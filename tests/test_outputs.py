"""Regressões de exportação e valores independentes publicados pelo NOAA."""
import csv
import math
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from magnetic_model import declinacao_magnetica
from memorial_builder import construir_memorial, exportar_docx, exportar_roteiro_csv


def dados_memorial():
    vertices = [
        dict(id="V-01", norte=7000000.0, leste=500000.0, latitude=-27.0, longitude=-45.0),
        dict(id="V-02", norte=7000010.0, leste=500000.0, latitude=-26.9999, longitude=-45.0),
        dict(id="V-03", norte=7000000.0, leste=500010.0, latitude=-27.0, longitude=-44.9999),
    ]
    segmentos = [
        dict(inicio=vertice, fim=vertices[(i + 1) % 3], distancia_m=10.0,
             azimute_dms="000°00'00\"", rumo_dms="N", angulo_interno_dms="060°00'00\"")
        for i, vertice in enumerate(vertices)
    ]
    return dict(vertices=vertices, segmentos=segmentos, crs_authid="EPSG:31983",
                crs_descricao="SIRGAS 2000 / UTM zone 23S", crs_referencia="EPSG:4674",
                area_m2=50.0, area_ha=0.005, perimetro_m=34.1421356)


class ExportacaoTests(unittest.TestCase):
    def test_memorial_identifica_imovel_metodo_e_datum_geografico(self):
        texto = construir_memorial(dados_memorial(), {"imovel": "Sítio A & B"})
        self.assertIn("Imóvel: Sítio A & B", texto)
        self.assertIn("Coordenadas geográficas: SIRGAS 2000 (EPSG:4674)", texto)
        self.assertIn("azimute de quadrícula", texto)
        self.assertIn("não equivalem ao SGL/Puissant do SIGEF", texto)

    def test_docx_preserva_texto_e_atributos_wordprocessingml(self):
        conteudo = construir_memorial(dados_memorial(), {"imovel": "Sítio A & B"})
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "memorial.docx"
            exportar_docx(conteudo, caminho)
            with ZipFile(caminho) as pacote:
                documento = ElementTree.fromstring(pacote.read("word/document.xml"))
        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        w = "{" + ns["w"] + "}"
        tamanho = documento.find(".//w:pgSz", ns)
        self.assertEqual(tamanho.get(w + "w"), "11906")
        self.assertEqual(tamanho.get(w + "h"), "16838")
        self.assertEqual(documento.find(".//w:sz", ns).get(w + "val"), "36")
        texto = "\n".join(no.text or "" for no in documento.findall(".//w:t", ns))
        self.assertIn("Sítio A & B", texto)
        self.assertIn("Método de cálculo:", texto)
        self.assertIn("não equivalem ao SGL/Puissant do SIGEF", texto)
        for no in documento.iter():
            self.assertTrue(all(chave.startswith("{") for chave in no.attrib), no.attrib)

    def test_csv_e_autossuficiente_para_identificar_coordenadas(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "roteiro.csv"
            exportar_roteiro_csv(dados_memorial(), caminho)
            with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
                linhas = list(csv.DictReader(arquivo, delimiter=";"))
        self.assertEqual(len(linhas), 3)
        for linha in linhas:
            self.assertEqual(linha["SRC das coordenadas planas"], "EPSG:31983")
            self.assertEqual(linha["SRC das coordenadas geográficas"], "EPSG:4674")
            self.assertEqual(linha["Método de cálculo"], "planar_no_src_projetado")

    def test_src_personalizado_e_identificado_e_preserva_wkt_no_csv(self):
        dados = dados_memorial()
        dados.update(crs_authid="", crs_descricao="Plano do levantamento",
                     crs_wkt='PROJCRS["Plano do levantamento"]')
        texto = construir_memorial(dados, {})
        self.assertIn("SRC projetado personalizado", texto)
        self.assertIn("WKT completo no relatório técnico", texto)
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "roteiro.csv"
            exportar_roteiro_csv(dados, caminho)
            with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
                linhas = list(csv.DictReader(arquivo, delimiter=";"))
        self.assertTrue(all(linha["Definição WKT do SRC plano"] == dados["crs_wkt"] for linha in linhas))


class ModeloMagneticoTests(unittest.TestCase):
    def test_valores_oficiais_noaa_ao_nivel_do_elipsoide(self):
        # NOAA WMM2025, linhas com altura elipsoidal 0 km:
        # https://www.ncei.noaa.gov/sites/g/files/anmtlf171/files/2025-02/WMM2025testvalues.pdf
        casos = (
            (2025.0, 80, 0, 1.28, 6523.2),
            (2025.0, 0, 120, -0.16, 39677.9),
            (2025.0, -80, -120, 68.78, 16898.1),
            (2027.5, 80, 0, 2.59, 6507.5),
            (2027.5, 0, 120, -0.24, 39702.0),
            (2027.5, -80, -120, 68.49, 16908.3),
        )
        for ano, latitude, longitude, declinacao, horizontal in casos:
            with self.subTest(ano=ano, latitude=latitude, longitude=longitude):
                calculada, intensidade = declinacao_magnetica(latitude, longitude, ano)
                self.assertAlmostEqual(calculada, declinacao, delta=0.0051)
                self.assertAlmostEqual(intensidade, horizontal, delta=0.051)

    def test_rejeita_coordenadas_fora_do_globo_e_nao_finitas(self):
        for valores in ((91, 0, 2026), (0, 181, 2026), (math.nan, 0, 2026),
                        (0, math.inf, 2026), (0, 0, math.nan), (0, 0, 2031)):
            with self.subTest(valores=valores), self.assertRaises(ValueError):
                declinacao_magnetica(*valores)


if __name__ == "__main__":
    unittest.main()
