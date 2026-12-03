"""Integração: seleção do imóvel, rastreabilidade persistente e diálogo Qt real."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.test_geometry_logic import QGIS_APP, modulo_dialogo
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsGeometry, QgsPointXY,
    QgsProject, QgsVectorFileWriter, QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QFont, QFontDatabase
from qgis.PyQt.QtWidgets import QGridLayout, QMainWindow


class MessageBarStub:
    def __init__(self):
        self.messages = []

    def pushSuccess(self, *args):
        self.messages.append(("success", args))

    def pushWarning(self, *args):
        self.messages.append(("warning", args))


class IfaceStub:
    def __init__(self):
        self.window = QMainWindow()
        self.canvas = QgsMapCanvas(self.window)
        self.window.setCentralWidget(self.canvas)
        self.bar = MessageBarStub()

    def mainWindow(self):
        return self.window

    def mapCanvas(self):
        return self.canvas

    def messageBar(self):
        return self.bar

    def setActiveLayer(self, camada):
        self.active = camada


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.crs = QgsCoordinateReferenceSystem("EPSG:31983")
        self.project = QgsProject.instance()
        self.layers = []

    def tearDown(self):
        for layer_id in self.layers:
            self.project.removeMapLayer(layer_id)

    def camada_caderneta(self):
        calculo = modulo_dialogo.calcular_caderneta(
            [{"vertice": codigo, "angulo_graus": 90, "distancia_m": 10}
             for codigo in ("CAMPO-A", "CAMPO-B", "CAMPO-C", "CAMPO-D")],
            500000, 7400000, 0,
        )
        pontos = [QgsPointXY(v["leste"], v["norte"]) for v in calculo["vertices"]]
        geometria = QgsGeometry.fromPolygonXY([pontos + [pontos[0]]])
        calculo["fingerprint_geometria"] = sha256(bytes(geometria.asWkb())).hexdigest()
        calculo["crs_wkt"] = self.crs.toWkt()
        calculo["arquivo_origem"] = "levantamento.csv"
        camada = QgsVectorLayer("Polygon?crs=EPSG:31983", "caderneta_teste", "memory")
        camada.dataProvider().addAttributes([QgsField("agrimensura_caderneta", QVariant.String)])
        camada.updateFields()
        feicao = QgsFeature(camada.fields())
        feicao.setGeometry(geometria)
        feicao.setAttribute("agrimensura_caderneta", json.dumps(calculo, ensure_ascii=False, allow_nan=False))
        self.assertTrue(camada.dataProvider().addFeatures([feicao])[0])
        camada.updateExtents()
        return camada, calculo

    def dados(self, camada):
        feicao = modulo_dialogo.escolher_feicao_poligonal(camada)
        dados = modulo_dialogo.processar_poligonal(feicao, camada.crs(), camada.crs())
        modulo_dialogo.anexar_caderneta_aos_dados(dados, camada, feicao)
        return dados

    def registrar(self, camada):
        self.project.addMapLayer(camada)
        self.layers.append(camada.id())

    def dialogo(self, camada):
        self.registrar(camada)
        fonte_windows = Path("C:/Windows/Fonts/arial.ttf")
        if fonte_windows.is_file():
            QFontDatabase.addApplicationFont(str(fonte_windows))
            QGIS_APP.setFont(QFont("Arial", 9))
        iface = IfaceStub()
        dialogo = modulo_dialogo.AgrimensuraDialog(iface)
        dialogo.camadas.setCurrentIndex(dialogo.camadas.findData(camada.id()))
        dialogo.src_calculo.setCrs(self.crs)
        self.addCleanup(iface.window.close)
        self.addCleanup(dialogo.close)
        return dialogo, iface

    def test_selecao_ambigua_recusada_e_selecao_unica_respeitada(self):
        camada, _ = self.camada_caderneta()
        primeira = next(camada.getFeatures())
        copia = QgsFeature(primeira)
        self.assertTrue(camada.dataProvider().addFeatures([copia])[0])
        ids = [f.id() for f in camada.getFeatures()]
        with self.assertRaisesRegex(ValueError, "vários imóveis"):
            modulo_dialogo.escolher_feicao_poligonal(camada)
        camada.selectByIds(ids)
        with self.assertRaisesRegex(ValueError, "somente uma"):
            modulo_dialogo.escolher_feicao_poligonal(camada)
        camada.selectByIds([ids[1]])
        self.assertEqual(modulo_dialogo.escolher_feicao_poligonal(camada).id(), ids[1])

    def test_codigos_originais_e_residuos_preservados(self):
        camada, calculo = self.camada_caderneta()
        dados = self.dados(camada)
        self.assertEqual([v["id"] for v in dados["vertices"]], [v["id"] for v in calculo["vertices"]])
        self.assertEqual(dados["calculo_caderneta"]["observacoes"], calculo["observacoes"])
        self.assertEqual(dados["fechamento_caderneta"], calculo["resumo"])
        self.assertIs(dados["segmentos"][0]["inicio"], dados["vertices"][0])
        self.assertEqual(dados["segmentos"][0]["inicio"]["id"], "CAMPO-A")

    def test_metadados_corrompidos_nao_impedem_calculo_da_geometria(self):
        for defeito in ("resumo_incompleto", "numero_infinito", "codigo_ausente"):
            with self.subTest(defeito=defeito):
                camada, calculo = self.camada_caderneta()
                if defeito == "resumo_incompleto":
                    del calculo["resumo"]["erro_linear_m"]
                elif defeito == "numero_infinito":
                    calculo["resumo"]["erro_linear_m"] = float("inf")
                else:
                    del calculo["vertices"][0]["id"]
                feicao = next(camada.getFeatures())
                campo = camada.fields().indexFromName("agrimensura_caderneta")
                self.assertTrue(camada.dataProvider().changeAttributeValues({feicao.id(): {campo: json.dumps(calculo)}}))
                dados = self.dados(camada)
                self.assertAlmostEqual(dados["area_m2"], 100.0)
                self.assertNotIn("fechamento_caderneta", dados)
                self.assertTrue(any("inválidos" in aviso for aviso in dados["avisos_tecnicos"]))

    def test_edicao_geometrica_torna_residuos_somente_historicos(self):
        camada, _ = self.camada_caderneta()
        feicao = next(camada.getFeatures())
        geometria = QgsGeometry(feicao.geometry())
        self.assertTrue(geometria.moveVertex(500001, 7400010, 1))
        self.assertTrue(camada.dataProvider().changeGeometryValues({feicao.id(): geometria}))
        dados = self.dados(camada)
        self.assertNotIn("fechamento_caderneta", dados)
        self.assertNotIn("calculo_caderneta", dados)
        self.assertIn("calculo_caderneta_historico", dados)
        self.assertTrue(any("histórico" in aviso for aviso in dados["avisos_tecnicos"]))

    def test_mudanca_src_sem_mover_coordenadas_invalida_vinculo(self):
        camada, _ = self.camada_caderneta()
        camada.setCrs(QgsCoordinateReferenceSystem("EPSG:31984"))
        dados = self.dados(camada)
        self.assertNotIn("fechamento_caderneta", dados)
        self.assertIn("calculo_caderneta_historico", dados)

    def test_caderneta_persiste_apos_salvar_e_reabrir_geopackage(self):
        # O pool OGR mantém conexões abertas no Windows até sair do processo.
        # Isolamos o roundtrip para remover o arquivo temporário ao terminar.
        with tempfile.TemporaryDirectory() as diretorio:
            caminho = Path(diretorio) / "levantamento.gpkg"
            script = (
                "from tests.test_workflows import WorkflowTests; import sys; "
                "caso=WorkflowTests(); caso.setUp(); "
                "caso.verificar_roundtrip_geopackage(sys.argv[1]); caso.tearDown()"
            )
            resultado = subprocess.run(
                [sys.executable, "-c", script, str(caminho)],
                cwd=str(Path(__file__).resolve().parents[1]),
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)

    def verificar_roundtrip_geopackage(self, caminho):
        camada, calculo = self.camada_caderneta()
        opcoes = QgsVectorFileWriter.SaveVectorOptions()
        opcoes.driverName = "GPKG"
        opcoes.layerName = "imovel"
        resultado = QgsVectorFileWriter.writeAsVectorFormatV3(
            camada, str(caminho), self.project.transformContext(), opcoes,
        )
        self.assertEqual(resultado[0], QgsVectorFileWriter.NoError, str(resultado))
        reaberta = QgsVectorLayer(f"{caminho}|layername=imovel", "reaberta", "ogr")
        self.assertTrue(reaberta.isValid())
        self.assertFalse(reaberta.customProperty("agrimensura/calculo_caderneta", ""))
        dados = self.dados(reaberta)
        self.assertEqual(dados["calculo_caderneta"]["observacoes"], calculo["observacoes"])
        self.assertEqual(dados["vertices"][0]["id"], "CAMPO-A")

    def test_dialogo_real_tem_grid_e_falha_limpa_dados_anteriores(self):
        camada, _ = self.camada_caderneta()
        dialogo, iface = self.dialogo(camada)
        grades = dialogo.findChildren(QGridLayout)
        self.assertTrue(any(grade.rowCount() >= 5 and grade.columnCount() == 2 for grade in grades))
        dialogo.show()
        QGIS_APP.processEvents()
        captura = Path(__file__).resolve().parents[1] / "tmp" / "dialogo_revisado.png"
        captura.parent.mkdir(exist_ok=True)
        self.assertTrue(dialogo.grab().save(str(captura)))
        self.assertTrue(dialogo.calcular())
        self.assertTrue(dialogo.dados)
        self.assertTrue(dialogo.saida.toPlainText())
        with patch.object(modulo_dialogo, "escolher_feicao_poligonal", side_effect=ValueError("falha simulada")), \
                patch.object(modulo_dialogo.QMessageBox, "critical") as critica:
            self.assertFalse(dialogo.calcular())
            self.assertIsNone(dialogo.dados)
            self.assertEqual(dialogo.saida.toPlainText(), "")
            critica.assert_called_once()

    def test_mover_extremo_norte_preserva_identidade_e_confrontantes(self):
        camada, _ = self.camada_caderneta()
        dialogo, iface = self.dialogo(camada)
        dialogo.codigo_credenciado.setText("AB12")
        self.assertTrue(dialogo.calcular())
        antes = {v["indice_origem"]: v["id"] for v in dialogo.dados["vertices"]}
        pares = {}
        for indice, segmento in enumerate(dialogo.dados["segmentos"]):
            segmento["confrontante"] = f"Vizinho {indice}"
            pares[(segmento["inicio"]["id"], segmento["fim"]["id"])] = segmento["confrontante"]
        feicao = next(camada.getFeatures())
        geometria = QgsGeometry(feicao.geometry())
        self.assertTrue(geometria.moveVertex(500000, 7400020, 1))
        self.assertTrue(camada.dataProvider().changeGeometryValues({feicao.id(): geometria}))
        with patch.object(modulo_dialogo.QMessageBox, "warning") as aviso:
            self.assertTrue(dialogo.atualizar_planta())
            aviso.assert_not_called()
        self.assertEqual({v["indice_origem"]: v["id"] for v in dialogo.dados["vertices"]}, antes)
        for segmento in dialogo.dados["segmentos"]:
            self.assertEqual(segmento["confrontante"], pares[(segmento["inicio"]["id"], segmento["fim"]["id"])])
        self.assertNotIn("fechamento_caderneta", dialogo.dados)
        self.assertIn("calculo_caderneta_historico", dialogo.dados)


if __name__ == "__main__":
    unittest.main()
