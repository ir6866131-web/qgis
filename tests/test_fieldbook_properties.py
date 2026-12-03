"""Propriedades numéricas independentes do QGIS e casos analíticos de caderneta."""
import csv
import io
import math
from pathlib import Path
import random
import tempfile
import unittest

from fieldbook import avaliar_tolerancia_fechamento, calcular_caderneta, ler_caderneta_csv


def observacoes(angulos, distancias):
    return [dict(vertice=f"P{i + 1}", angulo_graus=angulo, distancia_m=distancia)
            for i, (angulo, distancia) in enumerate(zip(angulos, distancias))]


def area_por_coordenadas(vertices):
    # Transladar antes da fórmula de Gauss evita cancelamento em coordenadas UTM.
    e0, n0 = vertices[0]["leste"], vertices[0]["norte"]
    xy = [(v["leste"] - e0, v["norte"] - n0) for v in vertices]
    return abs(math.fsum(a[0] * b[1] - b[0] * a[1]
                         for a, b in zip(xy, xy[1:] + xy[:1]))) / 2


def girar_vetor(leste, norte, graus):
    # Rotação horária dos eixos E/N, independente da recorrência de azimutes.
    seno, cosseno = math.sin(math.radians(graus)), math.cos(math.radians(graus))
    return leste * cosseno + norte * seno, norte * cosseno - leste * seno


def poligono_regular(n, raio=50):
    pontos = [(raio * math.cos(2 * math.pi * i / n),
               -raio * math.sin(2 * math.pi * i / n)) for i in range(n)]
    lado = 2 * raio * math.sin(math.pi / n)
    dados = observacoes([180 - 360 / n] * n, [lado] * n)
    return dados, pontos, 180 + 180 / n


class AnalyticTraverseTests(unittest.TestCase):
    def conferir_pontos(self, resultado, esperados, delta=1e-9):
        self.assertEqual(len(resultado["vertices"]), len(esperados))
        for i, (vertice, (leste, norte)) in enumerate(zip(resultado["vertices"], esperados)):
            with self.subTest(vertice=i):
                self.assertAlmostEqual(vertice["leste"], leste, delta=delta)
                self.assertAlmostEqual(vertice["norte"], norte, delta=delta)

    def test_retangulo_80_por_35_tem_area_perimetro_e_coordenadas_analiticas(self):
        resultado = calcular_caderneta(observacoes([90] * 4, [80, 35, 80, 35]), 0, 0, 0)
        self.conferir_pontos(resultado, [(0, 0), (0, 80), (35, 80), (35, 0)])
        self.assertAlmostEqual(area_por_coordenadas(resultado["vertices"]), 2800, places=9)
        self.assertAlmostEqual(resultado["resumo"]["perimetro_ajustado_m"], 230, places=10)

    def test_triangulo_3_4_5_preserva_catetos_hipotenusa_e_area(self):
        angulo_b = math.degrees(math.acos(3 / 5))
        dados = observacoes([90, angulo_b, 90 - angulo_b], [3, 5, 4])
        resultado = calcular_caderneta(dados, 0, 0, 0)
        self.conferir_pontos(resultado, [(0, 0), (0, 3), (4, 0)])
        self.assertAlmostEqual(area_por_coordenadas(resultado["vertices"]), 6, places=11)
        self.assertAlmostEqual(resultado["resumo"]["perimetro_ajustado_m"], 12, places=11)

    def test_trapezio_retangulo_tem_bases_e_area_analiticas(self):
        angulo_c = math.degrees(math.acos(-2 / math.sqrt(40)))
        dados = observacoes([90, 90, angulo_c, 180 - angulo_c], [6, 8, math.sqrt(40), 10])
        resultado = calcular_caderneta(dados, 0, 0, 0)
        self.conferir_pontos(resultado, [(0, 0), (0, 6), (8, 6), (10, 0)])
        self.assertAlmostEqual(area_por_coordenadas(resultado["vertices"]), 54, places=10)
        self.assertAlmostEqual(resultado["resumo"]["perimetro_ajustado_m"], 24 + math.sqrt(40), places=10)

    def test_contorno_concavo_em_l_preserva_angulo_reflexo(self):
        dados = observacoes([90, 90, 90, 270, 90, 90], [6, 2, 4, 4, 2, 6])
        resultado = calcular_caderneta(dados, 0, 0, 0)
        self.conferir_pontos(resultado, [(0, 0), (0, 6), (2, 6), (2, 2), (6, 2), (6, 0)])
        self.assertEqual(resultado["segmentos"][3]["angulo_corrigido_graus"], 270)
        self.assertAlmostEqual(area_por_coordenadas(resultado["vertices"]), 20, places=10)
        self.assertAlmostEqual(resultado["resumo"]["perimetro_ajustado_m"], 24, places=10)

    def test_poligonos_regulares_conferem_com_formula_circunscrita(self):
        for n in (3, 5, 7, 12, 37, 128):
            with self.subTest(n=n):
                dados, pontos, azimute = poligono_regular(n)
                resultado = calcular_caderneta(dados, 50, 0, azimute)
                self.conferir_pontos(resultado, pontos, delta=2e-9)
                self.assertAlmostEqual(area_por_coordenadas(resultado["vertices"]),
                                       n * 50 ** 2 * math.sin(2 * math.pi / n) / 2, delta=2e-7)
                self.assertAlmostEqual(resultado["resumo"]["perimetro_ajustado_m"],
                                       2 * n * 50 * math.sin(math.pi / n), delta=2e-9)

    def test_vies_angular_uniforme_e_removido_sem_deformar_retangulo(self):
        dados = observacoes([90 + 0.02] * 4, [80, 35, 80, 35])
        resultado = calcular_caderneta(dados, 0, 0, 0)
        self.conferir_pontos(resultado, [(0, 0), (0, 80), (35, 80), (35, 0)])
        self.assertAlmostEqual(resultado["resumo"]["erro_angular_segundos"], 288, places=7)
        self.assertAlmostEqual(math.fsum(s["correcao_angular_segundos"] for s in resultado["segmentos"]),
                               -288, places=7)


