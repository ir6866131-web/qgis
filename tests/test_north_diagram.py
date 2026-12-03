"""Regressões do diagrama: ângulos reais, rotação e reabertura no QGIS."""
from pathlib import Path
import importlib
import math
import tempfile
import unittest

from tests import test_layout_outputs as outputs
from tests.test_geometry_logic import QGIS_APP, modulo_dialogo
from qgis.core import QgsGeometry, QgsLayoutItemMarker, QgsPointXY, QgsProject
from qgis.PyQt.QtCore import QPointF


layout_module = outputs.modulo_layout


class NorthDiagramTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = outputs.LayoutOutputsTests()

    def tearDown(self):
        self.project.clear()

    def criar_planta(self):
        dados = self.fixture._dados()
        layout = layout_module.gerar_layout(
            dados, {"imovel": "Diagrama de teste"}, nome="Nortes A4", formato_folha="A4",
        )
        return dados, layout

    def marcadores(self, layout):
        resultado = {sigla: layout.itemById("agrimensura_norte_" + sigla)
                     for sigla in ("NQ", "NG", "NM")}
        for sigla, marker in resultado.items():
            self.assertIsInstance(marker, QgsLayoutItemMarker, sigla)
        return resultado

    def rotulos(self, layout):
        resultado = {sigla: layout.itemById("agrimensura_norte_rotulo_" + sigla)
                     for sigla in ("NQ", "NG", "NM")}
        for sigla, label in resultado.items():
            self.assertIsNotNone(label, sigla)
            self.assertEqual(label.text(), sigla)
        return resultado

    def assertAngulo(self, atual, esperado):
        diferenca = (float(atual) - float(esperado) + 180) % 360 - 180
        self.assertAlmostEqual(diferenca, 0.0, places=7)

    def test_girar_conteudo_e_quadro_atualiza_setas_e_siglas_imediatamente(self):
        dados, layout = self.criar_planta()
        mapa = layout.itemById("agrimensura_mapa_principal")
        markers = self.marcadores(layout)
        labels = self.rotulos(layout)
        orientacao = layout_module._dados_diagrama_orientacao(dados)
        offsets = {"NQ": 0.0, "NG": orientacao["convergencia"],
                   "NM": orientacao["convergencia"] + orientacao["declinacao"]}
        origens = {sigla: (marker.positionWithUnits().x(), marker.positionWithUnits().y())
                   for sigla, marker in markers.items()}
        posicoes = {sigla: (label.pos().x(), label.pos().y()) for sigla, label in labels.items()}
        fontes = {sigla: label.font().pointSizeF() for sigla, label in labels.items()}
        for sigla in ("NG", "NM"):
            self.assertAlmostEqual(origens[sigla][0], origens["NQ"][0], places=7)
            self.assertAlmostEqual(origens[sigla][1], origens["NQ"][1], places=7)
        # A mudança deve funcionar pelo vínculo nativo e pelos sinais, sem
        # precisar exportar, reabrir a janela ou pedir refresh manualmente.
        mapa.setMapRotation(31.0)
        mapa.setItemRotation(7.0)
        for sigla, marker in markers.items():
            with self.subTest(norte=sigla):
                self.assertAngulo(marker.northArrowRotation(), 38.0 + offsets[sigla])
                self.assertAlmostEqual(marker.positionWithUnits().x(), origens[sigla][0], places=7)
                self.assertAlmostEqual(marker.positionWithUnits().y(), origens[sigla][1], places=7)
                label = labels[sigla]
                self.assertNotEqual((label.pos().x(), label.pos().y()), posicoes[sigla])
                self.assertAngulo(label.rotation(), 0.0)
                self.assertEqual(label.font().pointSizeF(), fontes[sigla])
                self.assertGreaterEqual(label.font().pointSizeF(), 7.0)

    def test_reabrir_e_restaurar_vinculos_mantem_svg_e_reage_a_nova_rotacao(self):
        _, layout = self.criar_planta()
        mapa = layout.itemById("agrimensura_mapa_principal")
        mapa.setMapRotation(20.0)
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "nortes.qgz"
            self.assertTrue(self.project.write(str(caminho)))
            reaberto = QgsProject()
            try:
                self.assertTrue(reaberto.read(str(caminho)))
                layout_module.restaurar_vinculos_orientacao(reaberto)
                novo_layout = reaberto.layoutManager().layoutByName("Nortes A4")
                self.assertIsNotNone(novo_layout)
                novo_mapa = novo_layout.itemById("agrimensura_mapa_principal")
                markers = self.marcadores(novo_layout)
                labels = self.rotulos(novo_layout)
                posicoes = {sigla: (label.pos().x(), label.pos().y()) for sigla, label in labels.items()}
                offsets = {sigla: marker.northOffset() for sigla, marker in markers.items()}
                # Restaurar novamente é uma operação segura para o projeto já aberto.
                layout_module.restaurar_vinculos_orientacao(reaberto)
                novo_mapa.setMapRotation(65.0)
                for sigla, marker in markers.items():
                    with self.subTest(norte=sigla):
                        self.assertEqual(marker.linkedMap().id(), novo_mapa.id())
                        self.assertTrue(marker.symbol().symbolLayer(0).path().startswith("base64:"))
                        self.assertAngulo(marker.northArrowRotation(), 65.0 + offsets[sigla])
                        label = labels[sigla]
                        self.assertNotEqual((label.pos().x(), label.pos().y()), posicoes[sigla])
                        self.assertAngulo(label.rotation(), 0.0)
            finally:
                reaberto.clear()

    def test_atualizar_geometria_recalcula_angulos_e_preserva_rotacao_do_mapa(self):
        dados, layout = self.criar_planta()
        mapa = layout.itemById("agrimensura_mapa_principal")
        mapa.setMapRotation(25.0)
        antes = layout_module._dados_diagrama_orientacao(dados)
        camada = self.project.mapLayer(dados["camada_origem_id"])
        feicao = camada.getFeature(dados["feicao_origem_id"])
        anel = [QgsPointXY(p.x() + 10000.0, p.y()) for p in feicao.geometry().asPolygon()[0]]
        self.assertTrue(camada.dataProvider().changeGeometryValues({feicao.id(): QgsGeometry.fromPolygonXY([anel])}))
        camada.updateExtents()
        feicao = camada.getFeature(feicao.id())
        novos = modulo_dialogo.processar_poligonal(feicao, camada.crs(), camada.crs())
        novos.update(camada_origem_id=camada.id(), feicao_origem_id=feicao.id())
        esperado = layout_module._dados_diagrama_orientacao(novos)
        self.assertNotAlmostEqual(antes["convergencia"], esperado["convergencia"], places=4)
        self.assertTrue(layout_module.atualizar_layout(layout, novos))
        markers = self.marcadores(layout)
        self.assertAngulo(markers["NG"].northOffset(), esperado["convergencia"])
        self.assertAngulo(markers["NM"].northOffset(), esperado["convergencia"] + esperado["declinacao"])
        self.assertAngulo(markers["NG"].northArrowRotation(), 25.0 + esperado["convergencia"])
        self.assertIn(layout_module._angulo_com_ponto_cardinal(esperado["convergencia"]),
                      layout.itemById("agrimensura_norte_gamma").text())
        self.assertIn(layout_module._angulo_com_ponto_cardinal(esperado["declinacao"]),
                      layout.itemById("agrimensura_norte_declinacao").text())
        self.assertEqual(mapa.mapRotation(), 25.0)

    def conferir_anotacoes(self, layout, deslocamento_vertice=(0, 0), deslocamento_lado=(0, 0)):
        mapa = layout.itemById("agrimensura_mapa_principal")
        camada = layout_module._camada_vinculada_ao_layout(layout, "vertices")
        pontos = {}
        for feicao in camada.getFeatures():
            ponto = feicao.geometry().asPoint()
            pontos[str(feicao["vertex_id"])] = mapa.mapToScene(mapa.mapToItemCoords(QPointF(ponto.x(), ponto.y())))
        vertice = layout.itemById("vertex_label_1")
        ponto = pontos[vertice.customProperty("agrimensura/vertex_id")]
        # O XML do QGIS arredonda posições; 0,001 mm também cobre a reabertura.
        self.assertAlmostEqual(vertice.pos().x(), ponto.x() + float(vertice.customProperty("agrimensura/offset_x")) + deslocamento_vertice[0], delta=0.001)
        self.assertAlmostEqual(vertice.pos().y(), ponto.y() + float(vertice.customProperty("agrimensura/offset_y")) + deslocamento_vertice[1], delta=0.001)
        lado = next(item for item in layout.items() if item.customProperty("agrimensura/segment_id", ""))
        ini, fim = lado.customProperty("agrimensura/segment_id").split("|")
        p1, p2 = pontos[ini], pontos[fim]
        angulo = math.degrees(math.atan2(p2.y() - p1.y(), p2.x() - p1.x()))
        if angulo > 90:
            angulo -= 180
        elif angulo < -90:
            angulo += 180
        self.assertAngulo(lado.rotation(), angulo)
        radianos = math.radians(mapa.mapRotation() + mapa.rotation())
        ox, oy = (float(lado.customProperty("agrimensura/segment_offset_" + eixo)) for eixo in ("x", "y"))
        centro = lado.mapToScene(lado.rect().center())
        self.assertAlmostEqual(centro.x(), (p1.x() + p2.x()) / 2 + ox * math.cos(radianos) - oy * math.sin(radianos) + deslocamento_lado[0], delta=0.001)
        self.assertAlmostEqual(centro.y(), (p1.y() + p2.y()) / 2 + ox * math.sin(radianos) + oy * math.cos(radianos) + deslocamento_lado[1], delta=0.001)

    def test_girar_mapa_sincroniza_anotacoes_e_preserva_ajustes_manuais(self):
        dados, layout = self.criar_planta()
        mapa = layout.itemById("agrimensura_mapa_principal")
        vertice = layout.itemById("vertex_label_1")
        lado = next(item for item in layout.items() if item.customProperty("agrimensura/segment_id", ""))
        vertice.setPos(vertice.pos() + QPointF(3, -2))
        lado.setPos(lado.pos() + QPointF(4, 1))
        for giro in (31, 90, -45, 0):
            with self.subTest(giro=giro):
                mapa.setMapRotation(giro)
                mapa.setItemRotation(7)
                self.conferir_anotacoes(layout, (3, -2), (4, 1))
                self.assertTrue(layout_module.atualizar_layout(layout, dados))
                self.conferir_anotacoes(layout, (3, -2), (4, 1))

    def test_reabrir_servico_restaura_rotacao_das_anotacoes(self):
        _, layout = self.criar_planta()
        layout.itemById("agrimensura_mapa_principal").setMapRotation(20)
        store = importlib.import_module(f"{outputs.RAIZ_PLUGIN.name}.service_store")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "anotacoes.qgz"
            store.salvar_projeto_servico(self.project, caminho)
            reaberto = QgsProject()
            try:
                self.assertTrue(reaberto.read(str(caminho)))
                layout_module.restaurar_vinculos_orientacao(reaberto)
                novo = reaberto.layoutManager().layoutByName("Nortes A4")
                self.conferir_anotacoes(novo)
                novo.itemById("agrimensura_mapa_principal").setMapRotation(90)
                self.conferir_anotacoes(novo)
            finally:
                reaberto.clear()


if __name__ == "__main__":
    unittest.main()
