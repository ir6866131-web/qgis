"""Partições conferidas por triangulação/recorte em Python, sem overlay GIS no oráculo."""
import importlib
import math
import random
import unittest

from tests.test_geometry_logic import RAIZ_PLUGIN
from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY


motor = importlib.import_module(f"{RAIZ_PLUGIN.name}.subdivision")


def cruz(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def area_assinada(pontos):
    if len(pontos) < 3:
        return 0.0
    ox, oy = pontos[0]
    locais = [(x - ox, y - oy) for x, y in pontos]
    return math.fsum(a[0] * b[1] - b[0] * a[1]
                     for a, b in zip(locais, locais[1:] + locais[:1])) / 2


def limpar_colineares(pontos):
    pontos = list(pontos)
    mudou = True
    while mudou and len(pontos) > 3:
        mudou = False
        for i in range(len(pontos)):
            if abs(cruz(pontos[i - 1], pontos[i], pontos[(i + 1) % len(pontos)])) < 1e-8:
                del pontos[i]
                mudou = True
                break
    return pontos


def triangular(pontos):
    """Ear clipping de anel simples; só o oráculo conhece esta implementação."""
    restantes = limpar_colineares(pontos)
    if area_assinada(restantes) < 0:
        restantes.reverse()
    triangulos = []
    while len(restantes) > 3:
        for i, b in enumerate(restantes):
            a, c = restantes[i - 1], restantes[(i + 1) % len(restantes)]
            if cruz(a, b, c) <= 1e-10:
                continue
            outros = [p for j, p in enumerate(restantes) if j not in ((i - 1) % len(restantes), i, (i + 1) % len(restantes))]
            if any(min(cruz(a, b, p), cruz(b, c, p), cruz(c, a, p)) >= -1e-10 for p in outros):
                continue
            triangulos.append([a, b, c])
            del restantes[i]
            break
        else:
            raise AssertionError(f"O oráculo não conseguiu triangular o anel: {restantes!r}")
    triangulos.append(restantes)
    return triangulos


def recortar_semiplano(pontos, a, b):
    """Sutherland-Hodgman para o lado esquerdo da aresta a→b."""
    if not pontos:
        return []
    resultado = []
    anterior = pontos[-1]
    d_anterior = cruz(a, b, anterior)
    for atual in pontos:
        d_atual = cruz(a, b, atual)
        dentro_anterior, dentro_atual = d_anterior >= 0, d_atual >= 0
        if dentro_anterior != dentro_atual:
            t = d_anterior / (d_anterior - d_atual)
            resultado.append((anterior[0] + t * (atual[0] - anterior[0]),
                              anterior[1] + t * (atual[1] - anterior[1])))
        if dentro_atual:
            resultado.append(atual)
        anterior, d_anterior = atual, d_atual
    return resultado


def area_intersecao(pontos_a, pontos_b):
    # Interseções de triângulos são convexas. A soma cobre inclusive anéis
    # côncavos, sem chamar QgsGeometry.intersection/union/difference/area.
    total = []
    for triangulo_a in triangular(pontos_a):
        for triangulo_b in triangular(pontos_b):
            recorte = triangulo_a
            for a, b in zip(triangulo_b, triangulo_b[1:] + triangulo_b[:1]):
                recorte = recortar_semiplano(recorte, a, b)
            total.append(abs(area_assinada(recorte)))
    return math.fsum(total)


def transformar(pontos, origem=(500000, 7400000), rotacao=0, escala=1):
    radianos = math.radians(rotacao)
    c, s = math.cos(radianos), math.sin(radianos)
    return [(origem[0] + escala * (c * x - s * y), origem[1] + escala * (s * x + c * y))
            for x, y in pontos]


def pontos_geometria(geometria):
    return [(p.x(), p.y()) for p in geometria.asPolygon()[0][:-1]]


def poligono(pontos):
    anel = [QgsPointXY(x, y) for x, y in pontos]
    return QgsGeometry.fromPolygonXY([anel + [anel[0]]])


def linha(pontos):
    return QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in pontos])


def convexos():
    gerador = random.Random(773819)
    for n in (5, 8, 12):
        a, b = gerador.uniform(80, 140), gerador.uniform(50, 90)
        fase = gerador.uniform(0, 1)
        yield n, [(a * math.cos(fase + i * 2 * math.pi / n),
                   b * math.sin(fase + i * 2 * math.pi / n)) for i in range(n)]


CONVEXOS = list(convexos())
ESCADA = [(0, 0), (120, 0), (120, 90), (90, 90), (90, 60),
          (60, 60), (60, 80), (30, 80), (30, 50), (0, 50)]
