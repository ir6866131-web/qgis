"""Cancelamento, rastreabilidade e integridade de serviços nas saídas do diálogo."""
import copy
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests import test_workflows as fixtures
from tests import test_subdivision_delivery as subdivision_fixtures
from tests.test_geometry_logic import modulo_dialogo
from tests.test_service_store import layouts, store
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject
from qgis.PyQt.QtWidgets import QTableWidget


class ServiceResilienceTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = fixtures.WorkflowTests()
        self.fixture.setUp()
        self.avisos = {}
        for nome in ("critical", "warning", "information"):
            substituicao = patch.object(modulo_dialogo.QMessageBox, nome)
            self.avisos[nome] = substituicao.start()
            self.addCleanup(substituicao.stop)

    def tearDown(self):
        self.fixture.doCleanups()
        self.fixture.tearDown()
        self.project.clear()

    def dialogo_caderneta(self, duas_feicoes=False):
        camada, calculo = self.fixture.camada_caderneta()
        if duas_feicoes:
            copia = QgsFeature(next(camada.getFeatures()))
            geometria = QgsGeometry(copia.geometry())
            self.assertEqual(geometria.translate(100, 0), 0)
            copia.setGeometry(geometria)
            self.assertTrue(camada.dataProvider().addFeatures([copia])[0])
        ids = [f.id() for f in camada.getFeatures()]
        camada.selectByIds([ids[0]])
        dialogo, _ = self.fixture.dialogo(camada)
        dialogo.imovel.setText("Imóvel resiliente")
        self.assertTrue(dialogo.calcular())
        return dialogo, camada, calculo, ids

    def planta(self, dialogo):
        layout = layouts.gerar_layout(dialogo.dados, dialogo._identificacao(),
            nome="Planta de teste de resiliência", formato_folha="A4")
        dialogo.layout_gerado = layout
        dialogo.layout_para_pdf = layout
        dialogo.formato_layout_pdf = "A4"
        dialogo._registrar_calculo_layout(layout)
        return layout

    def feicoes(self, camada):
        return [(f.id(), bytes(f.geometry().asWkb()), f.attributes())
                for f in camada.getFeatures()]

    def auxiliares(self):
        return {c.id(): self.feicoes(c) for c in self.project.mapLayers().values()
                if c.customProperty("agrimensura/layout_temporario", "")}

    def exportar_csv(self, dialogo, caminho):
        with patch.object(modulo_dialogo.QFileDialog, "getSaveFileName",
                          return_value=(str(caminho), "")):
            dialogo.exportar_roteiro()

    def test_cancelar_selecao_das_saidas_e_salvamento_preserva_servico_e_arquivos(self):
        dialogo, camada, _, _ = self.dialogo_caderneta()
        layout = self.planta(dialogo)
        dialogo._guardar_servico()
        estado = store.ler_estado(self.project)
        geometria = self.feicoes(camada)
        auxiliares = self.auxiliares()
        with tempfile.TemporaryDirectory() as pasta:
            protegido = Path(pasta) / "entrega_anterior.pdf"
            protegido.write_bytes(b"documento anterior preservado")
            for nome in ("exportar_memorial", "exportar_roteiro", "exportar_pdf", "salvar_servico"):
                with self.subTest(acao=nome), patch.object(
                        modulo_dialogo.QFileDialog, "getSaveFileName", return_value=("", "")):
                    resultado = getattr(dialogo, nome)()
                    if nome == "salvar_servico":
                        self.assertFalse(resultado)
                self.assertEqual(protegido.read_bytes(), b"documento anterior preservado")
                self.assertEqual(list(Path(pasta).iterdir()), [protegido])
                self.assertEqual(store.ler_estado(self.project), estado)
                self.assertEqual(self.feicoes(camada), geometria)
                self.assertEqual(self.auxiliares(), auxiliares)
                self.assertIs(dialogo.layout_para_pdf, layout)
                self.assertEqual(camada.providerType(), "memory")

    def test_cancelar_edicao_dos_confrontantes_descarta_preenchimento_da_janela(self):
        dialogo, _, _, _ = self.dialogo_caderneta()
        for indice, segmento in enumerate(dialogo.dados["segmentos"]):
            segmento.update(tipo_limite="Cerca", confrontante=f"Vizinho {indice}")
        dialogo._guardar_servico()
        segmentos = copy.deepcopy(dialogo.dados["segmentos"])
        estado = store.ler_estado(self.project)

        def cancelar(janela):
            tabela = janela.findChild(QTableWidget)
            self.assertIsNotNone(tabela)
            tabela.item(0, 3).setText("Muro que não deve ser salvo")
            tabela.item(0, 4).setText("Confrontante que não deve ser salvo")
            return modulo_dialogo.QDialog.DialogCode.Rejected

        with patch.object(modulo_dialogo.QDialog, "exec", new=cancelar):
            dialogo.editar_limites_confrontantes()
        self.assertEqual(dialogo.dados["segmentos"], segmentos)
        self.assertEqual(store.ler_estado(self.project), estado)

    def test_mudar_src_destino_bloqueia_pdf_antigo_sem_modificar_planta(self):
        dialogo, camada, _, _ = self.dialogo_caderneta()
        layout = self.planta(dialogo)
        auxiliares = self.auxiliares()
        origem_wkt = camada.crs().toWkt()
        destino = QgsCoordinateReferenceSystem("EPSG:31984")
        self.assertNotEqual(destino, camada.crs())
        dialogo.src_calculo.setCrs(destino)
        with tempfile.TemporaryDirectory() as pasta:
            protegido = Path(pasta) / "planta.pdf"
            protegido.write_bytes(b"PDF anterior protegido")
            with patch.object(modulo_dialogo.QFileDialog, "getSaveFileName",
                              return_value=(str(protegido), "")) as escolher:
                dialogo.exportar_pdf()
            escolher.assert_not_called()
            self.assertEqual(protegido.read_bytes(), b"PDF anterior protegido")
        self.assertEqual(dialogo.dados["crs"], destino)
        self.assertEqual(layout.customProperty("agrimensura/crs_calculo_wkt"), origem_wkt)
        self.assertEqual(self.auxiliares(), auxiliares)
        self.avisos["warning"].assert_called()
        self.assertIs(dialogo.layout_para_pdf, layout)

    def test_caderneta_alterada_no_provider_revalida_memoria_sem_editar_geometria(self):
        dialogo, camada, calculo, ids = self.dialogo_caderneta()
        anterior = dialogo.dados
        geometria = bytes(camada.getFeature(ids[0]).geometry().asWkb())
        revisado = copy.deepcopy(calculo)
        revisado["arquivo_origem"] = "levantamento_revisado.csv"
        indice = camada.fields().indexFromName("agrimensura_caderneta")
        self.assertTrue(camada.dataProvider().changeAttributeValues({ids[0]: {
            indice: json.dumps(revisado, ensure_ascii=False, allow_nan=False)}}))
        self.assertIs(dialogo.dados, anterior, "O caso precisa exercitar a alteração sem invalidação por sinal.")
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "revisado.csv"
            self.exportar_csv(dialogo, caminho)
            self.assertTrue(caminho.is_file())
        self.assertIsNot(dialogo.dados, anterior)
        self.assertEqual(dialogo.dados["calculo_caderneta"]["arquivo_origem"], "levantamento_revisado.csv")
        self.assertEqual(bytes(camada.getFeature(ids[0]).geometry().asWkb()), geometria)
        anterior = dialogo.dados
        self.assertTrue(camada.dataProvider().changeAttributeValues({ids[0]: {indice: '{"resumo":'}}))
        self.assertIs(dialogo.dados, anterior)
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "sem_fechamento.csv"
            self.exportar_csv(dialogo, caminho)
            with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
                linhas = list(csv.DictReader(arquivo, delimiter=";"))
        self.assertNotIn("fechamento_caderneta", dialogo.dados)
        self.assertNotIn("calculo_caderneta", dialogo.dados)
        self.assertTrue(any("caderneta inválidos" in aviso for aviso in dialogo.dados["avisos_tecnicos"]))
        self.assertTrue(linhas)
        self.assertTrue(all(linha["Erro linear da caderneta (m)"] == "" for linha in linhas))

    def test_metadado_de_parcela_alterado_no_provider_torna_registro_historico(self):
        parcelas_fixture = subdivision_fixtures.SubdivisionDeliveryTests()
        parcelas_fixture.setUp()
        self.addCleanup(parcelas_fixture.tearDown)
        _, _, _, _, camada = parcelas_fixture.registrar()
        dialogo, _ = self.fixture.dialogo(camada)
        self.assertTrue(dialogo.calcular())
        self.assertIn("desmembramento", dialogo.dados)
        anterior = dialogo.dados
        fid = anterior["feicao_origem_id"]
        feicao = camada.getFeature(fid)
        geometria = bytes(feicao.geometry().asWkb())
        meta = json.loads(feicao["vertia_desmembramento"])
        meta["fingerprint_parcela"] = "0" * 64
        indice = camada.fields().indexFromName("vertia_desmembramento")
        self.assertTrue(camada.dataProvider().changeAttributeValues({fid: {
            indice: json.dumps(meta, ensure_ascii=False, allow_nan=False)}}))
        self.assertIs(dialogo.dados, anterior)
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "parcela.csv"
            self.exportar_csv(dialogo, caminho)
            self.assertTrue(caminho.is_file())
        self.assertIsNot(dialogo.dados, anterior)
        self.assertNotIn("desmembramento", dialogo.dados)
        self.assertEqual(dialogo.dados["desmembramento_historico"]["fingerprint_parcela"], "0" * 64)
        self.assertEqual(bytes(camada.getFeature(fid).geometry().asWkb()), geometria)

    def test_falha_io_na_exportacao_preserva_outro_servico_e_permite_nova_tentativa(self):
        dialogo, camada, _, ids = self.dialogo_caderneta(duas_feicoes=True)
        camada.selectByIds([ids[1]])
        dialogo.imovel.setText("Segundo imóvel protegido")
        self.assertTrue(dialogo.calcular())
        dialogo.dados["segmentos"][0].update(tipo_limite="Estrada", confrontante="Vizinho do segundo")
        dialogo._guardar_servico()
        chave_segundo = store.chave_servico(camada.id(), ids[1])
        segundo = copy.deepcopy(store.ler_estado(self.project)["servicos"][chave_segundo])
        camada.selectByIds([ids[0]])
        self.assertTrue(dialogo.calcular())
        estado = store.ler_estado(self.project)
        feicoes = self.feicoes(camada)
        with tempfile.TemporaryDirectory() as pasta:
            protegido = Path(pasta) / "roteiro.csv"
            protegido.write_bytes(b"roteiro anterior protegido")
            with patch.object(modulo_dialogo, "exportar_roteiro_csv", side_effect=PermissionError("arquivo bloqueado")):
                self.exportar_csv(dialogo, protegido)
            self.avisos["critical"].assert_called_once()
            self.assertEqual(protegido.read_bytes(), b"roteiro anterior protegido")
            self.assertEqual(store.ler_estado(self.project), estado)
            self.assertEqual(self.feicoes(camada), feicoes)
            atual = Path(pasta) / "nova_tentativa.csv"
            self.exportar_csv(dialogo, atual)
            with atual.open(encoding="utf-8-sig", newline="") as arquivo:
                self.assertEqual(len(list(csv.DictReader(arquivo, delimiter=";"))), 4)
        self.assertEqual(store.ler_estado(self.project)["servicos"][chave_segundo], segundo)

    def test_salvar_duas_vezes_mantem_origem_das_plantas_e_nao_duplica_geopackage(self):
        dialogo, camada, _, ids = self.dialogo_caderneta(duas_feicoes=True)
        self.assertTrue(camada.dataProvider().deleteFeatures([ids[0]]))
        camada.selectByIds([ids[1]])
        self.assertTrue(dialogo.calcular())
        layout = self.planta(dialogo)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "servico.qgz"
            with patch.object(modulo_dialogo.QFileDialog, "getSaveFileName", return_value=(str(caminho), "")):
                self.assertTrue(dialogo.salvar_servico())
            fid = dialogo.dados["feicao_origem_id"]
            self.assertNotEqual(fid, ids[1])
            self.assertEqual(layout.customProperty("agrimensura/feicao_origem_id"), fid)
            estado = store.ler_estado(self.project)
            fontes = {c.id(): c.source() for c in self.project.mapLayers().values()}
            auxiliares = self.auxiliares()
            arquivos = sorted(p.relative_to(pasta).as_posix() for p in Path(pasta).rglob("*.gpkg"))
            self.assertEqual(len(arquivos), 1)
            with patch.object(modulo_dialogo.QFileDialog, "getSaveFileName", return_value=(str(caminho), "")):
                self.assertTrue(dialogo.salvar_servico())
            self.assertEqual(store.ler_estado(self.project), estado)
            self.assertEqual({c.id(): c.source() for c in self.project.mapLayers().values()}, fontes)
            self.assertEqual(self.auxiliares(), auxiliares)
            self.assertEqual(sorted(p.relative_to(pasta).as_posix() for p in Path(pasta).rglob("*.gpkg")), arquivos)
            self.assertEqual(layout.customProperty("agrimensura/feicao_origem_id"), fid)
            self.assertEqual(dialogo._contexto_servico, (camada.id(), fid))
            self.assertTrue(dialogo.atualizar_planta())
            self.assertTrue(camada.getFeature(fid).isValid())


if __name__ == "__main__":
    unittest.main()
