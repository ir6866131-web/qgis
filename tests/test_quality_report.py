"""Rastreabilidade: snapshots, pendências e gravação de JSON sem perda de dados."""
import json
from pathlib import Path
import tempfile
import unittest

from quality_report import montar_relatorio_tecnico, exportar_relatorio_json


def dados_basicos():
    vertices = [{"id": f"V-{i + 1:02d}", "leste": x, "norte": y} for i, (x, y) in enumerate(((0, 0), (0, 10), (10, 0)))]
    segmentos = [{"inicio": v, "fim": vertices[(i + 1) % 3], "tipo_limite": "cerca", "confrontante": "Lote B"} for i, v in enumerate(vertices)]
    return {"vertices": vertices, "segmentos": segmentos, "area_m2": 50, "area_ha": 0.005, "perimetro_m": 34.14213562373095, "controle_geometrico": {"residuo_angular_geometrico_segundos": 0}}


class QualityReportTests(unittest.TestCase):
    def test_geometria_fechada_nao_inventa_qualidade_de_campo(self):
        relatorio = montar_relatorio_tecnico(dados_basicos(), {})
        codigos = {p["codigo"] for p in relatorio["pendencias"]}
        self.assertIn("sem_caderneta_vinculada", codigos)
        self.assertIn("precisao_posicional_nao_avaliada", codigos)
        self.assertIsNone(relatorio["fechamento_observado_caderneta"])
        self.assertIn("não equivale", relatorio["controle_geometrico"]["observacao"])

    def test_snapshot_nao_muda_quando_usuario_edita_dados(self):
        dados = dados_basicos()
        identificacao = {"imovel": "Sítio A"}
        relatorio = montar_relatorio_tecnico(dados, identificacao)
        dados["vertices"][0]["id"] = "ALTERADO"
        dados["segmentos"][0]["confrontante"] = "Alterado"
        identificacao["imovel"] = "Outro imóvel"
        self.assertEqual(relatorio["vertices"][0]["id"], "V-01")
        self.assertEqual(relatorio["segmentos"][0]["confrontante"], "Lote B")
        self.assertEqual(relatorio["identificacao"]["imovel"], "Sítio A")

    def test_fechamento_fora_de_criterio_e_diferente_de_criterio_ausente(self):
        dados = dados_basicos()
        dados["fechamento_caderneta"] = {"avaliacao_tolerancia": {"aprovado": False}, "referencia_tolerancia": "Especificação A"}
        relatorio = montar_relatorio_tecnico(dados, {})
        self.assertIn("fechamento_fora_tolerancia", {p["codigo"] for p in relatorio["pendencias"]})
        dados["fechamento_caderneta"] = {"avaliacao_tolerancia": {"angular_dentro_tolerancia": True, "linear_dentro_tolerancia": None}}
        relatorio = montar_relatorio_tecnico(dados, {})
        self.assertIn("tolerancias_incompletas", {p["codigo"] for p in relatorio["pendencias"]})
        self.assertIn("referencia_tolerancia_ausente", {p["codigo"] for p in relatorio["pendencias"]})

    def test_historico_e_limites_incompletos_sao_explicitos(self):
        dados = dados_basicos()
        dados["calculo_caderneta_historico"] = {"resumo": {"erro_linear_m": 0.001}}
        dados["segmentos"][0]["tipo_limite"] = ""
        dados["segmentos"][1]["confrontante"] = ""
        relatorio = montar_relatorio_tecnico(dados, {})
        codigos = {p["codigo"] for p in relatorio["pendencias"]}
        self.assertIn("limites_incompletos", codigos)
        self.assertIn("confrontantes_incompletos", codigos)
        self.assertIsNone(relatorio["fechamento_observado_caderneta"])
        self.assertEqual(relatorio["historico_caderneta"]["resumo"]["erro_linear_m"], 0.001)

    def test_json_estrito_preserva_arquivo_existente_se_ha_nan(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "relatorio.json"
            caminho.write_text("original", encoding="utf-8")
            with self.assertRaises(ValueError):
                exportar_relatorio_json({"invalido": float("nan")}, caminho)
            self.assertEqual(caminho.read_text(encoding="utf-8"), "original")
            relatorio = montar_relatorio_tecnico(dados_basicos(), {"imovel": "Área de teste"})
            exportar_relatorio_json(relatorio, caminho)
            lido = json.loads(caminho.read_text(encoding="utf-8"))
            self.assertEqual(lido["identificacao"]["imovel"], "Área de teste")
            self.assertEqual(list(Path(pasta).iterdir()), [caminho])

    def test_recusa_relatorio_sem_calculo(self):
        for dados in (None, {}, {"vertices": [], "segmentos": []}):
            with self.subTest(dados=dados), self.assertRaises(ValueError):
                montar_relatorio_tecnico(dados, {})


if __name__ == "__main__":
    unittest.main()
