"""Controles numéricos da caderneta, independentes da instalação do QGIS."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fieldbook import avaliar_tolerancia_fechamento, calcular_caderneta, ler_caderneta_csv, parse_angulo


def quadrado(distancias=(10, 10, 10, 10)):
    return [
        {"vertice": f"V{i + 1}", "angulo_graus": 90, "distancia_m": distancia}
        for i, distancia in enumerate(distancias)
    ]


class AngleTests(unittest.TestCase):
    def test_decimais_e_dms_validos(self):
        for valor, esperado in (
            ("45,5", 45.5), ("45°30'00\"", 45.5), ("45º30′00″", 45.5),
            ("45 30 00", 45.5), ("45:30:00", 45.5), ("45°30'", 45.5),
            ("45°30", 45.5), ("45 30,5", 45 + 30.5 / 60),
            ("-0°30'00\"", -0.5), ("1e2", 100), (".5", 0.5),
        ):
            with self.subTest(valor=valor):
                self.assertAlmostEqual(parse_angulo(valor), esperado)

    def test_recusa_texto_sinais_e_componentes_invalidos(self):
        for valor in (
            None, "", "abc45xyz", "45-30-00", "45°-30'", "45 30 -5", "45 60 00",
            "45 30 60", "45.5 30 00", "45 30.5 01", "12°°30", "12″30°",
            "nan", "inf", "1e999", "12foo30", "45/30/00",
        ):
            with self.subTest(valor=valor), self.assertRaises(ValueError):
                parse_angulo(valor)


class CsvTests(unittest.TestCase):
    def ler(self, conteudo):
        with tempfile.TemporaryDirectory() as diretorio:
            caminho = Path(diretorio) / "caderneta.csv"
            caminho.write_text(conteudo, encoding="utf-8-sig")
            return ler_caderneta_csv(caminho)

    def test_cabecalhos_acentuados_e_virgula_decimal(self):
        dados = self.ler(
            "Vértice;Ângulo interno;Distância horizontal (m)\n"
            "V1;90;10,5\nV2;90;10,5\nV3;90;10,5\nV4;90;10,5\n"
        )
        self.assertEqual(len(dados), 4)
        self.assertEqual(dados[0]["distancia_m"], 10.5)

    def test_rejeita_colunas_duplicadas_ambiguas_e_deslocadas(self):
        for conteudo in (
            "vertice;angulo;distancia;distância\nV1;90;10;20\n",
            "vertice;angulo;alpha;distancia\nV1;90;90;10\n",
            "vertice;angulo;distancia\nV1;90;10;inesperado\n",
        ):
            with self.subTest(conteudo=conteudo), self.assertRaises(ValueError):
                self.ler(conteudo)

    def test_rejeita_distancia_infinita_e_codigos_repetidos(self):
        for linhas in ("V1;90;inf\nV2;90;10\nV3;90;10\n", "V1;90;10\nv1;90;10\nV3;90;10\n"):
            with self.subTest(linhas=linhas), self.assertRaises(ValueError):
                self.ler("vertice;angulo;distancia\n" + linhas)


class TraverseTests(unittest.TestCase):
    def test_quadrado_perfeito_em_ambos_sentidos(self):
        for sentido, sinal_leste in (("horario", 1), ("anti-horario", -1)):
            with self.subTest(sentido=sentido):
                resultado = calcular_caderneta(quadrado(), 500000, 7000000, 0, sentido)
                pontos = resultado["vertices"]
                self.assertAlmostEqual(pontos[1]["norte"], 7000010)
                self.assertAlmostEqual(pontos[2]["leste"], 500000 + sinal_leste * 10)
                self.assertAlmostEqual(resultado["resumo"]["perimetro_m"], 40)
                self.assertIsNone(resultado["resumo"]["precisao_relativa"])
                self.assertIsNone(resultado["resumo"]["avaliacao_tolerancia"]["aprovado"])
                self.assertTrue(all(0 <= s["azimute_ajustado_graus"] < 360 for s in resultado["segmentos"]))
                json.dumps(resultado, allow_nan=False)

    def test_bowditch_distribui_residuos_por_comprimento_e_recalcula_lados(self):
        resultado = calcular_caderneta(quadrado((10, 10, 10, 10.04)), 0, 0, 0)
        resumo, segmentos = resultado["resumo"], resultado["segmentos"]
        self.assertAlmostEqual(resumo["erro_leste_m"], -0.04)
        self.assertAlmostEqual(resumo["erro_linear_m"], 0.04)
        self.assertAlmostEqual(resumo["precisao_relativa"], 1001)
        self.assertAlmostEqual(sum(s["correcao_leste_m"] for s in segmentos), 0.04)
        self.assertAlmostEqual(segmentos[3]["correcao_leste_m"] / segmentos[0]["correcao_leste_m"], 1.004)
        self.assertAlmostEqual(resumo["residuo_fechamento_leste_m"], 0, places=12)
        self.assertAlmostEqual(resumo["residuo_fechamento_norte_m"], 0, places=12)
        self.assertNotAlmostEqual(segmentos[0]["azimute_ajustado_graus"], 0)
        for indice, segmento in enumerate(segmentos):
            a = resultado["vertices"][indice]
            b = resultado["vertices"][(indice + 1) % 4]
            self.assertAlmostEqual(segmento["distancia_ajustada_m"], math.hypot(b["leste"] - a["leste"], b["norte"] - a["norte"]))

    def test_ajuste_angular_preserva_observacoes_originais(self):
        observacoes = quadrado()
        observacoes[1]["angulo_graus"] += 4 / 3600
        resultado = calcular_caderneta(observacoes, 0, 0, 0, tolerancia_angular_segundos=4)
        self.assertAlmostEqual(resultado["resumo"]["erro_angular_segundos"], 4, places=6)
        self.assertAlmostEqual(resultado["segmentos"][0]["correcao_angular_segundos"], -1, places=6)
        self.assertEqual(resultado["observacoes"], observacoes)
        self.assertIsNot(resultado["observacoes"][0], observacoes[0])
        self.assertAlmostEqual(sum(s["angulo_corrigido_graus"] for s in resultado["segmentos"]), 360)
        self.assertTrue(resultado["resumo"]["avaliacao_tolerancia"]["angular_dentro_tolerancia"])

    def test_api_direta_rejeita_dados_incompletos_e_nao_finitos(self):
        for campo, valor in (("vertice", ""), ("vertice", "V2"), ("angulo_graus", float("nan")), ("distancia_m", float("inf"))):
            dados = quadrado()
            dados[0][campo] = valor
            with self.subTest(campo=campo, valor=valor), self.assertRaises(ValueError):
                calcular_caderneta(dados, 0, 0, 0)
        for valor in (float("nan"), float("inf")):
            with self.subTest(valor=valor), self.assertRaises(ValueError):
                calcular_caderneta(quadrado(), valor, 0, 0)
        with self.assertRaises(ValueError):
            calcular_caderneta([{}, {}, {}], 0, 0, 0)


class ToleranceTests(unittest.TestCase):
    def test_aprovacao_reprovacao_e_ausencia_de_criterio(self):
        resumo = {"erro_angular_segundos": -10, "erro_linear_m": 0.1, "precisao_relativa": 5000}
        self.assertTrue(avaliar_tolerancia_fechamento(resumo, 10, 5000)["aprovado"])
        self.assertFalse(avaliar_tolerancia_fechamento(resumo, 9, 5000)["aprovado"])
        self.assertFalse(avaliar_tolerancia_fechamento(resumo, 10, 5001)["aprovado"])
        self.assertIsNone(avaliar_tolerancia_fechamento(resumo, 10)["aprovado"])
        self.assertTrue(avaliar_tolerancia_fechamento({"erro_angular_segundos": 0, "erro_linear_m": 0, "precisao_relativa": None}, 0, 5000)["aprovado"])

    def test_rejeita_tolerancias_invalidas_e_resumo_incompleto(self):
        resumo = {"erro_angular_segundos": 0, "erro_linear_m": 0, "precisao_relativa": None}
        for valor in (-1, float("nan"), float("inf")):
            with self.subTest(valor=valor), self.assertRaises(ValueError):
                avaliar_tolerancia_fechamento(resumo, valor)
        for valor in (0, -1, float("nan"), float("inf")):
            with self.subTest(valor=valor), self.assertRaises(ValueError):
                avaliar_tolerancia_fechamento(resumo, None, valor)
        for resumo_incompleto in ({}, {"erro_linear_m": 1, "precisao_relativa": None}):
            with self.subTest(resumo=resumo_incompleto), self.assertRaises(ValueError):
                avaliar_tolerancia_fechamento(resumo_incompleto, None, 5000)


if __name__ == "__main__":
    unittest.main()
