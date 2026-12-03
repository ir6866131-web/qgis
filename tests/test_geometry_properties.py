"""Propriedades planimétricas com sementes fixas e oráculos sem operações GIS."""
import math
import random
import re
import unittest

from tests.test_geometry_logic import modulo_dialogo
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY


def area_assinada(pontos):
    # Origem local evita a subtração de produtos de coordenadas UTM grandes.
    ox, oy = pontos[0]
    locais = [(x - ox, y - oy) for x, y in pontos]
    return math.fsum(a[0] * b[1] - b[0] * a[1]
                     for a, b in zip(locais, locais[1:] + locais[:1])) / 2


def distancia(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def angulo_interno(pontos, indice):
    anterior, atual, proximo = pontos[indice - 1], pontos[indice], pontos[(indice + 1) % len(pontos)]
    u = (anterior[0] - atual[0], anterior[1] - atual[1])
    v = (proximo[0] - atual[0], proximo[1] - atual[1])
    cosseno = (u[0] * v[0] + u[1] * v[1]) / (math.hypot(*u) * math.hypot(*v))
    menor = math.degrees(math.acos(max(-1.0, min(1.0, cosseno))))
    produto_vetorial = u[0] * v[1] - u[1] * v[0]
    return 360 - menor if produto_vetorial * area_assinada(pontos) > 0 else menor


def azimute_por_cosseno(a, b):
    de, dn = b[0] - a[0], b[1] - a[1]
    angulo = math.degrees(math.acos(max(-1.0, min(1.0, dn / math.hypot(de, dn)))))
    return (360 - angulo if de < 0 else angulo) % 360


def transformar(pontos, angulo=0, escala=1, deslocamento=(500000, 7400000)):
    radianos = math.radians(angulo)
    c, s = math.cos(radianos), math.sin(radianos)
    dx, dy = deslocamento
    return [(dx + escala * (c * x - s * y), dy + escala * (s * x + c * y)) for x, y in pontos]


def formas():
    gerador = random.Random(817231)
    resultado = []
    for n in (3, 5, 8, 13, 31):
        a, b, fase = gerador.uniform(60, 130), gerador.uniform(40, 100), gerador.uniform(0, 1)
        pontos = [(a * math.cos(fase + 2 * math.pi * i / n),
                   b * math.sin(fase + 2 * math.pi * i / n)) for i in range(n)]
        resultado.append((f"convexo_{n}", pontos))
    for n in (8, 10, 14):
        fase = gerador.uniform(0, 1)
        pontos = [((90 if i % 2 == 0 else 32) * math.cos(fase + 2 * math.pi * i / n),
                   (90 if i % 2 == 0 else 32) * math.sin(fase + 2 * math.pi * i / n)) for i in range(n)]
        resultado.append((f"concavo_{n}", pontos))
    return resultado


FORMAS = formas()


class GeometryPropertiesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crs = QgsCoordinateReferenceSystem("EPSG:31983")

    def calcular(self, pontos, **opcoes):
        anel = [QgsPointXY(x, y) for x, y in pontos]
        feicao = QgsFeature()
        feicao.setGeometry(QgsGeometry.fromPolygonXY([anel + [anel[0]]]))
        wkb = bytes(feicao.geometry().asWkb())
        dados = modulo_dialogo.processar_poligonal(feicao, self.crs, self.crs, **opcoes)
        self.assertEqual(bytes(feicao.geometry().asWkb()), wkb, "O cálculo alterou a entrada.")
        return dados

    def assertAngular(self, atual, esperado, tolerancia=1e-7):
        diferenca = (atual - esperado + 180) % 360 - 180
        self.assertAlmostEqual(diferenca, 0, delta=tolerancia)

    def conferir_oraculos(self, pontos, dados):
        self.assertAlmostEqual(dados["area_m2"], abs(area_assinada(pontos)), delta=1e-5)
        lados = [distancia(a, b) for a, b in zip(pontos, pontos[1:] + pontos[:1])]
        self.assertAlmostEqual(dados["perimetro_m"], math.fsum(lados), delta=1e-7)
        self.assertEqual(len(dados["segmentos"]), len(pontos))
        for indice, segmento in enumerate(dados["segmentos"]):
            self.assertAlmostEqual(segmento["distancia_m"], lados[indice], delta=1e-8)
            self.assertAngular(segmento["azimute_graus"], azimute_por_cosseno(pontos[indice], pontos[(indice + 1) % len(pontos)]))
            self.assertAlmostEqual(segmento["angulo_interno_graus"], angulo_interno(pontos, indice), delta=1e-7)
        self.assertAlmostEqual(math.fsum(s["angulo_interno_graus"] for s in dados["segmentos"]),
                               (len(pontos) - 2) * 180, delta=1e-7)

    def test_formas_convexas_e_concavas_conferem_com_shoelace_e_produto_escalar(self):
        for nome, locais in FORMAS:
            with self.subTest(forma=nome):
                pontos = transformar(locais)
                self.conferir_oraculos(pontos, self.calcular(pontos))

    def test_translacao_preserva_medidas_e_direcoes_em_diferentes_coordenadas_utm(self):
        for nome, locais in FORMAS:
            base = self.calcular(transformar(locais))
            for origem in ((505231.25, 7399870.5), (480000, 7620000)):
                with self.subTest(forma=nome, origem=origem):
                    atual = self.calcular(transformar(locais, deslocamento=origem))
                    self.assertAlmostEqual(atual["area_m2"], base["area_m2"], delta=1e-5)
                    self.assertAlmostEqual(atual["perimetro_m"], base["perimetro_m"], delta=1e-7)
                    for novo, anterior in zip(atual["segmentos"], base["segmentos"]):
                        self.assertAngular(novo["azimute_graus"], anterior["azimute_graus"])
                        self.assertAlmostEqual(novo["angulo_interno_graus"], anterior["angulo_interno_graus"], delta=1e-7)

    def test_rotacao_preserva_medidas_e_desloca_azimutes_pelo_angulo_aplicado(self):
        for nome, locais in FORMAS:
            base = self.calcular(transformar(locais))
            for rotacao in (17.5, 113, 271.25):
                with self.subTest(forma=nome, rotacao=rotacao):
                    atual = self.calcular(transformar(locais, angulo=rotacao))
                    self.assertAlmostEqual(atual["area_m2"], base["area_m2"], delta=1e-5)
                    self.assertAlmostEqual(atual["perimetro_m"], base["perimetro_m"], delta=1e-7)
                    for novo, anterior in zip(atual["segmentos"], base["segmentos"]):
                        self.assertAngular(novo["azimute_graus"], anterior["azimute_graus"] - rotacao)
                        self.assertAlmostEqual(novo["angulo_interno_graus"], anterior["angulo_interno_graus"], delta=1e-7)

    def test_escala_altera_area_quadraticamente_e_comprimentos_linearmente(self):
        for nome, locais in FORMAS:
            base = self.calcular(transformar(locais))
            for escala in (0.05, 0.5, 3.7, 100):
                with self.subTest(forma=nome, escala=escala):
                    atual = self.calcular(transformar(locais, escala=escala))
                    self.assertTrue(math.isclose(atual["area_m2"], base["area_m2"] * escala ** 2, rel_tol=1e-9, abs_tol=1e-5))
                    self.assertTrue(math.isclose(atual["perimetro_m"], base["perimetro_m"] * escala, rel_tol=1e-9, abs_tol=1e-7))
                    for novo, anterior in zip(atual["segmentos"], base["segmentos"]):
                        self.assertAlmostEqual(novo["distancia_m"], anterior["distancia_m"] * escala, delta=1e-6)
                        self.assertAngular(novo["azimute_graus"], anterior["azimute_graus"], tolerancia=1e-6)
                        self.assertAlmostEqual(novo["angulo_interno_graus"], anterior["angulo_interno_graus"], delta=1e-6)

    def test_reversao_e_inicio_do_anel_preservam_medidas_por_posicao(self):
        for nome, locais in FORMAS[1::2]:
            pontos = transformar(locais)
            base = self.calcular(pontos)
            angulos_por_xy = {(s["inicio"]["leste"], s["inicio"]["norte"]): s["angulo_interno_graus"]
                              for s in base["segmentos"]}
            for sentido in (1, -1):
                orientados = pontos[::sentido]
                for inicio in (0, 1, len(pontos) // 2):
                    with self.subTest(forma=nome, sentido=sentido, inicio=inicio):
                        anel = orientados[inicio:] + orientados[:inicio]
                        atual = self.calcular(anel)
                        self.conferir_oraculos(anel, atual)
                        for s in atual["segmentos"]:
                            self.assertAlmostEqual(s["angulo_interno_graus"],
                                angulos_por_xy[(s["inicio"]["leste"], s["inicio"]["norte"])], delta=1e-7)

    def test_normalizacao_credenciada_independe_do_inicio_e_sentido_do_anel(self):
        for nome, locais in FORMAS[1::2]:
            pontos = transformar(locais)
            opcoes = dict(codigo_credenciado="AB12", tipo_vertice="P", sequencia_inicial=27)
            base = self.calcular(pontos, **opcoes)
            esperado = [(v["id"], v["leste"], v["norte"]) for v in base["vertices"]]
            for sentido in (1, -1):
                orientados = pontos[::sentido]
                for inicio in (1, len(pontos) // 2):
                    with self.subTest(forma=nome, sentido=sentido, inicio=inicio):
                        atual = self.calcular(orientados[inicio:] + orientados[:inicio], **opcoes)
                        self.assertEqual([(v["id"], v["leste"], v["norte"]) for v in atual["vertices"]], esperado)
                        self.assertEqual(atual["controle_geometrico"]["sentido"], "horario")

    def test_azimute_dms_reconstroi_direcoes_geradas_com_arredondamento_a_segundo(self):
        gerador = random.Random(32571)
        angulos = [gerador.uniform(0, 360) for _ in range(48)]
        angulos.extend((0.0001, 89.9999, 90.0001, 179.9999, 180.0001, 269.9999, 270.0001, 359.9999))
        for esperado in angulos:
            with self.subTest(azimute=esperado):
                raio = gerador.uniform(0.01, 100000)
                radianos = math.radians(esperado)
                atual, texto = modulo_dialogo.azimute_dms(raio * math.sin(radianos), raio * math.cos(radianos))
                self.assertAngular(atual, esperado, tolerancia=1e-10)
                correspondencia = re.fullmatch(r"(\d{3})°(\d{2})'(\d{2})\"", texto)
                self.assertIsNotNone(correspondencia)
                graus, minutos, segundos = map(int, correspondencia.groups())
                self.assertLess(minutos, 60)
                self.assertLess(segundos, 60)
                self.assertAngular(graus + minutos / 60 + segundos / 3600, esperado, tolerancia=0.5 / 3600 + 1e-10)


if __name__ == "__main__":
    unittest.main()
