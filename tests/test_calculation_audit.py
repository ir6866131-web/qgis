"""Auditoria de resultados analíticos através do cálculo PyQGIS real.

As medidas e direções abaixo são dados de referência, não resultados de uma
segunda chamada ao cálculo. Os resíduos Bowditch têm solução racional manual.
GDAL/OSR confere a integração e a ordem dos eixos; também usa PROJ e não é uma
implementação geodésica independente. As tolerâncias deste arquivo são apenas
numéricas e não representam critérios de aceitação de levantamentos.
"""
import copy
from fractions import Fraction
import json
import math
import re
import unittest

from tests.test_geometry_logic import QGIS_APP, modulo_dialogo
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
)
from osgeo import osr

from fieldbook import calcular_caderneta
from quality_report import montar_relatorio_tecnico, validar_calculos


# Áreas: lado²; base × altura; catetos/2; quadrado 6×6 menos recorte 4×4.
CASOS = {
    "quadrado": dict(pontos=[(0, 0), (0, 12), (12, 12), (12, 0)],
        distancias=[12, 12, 12, 12], azimutes=[0, 90, 180, 270],
        angulos=[90, 90, 90, 90], area=144, perimetro=48),
    "retangulo": dict(pontos=[(0, 0), (0, 30), (40, 30), (40, 0)],
        distancias=[30, 40, 30, 40], azimutes=[0, 90, 180, 270],
        angulos=[90, 90, 90, 90], area=1200, perimetro=140),
    "triangulo_3_4_5": dict(pontos=[(0, 0), (0, 3), (4, 0)],
        distancias=[3, 5, 4], azimutes=[0, 126.86989764584402, 270],
        angulos=[90, 53.13010235415598, 36.86989764584402], area=6, perimetro=12),
    "l_concavo": dict(pontos=[(0, 0), (0, 6), (2, 6), (2, 2), (6, 2), (6, 0)],
        distancias=[6, 2, 4, 4, 2, 6], azimutes=[0, 90, 180, 90, 180, 270],
        angulos=[90, 90, 90, 270, 90, 90], area=20, perimetro=24),
}


def transformar(pontos, origem=(500000, 7400000), giro=0, escala=1):
    seno, cosseno = math.sin(math.radians(giro)), math.cos(math.radians(giro))
    return [(origem[0] + escala * (cosseno * e - seno * n),
             origem[1] + escala * (seno * e + cosseno * n)) for e, n in pontos]


def observacoes(caso, vies_segundos=0):
    return [dict(vertice=f"M-{i + 1}", angulo_graus=a + vies_segundos / 3600,
                 distancia_m=d) for i, (a, d) in enumerate(zip(caso["angulos"], caso["distancias"]))]


class CalculationAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.utm = QgsCoordinateReferenceSystem("EPSG:31983")

    def crs_local(self, origem):
        # Falsas origens mantêm a localização real em 20°S/45°W, mesmo com
        # coordenadas negativas ou grandes; evita testar UTM fora de domínio.
        crs = QgsCoordinateReferenceSystem.fromProj(
            "+proj=tmerc +lat_0=-20 +lon_0=-45 +k=1 "
            f"+x_0={origem[0]} +y_0={origem[1]} +ellps=GRS80 +units=m +no_defs")
        self.assertTrue(crs.isValid())
        return crs

    def feicao(self, pontos):
        anel = [QgsPointXY(e, n) for e, n in pontos]
        feicao = QgsFeature()
        feicao.setGeometry(QgsGeometry.fromPolygonXY([anel + [anel[0]]]))
        return feicao

    def calcular(self, pontos, crs=None, **opcoes):
        crs = self.utm if crs is None else crs
        feicao = self.feicao(pontos)
        antes, src_antes = bytes(feicao.geometry().asWkb()), crs.toWkt()
        dados = modulo_dialogo.processar_poligonal(feicao, crs, crs, **opcoes)
        self.assertEqual(bytes(feicao.geometry().asWkb()), antes)
        self.assertEqual(crs.toWkt(), src_antes)
        canonicos = copy.deepcopy((dados["vertices"], dados["segmentos"]))
        wkb_calculado = bytes(dados["geometria"].asWkb())
        validacao = validar_calculos(dados)
        divergencias = [v for v in validacao["verificacoes"] if v["status"] == "fail"]
        self.assertEqual(validacao["status"], "pass", divergencias)
        relatorio = montar_relatorio_tecnico(dados, {"imovel": "Auditoria analítica fictícia"})
        self.assertEqual(relatorio["validacao_calculos"]["status"], "pass")
        json.dumps(relatorio, allow_nan=False)
        self.assertEqual((dados["vertices"], dados["segmentos"]), canonicos)
        self.assertEqual(bytes(dados["geometria"].asWkb()), wkb_calculado)
        return dados

    def assertAngulo(self, observado, esperado, delta=1e-6):
        self.assertAlmostEqual((observado - esperado + 180) % 360 - 180, 0, delta=delta)

    def assertDms(self, texto, esperado):
        lido = re.fullmatch(r"(\d+)°(\d{2})'(\d{2})\"", texto)
        self.assertIsNotNone(lido, texto)
        graus, minutos, segundos = map(int, lido.groups())
        self.assertLess(minutos, 60)
        self.assertLess(segundos, 60)
        self.assertAngulo(graus + minutos / 60 + segundos / 3600, esperado,
                          delta=0.50001 / 3600)

    def conferir_caso(self, caso, origem=(500000, 7400000), giro=0, escala=1,
                      sentido=1, inicio=0, crs=None, **opcoes):
        transformados = transformar(caso["pontos"], origem, giro, escala)
        anel = transformados[::sentido]
        anel = anel[inicio:] + anel[:inicio]
        dados = self.calcular(anel, crs, **opcoes)
        self.assertAlmostEqual(dados["area_m2"], caso["area"] * escala ** 2, delta=1e-5)
        self.assertAlmostEqual(dados["area_ha"], caso["area"] * escala ** 2 / 10000, delta=1e-9)
        self.assertAlmostEqual(dados["perimetro_m"], caso["perimetro"] * escala, delta=1e-6)
        self.assertEqual(len(dados["segmentos"]), len(transformados))
        self.assertEqual({(v["leste"], v["norte"]) for v in dados["vertices"]}, set(transformados))
        angulos = dict(zip(transformados, caso["angulos"]))
        arestas = {}
        for i, a in enumerate(transformados):
            b = transformados[(i + 1) % len(transformados)]
            azimute = (caso["azimutes"][i] - giro) % 360
            arestas[a, b] = caso["distancias"][i] * escala, azimute
            arestas[b, a] = caso["distancias"][i] * escala, (azimute + 180) % 360
        for segmento in dados["segmentos"]:
            a = segmento["inicio"]["leste"], segmento["inicio"]["norte"]
            b = segmento["fim"]["leste"], segmento["fim"]["norte"]
            distancia, azimute = arestas[a, b]
            self.assertAlmostEqual(segmento["distancia_m"], distancia, delta=1e-6)
            self.assertAngulo(segmento["azimute_graus"], azimute)
            self.assertAngulo(segmento["angulo_interno_graus"], angulos[a])
            self.assertDms(segmento["azimute_dms"], azimute)
            self.assertDms(segmento["angulo_interno_dms"], angulos[a])
        return dados

    def test_quatro_contornos_tem_medidas_analiticas_e_validacao_integral(self):
        for nome, caso in CASOS.items():
            with self.subTest(forma=nome):
                dados = self.conferir_caso(caso)
                if nome == "l_concavo":
                    reflexo = next(s for s in dados["segmentos"]
                                   if (s["inicio"]["leste"], s["inicio"]["norte"]) == (500002, 7400002))
                    self.assertEqual(reflexo["angulo_interno_graus"], 270)

    def test_inicio_e_sentido_do_anel_preservam_angulos_por_coordenada(self):
        for nome, caso in CASOS.items():
            for sentido in (1, -1):
                for inicio in range(len(caso["pontos"])):
                    with self.subTest(forma=nome, sentido=sentido, inicio=inicio):
                        self.conferir_caso(caso, sentido=sentido, inicio=inicio,
                            codigo_credenciado="AB12", tipo_vertice="M", sequencia_inicial=701)

    def test_rotacao_e_escala_conferem_com_constantes_dos_contornos(self):
        for nome, caso in CASOS.items():
            for giro in (13.25, 90, 211.75):
                for escala in (0.5, 2.5, 32):
                    with self.subTest(forma=nome, giro=giro, escala=escala):
                        self.conferir_caso(caso, giro=giro, escala=escala)

    def test_origens_negativas_e_grandes_preservam_as_medidas_analiticas(self):
        for origem in ((-2000000, -5000000), (1000000000, -1000000000), (1e12, 1e12)):
            crs = self.crs_local(origem)
            for nome, caso in CASOS.items():
                with self.subTest(origem=origem, forma=nome):
                    self.conferir_caso(caso, origem=origem, crs=crs)

    def test_hipotenusa_3_4_5_confere_rumos_e_dms_nos_quatro_quadrantes(self):
        triangulo = CASOS["triangulo_3_4_5"]
        referencias = (
            (1, 1, 126.86989764584402, '126°52\'12"', "SE"),
            (-1, 1, 233.13010235415598, '233°07\'48"', "SW"),
            (1, -1, 53.13010235415598, '053°07\'48"', "NE"),
            (-1, -1, 306.86989764584402, '306°52\'12"', "NW"),
        )
        for sx, sy, azimute, dms, quadrante in referencias:
            with self.subTest(quadrante=quadrante):
                pontos = transformar([(sx * e, sy * n) for e, n in triangulo["pontos"]])
                dados = self.calcular(pontos)
                por_xy = {(s["inicio"]["leste"], s["inicio"]["norte"]): s for s in dados["segmentos"]}
                hipotenusa = por_xy[pontos[1]]
                self.assertEqual(hipotenusa["distancia_m"], 5)
                self.assertAngulo(hipotenusa["azimute_graus"], azimute, delta=1e-10)
                self.assertEqual(hipotenusa["azimute_dms"], dms)
                self.assertEqual(hipotenusa["rumo_dms"], '053°07\'48" ' + quadrante)
                for ponto, angulo in zip(pontos, triangulo["angulos"]):
                    self.assertAngulo(por_xy[ponto]["angulo_interno_graus"], angulo, delta=1e-10)
        cardinais = self.conferir_caso(CASOS["quadrado"])
        self.assertEqual([s["rumo_dms"] for s in cardinais["segmentos"]],
            ['000°00\'00" N', '090°00\'00" E', '000°00\'00" S', '090°00\'00" W'])

    def test_geometrias_e_src_invalidos_sao_recusados_sem_mutacao(self):
        geometrias = [
            QgsGeometry.fromWkt("POLYGON ((0 0,2 2,0 2,2 0,0 0))"),
            QgsGeometry.fromWkt("POLYGON ((0 0,0 1,0 1,1 0,0 0))"),
            QgsGeometry.fromWkt("POLYGON ((0 0,1 0,2 0,0 0))"),
            QgsGeometry.fromWkt("POLYGON ((0 0,0 10,10 10,10 0,0 0),(2 2,4 2,4 4,2 4,2 2))"),
            QgsGeometry.fromWkt("MULTIPOLYGON (((0 0,0 1,1 0,0 0)),((2 0,2 1,3 0,2 0)))"),
            QgsGeometry.fromWkt("POINT (0 0)"),
            self.feicao([(0, 0), (math.nan, 1), (1, 0)]).geometry(),
        ]
        for geometria in geometrias:
            feicao = QgsFeature()
            feicao.setGeometry(geometria)
            antes = bytes(feicao.geometry().asWkb())
            with self.subTest(tipo=geometria.wkbType(), wkt=geometria.asWkt()), self.assertRaises(ValueError):
                modulo_dialogo.processar_poligonal(feicao, self.utm, self.utm)
            self.assertEqual(bytes(feicao.geometry().asWkb()), antes)
        feicao = self.feicao(transformar(CASOS["retangulo"]["pontos"]))
        antes = bytes(feicao.geometry().asWkb())
        projeto_antes = QgsProject.instance().crs().toWkt()
        for destino in (QgsCoordinateReferenceSystem(), QgsCoordinateReferenceSystem("EPSG:4326"),
                        QgsCoordinateReferenceSystem("EPSG:2263"), QgsCoordinateReferenceSystem("EPSG:4978")):
            with self.subTest(destino=destino.authid()), self.assertRaises(ValueError):
                modulo_dialogo.processar_poligonal(feicao, self.utm, destino)
        with self.assertRaises(ValueError):
            modulo_dialogo.processar_poligonal(feicao, QgsCoordinateReferenceSystem(), self.utm)
        self.assertEqual(bytes(feicao.geometry().asWkb()), antes)
        self.assertEqual(QgsProject.instance().crs().toWkt(), projeto_antes)

    def test_coordenadas_geograficas_conferem_com_interface_osr_e_ponto_analitico(self):
        # Esta conferência detecta troca de latitude/longitude e SRC, mas QGIS
        # e OSR compartilham PROJ: não é validação independente do algoritmo UTM.
        for epsg, origem in ((31979, (500000, 8900000)), (31983, (500000, 7400000)),
                             (31985, (300000, 9100000)), (31983, (500000, 10000000))):
            with self.subTest(epsg=epsg, origem=origem):
                crs = QgsCoordinateReferenceSystem(f"EPSG:{epsg}")
                dados = self.calcular(transformar(CASOS["retangulo"]["pontos"], origem), crs)
                src, destino = osr.SpatialReference(), osr.SpatialReference()
                src.ImportFromEPSG(epsg)
                destino.ImportFromEPSG(4674)
                for sistema in (src, destino):
                    sistema.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
                operacao = osr.CoordinateTransformation(src, destino)
                for vertice in dados["vertices"]:
                    longitude, latitude, _ = operacao.TransformPoint(vertice["leste"], vertice["norte"])
                    self.assertAlmostEqual(vertice["longitude"], longitude, delta=1e-9)
                    self.assertAlmostEqual(vertice["latitude"], latitude, delta=1e-9)
                if origem == (500000, 10000000):
                    self.assertAlmostEqual(dados["vertices"][0]["longitude"], -45, delta=1e-10)
                    self.assertAlmostEqual(dados["vertices"][0]["latitude"], 0, delta=1e-10)

    def test_caderneta_perfeita_reproduz_retangulo_triangulo_e_concavidade(self):
        origem = (500000, 7400000)
        for nome in ("retangulo", "triangulo_3_4_5", "l_concavo"):
            caso = CASOS[nome]
            for sentido, sx in (("horario", 1), ("anti-horario", -1)):
                with self.subTest(forma=nome, sentido=sentido):
                    entradas = observacoes(caso)
                    antes = copy.deepcopy(entradas)
                    resultado = calcular_caderneta(entradas, *origem, 0, sentido)
                    self.assertEqual(entradas, antes)
                    for v, (e, n) in zip(resultado["vertices"], caso["pontos"]):
                        self.assertAlmostEqual(v["leste"], origem[0] + sx * e, delta=2e-8)
                        self.assertAlmostEqual(v["norte"], origem[1] + n, delta=2e-8)
                    resumo = resultado["resumo"]
                    self.assertAlmostEqual(resumo["erro_angular_segundos"], 0, delta=1e-8)
                    self.assertAlmostEqual(resumo["erro_linear_m"], 0, delta=1e-10)
                    self.assertAlmostEqual(resumo["perimetro_ajustado_m"], caso["perimetro"], delta=1e-9)
                    self.assertIsNone(resumo["avaliacao_tolerancia"]["aprovado"])
                    pontos = [(v["leste"], v["norte"]) for v in resultado["vertices"]]
                    self.assertAlmostEqual(self.calcular(pontos)["area_m2"], caso["area"], delta=1e-6)
                    json.dumps(resultado, allow_nan=False)

    def test_vies_angular_uniforme_conhecido_nao_deforma_area_apos_ajuste(self):
        for nome in ("quadrado", "l_concavo"):
            caso = CASOS[nome]
            for vies in (-2.5, 3.25):
                with self.subTest(forma=nome, vies_segundos=vies):
                    entradas = observacoes(caso, vies)
                    antes = copy.deepcopy(entradas)
                    resultado = calcular_caderneta(entradas, 0, 0, 0)
                    self.assertEqual(entradas, antes)
                    resumo = resultado["resumo"]
                    self.assertAlmostEqual(resumo["erro_angular_segundos"], len(entradas) * vies, delta=1e-7)
                    for s, angulo in zip(resultado["segmentos"], caso["angulos"]):
                        self.assertAlmostEqual(s["correcao_angular_segundos"], -vies, delta=1e-7)
                        self.assertAlmostEqual(s["angulo_corrigido_graus"], angulo, delta=1e-11)
                    for v, (e, n) in zip(resultado["vertices"], caso["pontos"]):
                        self.assertAlmostEqual(v["leste"], e, delta=1e-10)
                        self.assertAlmostEqual(v["norte"], n, delta=1e-10)
                    pontos = [(v["leste"], v["norte"]) for v in resultado["vertices"]]
                    self.assertAlmostEqual(self.calcular(pontos, self.crs_local((0, 0)))["area_m2"],
                                           caso["area"], delta=1e-9)
                    self.assertIsNone(resumo["avaliacao_tolerancia"]["aprovado"])

    def test_bowditch_residuo_9_por_12_mm_confere_solucao_racional_manual(self):
        # Direções N/E/S/W: resíduo (0,009; 0,012), norma 0,015 m.
        # Solução racional de quatro lados 30,012/40,009/30/40 m, obtida
        # previamente; nenhum valor esperado é extraído do cálculo auditado.
        f = Fraction
        esperados = [(f(0), f(0)), (f(-67527, 35005250), f(1050487527, 35005250)),
                     (f(800210, 20003), f(600210, 20003)), (f(5601200, 140021), f(480, 140021))]
        correcoes = [(f(-67527, 35005250), f(-45018, 17502625)),
                     (f(-360081, 140021000), f(-120027, 35005250)),
                     (f(-270, 140021), f(-360, 140021)), (f(-360, 140021), f(-480, 140021))]
        distancias_ajustadas = [30.009427990669148, 40.00642852553755,
                               30.002571104880884, 40.00257118980025]
        for origem in ((0, 0), (500000, 7400000), (-700000, -8000000)):
            with self.subTest(origem=origem):
                entradas = observacoes(CASOS["retangulo"])
                for item, distancia in zip(entradas, (30.012, 40.009, 30, 40)):
                    item["distancia_m"] = distancia
                antes = copy.deepcopy(entradas)
                resultado = calcular_caderneta(entradas, *origem, 0)
                self.assertEqual(entradas, antes)
                resumo = resultado["resumo"]
                for campo, esperado in (("erro_leste_m", 0.009), ("erro_norte_m", 0.012),
                        ("erro_linear_m", 0.015), ("perimetro_m", 140.021),
                        ("precisao_relativa", float(f(140021, 15))),
                        ("perimetro_ajustado_m", 140.02099881088784)):
                    self.assertAlmostEqual(resumo[campo], esperado, delta=1e-8)
                for v, (e, n) in zip(resultado["vertices"], esperados):
                    self.assertAlmostEqual(v["leste"], origem[0] + float(e), delta=2e-9)
                    self.assertAlmostEqual(v["norte"], origem[1] + float(n), delta=2e-9)
                for s, (ce, cn), distancia in zip(resultado["segmentos"], correcoes, distancias_ajustadas):
                    self.assertAlmostEqual(s["correcao_leste_m"], float(ce), delta=1e-12)
                    self.assertAlmostEqual(s["correcao_norte_m"], float(cn), delta=1e-12)
                    self.assertAlmostEqual(s["distancia_ajustada_m"], distancia, delta=1e-11)
                for eixo in ("leste", "norte"):
                    self.assertAlmostEqual(resumo[f"residuo_fechamento_{eixo}_m"], 0, delta=1e-11)
                    self.assertAlmostEqual(resultado["vertices"][-1][f"fechamento_estimado_{eixo}"],
                                           origem[0 if eixo == "leste" else 1], delta=2e-9)
                pontos = [(v["leste"], v["norte"]) for v in resultado["vertices"]]
                dados = self.calcular(pontos, self.crs_local(origem))
                self.assertAlmostEqual(dados["area_m2"], float(f(600277527, 500075)), delta=1e-6)
                self.assertAlmostEqual(dados["perimetro_m"], 140.02099881088784, delta=1e-8)
                self.assertIsNone(resumo["avaliacao_tolerancia"]["aprovado"])
                json.dumps(resultado, allow_nan=False)

    def test_caderneta_invalida_nao_altera_observacoes(self):
        referencias = []
        for campo, valor in (("angulo_graus", 0), ("angulo_graus", 360),
                             ("distancia_m", -1), ("vertice", "")):
            entradas = observacoes(CASOS["retangulo"])
            entradas[1][campo] = valor
            referencias.append(entradas)
        duplicadas = observacoes(CASOS["retangulo"])
        duplicadas[1]["vertice"] = duplicadas[0]["vertice"].lower()
        referencias.extend((duplicadas, observacoes(CASOS["retangulo"])[:2]))
        for entradas in referencias:
            antes = copy.deepcopy(entradas)
            with self.subTest(entradas=entradas), self.assertRaises(ValueError):
                calcular_caderneta(entradas, 500000, 7400000, 0)
            self.assertEqual(entradas, antes)
        for valor in (math.nan, math.inf, -math.inf):
            entradas = observacoes(CASOS["retangulo"])
            entradas[1]["distancia_m"] = valor
            antes = json.dumps(entradas)
            with self.subTest(nao_finito=str(valor)), self.assertRaises(ValueError):
                calcular_caderneta(entradas, 500000, 7400000, 0)
            self.assertEqual(json.dumps(entradas), antes)

    def test_relatorio_recusa_resultados_adulterados_e_nao_emite_nan(self):
        dados = self.conferir_caso(CASOS["triangulo_3_4_5"])
        mutacoes = (
            (None, "area_m2", 7, "area_m2"),
            (None, "perimetro_m", 13, "perimetro_m"),
            ("segmentos", "distancia_m", 4, "segmento_1_distancia"),
            ("segmentos", "azimute_graus", 90, "segmento_1_azimute"),
            ("segmentos", "rumo_dms", '000°00\'00" S', "segmento_1_rumo_dms"),
            ("vertices", "leste", math.nan, "coordenadas_finitas"),
        )
        for grupo, campo, valor, codigo in mutacoes:
            copia = dict(dados, vertices=copy.deepcopy(dados["vertices"]),
                         segmentos=copy.deepcopy(dados["segmentos"]))
            (copia[grupo][0] if grupo else copia)[campo] = valor
            with self.subTest(controle=codigo):
                resultado = validar_calculos(copia)
                self.assertEqual(resultado["status"], "fail")
                item = next(v for v in resultado["verificacoes"] if v["codigo"] == codigo)
                self.assertEqual(item["status"], "fail")
                json.dumps(resultado, allow_nan=False)
        self.assertEqual(validar_calculos(dados)["status"], "pass")


if __name__ == "__main__":
    unittest.main()
