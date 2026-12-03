"""Integração PyQGIS: plantas independentes e curvas de raster multibanda."""
import importlib
import math
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from tests.test_geometry_logic import QGIS_APP, RAIZ_PLUGIN, modulo_dialogo
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,
    QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorLayer,
)

modulo_layout = importlib.import_module(f"{RAIZ_PLUGIN.name}.layout_generator")
modulo_curvas = importlib.import_module(f"{RAIZ_PLUGIN.name}.contours")


class LayoutOutputsTests(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()

    def tearDown(self):
        QgsProject.instance().clear()

    def _dados(self, quantidade=4):
        camada = QgsVectorLayer("Polygon?crs=EPSG:31983", "Imóvel", "memory")
        feicao = QgsFeature(camada.fields())
        pontos = [
            QgsPointXY(500000, 7000000), QgsPointXY(500000, 7000100),
            QgsPointXY(500100, 7000100), QgsPointXY(500100, 7000000),
            QgsPointXY(500000, 7000000),
        ]
        if quantidade != 4:
            pontos = [QgsPointXY(500000 + 1000 * math.cos(i * 2 * math.pi / quantidade),
                                 7000000 + 1000 * math.sin(i * 2 * math.pi / quantidade))
                      for i in range(quantidade)]
            pontos.append(pontos[0])
        feicao.setGeometry(QgsGeometry.fromPolygonXY([pontos]))
        camada.dataProvider().addFeatures([feicao])
        camada.updateExtents()
        QgsProject.instance().addMapLayer(camada)
        feicao = next(camada.getFeatures())
        dados = modulo_dialogo.processar_poligonal(feicao, camada.crs(), camada.crs())
        dados.update(camada_origem_id=camada.id(), feicao_origem_id=feicao.id())
        return dados

    def test_criar_e_atualizar_plantas_preserva_as_demais(self):
        dados = self._dados()
        primeira = modulo_layout.gerar_layout(dados, {"imovel": "Primeira"}, nome="Primeira")
        vertices_primeira = modulo_layout._camada_vinculada_ao_layout(primeira, "vertices")
        segunda = modulo_layout.gerar_layout(dados, {"imovel": "Segunda"}, nome="Segunda")
        vertices_segunda = modulo_layout._camada_vinculada_ao_layout(segunda, "vertices")
        self.assertIsNotNone(QgsProject.instance().mapLayer(vertices_primeira.id()))
        self.assertNotEqual(vertices_primeira.id(), vertices_segunda.id())
        antes = [feicao.geometry().asWkt() for feicao in vertices_segunda.getFeatures()]
        dados["vertices"][0]["leste"] += 2.0
        modulo_layout.atualizar_layout(primeira, dados)
        self.assertEqual(antes, [feicao.geometry().asWkt() for feicao in vertices_segunda.getFeatures()])
        self.assertEqual(next(vertices_primeira.getFeatures()).geometry().asPoint().x(), 500002)
        # Recriar pelo mesmo nome deve limpar apenas as auxiliares da planta substituída.
        antigo_id = vertices_primeira.id()
        modulo_layout.gerar_layout(dados, {}, nome="Primeira")
        self.assertIsNone(QgsProject.instance().mapLayer(antigo_id))
        self.assertIsNotNone(QgsProject.instance().mapLayer(vertices_segunda.id()))

    def test_roteiro_denso_cria_todas_as_folhas_necessarias(self):
        dados = self._dados(120)
        layout = modulo_layout.gerar_layout(dados, {}, nome="Roteiro denso")
        self.assertGreater(layout.pageCollection().pageCount(), 2)
        tabelas = [tabela for tabela in layout.multiFrames()
                   if isinstance(tabela, modulo_layout.QgsLayoutItemAttributeTable)]
        self.assertEqual(len(tabelas), 1)
        tabela = tabelas[0]
        contexto = modulo_layout.QgsLayoutUtils.createRenderContextForLayout(layout, None)
        faixas = [tabela.rowRange(contexto, i) for i in range(tabela.frameCount())]
        self.assertEqual(faixas[0][0], 0)
        self.assertEqual(faixas[-1][1], 120)
        for anterior, posterior in zip(faixas, faixas[1:]):
            self.assertEqual(anterior[1], posterior[0])
        self.assertIn(str(layout.pageCollection().pageCount()), layout.itemById("agrimensura_folha").text())

    def test_atualizar_a4_preserva_posicao_e_tamanho_das_anotacoes(self):
        dados = self._dados()
        layout = modulo_layout.gerar_layout(dados, {}, nome="Atualização A4", formato_folha="A4")
        itens = [item for item in layout.items() if isinstance(item, modulo_layout.QgsLayoutItemLabel)
                 and (item.customProperty("agrimensura/vertex_id", "")
                      or item.customProperty("agrimensura/segment_id", ""))]
        antes = {item.id(): (item.pos().x(), item.pos().y(), item.sizeWithUnits().width(), item.sizeWithUnits().height()) for item in itens}
        self.assertTrue(antes)
        for atualizacao in range(2):
            modulo_layout.atualizar_layout(layout, dados)
            for item in itens:
                with self.subTest(item=item.id(), atualizacao=atualizacao):
                    depois = (item.pos().x(), item.pos().y(), item.sizeWithUnits().width(), item.sizeWithUnits().height())
                    for esperado, resultado in zip(antes[item.id()], depois):
                        self.assertAlmostEqual(esperado, resultado, places=5)

    def test_atualizar_preserva_escala_textual_em_todos_os_formatos(self):
        dados = self._dados()
        for formato in ("A4", "A3", "A2", "A1", "A0"):
            with self.subTest(formato=formato):
                layout = modulo_layout.gerar_layout(dados, {}, nome="Escala " + formato, formato_folha=formato)
                mapa = layout.itemById("agrimensura_mapa_principal")
                item = layout.itemById("agrimensura_referencia_cartografica")
                texto_inicial = item.text()
                escala_real = mapa.scale()
                escala = f"1:{escala_real:,.0f}".replace(",", ".")
                self.assertIn(escala, texto_inicial)
                for repeticao in range(2):
                    self.assertTrue(modulo_layout.atualizar_layout(layout, dados))
                    self.assertAlmostEqual(mapa.scale(), escala_real, places=7)
                    self.assertEqual(item.text(), texto_inicial)

    def test_atualizar_recusa_outro_imovel_antes_de_alterar_auxiliares(self):
        dados = self._dados()
        layout = modulo_layout.gerar_layout(dados, {}, nome="Origem protegida")
        vertices = modulo_layout._camada_vinculada_ao_layout(layout, "vertices")
        antes = [f.geometry().asWkt() for f in vertices.getFeatures()]
        outro = self._dados()
        with self.assertRaisesRegex(ValueError, "outro imóvel"):
            modulo_layout.atualizar_layout(layout, outro)
        self.assertEqual(antes, [f.geometry().asWkt() for f in vertices.getFeatures()])
        outro = dict(dados, feicao_origem_id=dados["feicao_origem_id"] + 1)
        with self.assertRaisesRegex(ValueError, "outro imóvel"):
            modulo_layout.atualizar_layout(layout, outro)
        self.assertEqual(antes, [f.geometry().asWkt() for f in vertices.getFeatures()])
        outro = dict(dados, crs=QgsCoordinateReferenceSystem("EPSG:31982"))
        with self.assertRaisesRegex(ValueError, "SRC de cálculo mudou"):
            modulo_layout.atualizar_layout(layout, outro)
        self.assertEqual(antes, [f.geometry().asWkt() for f in vertices.getFeatures()])

    def test_auxiliares_preservam_src_personalizado_sem_codigo_epsg(self):
        customizado = QgsCoordinateReferenceSystem.fromProj(
            "+proj=tmerc +lat_0=-20 +lon_0=-44.1234 +k=1 +x_0=500000 "
            "+y_0=10000000 +ellps=GRS80 +units=m +no_defs"
        )
        self.assertTrue(customizado.isValid())
        self.assertFalse(customizado.authid())
        dados = self._dados()
        camada = QgsProject.instance().mapLayer(dados["camada_origem_id"])
        camada.setCrs(customizado)
        feicao = camada.getFeature(dados["feicao_origem_id"])
        dados = modulo_dialogo.processar_poligonal(feicao, customizado, customizado)
        dados.update(camada_origem_id=camada.id(), feicao_origem_id=feicao.id())
        layout = modulo_layout.gerar_layout(dados, {}, nome="SRC personalizado")
        for papel in ("vertices", "limite_planta", "roteiro_completo"):
            auxiliar = modulo_layout._camada_vinculada_ao_layout(layout, papel)
            self.assertEqual(auxiliar.crs(), customizado, papel)
        roteiro_simples = modulo_layout._camada_roteiro(dados["segmentos"], customizado)
        self.assertEqual(roteiro_simples.crs(), customizado)

    def test_atualizar_medidas_a4_mantem_metros_quadrados_e_hectares_separados(self):
        dados = self._dados()
        layout = modulo_layout.gerar_layout(dados, {}, nome="Medidas A4", formato_folha="A4")
        camada = QgsProject.instance().mapLayer(dados["camada_origem_id"])
        feicao = camada.getFeature(dados["feicao_origem_id"])
        pontos = [QgsPointXY(500000 + (p.x() - 500000) * 2, p.y())
                  for p in feicao.geometry().asPolygon()[0]]
        self.assertTrue(camada.dataProvider().changeGeometryValues({feicao.id(): QgsGeometry.fromPolygonXY([pontos])}))
        feicao = camada.getFeature(feicao.id())
        novos = modulo_dialogo.processar_poligonal(feicao, camada.crs(), camada.crs())
        novos.update(camada_origem_id=camada.id(), feicao_origem_id=feicao.id())
        modulo_layout.atualizar_layout(layout, novos)
        self.assertEqual(layout.itemById("agrimensura_area_perimetro").text(), "20.000,00 m²")
        self.assertEqual(layout.itemById("agrimensura_area_hectares").text(), "2,00 ha")
        self.assertEqual(layout.itemById("agrimensura_perimetro_valor").text(), "600,00 m")

    def test_escala_grafica_cabe_no_mapa_de_uma_parcela_estreita(self):
        dados = self._dados()
        camada = QgsProject.instance().mapLayer(dados["camada_origem_id"])
        feicao = camada.getFeature(dados["feicao_origem_id"])
        pontos = [QgsPointXY(p.x(), 7000000 + (p.y() - 7000000) * 3.4)
                  for p in feicao.geometry().asPolygon()[0]]
        self.assertTrue(camada.dataProvider().changeGeometryValues({feicao.id(): QgsGeometry.fromPolygonXY([pontos])}))
        feicao = camada.getFeature(feicao.id())
        novos = modulo_dialogo.processar_poligonal(feicao, camada.crs(), camada.crs())
        novos.update(camada_origem_id=camada.id(), feicao_origem_id=feicao.id())
        layout = modulo_layout.gerar_layout(novos, {}, nome="Parcela estreita", formato_folha="A3")
        mapa = layout.itemById("agrimensura_mapa_principal")
        barras = [item for item in layout.items() if isinstance(item, modulo_layout.QgsLayoutItemScaleBar)]
        self.assertEqual(len(barras), 1)
        barras[0].update()
        self.assertLessEqual(barras[0].pos().x() + barras[0].sizeWithUnits().width(),
                             mapa.pos().x() + mapa.sizeWithUnits().width())

    def test_curvas_respeitam_nodata_e_banda_e_registram_parametros(self):
        from osgeo import gdal
        from processing.algs.gdal.GdalAlgorithmProvider import GdalAlgorithmProvider
        from processing.core.ProcessingConfig import ProcessingConfig
        ProcessingConfig.initialize()
        # Registrar somente GDAL evita carregar renderizadores 3D/PDAL alheios
        # ao teste no ambiente headless.
        provedor_gdal = QGIS_APP.processingRegistry().providerById("gdal")
        if not provedor_gdal:
            provedor_gdal = GdalAlgorithmProvider()
            QGIS_APP.processingRegistry().addProvider(provedor_gdal)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "mde.tif"
            raster = gdal.GetDriverByName("GTiff").Create(str(caminho), 5, 5, 2, gdal.GDT_Float32)
            raster.SetGeoTransform((500000, 1, 0, 7000000, 0, -1))
            raster.SetProjection(QgsCoordinateReferenceSystem("EPSG:31983").toWkt())
            raster.GetRasterBand(1).WriteRaster(0, 0, 5, 5, struct.pack("25f", *range(100, 125)))
            cotas = [float(coluna * 10) for linha in range(5) for coluna in range(5)]
            cotas[12] = -9999.0
            raster.GetRasterBand(2).WriteRaster(0, 0, 5, 5, struct.pack("25f", *cotas))
            raster.GetRasterBand(2).SetNoDataValue(-9999)
            raster = None
            camada = QgsRasterLayer(str(caminho), "MDE de teste")
            self.assertTrue(camada.isValid())
            QgsProject.instance().addMapLayer(camada)
            dialogo = modulo_curvas.ContourDialog(MagicMock())
            dialogo.banda.setValue(2)
            dialogo.intervalo.setValue(10)
            dialogo.referencia_vertical.setText("Altura elipsoidal WGS 84, metros")
            with patch.object(modulo_curvas.QMessageBox, "critical") as erro:
                dialogo.gerar()
                self.assertFalse(erro.called, erro.call_args)
            curvas = [item for item in QgsProject.instance().mapLayers().values()
                      if isinstance(item, QgsVectorLayer)]
            self.assertEqual(len(curvas), 1)
            niveis = [float(feicao["ELEV"]) for feicao in curvas[0].getFeatures()]
            self.assertTrue(niveis)
            self.assertTrue(all(0 <= nivel <= 40 for nivel in niveis), niveis)
            self.assertEqual(curvas[0].customProperty("agrimensura/curvas/banda"), 2)
            self.assertIn("Altura elipsoidal WGS 84", curvas[0].metadata().abstract())
            self.assertIn("NoData respeitado", curvas[0].metadata().abstract())
            # Soltar o provider antes de TemporaryDirectory excluir o GeoTIFF no Windows.
            QgsProject.instance().removeMapLayer(camada.id())
            dialogo = None
            camada = None


if __name__ == "__main__":
    unittest.main()
