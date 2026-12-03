"""Geração de curvas de nível a partir de rasters de elevação no QGIS."""
from datetime import datetime, timezone
import re
from qgis.PyQt.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QLineEdit, QMessageBox, QSpinBox, QVBoxLayout,
)
from qgis.core import QgsProcessing, QgsProject, QgsRasterLayer, QgsVectorLayer


class ContourDialog(QDialog):
    """Executa o algoritmo nativo de contorno e adiciona o resultado ao projeto."""

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle("Gerar curvas de nível")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.rasters = QComboBox()
        self.rasters.setToolTip(
            "Selecione um MDE/MDT ou outro raster que armazene cotas. "
            "Imagens de satélite não contêm elevação e não servem para gerar curvas de nível."
        )
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer, QgsRasterLayer) and layer.isValid():
                self.rasters.addItem(layer.name(), layer.id())
        if not self.rasters.count():
            self.rasters.addItem("Nenhum raster carregado", None)
        form.addRow("MDE/MDT (raster de elevação):", self.rasters)

        self.banda = QSpinBox()
        self.banda.setMinimum(1)
        self.banda.setToolTip("Banda que contém as cotas, sem conversão automática de unidades ou datum vertical.")
        form.addRow("Banda de elevação:", self.banda)
        self.rasters.currentIndexChanged.connect(self._atualizar_bandas)
        self._atualizar_bandas()

        self.intervalo = QDoubleSpinBox()
        self.intervalo.setDecimals(3)
        self.intervalo.setRange(0.001, 1000000.0)
        self.intervalo.setValue(1.0)
        self.intervalo.setToolTip("Intervalo vertical nas unidades dos valores do raster (geralmente metros).")
        form.addRow("Equidistância (unidades do raster):", self.intervalo)

        self.campo = QLineEdit("ELEV")
        self.campo.setMaxLength(10)
        self.campo.setToolTip("Nome do campo que armazenará a cota de cada curva.")
        form.addRow("Campo de elevação:", self.campo)

        self.referencia_vertical = QLineEdit()
        self.referencia_vertical.setPlaceholderText("Ex.: altitude normal, datum Imbituba; ou altura elipsoidal")
        form.addRow("Referência altimétrica:", self.referencia_vertical)

        self.nome_saida = QLineEdit("Curvas de nível")
        form.addRow("Nome da camada de saída:", self.nome_saida)
        layout.addLayout(form)

        buttons = QDialogButtonBox()
        self.gerar_btn = buttons.addButton("Gerar", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        self.gerar_btn.clicked.connect(self.gerar)
        layout.addWidget(buttons)

    def _atualizar_bandas(self):
        layer = QgsProject.instance().mapLayer(self.rasters.currentData())
        valido = isinstance(layer, QgsRasterLayer) and layer.isValid() and layer.bandCount() > 0
        self.banda.setMaximum(layer.bandCount() if valido else 1)
        self.banda.setEnabled(valido)

    def gerar(self):
        layer = QgsProject.instance().mapLayer(self.rasters.currentData())
        if not isinstance(layer, QgsRasterLayer) or not layer.isValid():
            QMessageBox.warning(self, "Raster necessário", "Carregue um raster válido de elevação no projeto.")
            return
        field = self.campo.text().strip()
        name = self.nome_saida.text().strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,9}", field):
            QMessageBox.warning(self, "Campo inválido", "Use até 10 caracteres, iniciando por letra e contendo letras sem acento, números ou _.")
            return
        if not name:
            QMessageBox.warning(self, "Nome necessário", "Informe um nome para a camada de saída.")
            return
        try:
            import processing
            result = processing.run(
                # Curvas de nível são fornecidas pelo provedor GDAL do QGIS.
                "gdal:contour",
                {
                    "INPUT": layer,
                    "BAND": self.banda.value(),
                    "INTERVAL": self.intervalo.value(),
                    "FIELD_NAME": field,
                    "CREATE_3D": False,
                    # Respeitar as células vazias evita curvas artificiais até
                    # os valores sentinela (por exemplo, -9999).
                    "IGNORE_NODATA": False,
                    "NODATA": None,
                    "OFFSET": 0.0,
                    "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT,
                },
            )
            output = result.get("OUTPUT")
            if isinstance(output, str):
                output = QgsVectorLayer(output, name, "ogr")
            if not isinstance(output, QgsVectorLayer) or not output.isValid():
                raise RuntimeError("O QGIS não retornou uma camada vetorial válida.")
            if output.featureCount() == 0:
                raise ValueError(
                    "Nenhuma curva foi criada. Confira se a banda selecionada contém cotas "
                    "e reduza a equidistância para ficar abaixo da variação de elevação do raster."
                )
            output.setName(name)
            referencia_vertical = self.referencia_vertical.text().strip() or "Não informada"
            gerado_em = datetime.now(timezone.utc).isoformat()
            parametros = {
                "algoritmo": "gdal:contour", "raster_nome": layer.name(),
                "raster_id": layer.id(), "banda": self.banda.value(),
                "equidistancia": self.intervalo.value(), "campo_cota": field,
                "referencia_vertical": referencia_vertical,
                "gerado_em_utc": gerado_em, "respeita_nodata": True,
            }
            for chave, valor in parametros.items():
                output.setCustomProperty("agrimensura/curvas/" + chave, valor)
            metadados = output.metadata()
            metadados.setAbstract(
                f"Curvas derivadas de {layer.name()}; banda {self.banda.value()}; "
                f"equidistância {self.intervalo.value():g} nas unidades dos valores do raster; "
                f"referência altimétrica: {referencia_vertical}. Algoritmo gdal:contour, "
                f"NoData respeitado; geração UTC {gerado_em}. "
                "As cotas mantêm as unidades e o referencial vertical do raster de origem."
            )
            output.setMetadata(metadados)
            QgsProject.instance().addMapLayer(output)
            self.iface.messageBar().pushSuccess(
                "Agrimensura", f"Curvas de nível geradas com intervalo de {self.intervalo.value():g}."
            )
            self.accept()
        except Exception as erro:
            QMessageBox.critical(
                self,
                "Falha na geração das curvas",
                f"{erro}\n\nConfira se o provedor Processing e o algoritmo GDAL de contorno estão disponíveis.",
            )