class TraverseInvarianceTests(unittest.TestCase):
    def setUp(self):
        self.dados = observacoes([90 + 3 / 3600, 90 - 1 / 3600,
                                 90 + 7 / 3600, 90 + 1 / 3600],
                                [80.015, 35.006, 79.993, 34.987])
        self.base = calcular_caderneta(self.dados, 0, 0, 23.75)

    def test_translacao_utm_altera_apenas_coordenadas_absolutas(self):
        for de, dn in ((500000, 7000000), (-350000, -8000000), (0.125, -0.375)):
            with self.subTest(de=de, dn=dn):
                movido = calcular_caderneta(self.dados, de, dn, 23.75)
                for a, b in zip(self.base["vertices"], movido["vertices"]):
                    self.assertAlmostEqual(b["leste"] - de, a["leste"], delta=2e-9)
                    self.assertAlmostEqual(b["norte"] - dn, a["norte"], delta=2e-9)
                self.assertEqual(movido["segmentos"], self.base["segmentos"])
                self.assertEqual(movido["resumo"], self.base["resumo"])

    def test_rotacao_transforma_vertices_sem_alterar_distancias_e_precisao(self):
        for giro in (-725, 13.7, 91, 180, 361.25):
            with self.subTest(giro=giro):
                girado = calcular_caderneta(self.dados, 0, 0, 23.75 + giro)
                for a, b in zip(self.base["vertices"], girado["vertices"]):
                    e, n = girar_vetor(a["leste"], a["norte"], giro)
                    self.assertAlmostEqual(b["leste"], e, delta=2e-10)
                    self.assertAlmostEqual(b["norte"], n, delta=2e-10)
                self.assertAlmostEqual(girado["resumo"]["precisao_relativa"],
                                       self.base["resumo"]["precisao_relativa"], delta=1e-6)
                for a, b in zip(self.base["segmentos"], girado["segmentos"]):
                    self.assertAlmostEqual(a["distancia_ajustada_m"], b["distancia_ajustada_m"], delta=1e-10)
                    diferenca = (b["azimute_ajustado_graus"] - a["azimute_ajustado_graus"] - giro + 180) % 360 - 180
                    self.assertAlmostEqual(diferenca, 0, delta=1e-9)

    def test_rotacao_transforma_residuo_e_vetores_de_correcao(self):
        giro = 123.456
        girado = calcular_caderneta(self.dados, 0, 0, 23.75 + giro)
        e, n = girar_vetor(self.base["resumo"]["erro_leste_m"], self.base["resumo"]["erro_norte_m"], giro)
        self.assertAlmostEqual(girado["resumo"]["erro_leste_m"], e, delta=1e-11)
        self.assertAlmostEqual(girado["resumo"]["erro_norte_m"], n, delta=1e-11)
        for a, b in zip(self.base["segmentos"], girado["segmentos"]):
            e, n = girar_vetor(a["correcao_leste_m"], a["correcao_norte_m"], giro)
            self.assertAlmostEqual(b["correcao_leste_m"], e, delta=1e-11)
            self.assertAlmostEqual(b["correcao_norte_m"], n, delta=1e-11)

    def test_escala_conserva_precisao_relativa_e_escala_area_ao_quadrado(self):
        for fator in (0.001, 0.5, 2, 10000):
            with self.subTest(fator=fator):
                dados = [dict(o, distancia_m=o["distancia_m"] * fator) for o in self.dados]
                ampliado = calcular_caderneta(dados, 0, 0, 23.75)
                for a, b in zip(self.base["vertices"], ampliado["vertices"]):
                    self.assertAlmostEqual(b["leste"] / fator, a["leste"], delta=1e-10)
                    self.assertAlmostEqual(b["norte"] / fator, a["norte"], delta=1e-10)
                self.assertAlmostEqual(ampliado["resumo"]["precisao_relativa"],
                                       self.base["resumo"]["precisao_relativa"], delta=1e-6)
                self.assertAlmostEqual(ampliado["resumo"]["erro_linear_m"] / fator,
                                       self.base["resumo"]["erro_linear_m"], delta=1e-11)
                self.assertAlmostEqual(area_por_coordenadas(ampliado["vertices"]) / fator ** 2,
                                       area_por_coordenadas(self.base["vertices"]), delta=1e-8)

    def test_trocar_sentido_espelha_caderneta_irregular_no_eixo_norte(self):
        horario = calcular_caderneta(self.dados, 0, 0, 0, "horario")
        anti = calcular_caderneta(self.dados, 0, 0, 0, "anti-horario")
        for a, b in zip(horario["vertices"], anti["vertices"]):
            self.assertAlmostEqual(a["leste"], -b["leste"], delta=1e-11)
            self.assertAlmostEqual(a["norte"], b["norte"], delta=1e-11)
        self.assertAlmostEqual(area_por_coordenadas(horario["vertices"]),
                               area_por_coordenadas(anti["vertices"]), delta=1e-9)

    def test_azimute_inicial_e_periodico_em_voltas_completas(self):
        for voltas in (-100, -1, 1, 100):
            with self.subTest(voltas=voltas):
                repetido = calcular_caderneta(self.dados, 0, 0, 23.75 + 360 * voltas)
                self.assertEqual(repetido, self.base)


