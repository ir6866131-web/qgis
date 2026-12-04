"""Cadastro de pessoas: esquema estrito, UUID e preservação em falhas de IO."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import client_registry as registry


class ClientRegistryTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.raiz = Path(self.pasta.name)
        self.caminho = self.raiz / "clientes.json"

    def criar(self, nome="Cliente de Exemplo", **campos):
        return registry.salvar_cliente(self.caminho, dict(nome=nome, **campos))

    def registro(self):
        return {"id": "00000000-0000-4000-8000-000000000001", "nome": "Pessoa fictícia",
                "documento": "DOC-DEMO", "telefone": "", "email": "", "endereco": ""}

    def test_arquivo_ausente_retorna_vazio_sem_criar_arquivo(self):
        self.assertEqual(registry.carregar_clientes(self.caminho), [])
        self.assertFalse(self.caminho.exists())

    def test_novo_cliente_tem_uuid_e_campos_de_pessoa_sem_dados_do_imovel(self):
        cliente = self.criar("  Cliente de Exemplo  ", documento="DOC-DEMO", email="pessoa@example.test")
        self.assertEqual(cliente["nome"], "Cliente de Exemplo")
        self.assertEqual(uuid.UUID(cliente["id"]).version, 4)
        self.assertEqual(set(cliente), {"id", *registry.CAMPOS_CLIENTE})
        self.assertEqual(cliente["telefone"], "")
        self.assertEqual(registry.carregar_clientes(self.caminho), [cliente])
        estado = json.loads(self.caminho.read_text(encoding="utf-8"))
        self.assertEqual(estado["schema"], "vertia/clientes/1")
        self.assertEqual(estado["clientes"], [cliente])

    def test_atualizacao_preserva_uuid_e_os_outros_clientes(self):
        primeiro = self.criar("Pessoa A", documento="DOC-A")
        segundo = self.criar("Pessoa B", documento="DOC-B")
        atualizado = registry.salvar_cliente(self.caminho, {"nome": "Pessoa A revisada", "documento": "DOC-A2"}, primeiro["id"])
        self.assertEqual(atualizado["id"], primeiro["id"])
        self.assertEqual(registry.carregar_clientes(self.caminho), [atualizado, segundo])

    def test_nomes_duplicados_criam_pessoas_com_ids_diferentes(self):
        primeiro = self.criar()
        segundo = self.criar()
        self.assertNotEqual(primeiro["id"], segundo["id"])
        self.assertEqual(primeiro["nome"], segundo["nome"])
        self.assertEqual(len(registry.carregar_clientes(self.caminho)), 2)

    def test_uuid_invalido_ou_ausente_nao_cria_cliente_por_engano(self):
        self.criar()
        protegido = self.caminho.read_bytes()
        for identificador in ("nao-e-uuid", 42, "00000000-0000-4000-8000-000000000099"):
            with self.subTest(identificador=identificador):
                with self.assertRaises(ValueError):
                    registry.salvar_cliente(self.caminho, {"nome": "Pessoa revisada"}, identificador)
                self.assertEqual(self.caminho.read_bytes(), protegido)

    def test_json_corrompido_e_utf8_invalido_nao_sao_ignorados_nem_sobrescritos(self):
        for bruto in (b'{"schema":', b'\xff\xfe\x00corrompido'):
            with self.subTest(bruto=bruto):
                self.caminho.write_bytes(bruto)
                with self.assertRaises(ValueError):
                    registry.carregar_clientes(self.caminho)
                with self.assertRaises(ValueError):
                    self.criar()
                self.assertEqual(self.caminho.read_bytes(), bruto)

    def test_esquema_versao_tipos_chaves_duplicadas_e_ids_repetidos_sao_recusados(self):
        registro = self.registro()
        estado = {"schema": registry.SCHEMA, "clientes": [registro]}
        sem_campo = copy.deepcopy(estado)
        sem_campo["clientes"][0].pop("email")
        campo_de_imovel = copy.deepcopy(estado)
        campo_de_imovel["clientes"][0]["matricula"] = "DEMO"
        id_repetido = copy.deepcopy(estado)
        id_repetido["clientes"].append(dict(registro, id=registro["id"].upper()))
        invalidos = [[], {}, {"schema": "vertia/clientes/2", "clientes": []},
                     dict(estado, extra=True), dict(estado, clientes={}), sem_campo, campo_de_imovel, id_repetido,
                     dict(estado, clientes=[dict(registro, telefone=123)]),
                     dict(estado, clientes=[dict(registro, nome=" ")]),
                     dict(estado, clientes=[dict(registro, id=False)])]
        brutos = [json.dumps(item, ensure_ascii=False).encode("utf-8") for item in invalidos]
        brutos.extend([b'{"schema":"vertia/clientes/1","clientes":[],"clientes":[]}',
                       b'{"schema":"vertia/clientes/1","clientes":NaN}'])
        for indice, bruto in enumerate(brutos):
            with self.subTest(caso=indice):
                self.caminho.write_bytes(bruto)
                with self.assertRaises(ValueError):
                    self.criar()
                self.assertEqual(self.caminho.read_bytes(), bruto)

    def test_limites_de_texto_sao_respeitados_sem_truncar_valores(self):
        dados = {campo: "X" * limite for campo, limite in registry.LIMITES_CLIENTE.items()}
        cliente = registry.salvar_cliente(self.caminho, dados)
        self.assertEqual({c: cliente[c] for c in registry.CAMPOS_CLIENTE}, dados)
        protegido = self.caminho.read_bytes()
        for campo, limite in registry.LIMITES_CLIENTE.items():
            with self.subTest(campo=campo), self.assertRaises(ValueError):
                registry.salvar_cliente(self.caminho, dict(dados, **{campo: "X" * (limite + 1)}), cliente["id"])
            self.assertEqual(self.caminho.read_bytes(), protegido)

    def test_unicode_e_endereco_multilinha_sao_preservados(self):
        cliente = self.criar("  Associac\u0327a\u0303o de Exemplo  ", endereco="Rua demonstrativa\nLocalidade fictícia")
        self.assertEqual(cliente["nome"], "Associação de Exemplo")
        self.assertEqual(registry.carregar_clientes(self.caminho)[0]["endereco"], "Rua demonstrativa\nLocalidade fictícia")

    def test_campos_de_imovel_valores_nao_textuais_e_controles_nao_entram_no_cadastro(self):
        invalidos = [{}, {"nome": ""}, {"nome": "Pessoa", "matricula": "DEMO"},
                     {"nome": "Pessoa", "imovel": "DEMO"}, {"nome": "Pessoa", "id": str(uuid.uuid4())},
                     {"nome": None}, {"nome": True}, {"nome": "Pessoa", "documento": 0},
                     {"nome": "Pessoa\x00"}, {"nome": "Pessoa", "telefone": "linha\nindevida"}]
        for indice, dados in enumerate(invalidos):
            with self.subTest(caso=indice), self.assertRaises(ValueError):
                registry.salvar_cliente(self.caminho, dados)
            self.assertFalse(self.caminho.exists())

    def test_falha_no_replace_preserva_destino_e_remove_temporarios(self):
        for existente in (False, True):
            with self.subTest(existente=existente):
                if existente:
                    self.criar()
                protegido = self.caminho.read_bytes() if existente else None
                with patch.object(registry.os, "replace", side_effect=PermissionError("Falha de IO simulada")):
                    with self.assertRaises(PermissionError):
                        self.criar("Pessoa que não foi gravada")
                self.assertEqual(self.caminho.read_bytes() if self.caminho.exists() else None, protegido)
                self.assertEqual(list(self.raiz.glob(".vertia_clientes_*.tmp")), [])

    def test_falha_de_sincronizacao_do_disco_preserva_cadastro_anterior(self):
        self.criar()
        protegido = self.caminho.read_bytes()
        with patch.object(registry.os, "fsync", side_effect=OSError("Falha de disco simulada")):
            with self.assertRaises(OSError):
                self.criar("Pessoa que não foi gravada")
        self.assertEqual(self.caminho.read_bytes(), protegido)
        self.assertEqual(list(self.raiz.glob(".vertia_clientes_*.tmp")), [])

    def test_pasta_nova_e_criada_e_falha_de_caminho_nao_destroi_outro_arquivo(self):
        caminho = self.raiz / "nova" / "pasta" / "clientes.json"
        cliente = registry.salvar_cliente(caminho, {"nome": "Pessoa fictícia"})
        self.assertEqual(registry.carregar_clientes(caminho), [cliente])
        protegido = self.raiz / "arquivo"
        protegido.write_bytes(b"arquivo protegido")
        with self.assertRaises(OSError):
            registry.salvar_cliente(protegido / "clientes.json", {"nome": "Pessoa fictícia"})
        self.assertEqual(protegido.read_bytes(), b"arquivo protegido")

    def test_exclusao_usa_uuid_sem_remover_homonimo_e_ausente_nao_grava(self):
        primeiro, segundo = self.criar(), self.criar()
        self.assertTrue(registry.excluir_cliente(self.caminho, primeiro["id"]))
        self.assertEqual(registry.carregar_clientes(self.caminho), [segundo])
        protegido = self.caminho.read_bytes()
        self.assertFalse(registry.excluir_cliente(self.caminho, primeiro["id"]))
        self.assertEqual(self.caminho.read_bytes(), protegido)
        outro = self.raiz / "ausente.json"
        self.assertFalse(registry.excluir_cliente(outro, primeiro["id"]))
        self.assertFalse(outro.exists())

    def test_resultado_carregado_nao_compartilha_estado_mutavel_com_arquivo(self):
        cliente = self.criar()
        carregados = registry.carregar_clientes(self.caminho)
        carregados[0]["nome"] = "Alteração somente na memória"
        carregados.clear()
        self.assertEqual(registry.carregar_clientes(self.caminho), [cliente])


if __name__ == "__main__":
    unittest.main()
