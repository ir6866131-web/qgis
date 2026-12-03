"""Saídas com caracteres especiais e falhas de disco sem perda do relatório."""
import copy
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from tests import test_outputs as fixtures
import quality_report
from memorial_builder import construir_memorial, exportar_docx, exportar_roteiro_csv


class ExportResilienceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def destino_protegido(self):
        caminho = self.root / "relatório anterior.json"
        conteudo = b'{"servico": "anterior", "revisao": 3}\n'
        caminho.write_bytes(conteudo)
        return caminho, conteudo

    def conferir_preservacao(self, caminho, anterior):
        self.assertEqual(caminho.read_bytes(), anterior)
        self.assertEqual(set(self.root.iterdir()), {caminho})

    def test_json_falha_ao_substituir_preserva_arquivo_e_remove_temporario(self):
        caminho, anterior = self.destino_protegido()
        with patch.object(quality_report.os, "replace", side_effect=PermissionError("arquivo em uso")):
            with self.assertRaises(PermissionError):
                quality_report.exportar_relatorio_json({"servico": "novo"}, caminho)
        self.conferir_preservacao(caminho, anterior)

    def test_json_falha_ao_criar_temporario_preserva_arquivo_anterior(self):
        caminho, anterior = self.destino_protegido()
        with patch.object(quality_report.tempfile, "NamedTemporaryFile", side_effect=PermissionError("pasta sem escrita")):
            with self.assertRaises(PermissionError):
                quality_report.exportar_relatorio_json({"servico": "novo"}, caminho)
        self.conferir_preservacao(caminho, anterior)

    def test_json_recusa_objeto_ciclo_e_infinito_sem_tocar_no_destino(self):
        caminho, anterior = self.destino_protegido()
        ciclo = {}
        ciclo["retorno"] = ciclo
        casos = (("objeto", {"objeto": object()}, TypeError), ("ciclo", ciclo, ValueError),
                 ("infinito_positivo", {"erro": float("inf")}, ValueError),
                 ("infinito_negativo", {"erro": -float("inf")}, ValueError))
        for nome, invalido, excecao in casos:
            with self.subTest(caso=nome):
                with self.assertRaises(excecao):
                    quality_report.exportar_relatorio_json(invalido, caminho)
                self.conferir_preservacao(caminho, anterior)

    def test_json_snapshot_historico_profundo_e_unicode_sobrevivem_a_revisoes(self):
        dados = fixtures.dados_memorial()
        dados["calculo_caderneta_historico"] = {"observacoes": [{"codigo": "P-Á", "residuos": [0.001, -0.002]}]}
        dados["desmembramento"] = {"origem_identificacao": {"imovel": "Matriz São José & Filhos"}}
        identificacao = {"imovel": "Sítio Água Branca", "fontes": "GNSS; caderneta\nRevisão técnica"}
        relatorio = quality_report.montar_relatorio_tecnico(dados, identificacao)
        esperado = copy.deepcopy(relatorio)
        dados["calculo_caderneta_historico"]["observacoes"][0]["residuos"].append(999)
        dados["desmembramento"]["origem_identificacao"]["imovel"] = "ALTERADO"
        caminho = self.root / "serviço com acentuação.json"
        for revisao in (1, 2, 3):
            relatorio["revisao_teste"] = revisao
            self.assertEqual(quality_report.exportar_relatorio_json(relatorio, caminho), str(caminho))
            lido = json.loads(caminho.read_text(encoding="utf-8"))
            self.assertEqual(lido.pop("revisao_teste"), revisao)
            self.assertEqual(lido, esperado)
            self.assertEqual(set(self.root.iterdir()), {caminho})

    def test_csv_preserva_delimitadores_aspas_quebras_de_linha_e_wkt(self):
        dados = fixtures.dados_memorial()
        vizinhos = ['Sítio "Boa Vista"; João & Maria\nMatrícula 12', "Área São José\r\nLote B", "<Faixa de domínio>"]
        dados["crs_wkt"] = 'PROJCRS["Plano; local",REMARK["linha 1\nlinha 2"]]'
        for segmento, confrontante in zip(dados["segmentos"], vizinhos):
            segmento.update(tipo_limite='Cerca; "arame"', confrontante=confrontante)
        caminho = self.root / "roteiro com acentos.csv"
        exportar_roteiro_csv(dados, caminho)
        self.assertTrue(caminho.read_bytes().startswith(b"\xef\xbb\xbf"))
        with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
            leitor = csv.DictReader(arquivo, delimiter=";")
            linhas = list(leitor)
        self.assertEqual(len(linhas), 3)
        self.assertEqual(len(leitor.fieldnames), len(set(leitor.fieldnames)))
        self.assertEqual([linha["Confrontante"] for linha in linhas], vizinhos)
        self.assertTrue(all(linha["Tipo de limite"] == 'Cerca; "arame"' for linha in linhas))
        self.assertTrue(all(linha["Definição WKT do SRC plano"] == dados["crs_wkt"] for linha in linhas))
        self.assertTrue(all(None not in linha and None not in linha.values() for linha in linhas))
        self.assertEqual(linhas[-1]["Vértice final"], linhas[0]["Vértice inicial"])

    def test_csv_coordenadas_negativas_e_pequenas_distancias_mantem_precisao_de_saida(self):
        dados = fixtures.dados_memorial()
        dados["vertices"][1].update(leste=-1234.56789, norte=7400000.12345, latitude=-23.123456789, longitude=-45.987654321)
        dados["segmentos"][0]["distancia_m"] = 0.012345
        caminho = self.root / "precisao.csv"
        exportar_roteiro_csv(dados, caminho)
        with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
            linha = next(csv.DictReader(arquivo, delimiter=";"))
        self.assertEqual(linha["Leste final (m)"], "-1.234,568")
        self.assertEqual(linha["Norte final (m)"], "7.400.000,123")
        self.assertEqual(linha["Latitude final (graus decimais)"], "-23,12345679")
        self.assertEqual(linha["Longitude final (graus decimais)"], "-45,98765432")
        self.assertEqual(linha["Distância (m)"], "0,012")

    def test_docx_preserva_caracteres_xml_e_pacote_tem_relacionamento_valido(self):
        especiais = 'Sítio São José & <Filhos> "Leste" — ação nº 12'
        dados = fixtures.dados_memorial()
        dados["segmentos"][0]["confrontante"] = especiais
        conteudo = construir_memorial(dados, {"imovel": especiais, "proprietario": especiais})
        caminho = self.root / "memorial São José.docx"
        exportar_docx(conteudo, caminho)
        with ZipFile(caminho) as pacote:
            self.assertIsNone(pacote.testzip())
            documento = ElementTree.fromstring(pacote.read("word/document.xml"))
            rels = ElementTree.fromstring(pacote.read("_rels/.rels"))
            tipos = ElementTree.fromstring(pacote.read("[Content_Types].xml"))
            self.assertTrue(all(rel.attrib["Target"] in pacote.namelist() for rel in rels))
            declarados = {no.attrib["PartName"] for no in tipos if "PartName" in no.attrib}
            self.assertIn("/word/document.xml", declarados)
        textos = [no.text or "" for no in documento.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")]
        self.assertGreaterEqual("\n".join(textos).count(especiais), 3)
        self.assertIn("fechando assim o perímetro descrito.", "\n".join(textos))

    def test_exportacoes_nao_alteram_dados_e_identificacao_de_entrada(self):
        dados = fixtures.dados_memorial()
        identificacao = {"imovel": "Área de teste", "responsavel": "Profissional"}
        antes = copy.deepcopy((dados, identificacao))
        conteudo = construir_memorial(dados, identificacao)
        exportar_docx(conteudo, self.root / "memorial.docx")
        exportar_roteiro_csv(dados, self.root / "roteiro.csv")
        quality_report.exportar_relatorio_json(
            quality_report.montar_relatorio_tecnico(dados, identificacao), self.root / "relatorio.json")
        self.assertEqual((dados, identificacao), antes)


if __name__ == "__main__":
    unittest.main()