class BowditchConservationTests(unittest.TestCase):
    def test_residuo_cardinal_08_por_06_produz_erro_linear_01(self):
        dados = observacoes([90] * 4, [30, 40, 30.06, 39.92])
        resultado = calcular_caderneta(dados, 0, 0, 0)
        resumo = resultado["resumo"]
        self.assertAlmostEqual(resumo["erro_leste_m"], 0.08, places=11)
        self.assertAlmostEqual(resumo["erro_norte_m"], -0.06, places=11)
        self.assertAlmostEqual(resumo["erro_linear_m"], 0.1, places=11)
        self.assertAlmostEqual(resumo["precisao_relativa"], 1399.8, places=7)
        self.assertAlmostEqual(math.fsum(s["correcao_leste_m"] for s in resultado["segmentos"]), -0.08, places=11)
        self.assertAlmostEqual(math.fsum(s["correcao_norte_m"] for s in resultado["segmentos"]), 0.06, places=11)

    def test_erros_sinteticos_conferem_com_vetores_da_geometria_conhecida(self):
        gerador = random.Random(20261202)
        for n in (3, 5, 7, 20, 51):
            with self.subTest(n=n):
                dados, pontos, azimute = poligono_regular(n, raio=80)
                lado_ideal = dados[0]["distancia_m"]
                for item in dados:
                    item["distancia_m"] += gerador.uniform(-0.025, 0.025)
                # Direções independentes: diferenças das coordenadas ideais,
                # sem usar azimutes ou projeções devolvidos pelo plugin.
                vetores = [((b[0] - a[0]) / lado_ideal, (b[1] - a[1]) / lado_ideal)
                           for a, b in zip(pontos, pontos[1:] + pontos[:1])]
                erro_e = math.fsum(o["distancia_m"] * v[0] for o, v in zip(dados, vetores))
                erro_n = math.fsum(o["distancia_m"] * v[1] for o, v in zip(dados, vetores))
                resultado = calcular_caderneta(dados, pontos[0][0], pontos[0][1], azimute)
                resumo, segmentos = resultado["resumo"], resultado["segmentos"]
                self.assertAlmostEqual(resumo["erro_leste_m"], erro_e, delta=1e-9)
                self.assertAlmostEqual(resumo["erro_norte_m"], erro_n, delta=1e-9)
                self.assertAlmostEqual(resumo["erro_linear_m"], math.hypot(erro_e, erro_n), delta=1e-9)
                for eixo in ("leste", "norte"):
                    self.assertAlmostEqual(math.fsum(s[f"correcao_{eixo}_m"] for s in segmentos),
                                           -resumo[f"erro_{eixo}_m"], delta=1e-12)
                    self.assertAlmostEqual(math.fsum(s[f"delta_{eixo}_ajustado_m"] for s in segmentos), 0, delta=1e-10)
                for i, segmento in enumerate(segmentos):
                    self.assertEqual(segmento["inicio"], f"P{i + 1}")
                    self.assertEqual(segmento["fim"], f"P{(i + 1) % n + 1}")
                    a, b = resultado["vertices"][i], resultado["vertices"][(i + 1) % n]
                    self.assertAlmostEqual(segmento["distancia_ajustada_m"],
                                           math.hypot(b["leste"] - a["leste"], b["norte"] - a["norte"]), delta=1e-10)
                self.assertAlmostEqual(resultado["vertices"][-1]["fechamento_estimado_leste"], pontos[0][0], delta=1e-9)
                self.assertAlmostEqual(resultado["vertices"][-1]["fechamento_estimado_norte"], pontos[0][1], delta=1e-9)

    def test_razao_das_normas_de_correcao_segue_razao_das_distancias(self):
        dados = observacoes([90] * 4, [30, 40, 30.06, 39.92])
        resultado = calcular_caderneta(dados, 0, 0, 17)
        taxas = [math.hypot(s["correcao_leste_m"], s["correcao_norte_m"]) / s["distancia_observada_m"]
                 for s in resultado["segmentos"]]
        esperado = 0.1 / 139.98
        for taxa in taxas:
            self.assertAlmostEqual(taxa, esperado, delta=1e-14)


