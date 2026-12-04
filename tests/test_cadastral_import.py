"""Mapeamento conservador de atributos, sem QGIS ou dados pessoais reais."""
import copy
from datetime import date, datetime, timezone
from decimal import Decimal
import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cadastral_import import mapear_atributos_cadastrais


class NullDoProvider:
    def isNull(self):
        return True


class CadastralImportTests(unittest.TestCase):
    def test_campos_internos_retornam_valores_e_proveniencia(self):
        atributos = {"imovel": "Sítio fictício", "proprietario": "Pessoa de Exemplo", "matricula": "DEMO-01",
                     "municipio": "Município de Exemplo / PI", "cpf": "DOC-DEMO", "cartorio": "CNS-DEMO",
                     "codigo_sncr": "SNCR-DEMO", "responsavel": "Profissional de Exemplo", "crea": "CREA-DEMO",
                     "formacao": "Engenharia de teste", "art_rrt": "ART-DEMO", "codigo_credenciado": "AB12",
                     "fontes": "Levantamento fictício", "data_referencia": "04/12/2026"}
        resultado = mapear_atributos_cadastrais(atributos)
        self.assertEqual(resultado["dados"], atributos)
        self.assertEqual(resultado["origens"], {campo: [campo] for campo in atributos})
        self.assertEqual(resultado["ambiguidades"], {})

    def test_aliases_do_schema_publico_sigef_nao_presumem_dados_do_detentor(self):
        resultado = mapear_atributos_cadastrais({
            "nome_area": "Área demonstrativa", "registro_m": "REG-DEMO", "codigo_imo": "0000000000000",
            "rt": "ab12", "art": "ART-DEMO", "parcela_co": "00000000-0000-4000-8000-000000000001",
            "municipio_": 1234567, "uf_id": 0,
        })
        self.assertEqual(resultado["dados"], {"imovel": "Área demonstrativa", "matricula": "REG-DEMO",
                         "codigo_sncr": "0000000000000", "codigo_credenciado": "AB12", "art_rrt": "ART-DEMO"})
        self.assertNotIn("proprietario", resultado["dados"])
        self.assertNotIn("cpf", resultado["dados"])
        self.assertNotIn("municipio", resultado["dados"])
        self.assertEqual(resultado["origens"]["matricula"], ["registro_m"])

    def test_acentos_caixa_separadores_e_prefixos_explicitos_sao_normalizados(self):
        exemplos = [("SIGEF:NOME ÁREA", "imovel"), ("SNCI.MATRÍCULA", "matricula"),
                    ("Nome / Proprietário", "proprietario"), ("Nº Matrícula", "matricula"),
                    ("Responsável Técnico", "responsavel"), ("CPF/CNPJ", "cpf")]
        for atributo, campo in exemplos:
            with self.subTest(atributo=atributo):
                resultado = mapear_atributos_cadastrais({atributo: "Dado fictício"})
                self.assertEqual(resultado["dados"], {campo: "Dado fictício"})
                self.assertEqual(resultado["origens"][campo], [atributo])

    def test_valores_conflitantes_sao_listados_sem_escolha_silenciosa(self):
        atributos = {"matricula": "REG-A", "registro_m": "REG-B", "imovel": "Área fictícia"}
        resultado = mapear_atributos_cadastrais(atributos)
        self.assertEqual(resultado["dados"], {"imovel": "Área fictícia"})
        self.assertNotIn("matricula", resultado["origens"])
        self.assertEqual(resultado["ambiguidades"], {"matricula": [
            {"atributo": "matricula", "valor": "REG-A"}, {"atributo": "registro_m", "valor": "REG-B"}]})

    def test_aliases_concordantes_unem_origens_sem_duplicar_campo(self):
        atributos = {"NOME_AREA": "  Sítio de Exemplo ", "denominação": "SÍTIO   DE EXEMPLO"}
        resultado = mapear_atributos_cadastrais(atributos)
        self.assertEqual(resultado["dados"], {"imovel": "Sítio de Exemplo"})
        self.assertEqual(resultado["origens"], {"imovel": ["NOME_AREA", "denominação"]})
        self.assertEqual(resultado["ambiguidades"], {})

    def test_null_nan_infinito_e_placeholders_nao_se_tornam_texto_cadastral(self):
        vazios = (None, NullDoProvider(), math.nan, math.inf, -math.inf, Decimal("NaN"),
                  "", "  ", "NULL", "<NULL>", "None", "NaN", "N/A", "-")
        for indice, valor in enumerate(vazios):
            with self.subTest(caso=indice):
                self.assertEqual(mapear_atributos_cadastrais({"matricula": valor}),
                                 {"dados": {}, "origens": {}, "ambiguidades": {}})

    def test_codigos_de_parcela_certificacao_ccir_car_e_ids_genericos_sao_ignorados(self):
        atributos = {nome: "0000000000000" for nome in (
            "parcela_co", "parcela", "codigo_sigef", "codigo_parcela", "certificacao", "certificado",
            "codigo", "id", "objectid", "ccir", "car", "codigo_imovel", "registro",
            "data_aprov", "data_submi", "registro_d", "cod_mun", "uf_id", "nome")}
        self.assertEqual(mapear_atributos_cadastrais(atributos),
                         {"dados": {}, "origens": {}, "ambiguidades": {}})

    def test_numeros_inteiros_so_alimentam_identificadores_sem_inventar_zeros(self):
        resultado = mapear_atributos_cadastrais({"matricula": 42.0, "cpf": 0, "crea": 42,
                                               "municipio": 1234567, "responsavel": 123,
                                               "art": True, "codigo_sncr": 12.5})
        self.assertEqual(resultado["dados"], {"matricula": "42", "cpf": "0", "crea": "42"})
        self.assertEqual(mapear_atributos_cadastrais({"matricula": "00042"})["dados"]["matricula"], "00042")
        self.assertEqual(mapear_atributos_cadastrais({"municipio": "1234567"})["dados"], {})

    def test_campos_truncados_de_codigo_rural_exigem_13_digitos(self):
        for alias in ("codigo_imo", "cod_imov"):
            with self.subTest(alias=alias):
                self.assertEqual(mapear_atributos_cadastrais({alias: "000.000.000.000-0"})["dados"],
                                 {"codigo_sncr": "000.000.000.000-0"})
                for indevido in ("00000000-0000-4000-8000-000000000001", "PARCELA-DEMO", "123"):
                    self.assertEqual(mapear_atributos_cadastrais({alias: indevido})["dados"], {})

    def test_rt_e_codigo_do_credenciado_nao_nome_ou_registro_profissional(self):
        self.assertEqual(mapear_atributos_cadastrais({"rt": "AB12"})["dados"], {"codigo_credenciado": "AB12"})
        resultado = mapear_atributos_cadastrais({"rt": "Profissional de Exemplo", "responsavel": "Pessoa técnica"})
        self.assertEqual(resultado["dados"], {"responsavel": "Pessoa técnica"})
        self.assertEqual(mapear_atributos_cadastrais({"codigo_credenciado": "AB12345"})["dados"], {})

    def test_datas_explicitas_sao_preservadas_e_objetos_incompativeis_ignorados(self):
        for valor, esperado in ((date(2026, 12, 4), "2026-12-04"),
                                (datetime(2026, 12, 4, 12, 30, tzinfo=timezone.utc), "2026-12-04T12:30:00+00:00")):
            with self.subTest(valor=valor):
                self.assertEqual(mapear_atributos_cadastrais({"data_levantamento": valor})["dados"],
                                 {"data_referencia": esperado})
        self.assertEqual(mapear_atributos_cadastrais({"imovel": object(), "matricula": ["REG-DEMO"]})["dados"], {})

    def test_entrada_invalida_e_mutacao_do_resultado_nao_alteram_atributos(self):
        for entrada in (None, [], "imovel", {1: "valor"}):
            with self.subTest(tipo=type(entrada).__name__), self.assertRaises(TypeError):
                mapear_atributos_cadastrais(entrada)
        atributos = {"nome_area": "Área fictícia", "matricula": "REG-A", "registro_m": "REG-B"}
        copia = copy.deepcopy(atributos)
        resultado = mapear_atributos_cadastrais(atributos)
        resultado["dados"]["imovel"] = "Alteração na prévia"
        resultado["ambiguidades"]["matricula"][0]["valor"] = "Alteração na prévia"
        self.assertEqual(atributos, copia)
        self.assertEqual(mapear_atributos_cadastrais(atributos)["dados"]["imovel"], "Área fictícia")


if __name__ == "__main__":
    unittest.main()
