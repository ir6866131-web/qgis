"""Legendas nativas em retrato: tema, texto integral e limites de impressão."""
import builtins
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from tests import test_layout_outputs as fixtures
from tests.test_geometry_logic import QGIS_APP
from qgis.core import (
    Qgis, QgsCategorizedSymbolRenderer, QgsField, QgsFillSymbol, QgsLayerTreeModel,
    QgsLayoutExporter, QgsLayoutItemLegend, QgsMapThemeCollection, QgsPrintLayout,
    QgsProject, QgsRendererCategory, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QFont, QFontDatabase


layouts = fixtures.modulo_layout


def normalizar(texto):
    return "".join(str(texto).split())


class PortraitLegendTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = fixtures.LayoutOutputsTests()
        fonte = Path("C:/Windows/Fonts/arial.ttf")
        if fonte.is_file():
            QFontDatabase.addApplicationFont(str(fonte))
            QGIS_APP.setFont(QFont("Arial", 9))

    def tearDown(self):
        self.project.clear()

    def preparar(self, muitas_classes=False):
        dados = self.fixture._dados()
        camada = self.project.mapLayer(dados["camada_origem_id"])
        camada.setName("Cobertura e uso do solo nas áreas de preservação permanente e reserva legal do imóvel")
        camada.dataProvider().addAttributes([QgsField("classe", QVariant.String)])
        camada.updateFields()
        rotulos = ([f"Classe demonstrativa de uso e cobertura do solo número {i}" for i in range(60)]
                   if muitas_classes else [
                       "Vegetação nativa em estágio avançado de regeneração na área de preservação permanente",
                       "CLASSE_" + "DEMONSTRATIVA" * 9,
                       "CLASSE_OCULTA_NO_TEMA",
                   ])
        categorias = [QgsRendererCategory(str(i), QgsFillSymbol.createSimple({"color": cor}), rotulo)
                      for i, (cor, rotulo) in enumerate(zip(
                          ["#358454", "#DBB64C", "#A65542"] * (len(rotulos) // 3 + 1), rotulos))]
        camada.setRenderer(QgsCategorizedSymbolRenderer("classe", categorias))
        if not muitas_classes:
            chave_oculta = camada.renderer().legendSymbolItems()[-1].ruleKey()
            camada.renderer().checkLegendSymbolItem(chave_oculta, False)
        raiz = self.project.layerTreeRoot()
        modelo = QgsLayerTreeModel(raiz)
        modelo.layerLegendNodes(raiz.findLayer(camada.id()))
        tema = "Tema de conferência da legenda"
        estado = QgsMapThemeCollection.createThemeFromCurrentState(raiz, modelo)
        self.project.mapThemeCollection().insert(tema, estado)
        # Camadas adicionadas depois do tema não podem entrar na legenda.
        for nome, auxiliar in (("FORA_DO_TEMA", False), ("AUXILIAR_FORA_DO_TEMA", True)):
            extra = QgsVectorLayer("Polygon?crs=EPSG:31983", nome, "memory")
            if auxiliar:
                extra.setCustomProperty("agrimensura/layout_temporario", "conferencia")
            self.project.addMapLayer(extra)
        return dados, camada, tema, rotulos

    def criar(self, dados, tema, formato="A4"):
        return layouts.gerar_layout_tematico(dados, {"imovel": "Imóvel fictício da legenda"},
            tema=tema, titulo="Mapa temático de teste", formato_folha=formato,
            orientacao_folha="Retrato")

    def conferir_saida(self, layout, camada, tema, rotulos):
        legenda = layout.itemById("agrimensura_legenda_tematico")
        self.assertIsInstance(legenda, QgsLayoutItemLegend)
        mapa = layout.itemById("agrimensura_mapa_tematico")
        self.assertTrue(mapa.followVisibilityPreset())
        self.assertEqual(mapa.followVisibilityPresetName(), tema)
        self.assertFalse(legenda.autoUpdateModel())
        self.assertEqual([no.layerId() for no in legenda.model().rootGroup().findLayers()], [camada.id()])
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "legenda.svg"
            configuracao = QgsLayoutExporter.SvgExportSettings()
            configuracao.dpi = 96
            configuracao.textRenderFormat = Qgis.TextRenderFormat.AlwaysText
            self.assertEqual(QgsLayoutExporter(layout).exportToSvg(str(caminho), configuracao),
                             QgsLayoutExporter.ExportResult.Success)
            QGIS_APP.processEvents()
            texto = "\n".join("".join(no.itertext()) for no in ElementTree.parse(caminho).getroot().iter()
                              if no.tag.endswith("}text"))
        for esperado in (camada.name(), *rotulos[:2]):
            self.assertIn(normalizar(esperado), normalizar(texto))
        for ausente in (rotulos[-1], "FORA_DO_TEMA", "AUXILIAR_FORA_DO_TEMA"):
            self.assertNotIn(normalizar(ausente), normalizar(texto))
        fator = layout.pageCollection().page(0).sizeWithUnits().width() / 297.0
        self.assertLessEqual(legenda.positionWithUnits().x() + legenda.sizeWithUnits().width(),
                             98.0 * fator + 0.1)
        self.assertLessEqual(legenda.positionWithUnits().y() + legenda.sizeWithUnits().height(),
                             397.0 * fator + 0.1)
        self.assertGreaterEqual(legenda.style(layouts.QgsLegendStyle.Style.SymbolLabel).font().pointSizeF(), 7.0)
        return legenda

    def test_nomes_e_classes_longos_cabem_em_a4_a3_sem_mudar_tema_ou_simbologia(self):
        dados, camada, tema, rotulos = self.preparar()
        nome_original = camada.name()
        categorias = [(c.label(), c.symbol().color().name()) for c in camada.renderer().categories()]
        estilos = dict(self.project.mapThemeCollection().mapThemeStyleOverrides(tema))
        for formato in ("A4", "A3"):
            with self.subTest(formato=formato):
                layout = self.criar(dados, tema, formato)
                self.conferir_saida(layout, camada, tema, rotulos)
                self.assertEqual(camada.name(), nome_original)
                self.assertEqual([(c.label(), c.symbol().color().name()) for c in camada.renderer().categories()], categorias)
                self.assertEqual(dict(self.project.mapThemeCollection().mapThemeStyleOverrides(tema)), estilos)
                if formato == "A4":
                    with tempfile.TemporaryDirectory() as pasta:
                        caminho = Path(pasta) / "legenda.qgz"
                        self.assertTrue(self.project.write(str(caminho)))
                        reaberto = QgsProject()
                        try:
                            self.assertTrue(reaberto.read(str(caminho)))
                            nova_camada = reaberto.mapLayer(camada.id())
                            self.assertIsNotNone(nova_camada)
                            self.assertEqual([(c.label(), c.symbol().color().name())
                                              for c in nova_camada.renderer().categories()], categorias)
                            self.conferir_saida(reaberto.layoutManager().layoutByName(layout.name()),
                                                nova_camada, tema, rotulos)
                        finally:
                            reaberto.clear()

    def test_quebra_medida_funciona_sem_api_de_auto_wrap_introduzida_na_3_44(self):
        dados, camada, tema, rotulos = self.preparar()

        def api_disponivel(objeto, nome):
            return False if nome == "setAutoWrapLinesAfter" else builtins.hasattr(objeto, nome)

        with patch.object(layouts, "hasattr", side_effect=api_disponivel, create=True):
            layout = self.criar(dados, tema)
        self.conferir_saida(layout, camada, tema, rotulos)

    def test_legenda_sem_altura_disponivel_interrompe_e_remove_apenas_layout_parcial(self):
        dados, _, tema, _ = self.preparar(muitas_classes=True)
        anterior = QgsPrintLayout(self.project)
        anterior.initializeDefaults()
        anterior.setName("Planta anterior preservada")
        self.project.layoutManager().addLayout(anterior)
        camadas = set(self.project.mapLayers())
        with self.assertRaisesRegex(ValueError, "legenda do tema não cabe"):
            self.criar(dados, tema)
        self.assertEqual(self.project.layoutManager().printLayouts(), [anterior])
        self.assertEqual(set(self.project.mapLayers()), camadas)
        self.assertIn(tema, self.project.mapThemeCollection().mapThemes())


if __name__ == "__main__":
    unittest.main()
