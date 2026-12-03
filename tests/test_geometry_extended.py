"""Regressões topológicas e cartográficas com a única aplicação QGIS da suíte."""
import unittest

from tests.test_geometry_logic import QGIS_APP, modulo_dialogo
from qgis.core import (
    NULL, QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsGeometry,
    QgsPointXY, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant


class GeometryExtendedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crs = QgsCoordinateReferenceSystem("EPSG:31983")

    def feicao(self, coordenadas):
        pontos = [QgsPointXY(500000 + e, 7400000 + n) for e, n in coordenadas]
        feicao = QgsFeature()
        feicao.setGeometry(QgsGeometry.fromPolygonXY([pontos + [pontos[0]]]))
        return feicao

    def processar(self, feicao, **kwargs):
        return modulo_dialogo.processar_poligonal(feicao, self.crs, self.crs, **kwargs)

    def test_concavidade_e_soma_angular_em_ambos_sentidos(self):
        contorno = [(0, 0), (20, 0), (20, 20), (10, 10), (0, 20)]
        for pontos, sentido in ((contorno, "anti-horario"), (list(reversed(contorno)), "horario")):
            with self.subTest(sentido=sentido):
                dados = self.processar(self.feicao(pontos))
                angulos = [s["angulo_interno_graus"] for s in dados["segmentos"]]
                self.assertAlmostEqual(sum(angulos), 540)
                self.assertEqual(sum(a > 180 for a in angulos), 1)
                self.assertAlmostEqual(dados["area_m2"], 300)
                self.assertEqual(dados["controle_geometrico"]["sentido"], sentido)
                self.assertAlmostEqual(dados["controle_geometrico"]["residuo_angular_geometrico_segundos"], 0)

    def test_rejeita_src_origem_invalido_e_destino_graus_ou_pes(self):
        feicao = self.feicao([(0, 0), (10, 0), (10, 10), (0, 10)])
        for origem, destino in (
            (QgsCoordinateReferenceSystem(), self.crs),
            (self.crs, QgsCoordinateReferenceSystem("EPSG:4326")),
            (self.crs, QgsCoordinateReferenceSystem("EPSG:2227")),
            (self.crs, QgsCoordinateReferenceSystem("EPSG:4978")),
            (self.crs, QgsCoordinateReferenceSystem()),
        ):
            with self.subTest(origem=origem.authid(), destino=destino.authid()), self.assertRaises(ValueError):
                modulo_dialogo.processar_poligonal(feicao, origem, destino)

    def test_aceita_src_projetado_personalizado_sem_authid(self):
        personalizado = QgsCoordinateReferenceSystem()
        self.assertTrue(personalizado.createFromProj(
            "+proj=tmerc +lat_0=0 +lon_0=-45.12345 +k=0.99961 +x_0=500001 "
            "+y_0=10000001 +ellps=GRS80 +units=m +no_defs"
        ))
        self.assertEqual(personalizado.authid(), "")
        feicao = self.feicao([(0, 0), (10, 0), (10, 10), (0, 10)])
        dados = modulo_dialogo.processar_poligonal(feicao, personalizado, personalizado)
        self.assertAlmostEqual(dados["area_m2"], 100)
        self.assertAlmostEqual(dados["perimetro_m"], 40)
        self.assertEqual(dados["crs_authid"], "")

    def test_rejeita_buraco_multipart_e_auto_intersecao(self):
        contorno = self.feicao([(0, 0), (20, 0), (20, 20), (0, 20)]).geometry().asPolygon()[0]
        furo = self.feicao([(5, 5), (5, 10), (10, 10), (10, 5)]).geometry().asPolygon()[0]
        segundo = self.feicao([(30, 0), (40, 0), (40, 10), (30, 10)]).geometry().asPolygon()[0]
        geometrias = (
            QgsGeometry.fromPolygonXY([contorno, furo]),
            QgsGeometry.fromMultiPolygonXY([[contorno], [segundo]]),
            self.feicao([(0, 0), (20, 20), (20, 0), (0, 20)]).geometry(),
        )
        for geometria in geometrias:
            feicao = QgsFeature()
            feicao.setGeometry(geometria)
            with self.subTest(wkt=geometria.asWkt()), self.assertRaises(ValueError):
                self.processar(feicao)

    def test_recusa_limite_curvo_sem_segmentacao_implicita(self):
        geometria = QgsGeometry.fromWkt(
            "CURVEPOLYGON (CIRCULARSTRING (500000 7400000, 500010 7400010, "
            "500020 7400000, 500010 7399990, 500000 7400000))"
        )
        self.assertFalse(geometria.isNull())
        feicao = QgsFeature()
        feicao.setGeometry(geometria)
        with self.assertRaisesRegex(ValueError, "curv"):
            self.processar(feicao)

    def test_normalizacao_credenciado_preserva_geometria_e_indices_originais(self):
        feicao = self.feicao([(0, 0), (10, 0), (10, 10), (0, 10)])
        wkb_original = bytes(feicao.geometry().asWkb())
        dados = self.processar(feicao, codigo_credenciado="ab12", tipo_vertice="m", sequencia_inicial=15)
        self.assertEqual([v["id"] for v in dados["vertices"]], [f"AB12-M-{i}" for i in range(15, 19)])
        self.assertEqual([v["indice_origem"] for v in dados["vertices"]], [2, 1, 0, 3])
        self.assertEqual(dados["controle_geometrico"]["sentido"], "horario")
        self.assertEqual(dados["vertices"][0]["norte"], 7400010)
        self.assertEqual(bytes(feicao.geometry().asWkb()), wkb_original)

    def test_sequencia_documental_exige_inteiro_positivo(self):
        feicao = self.feicao([(0, 0), (10, 0), (10, 10), (0, 10)])
        for sequencia in (True, 0, -1, 1.5):
            with self.subTest(sequencia=sequencia), self.assertRaises(ValueError):
                self.processar(feicao, codigo_credenciado="AB12", sequencia_inicial=sequencia)

    def test_avisa_quando_imovel_esta_fora_do_fuso_de_calculo(self):
        feicao = self.feicao([(0, 0), (10, 0), (10, 10), (0, 10)])
        dados = modulo_dialogo.processar_poligonal(
            feicao, self.crs, QgsCoordinateReferenceSystem("EPSG:31984"),
        )
        self.assertTrue(any("área de uso" in aviso for aviso in dados["avisos_tecnicos"]))
        dados_local = self.processar(feicao)
        self.assertFalse(any("área de uso" in aviso for aviso in dados_local["avisos_tecnicos"]))

    def test_mercator_emite_aviso_de_distorcao(self):
        feicao = self.feicao([(0, 0), (10, 0), (10, 10), (0, 10)])
        dados = modulo_dialogo.processar_poligonal(feicao, self.crs, QgsCoordinateReferenceSystem("EPSG:3857"))
        self.assertTrue(any("Mercator" in aviso for aviso in dados["avisos_tecnicos"]))

    def test_azimute_recusa_alinhamento_nulo_e_nao_finito(self):
        for de, dn in ((0, 0), (float("nan"), 1), (1, float("inf"))):
            with self.subTest(de=de, dn=dn), self.assertRaises(ValueError):
                modulo_dialogo.azimute_dms(de, dn)

    def test_rumos_em_todos_quadrantes(self):
        for azimute, quadrante in ((45, "NE"), (135, "SE"), (225, "SW"), (315, "NW")):
            with self.subTest(azimute=azimute):
                self.assertEqual(modulo_dialogo.rumo_dms(azimute), f'045°00\'00" {quadrante}')
        with self.assertRaises(ValueError):
            modulo_dialogo.rumo_dms(float("nan"))


class PointOrderExtendedTests(unittest.TestCase):
    def feicoes(self, valores):
        camada = QgsVectorLayer("Point?crs=EPSG:31983", "pontos_teste", "memory")
        camada.dataProvider().addAttributes([QgsField("ordem", QVariant.String)])
        camada.updateFields()
        feicoes = []
        for indice, valor in enumerate(valores):
            feicao = QgsFeature(camada.fields())
            feicao.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500000 + indice * 10, 7400000 + indice)))
            feicao.setAttributes([valor])
            feicoes.append(feicao)
        return feicoes

    def test_recusa_ordem_nula_nao_finita_ou_repetida(self):
        for valores in ((None, 2, 3), (NULL, 2, 3), ("", 2, 3), (float("nan"), 2, 3), ("inf", 2, 3), (1, "1.0", 3)):
            with self.subTest(valores=valores), self.assertRaises(ValueError):
                modulo_dialogo.ordenar_pontos_para_poligono(self.feicoes(valores), "ordem")

    def test_ordem_numerica_com_virgula(self):
        pontos, campo = modulo_dialogo.ordenar_pontos_para_poligono(self.feicoes(("2", "1,5", "10")), "ordem")
        self.assertEqual(campo, "ordem")
        self.assertEqual([p.x() for p in pontos], [500010, 500000, 500020])

    def test_recusa_pontos_coincidentes(self):
        feicoes = self.feicoes((1, 2, 3))
        feicoes[1].setGeometry(feicoes[0].geometry())
        with self.assertRaises(ValueError):
            modulo_dialogo.ordenar_pontos_para_poligono(feicoes, "ordem")


if __name__ == "__main__":
    unittest.main()
