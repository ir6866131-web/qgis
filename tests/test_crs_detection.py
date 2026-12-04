"""Sugestão UTM por localização, catálogo QGIS e fronteiras geográficas."""
import importlib
import math
import unittest

from tests.test_geometry_logic import QGIS_APP, RAIZ_PLUGIN
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCoordinateTransformContext,
    QgsGeometry, QgsPointXY, QgsProject,
)


modulo = importlib.import_module(f"{RAIZ_PLUGIN.name}.crs_detection")


class CrsDetectionTests(unittest.TestCase):
    def setUp(self):
        self.geografico = QgsCoordinateReferenceSystem("EPSG:4326")
        self.contexto = QgsCoordinateTransformContext()
        self.projeto = QgsProject.instance()

    def ponto(self, longitude, latitude):
        return QgsGeometry.fromPointXY(QgsPointXY(longitude, latitude))

    def retangulo(self, oeste, sul, leste, norte):
        pontos = [QgsPointXY(oeste, sul), QgsPointXY(leste, sul), QgsPointXY(leste, norte),
                  QgsPointXY(oeste, norte), QgsPointXY(oeste, sul)]
        return QgsGeometry.fromPolygonXY([pontos])

    def sugerir(self, geometria, origem=None, contexto=None):
        origem = self.geografico if origem is None else origem
        antes = bytes(geometria.asWkb())
        wkt_origem, wkt_projeto = origem.toWkt(), self.projeto.crs().toWkt()
        resultado = modulo.detectar_utm(geometria, origem, contexto)
        self.assertEqual(bytes(geometria.asWkb()), antes)
        self.assertEqual(origem.toWkt(), wkt_origem)
        self.assertEqual(self.projeto.crs().toWkt(), wkt_projeto)
        self.assertTrue(resultado["crs"].isValid())
        self.assertIsInstance(resultado["fuso"], int)
        self.assertIn(resultado["hemisferio"], ("N", "S"))
        self.assertEqual(len(resultado["avisos"]), len(resultado["codigos_avisos"]))
        self.assertEqual(resultado["centro_geografico"]["crs"], "EPSG:4326")
        return resultado

    def test_localizacoes_brasileiras_em_fusos_e_hemisferios_distintos_usam_sirgas(self):
        locais = [
            ("Rio Branco", -67.81, -9.97, 31979, 19, "S"),
            ("Manaus", -60.02, -3.12, 31980, 20, "S"),
            ("Cuiaba", -56.10, -15.60, 31981, 21, "S"),
            ("Porto Alegre", -51.23, -30.03, 31982, 22, "S"),
            ("Brasilia", -47.88, -15.79, 31983, 23, "S"),
            ("Sao Paulo", -46.63, -23.55, 31983, 23, "S"),
            ("Salvador", -38.50, -12.97, 31984, 24, "S"),
            ("Recife", -34.88, -8.05, 31985, 25, "S"),
            ("Macapa", -51.05, 0.035, 31976, 22, "N"),
            ("Boa Vista", -60.67, 2.82, 31974, 20, "N"),
            ("Trindade", -29.32, -20.50, 5396, 26, "S"),
        ]
        for nome, lon, lat, epsg, fuso, hemisferio in locais:
            with self.subTest(local=nome):
                resultado = self.sugerir(self.ponto(lon, lat))
                self.assertEqual(resultado["crs"].authid(), f"EPSG:{epsg}")
                self.assertEqual(resultado["fuso"], fuso)
                self.assertEqual(resultado["hemisferio"], hemisferio)
                self.assertEqual(resultado["datum"], "SIRGAS 2000")
                self.assertEqual(resultado["crs"].geographicCrsAuthId(), "EPSG:4674")

    def test_extensoes_norte_23_e_24_consultam_os_registros_epsg_instalados(self):
        for epsg, fuso in ((6210, 23), (6211, 24)):
            with self.subTest(epsg=epsg):
                referencia = QgsCoordinateReferenceSystem(f"EPSG:{epsg}")
                self.assertTrue(referencia.isValid())
                area = referencia.bounds()
                longitude = (area.xMinimum() + area.xMaximum()) / 2
                latitude = (max(0, area.yMinimum()) + area.yMaximum()) / 2
                self.assertGreater(latitude, 0)
                resultado = self.sugerir(self.ponto(longitude, latitude))
                self.assertEqual(resultado["crs"], referencia)
                self.assertEqual((resultado["fuso"], resultado["hemisferio"]), (fuso, "N"))

    def test_wgs84_fora_da_area_sirgas_preserva_fuso_e_hemisferio(self):
        for local, lon, lat, epsg in (("Lisboa", -9.14, 38.72, 32629),
                ("Nova York", -74.0, 40.70, 32618), ("Toquio", 139.69, 35.68, 32654),
                ("Sydney", 151.21, -33.87, 32756), ("Cidade do Cabo", 18.4, -33.9, 32734),
                ("Norte fora do registro 21N", -57.0, 0.1, 32621)):
            with self.subTest(local=local):
                resultado = self.sugerir(self.ponto(lon, lat))
                self.assertEqual(resultado["crs"].authid(), f"EPSG:{epsg}")
                self.assertEqual(resultado["datum"], "WGS 84")
                self.assertEqual(resultado["crs"].geographicCrsAuthId(), "EPSG:4326")
                self.assertIn("wgs84_por_area", resultado["codigos_avisos"])

    def test_centroide_usa_area_da_geometria_e_nao_media_dos_vertices(self):
        locais = [(0, 0), (4, 0), (4, 1), (1, 1), (1, 4), (0, 4)]
        pontos = [QgsPointXY(-46 + x / 100, -16 + y / 100) for x, y in locais]
        geometria = QgsGeometry.fromPolygonXY([pontos + [pontos[0]]])
        resultado = self.sugerir(geometria)
        # L = retângulo 4×1 + retângulo 1×3: centro 9.5/7 em ambos os eixos.
        self.assertAlmostEqual(resultado["centro_geografico"]["longitude"], -46 + (9.5 / 7) / 100, places=9)
        self.assertAlmostEqual(resultado["centro_geografico"]["latitude"], -16 + (9.5 / 7) / 100, places=9)

    def test_src_metrico_e_personalizado_sao_transformados_sem_modificar_as_entradas(self):
        crs_metrico = QgsCoordinateReferenceSystem("EPSG:31983")
        customizado = QgsCoordinateReferenceSystem.fromProj(
            "+proj=tmerc +lat_0=-20 +lon_0=-44.12345 +k=1 +x_0=500001 "
            "+y_0=10000001 +ellps=GRS80 +units=m +no_defs")
        self.assertTrue(customizado.isValid())
        self.assertEqual(customizado.authid(), "")
        for origem in (crs_metrico, customizado):
            with self.subTest(src=origem.authid() or "personalizado"):
                geometria = self.ponto(-44.5, -20.5)
                self.assertEqual(geometria.transform(QgsCoordinateTransform(self.geografico, origem, self.contexto)), 0)
                resultado = self.sugerir(geometria, origem, self.contexto)
                self.assertEqual(resultado["crs"].authid(), "EPSG:31983")
                self.assertAlmostEqual(resultado["centro_geografico"]["longitude"], -44.5, places=7)
                self.assertAlmostEqual(resultado["centro_geografico"]["latitude"], -20.5, places=7)

    def test_projeto_contexto_e_contexto_padrao_retornam_a_mesma_sugestao(self):
        geometria = self.ponto(-46.63, -23.55)
        resultados = [self.sugerir(geometria, contexto=c) for c in (None, self.projeto, self.projeto.transformContext())]
        self.assertTrue(all(r["crs"] == resultados[0]["crs"] for r in resultados))
        with self.assertRaisesRegex(ValueError, "contexto"):
            modulo.detectar_utm(geometria, self.geografico, object())

    def test_avisa_quando_geometria_atravessa_fuso_e_equador(self):
        resultado = self.sugerir(self.retangulo(-48.02, -15.9, -47.98, -15.8))
        self.assertEqual((resultado["fuso"], resultado["hemisferio"]), (23, "S"))
        self.assertIn("multiplos_fusos", resultado["codigos_avisos"])
        self.assertIn("fora_area_uso", resultado["codigos_avisos"])
        for sul, norte, hemi in ((-0.1, 0.1, "N"), (-0.2, 0.1, "S")):
            with self.subTest(sul=sul, norte=norte):
                resultado = self.sugerir(self.retangulo(-51.1, sul, -51.0, norte))
                self.assertEqual(resultado["hemisferio"], hemi)
                self.assertIn("cruza_equador", resultado["codigos_avisos"])

    def test_antimeridiano_nao_produz_centro_em_greenwich_e_independe_da_ordem(self):
        contorno = [(179.8, 10), (-179.8, 10), (-179.8, 11), (179.8, 11)]
        for invertido in (False, True):
            for inicio in (0, 2):
                with self.subTest(invertido=invertido, inicio=inicio):
                    pontos = contorno[::-1] if invertido else contorno[:]
                    pontos = pontos[inicio:] + pontos[:inicio]
                    anel = [QgsPointXY(x, y) for x, y in pontos + pontos[:1]]
                    resultado = self.sugerir(QgsGeometry.fromPolygonXY([anel]))
                    self.assertAlmostEqual(resultado["centro_geografico"]["longitude"], 180)
                    self.assertAlmostEqual(resultado["centro_geografico"]["latitude"], 10.5)
                    self.assertEqual(resultado["crs"].authid(), "EPSG:32660")
                    self.assertIn("antimeridiano", resultado["codigos_avisos"])

    def test_extremos_180_e_menos_180_e_sessenta_fusos_nao_excedem_intervalo(self):
        for longitude, fuso in ((-180, 1), (180, 60), (-174, 2), (0, 31), (174, 60)):
            with self.subTest(longitude=longitude):
                self.assertEqual(self.sugerir(self.ponto(longitude, 45))["fuso"], fuso)
        for fuso in range(1, 61):
            with self.subTest(fuso=fuso):
                longitude = -183 + fuso * 6
                resultado = self.sugerir(self.ponto(longitude, 45))
                self.assertEqual(resultado["crs"].authid(), f"EPSG:{32600 + fuso}")

    def test_excecoes_da_noruega_e_svalbard(self):
        for lon, lat, fuso in ((4, 60, 32), (2, 60, 31), (4, 64, 31),
                (8, 78, 31), (9, 78, 33), (20.9999, 78, 33), (21, 78, 35),
                (33, 78, 37), (42, 78, 38), (8, 84, 31)):
            with self.subTest(longitude=lon, latitude=lat):
                resultado = self.sugerir(self.ponto(lon, lat))
                self.assertEqual(resultado["crs"].authid(), f"EPSG:{32600 + fuso}")

    def test_limites_utm_sao_inclusivos_mas_geometria_parcialmente_fora_e_recusada(self):
        for latitude, epsg in ((-80, 32730), (84, 32630)):
            with self.subTest(latitude=latitude):
                self.assertEqual(self.sugerir(self.ponto(-5, latitude))["crs"].authid(), f"EPSG:{epsg}")
        for geometria in (self.ponto(-5, -80.0001), self.ponto(-5, 84.0001), self.retangulo(-5, 83.5, -4, 84.2)):
            with self.assertRaisesRegex(ValueError, "intervalo UTM"):
                modulo.detectar_utm(geometria, self.geografico)

    def test_recusa_vazio_nao_finito_src_ausente_e_graus_incompativeis(self):
        for geometria in (None, QgsGeometry(), QgsGeometry.fromWkt("POLYGON EMPTY"),
                self.ponto(float("nan"), 0), self.ponto(0, float("inf"))):
            with self.subTest(geometria=str(geometria)), self.assertRaises(ValueError):
                modulo.detectar_utm(geometria, self.geografico)
        for origem in (None, QgsCoordinateReferenceSystem()):
            with self.assertRaisesRegex(ValueError, "SRC de origem"):
                modulo.detectar_utm(self.ponto(500000, 7000000), origem)
        for x, y in ((500000, 7000000), (500000, 10)):
            with self.assertRaisesRegex(ValueError, "longitude/latitude"):
                modulo.detectar_utm(self.ponto(x, y), self.geografico)

    def test_datum_de_origem_nao_e_inferido_apenas_do_elipsoide_ou_nome_da_camada(self):
        origem = QgsCoordinateReferenceSystem("EPSG:4618")  # SAD69.
        resultado = self.sugerir(self.ponto(-46.63, -23.55), origem, self.contexto)
        self.assertEqual(resultado["datum"], "SIRGAS 2000")
        self.assertEqual(resultado["crs"].geographicCrsAuthId(), "EPSG:4674")
        self.assertIn("datum_sugerido_diferente", resultado["codigos_avisos"])


if __name__ == "__main__":
    unittest.main()