SIMILARIDADES = [((500000, 7400000), 0, 1), ((500000, 7400000), 37, 0.25),
                 ((650000, 7800000), 121, 3)]


class SubdivisionPropertiesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crs = QgsCoordinateReferenceSystem("EPSG:31983")

    def conferir_particao(self, original, resultado, areas_esperadas):
        pontos_original = pontos_geometria(original)
        area_original = abs(area_assinada(pontos_original))
        tolerancia = max(2e-5, area_original * 1e-8)
        parcelas = resultado["parcelas"]
        self.assertEqual(len(parcelas), len(areas_esperadas))
        aneis = [pontos_geometria(parcela) for parcela in parcelas]
        areas = [abs(area_assinada(anel)) for anel in aneis]
        self.assertAlmostEqual(math.fsum(areas), area_original, delta=tolerancia)
        for atual, esperada in zip(sorted(areas), sorted(areas_esperadas)):
            self.assertAlmostEqual(atual, esperada, delta=tolerancia)
        for i, (parcela, anel, area) in enumerate(zip(parcelas, aneis, areas)):
            self.assertTrue(parcela.isGeosValid())
            self.assertFalse(parcela.isMultipart())
            self.assertEqual(len(parcela.asPolygon()), 1)
            self.assertGreater(area, 0)
            self.assertAlmostEqual(resultado["areas_m2"][i], area, delta=tolerancia)
            # Dentro da matriz + áreas somadas + ausência de sobreposição
            # demonstram cobertura, com tolerância explicitada em m².
            self.assertAlmostEqual(area_intersecao(anel, pontos_original), area, delta=tolerancia)
            for outro in aneis[i + 1:]:
                self.assertLessEqual(area_intersecao(anel, outro), tolerancia,
                                     "O oráculo independente encontrou parcelas sobrepostas.")

    def dividir_linhas(self, original, cortes):
        matriz_antes = bytes(original.asWkb())
        cortes_antes = [bytes(corte.asWkb()) for corte in cortes]
        resultado = motor.dividir_por_linhas(original, cortes, self.crs)
        self.assertEqual(bytes(original.asWkb()), matriz_antes)
        self.assertEqual([bytes(corte.asWkb()) for corte in cortes], cortes_antes)
        return resultado

    def dividir_areas(self, original, areas, azimute, lado="menor"):
        matriz_antes = bytes(original.asWkb())
        resultado = motor.dividir_por_areas(original, areas, azimute, lado, self.crs)
        self.assertEqual(bytes(original.asWkb()), matriz_antes)
        return resultado

    def conferir_mesmas_parcelas(self, primeiro, segundo):
        aneis_primeiro = [pontos_geometria(g) for g in primeiro["parcelas"]]
        aneis_segundo = [pontos_geometria(g) for g in segundo["parcelas"]]
        self.assertEqual(len(aneis_primeiro), len(aneis_segundo))
        usados = set()
        for anel in aneis_primeiro:
            area = abs(area_assinada(anel))
            tolerancia = max(2e-5, area * 1e-8)
            iguais = [i for i, outro in enumerate(aneis_segundo) if i not in usados
                      and abs(abs(area_assinada(outro)) - area) <= tolerancia
                      and abs(area_intersecao(anel, outro) - area) <= tolerancia]
            self.assertEqual(len(iguais), 1, "A partição mudou espacialmente.")
            usados.add(iguais[0])

    def test_oraculo_independente_confere_intersecoes_concavas_conhecidas(self):
        ele = [(0, 0), (8, 0), (8, 3), (3, 3), (3, 8), (0, 8)]
        quadrado = [(1, 1), (5, 1), (5, 5), (1, 5)]
        self.assertAlmostEqual(math.fsum(abs(area_assinada(t)) for t in triangular(ele)), 39)
        self.assertAlmostEqual(area_intersecao(ele, quadrado), 12)
        self.assertAlmostEqual(area_intersecao(ele, ele), 39)
        self.assertAlmostEqual(area_intersecao(ele, [(x + 100, y) for x, y in quadrado]), 0)

    def test_cortes_convexos_conferem_com_recorte_analitico_em_duas_regioes_utm(self):
        for n, locais in CONVEXOS:
            for origem in ((500000, 7400000), (650000, 7800000)):
                original = poligono(transformar(locais, origem))
                for angulo in (11, 68, 143):
                    with self.subTest(vertices=n, origem=origem, angulo=angulo):
                        r = math.radians(angulo)
                        d, normal = (math.cos(r), math.sin(r)), (-math.sin(r), math.cos(r))
                        a = (8 * normal[0] - 500 * d[0], 8 * normal[1] - 500 * d[1])
                        b = (8 * normal[0] + 500 * d[0], 8 * normal[1] + 500 * d[1])
                        esperadas = [abs(area_assinada(recortar_semiplano(locais, a, b))),
                                     abs(area_assinada(recortar_semiplano(locais, b, a)))]
                        resultado = self.dividir_linhas(original, [linha(transformar([a, b], origem))])
                        self.conferir_particao(original, resultado, esperadas)

    def test_cortes_em_escada_concava_preservam_areas_sob_similaridades(self):
        # Integral das quatro faixas do teto: 30*50+30*80+30*60+30*90=8400.
        # Cortes x=45 e x=75: áreas 2700, 2100 e 3600 m² antes da escala.
        for origem, rotacao, escala in SIMILARIDADES:
            with self.subTest(origem=origem, rotacao=rotacao, escala=escala):
                original = poligono(transformar(ESCADA, origem, rotacao, escala))
                cortes = [linha(transformar([(x, -200), (x, 300)], origem, rotacao, escala)) for x in (45, 75)]
                resultado = self.dividir_linhas(original, cortes)
                self.conferir_particao(original, resultado, [a * escala ** 2 for a in (2700, 2100, 3600)])

    def test_areas_alvo_em_convexos_conferem_cobertura_sem_overlay_do_qgis(self):
        for n, locais in CONVEXOS:
            total = abs(area_assinada(locais))
            for origem in ((500000, 7400000), (650000, 7800000)):
                for azimute in (13, 71, 137):
                    with self.subTest(vertices=n, origem=origem, azimute=azimute):
                        original = poligono(transformar(locais, origem))
                        areas = [total * 0.17, total * 0.29]
                        resultado = self.dividir_areas(original, areas, azimute)
                        self.conferir_particao(original, resultado, areas + [total * 0.54])
                        self.assertEqual(resultado["indice_remanescente"], 2)

    def test_areas_em_concavo_respeitam_rotacao_e_escala_de_divisas_paralelas(self):
        for origem, rotacao, escala in SIMILARIDADES:
            for lado in ("menor", "maior"):
                with self.subTest(origem=origem, rotacao=rotacao, escala=escala, lado=lado):
                    original = poligono(transformar(ESCADA, origem, rotacao, escala))
                    areas = [2700 * escala ** 2, 2100 * escala ** 2]
                    resultado = self.dividir_areas(original, areas, -rotacao, lado)
                    self.conferir_particao(original, resultado, areas + [3600 * escala ** 2])

    def test_areas_alvo_e_linhas_analiticas_produzem_mesmas_parcelas_concavas(self):
        for origem, rotacao, escala in SIMILARIDADES:
            with self.subTest(origem=origem, rotacao=rotacao, escala=escala):
                original = poligono(transformar(ESCADA, origem, rotacao, escala))
                cortes = [linha(transformar([(x, -200), (x, 300)], origem, rotacao, escala)) for x in (45, 75)]
                por_linhas = self.dividir_linhas(original, cortes)
                por_areas = self.dividir_areas(original, [2700 * escala ** 2, 2100 * escala ** 2], -rotacao)
                self.conferir_mesmas_parcelas(por_linhas, por_areas)

    def test_ordem_e_sentido_de_cortes_cruzados_nao_mudam_a_particao(self):
        locais = CONVEXOS[-1][1]
        for origem, rotacao, escala in SIMILARIDADES:
            with self.subTest(origem=origem, rotacao=rotacao, escala=escala):
                original = poligono(transformar(locais, origem, rotacao, escala))
                segmentos = [[(10, -300), (10, 300)], [(-300, -12), (300, -12)]]
                cortes = [linha(transformar(pontos, origem, rotacao, escala)) for pontos in segmentos]
                invertidos = [linha(transformar(pontos[::-1], origem, rotacao, escala)) for pontos in segmentos[::-1]]
                primeiro = self.dividir_linhas(original, cortes)
                segundo = self.dividir_linhas(original, invertidos)
                self.assertEqual(len(primeiro["parcelas"]), 4)
                self.conferir_mesmas_parcelas(primeiro, segundo)
                # Os alvos vêm da primeira partição, mas cobertura e ausência
                # de sobreposição são conferidas independentemente para ambas.
                esperadas = [abs(area_assinada(pontos_geometria(g))) for g in primeiro["parcelas"]]
                self.conferir_particao(original, primeiro, esperadas)
                self.conferir_particao(original, segundo, esperadas)


if __name__ == "__main__":
    unittest.main()