class ToleranceBoundaryTests(unittest.TestCase):
    def test_limiar_angular_simetrico_para_erro_positivo_e_negativo(self):
        for sinal in (-1, 1):
            for erro, esperado in ((9.9999, True), (10, True), (10.0001, False)):
                with self.subTest(sinal=sinal, erro=erro):
                    resumo = dict(erro_angular_segundos=sinal * erro, erro_linear_m=0.1, precisao_relativa=5000)
                    self.assertIs(avaliar_tolerancia_fechamento(resumo, 10, 5000)["aprovado"], esperado)

    def test_limiar_linear_exige_denominador_igual_ou_maior(self):
        for precisao, esperado in ((4999.9999, False), (5000, True), (5000.0001, True)):
            with self.subTest(precisao=precisao):
                resumo = dict(erro_angular_segundos=0, erro_linear_m=0.1, precisao_relativa=precisao)
                self.assertIs(avaliar_tolerancia_fechamento(resumo, 0, 5000)["aprovado"], esperado)

    def test_resultado_triestado_cobre_todas_combinacoes_de_criterios(self):
        resumo = dict(erro_angular_segundos=10, erro_linear_m=0.1, precisao_relativa=5000)
        for angular, a in ((None, None), (11, True), (9, False)):
            for linear, b in ((None, None), (4000, True), (6000, False)):
                with self.subTest(angular=angular, linear=linear):
                    esperado = False if a is False or b is False else True if a is True and b is True else None
                    self.assertIs(avaliar_tolerancia_fechamento(resumo, angular, linear)["aprovado"], esperado)

    def test_ausencia_precisao_so_e_aceita_ate_residuo_1e_menos_12(self):
        for residuo in (0, 1e-13, 1e-12):
            resumo = dict(erro_angular_segundos=0, erro_linear_m=residuo, precisao_relativa=None)
            self.assertTrue(avaliar_tolerancia_fechamento(resumo, 0, 100000)["aprovado"])
        for residuo in (-1e-15, math.nextafter(1e-12, math.inf)):
            with self.subTest(residuo=residuo), self.assertRaises(ValueError):
                avaliar_tolerancia_fechamento(dict(erro_angular_segundos=0, erro_linear_m=residuo, precisao_relativa=None), 0, 100000)


