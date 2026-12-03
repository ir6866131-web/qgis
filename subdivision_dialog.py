"""Prévia de desmembramento por linhas ou áreas, sem alterar a matriz."""
import math

from qgis.PyQt.QtCore import Qt, QLocale, QVariant
from qgis.PyQt.QtGui import QColor, QFont
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)
from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsCoordinateTransform, QgsFeature,
    QgsField, QgsFillSymbol, QgsGeometry, QgsLineSymbol, QgsPointXY,
    QgsProject, QgsRendererCategory, QgsVectorLayer, QgsWkbTypes,
    QgsPalLayerSettings, QgsTextFormat, QgsTextBufferSettings, QgsVectorLayerSimpleLabeling,
)
from qgis.gui import QgsMapCanvas, QgsMapToolEmitPoint, QgsMapToolPan


CORES_PARCELAS = ("#789986", "#C5A27E", "#97AEB6", "#B2B985", "#C5A4A4", "#AAA4C0")


def numero_area(valor, casas=2):
    return f"{valor:,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")


class SubdivisionDialog(QDialog):
    """Conferência explícita das parcelas antes de criar uma nova camada."""

    def __init__(self, dados, identificacao, parent=None):
        super().__init__(parent)
        self.dados, self.identificacao = dados, dict(identificacao)
        self.geometria = QgsGeometry(dados["geometria"])
        self.crs = dados["crs"]
        self.resultado = self.resultado_final = None
        self.linhas_desenhadas = []
        self._primeiro_ponto = None
        self._camadas_previas = []
        self._construindo = True
        self._unidade_anterior = 1.0
        self.setWindowTitle("VÉRTIA — Desmembrar imóvel")
        tela = self.screen().availableGeometry()
        self.resize(min(1120, int(tela.width() * .92)), min(810, int(tela.height() * .9)))
        layout = QVBoxLayout(self)
        titulo = QLabel("Desmembramento do imóvel")
        titulo.setStyleSheet("font-size:18px; font-weight:600; color:#344D42; margin:4px 0;")
        layout.addWidget(titulo)
        resumo = QLabel(f"{identificacao.get('imovel') or 'Imóvel selecionado'}  ·  "
            f"Área da matriz: {numero_area(dados['area_m2'])} m²  ·  {self.crs.authid() or self.crs.description()}")
        resumo.setWordWrap(True)
        layout.addWidget(resumo)
        corpo = QSplitter(Qt.Orientation.Horizontal, self)
        controles = QWidget(self)
        esquerda = QVBoxLayout(controles)
        esquerda.setContentsMargins(0, 0, 8, 0)
        self.metodos = QTabWidget(self)
        self.aba_areas = QWidget(self)
        areas_layout = QVBoxLayout(self.aba_areas)
        orientacao = QFormLayout()
        self.azimute = QDoubleSpinBox(self)
        self.azimute.setRange(0, 359.999999)
        self.azimute.setDecimals(4)
        self.azimute.setSuffix("°")
        self.azimute.setLocale(QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil))
        self.azimute.setToolTip("Direção das divisas: 0° norte-sul; 90° leste-oeste. Contado do norte, no sentido horário.")
        self.lado = QComboBox(self)
        self.lado.addItem("Esquerdo da direção informada", "menor")
        self.lado.addItem("Direito da direção informada", "maior")
        self.unidade = QComboBox(self)
        self.unidade.addItem("m²", 1.0)
        self.unidade.addItem("ha", 10000.0)
        orientacao.addRow("Azimute das divisas:", self.azimute)
        orientacao.addRow("Começar pelo lado:", self.lado)
        orientacao.addRow("Unidade das áreas:", self.unidade)
        areas_layout.addLayout(orientacao)
        nota = QLabel("As divisas serão paralelas. Em 0°, o lado esquerdo é oeste; em 90°, é norte. A sobra forma o remanescente.")
        nota.setWordWrap(True)
        areas_layout.addWidget(nota)
        self.areas = QTableWidget(0, 2, self)
        self.areas.setHorizontalHeaderLabels(["Nome da parcela", "Área desejada"])
        self.areas.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        areas_layout.addWidget(self.areas, 1)
        linha_botoes = QHBoxLayout()
        adicionar = QPushButton("Adicionar parcela")
        remover = QPushButton("Remover")
        adicionar.clicked.connect(lambda: self.adicionar_area())
        remover.clicked.connect(self.remover_area)
        linha_botoes.addWidget(adicionar)
        linha_botoes.addWidget(remover)
        areas_layout.addLayout(linha_botoes)
        iguais_layout = QHBoxLayout()
        self.quantidade_iguais = QSpinBox(self)
        self.quantidade_iguais.setRange(2, 100)
        iguais_layout.addWidget(self.quantidade_iguais)
        iguais = QPushButton("Preencher partes iguais")
        iguais.clicked.connect(self.preencher_iguais)
        iguais_layout.addWidget(iguais)
        areas_layout.addLayout(iguais_layout)
        self.nome_remanescente = QLineEdit("Remanescente", self)
        rem_form = QFormLayout()
        rem_form.addRow("Nome da sobra:", self.nome_remanescente)
        areas_layout.addLayout(rem_form)
        self.metodos.addTab(self.aba_areas, "Por áreas")
        self.aba_linhas = QWidget(self)
        linhas_layout = QVBoxLayout(self.aba_linhas)
        self.fonte_linhas = QComboBox(self)
        self.fonte_linhas.addItem("Desenhar cortes na prévia", None)
        for camada in QgsProject.instance().mapLayers().values():
            if isinstance(camada, QgsVectorLayer) and camada.isValid() and not camada.customProperty("agrimensura/layout_temporario", "") and camada.geometryType() == QgsWkbTypes.GeometryType.LineGeometry:
                self.fonte_linhas.addItem(camada.name(), camada.id())
        linhas_layout.addWidget(QLabel("Linhas de corte:"))
        linhas_layout.addWidget(self.fonte_linhas)
        self.desenhar_btn = QPushButton("Desenhar corte com dois pontos")
        self.desenhar_btn.clicked.connect(self.iniciar_desenho)
        linhas_layout.addWidget(self.desenhar_btn)
        limpar = QPushButton("Limpar cortes desenhados")
        limpar.clicked.connect(self.limpar_linhas)
        linhas_layout.addWidget(limpar)
        instrucoes = QLabel("Clique no começo e no fim de cada corte, atravessando o imóvel. Comece e termine fora do limite. Você pode desenhar vários cortes.\n\nAo usar uma camada, serão usadas as linhas selecionadas; sem seleção, todas as linhas.")
        instrucoes.setWordWrap(True)
        linhas_layout.addWidget(instrucoes)
        linhas_layout.addStretch()
        self.metodos.addTab(self.aba_linhas, "Por linhas")
        esquerda.addWidget(self.metodos, 1)
        self.prever_btn = QPushButton("Calcular e conferir prévia")
        self.prever_btn.setStyleSheet("padding:8px; background:#344D42; color:white;")
        self.prever_btn.clicked.connect(self.calcular_previa)
        esquerda.addWidget(self.prever_btn)
        corpo.addWidget(controles)
        direita = QWidget(self)
        direita_layout = QVBoxLayout(direita)
        direita_layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = QgsMapCanvas(self)
        self.canvas.setCanvasColor(QColor("#FAFCFA"))
        self.canvas.setDestinationCrs(self.crs)
        self.canvas.setMinimumSize(350, 260)
        self._pan = QgsMapToolPan(self.canvas)
        self._desenho = QgsMapToolEmitPoint(self.canvas)
        self._desenho.canvasClicked.connect(self._capturar_corte)
        self.canvas.setMapTool(self._pan)
        direita_layout.addWidget(self.canvas, 3)
        self.status = QLabel("Informe as áreas ou as linhas e calcule a prévia.")
        self.status.setWordWrap(True)
        direita_layout.addWidget(self.status)
        self.parcelas = QTableWidget(0, 6, self)
        self.parcelas.setHorizontalHeaderLabels(["Nome", "Papel", "Área (m²)", "Área (ha)", "Perímetro (m)", "% da matriz"])
        self.parcelas.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.parcelas.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.parcelas.setMinimumHeight(145)
        self.parcelas.itemChanged.connect(self._atualizar_nomes_previa)
        direita_layout.addWidget(self.parcelas, 2)
        self.balanco = QLabel("A matriz será preservada; as parcelas serão criadas em uma nova camada.")
        self.balanco.setWordWrap(True)
        direita_layout.addWidget(self.balanco)
        corpo.addWidget(direita)
        corpo.setSizes([360, 710])
        layout.addWidget(corpo, 1)
        self.botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel, self)
        self.criar_btn = self.botoes.addButton("Criar parcelas conferidas", QDialogButtonBox.ButtonRole.AcceptRole)
        self.criar_btn.setEnabled(False)
        self.criar_btn.clicked.connect(self.confirmar)
        self.botoes.rejected.connect(self.reject)
        layout.addWidget(self.botoes)
        self.metodos.currentChanged.connect(self._invalidar_previa)
        self.azimute.valueChanged.connect(self._invalidar_previa)
        self.lado.currentIndexChanged.connect(self._invalidar_previa)
        self.unidade.currentIndexChanged.connect(self._trocar_unidade)
        self.fonte_linhas.currentIndexChanged.connect(self._invalidar_previa)
        self.areas.itemChanged.connect(self._invalidar_previa)
        self.nome_remanescente.textChanged.connect(self._invalidar_previa)
        self.adicionar_area(dados["area_m2"] / 2)
        self._construindo = False
        self._mostrar_geometrias([])

    def adicionar_area(self, area_m2=None):
        if self.areas.rowCount() >= 100:
            return
        linha = self.areas.rowCount()
        self.areas.insertRow(linha)
        usados = {self.areas.item(i, 0).text() for i in range(linha) if self.areas.item(i, 0)}
        numero = linha + 1
        while f"Parcela {numero:02d}" in usados:
            numero += 1
        self.areas.setItem(linha, 0, QTableWidgetItem(f"Parcela {numero:02d}"))
        valor = QDoubleSpinBox(self.areas)
        valor.setLocale(QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil))
        valor.setDecimals(6)
        valor.setRange(.000001, 1e14)
        valor.setGroupSeparatorShown(True)
        valor.setValue((area_m2 if area_m2 is not None else self.dados["area_m2"] / 4) / self.unidade.currentData())
        valor.valueChanged.connect(self._invalidar_previa)
        self.areas.setCellWidget(linha, 1, valor)
        self._invalidar_previa()

    def remover_area(self):
        linha = self.areas.currentRow()
        if linha >= 0:
            self.areas.removeRow(linha)
            self._invalidar_previa()

    def preencher_iguais(self):
        self.areas.setRowCount(0)
        quantidade = self.quantidade_iguais.value()
        for _ in range(quantidade):
            self.adicionar_area(self.dados["area_m2"] / quantidade)

    def _trocar_unidade(self):
        novo = self.unidade.currentData()
        for i in range(self.areas.rowCount()):
            valor = self.areas.cellWidget(i, 1)
            valor.blockSignals(True)
            valor.setValue(valor.value() * self._unidade_anterior / novo)
            valor.blockSignals(False)
        self._unidade_anterior = novo
        self._invalidar_previa()

    def _invalidar_previa(self, *args):
        if self._construindo:
            return
        self.resultado = self.resultado_final = None
        self.criar_btn.setEnabled(False)
        self.parcelas.setRowCount(0)
        self.status.setText("Parâmetros alterados. Calcule a prévia para conferir as parcelas.")
        self.balanco.setText("A matriz será preservada; as parcelas serão criadas em uma nova camada.")
        self._mostrar_geometrias([])

    def iniciar_desenho(self):
        self.metodos.setCurrentIndex(1)
        self.fonte_linhas.setCurrentIndex(0)
        self._primeiro_ponto = None
        self.canvas.setMapTool(self._desenho)
        self.status.setText("Clique no primeiro ponto do corte, fora do imóvel; depois clique no ponto final.")

    def _capturar_corte(self, ponto, botao):
        if botao != Qt.MouseButton.LeftButton:
            self._primeiro_ponto = None
            self.canvas.setMapTool(self._pan)
            return
        if self._primeiro_ponto is None:
            self._primeiro_ponto = QgsPointXY(ponto)
            self.status.setText("Agora clique no ponto final do corte, do outro lado do imóvel.")
            return
        if self._primeiro_ponto == ponto:
            return
        self.linhas_desenhadas.append(QgsGeometry.fromPolylineXY([self._primeiro_ponto, QgsPointXY(ponto)]))
        self._primeiro_ponto = None
        self.canvas.setMapTool(self._pan)
        self._invalidar_previa()
        self.status.setText(f"{len(self.linhas_desenhadas)} corte(s) desenhado(s). Calcule a prévia ou desenhe outro corte.")

    def limpar_linhas(self):
        self.linhas_desenhadas.clear()
        self._primeiro_ponto = None
        self._invalidar_previa()

    def _obter_linhas(self):
        camada_id = self.fonte_linhas.currentData()
        if not camada_id:
            return [QgsGeometry(g) for g in self.linhas_desenhadas]
        camada = QgsProject.instance().mapLayer(camada_id)
        if not camada or not camada.isValid() or not camada.crs().isValid():
            raise ValueError("A camada de linhas precisa estar disponível e ter SRC válido.")
        transformar = QgsCoordinateTransform(camada.crs(), self.crs, QgsProject.instance())
        feicoes = camada.getSelectedFeatures() if camada.selectedFeatureCount() else camada.getFeatures()
        linhas = []
        for f in feicoes:
            g = QgsGeometry(f.geometry())
            if g.isNull() or g.isEmpty() or QgsWkbTypes.isCurvedType(g.wkbType()):
                raise ValueError("As linhas de corte devem ter geometria válida e segmentos retos.")
            if g.transform(transformar) != 0:
                raise ValueError("Não foi possível transformar uma linha para o SRC de cálculo.")
            partes = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
            linhas.extend(QgsGeometry.fromPolylineXY(p) for p in partes)
            if len(linhas) > 100:
                raise ValueError("Use no máximo 100 linhas de corte por operação.")
        return linhas

    def calcular_previa(self):
        from .subdivision import dividir_por_areas, dividir_por_linhas
        try:
            if self.metodos.currentIndex() == 0:
                nomes = [self.areas.item(i, 0).text().strip() for i in range(self.areas.rowCount())]
                valores = [self.areas.cellWidget(i, 1).value() * self.unidade.currentData() for i in range(self.areas.rowCount())]
                self.resultado = dividir_por_areas(self.geometria, valores, self.azimute.value(), self.lado.currentData(), self.crs)
                if self.resultado.get("indice_remanescente") is not None:
                    nomes.append(self.nome_remanescente.text().strip())
            else:
                self.resultado = dividir_por_linhas(self.geometria, self._obter_linhas(), self.crs)
                nomes = [f"Parcela {i + 1:02d}" for i in range(len(self.resultado["parcelas"]))]
            self._validar_nomes(nomes)
            self._preencher_resultados(nomes)
            self._mostrar_geometrias(self.resultado["parcelas"])
            soma = math.fsum(self.resultado["areas_m2"])
            self.balanco.setText(f"Matriz: {numero_area(self.resultado['area_original_m2'], 4)} m²  ·  "
                f"Parcelas: {numero_area(soma, 4)} m²\nDiferença: {numero_area(self.resultado['diferenca_m2'], 6)} m². "
                "Cobertura e ausência de sobreposição conferidas.")
            self.balanco.setStyleSheet("color:#344D42; font-weight:600;")
            self.status.setText("Confira o desenho, os nomes e o papel de cada parte. A matriz permanecerá intacta.")
            self.criar_btn.setEnabled(True)
            return True
        except Exception as erro:
            self._invalidar_previa()
            QMessageBox.warning(self, "Não foi possível dividir o imóvel", str(erro))
            return False

    def _preencher_resultados(self, nomes):
        self.parcelas.setRowCount(len(nomes))
        remanescente = self.resultado.get("indice_remanescente")
        for i, nome in enumerate(nomes):
            item = QTableWidgetItem(nome)
            item.setBackground(QColor(CORES_PARCELAS[i % len(CORES_PARCELAS)]).lighter(165))
            self.parcelas.setItem(i, 0, item)
            papel = QComboBox(self.parcelas)
            papel.addItem("Parcela", "parcela")
            papel.addItem("Remanescente", "remanescente")
            papel.setCurrentIndex(1 if i == remanescente else 0)
            papel.setEnabled(self.metodos.currentIndex() == 1)
            self.parcelas.setCellWidget(i, 1, papel)
            medidas = [numero_area(self.resultado["areas_m2"][i], 4),
                numero_area(self.resultado["areas_m2"][i] / 10000, 6),
                numero_area(self.resultado["perimetros_m"][i], 3),
                numero_area(self.resultado["areas_m2"][i] / self.resultado["area_original_m2"] * 100, 3)]
            for j, texto in enumerate(medidas, 2):
                celula = QTableWidgetItem(texto)
                celula.setFlags(celula.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.parcelas.setItem(i, j, celula)

    @staticmethod
    def _validar_nomes(nomes):
        if any(not n or len(n) > 120 for n in nomes):
            raise ValueError("Informe um nome de até 120 caracteres para cada parcela.")
        if len({n.casefold() for n in nomes}) != len(nomes):
            raise ValueError("Cada parcela e o remanescente devem ter nomes diferentes.")

    def confirmar(self):
        try:
            if not self.resultado:
                raise ValueError("Calcule e confira a prévia antes de criar as parcelas.")
            nomes = [self.parcelas.item(i, 0).text().strip() for i in range(self.parcelas.rowCount())]
            self._validar_nomes(nomes)
            restantes = [i for i in range(self.parcelas.rowCount())
                         if self.parcelas.cellWidget(i, 1).currentData() == "remanescente"]
            if len(restantes) > 1:
                raise ValueError("Marque no máximo uma parte como remanescente.")
            self.resultado_final = {"resultado": self.resultado, "nomes": nomes,
                "indice_remanescente": restantes[0] if restantes else None}
            self.accept()
        except ValueError as erro:
            QMessageBox.warning(self, "Conferir parcelas", str(erro))

    def _mostrar_geometrias(self, parcelas):
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        self._camadas_previas = []
        camada = QgsVectorLayer("Polygon", "Prévia das parcelas", "memory")
        camada.setCrs(self.crs)
        camada.dataProvider().addAttributes([QgsField("parte", QVariant.Int), QgsField("rotulo", QVariant.String)])
        camada.updateFields()
        geometrias = parcelas or [self.geometria]
        feicoes, categorias = [], []
        for i, g in enumerate(geometrias):
            f = QgsFeature(camada.fields())
            f.setGeometry(QgsGeometry(g))
            nome = (self.parcelas.item(i, 0).text() if parcelas and i < self.parcelas.rowCount() and self.parcelas.item(i, 0)
                    else self.identificacao.get("imovel") or "Matriz")
            f.setAttributes([i, nome])
            feicoes.append(f)
            simbolo = QgsFillSymbol.createSimple({"color": CORES_PARCELAS[i % len(CORES_PARCELAS)] if parcelas else "#EDF2ED",
                "outline_color": "#344D42", "outline_width": "0.35"})
            categorias.append(QgsRendererCategory(i, simbolo, str(i + 1)))
        camada.dataProvider().addFeatures(feicoes)
        camada.setRenderer(QgsCategorizedSymbolRenderer("parte", categorias))
        formato = QgsTextFormat()
        fonte = QFont("Arial", 9)
        fonte.setBold(True)
        formato.setFont(fonte)
        formato.setSize(9)
        formato.setColor(QColor("#303A34"))
        buffer = QgsTextBufferSettings()
        buffer.setEnabled(True)
        buffer.setSize(.7)
        buffer.setColor(QColor("#FFFFFF"))
        formato.setBuffer(buffer)
        rotulos = QgsPalLayerSettings()
        rotulos.fieldName = "rotulo"
        rotulos.setFormat(formato)
        camada.setLabeling(QgsVectorLayerSimpleLabeling(rotulos))
        camada.setLabelsEnabled(True)
        camada.updateExtents()
        self._camadas_previas.append(camada)
        camadas = [camada]
        if self.metodos.currentIndex() == 1 and self.linhas_desenhadas and self.fonte_linhas.currentData() is None:
            cortes = QgsVectorLayer("LineString", "Cortes", "memory")
            cortes.setCrs(self.crs)
            fs = []
            for g in self.linhas_desenhadas:
                f = QgsFeature()
                f.setGeometry(QgsGeometry(g))
                fs.append(f)
            cortes.dataProvider().addFeatures(fs)
            cortes.renderer().setSymbol(QgsLineSymbol.createSimple({"line_color": "#B38A63", "line_width": "0.5"}))
            self._camadas_previas.append(cortes)
            camadas.insert(0, cortes)
        self.canvas.setLayers(camadas)
        ext = self.geometria.boundingBox()
        ext.scale(1.3)
        self.canvas.setExtent(ext)
        self.canvas.refresh()

    def _atualizar_nomes_previa(self, item):
        if item.column() != 0 or not self.resultado or not self._camadas_previas:
            return
        camada = self._camadas_previas[0]
        indice = camada.fields().indexFromName("rotulo")
        if indice < 0:
            return
        valores = {}
        for f in camada.getFeatures():
            linha = int(f["parte"])
            celula = self.parcelas.item(linha, 0)
            if celula is not None:
                valores[f.id()] = {indice: celula.text()}
        camada.dataProvider().changeAttributeValues(valores)
        camada.triggerRepaint()
        self.canvas.refresh()

    def done(self, resultado):
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        super().done(resultado)