class CsvDialectPropertyTests(unittest.TestCase):
    def test_delimitadores_newlines_bom_e_aspas_preservam_os_mesmos_dados(self):
        esperados = [dict(vertice=nome, angulo_graus=angulo, distancia_m=distancia)
                     for nome, angulo, distancia in (("A;1", 90.5, 3.25), ("B,2", 53.25, 5.5), ('C"3', 36.25, 4.75))]
        for delimitador in (";", ",", "\t"):
            for newline in ("\n", "\r\n"):
                for encoding in ("utf-8", "utf-8-sig"):
                    with self.subTest(delimitador=delimitador, newline=repr(newline), encoding=encoding):
                        texto = io.StringIO(newline="")
                        escritor = csv.writer(texto, delimiter=delimitador, lineterminator=newline)
                        escritor.writerow(["Station", "Interior angle", "Distance (m)"])
                        for linha in esperados:
                            escritor.writerow([linha["vertice"], str(linha["angulo_graus"]).replace(".", ","),
                                               str(linha["distancia_m"]).replace(".", ",")])
                        with tempfile.TemporaryDirectory() as diretorio:
                            caminho = Path(diretorio) / "caderneta.csv"
                            caminho.write_bytes(texto.getvalue().encode(encoding))
                            self.assertEqual(ler_caderneta_csv(caminho), esperados)

    def test_dms_com_aspas_e_notacao_cientifica_em_csv_por_virgula(self):
        texto = io.StringIO(newline="")
        escritor = csv.writer(texto, delimiter=",", lineterminator="\r\n")
        escritor.writerow(["vertex", "alpha", "dh"])
        escritor.writerows([["Á-01", '90°30\'00"', "3.25e1"],
                            ["B-02", '53°15\'00"', "5.5e1"],
                            ["C-03", '36°15\'00"', "4.75e1"]])
        with tempfile.TemporaryDirectory() as diretorio:
            caminho = Path(diretorio) / "dms.csv"
            caminho.write_bytes(texto.getvalue().encode("utf-8-sig"))
            dados = ler_caderneta_csv(caminho)
        self.assertEqual([d["vertice"] for d in dados], ["Á-01", "B-02", "C-03"])
        self.assertEqual([d["angulo_graus"] for d in dados], [90.5, 53.25, 36.25])
        self.assertEqual([d["distancia_m"] for d in dados], [32.5, 55, 47.5])


if __name__ == "__main__":
    unittest.main()
