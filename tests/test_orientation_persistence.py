"""Orientação escolhida por imóvel e recuperada dos arquivos do serviço."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests import test_workflows as fixtures
from tests import test_subdivision_delivery as subdivision_fixtures
from tests.test_geometry_logic import modulo_dialogo
from tests.test_service_store import store
from qgis.core import QgsFeature, QgsProject, QgsVectorFileWriter, QgsVectorLayer


class OrientationPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = fixtures.WorkflowTests()
        self.fixture.setUp()
        for nome in ("critical", "warning", "information"):
            substituicao = patch.object(modulo_dialogo.QMessageBox, nome)
            substituicao.start()
            self.addCleanup(substituicao.stop)

    def tearDown(self):
        self.fixture.doCleanups()
        self.fixture.tearDown()
        self.project.clear()

    def dialogo(self, duas_feicoes=False):
        camada, _ = self.fixture.camada_caderneta()
        if duas_feicoes:
            self.assertTrue(camada.dataProvider().addFeatures([QgsFeature(next(camada.getFeatures()))])[0])
        ids = [f.id() for f in camada.getFeatures()]
        camada.selectByIds([ids[0]])
        dialogo, iface = self.fixture.dialogo(camada)
        self.assertTrue(dialogo.calcular())
        return dialogo, iface, camada, ids

    def escolher(self, combo, valor):
        indice = combo.findData(valor)
        self.assertGreaterEqual(indice, 0)
        combo.setCurrentIndex(indice)

    def reabrir(self, dialogo, iface):
        dialogo.close()
        novo = modulo_dialogo.AgrimensuraDialog(iface)
        self.fixture.addCleanup(novo.close)
        return novo

    def preparar_parcelas(self, formato="A4", orientacao=None):
        caso = subdivision_fixtures.SubdivisionDeliveryTests()
        caso.setUp()
        self.addCleanup(caso.tearDown)
        _, _, _, preparadas = caso.criar_conjunto()
        argumentos = {"formato_folha": formato}
        if orientacao is not None:
            argumentos["orientacao_folha"] = orientacao
        return subdivision_fixtures.delivery.registrar_parcelas(preparadas, self.project, **argumentos)

    def gravar_e_reabrir_geopackage(self, camada, caminho):
        opcoes = QgsVectorFileWriter.SaveVectorOptions()
        opcoes.driverName, opcoes.layerName = "GPKG", "parcelas"
        erro = QgsVectorFileWriter.writeAsVectorFormatV2(
            camada, str(caminho), self.project.transformContext(), opcoes)
        self.assertEqual(erro[0], QgsVectorFileWriter.NoError, str(erro))
        reaberta = QgsVectorLayer(f"{caminho}|layername=parcelas", "Parcelas reabertas", "ogr")
        self.assertTrue(reaberta.isValid())
        self.assertEqual(reaberta.featureCount(), camada.featureCount())
        self.assertFalse(reaberta.customProperty(subdivision_fixtures.delivery.CHAVE_OPERACAO, ""))
        return reaberta

    def test_servico_novo_inicia_automatico_e_reabre_retrato_sem_alterar_calculo(self):
        dialogo, iface, _, _ = self.dialogo()
        self.assertEqual(dialogo.orientacao_folha.currentData(), "Automática")
        self.assertFalse(any("Paisagem" in dialogo.formato_folha.itemText(i)
                             for i in range(dialogo.formato_folha.count())))
        fingerprint = dialogo.dados["fingerprint_geometria"]
        self.escolher(dialogo.formato_folha, "A4")
        self.escolher(dialogo.orientacao_folha, "Retrato")
        estado = store.ler_estado(self.project)
        opcoes = estado["servicos"][estado["ativo"]]["opcoes"]
        self.assertEqual(opcoes["orientacao_folha"], "Retrato")
        self.assertEqual(opcoes["formato_folha"], "A4")
        self.assertEqual(dialogo.dados["fingerprint_geometria"], fingerprint)
        novo = self.reabrir(dialogo, iface)
        self.assertEqual(novo.orientacao_folha.currentData(), "Retrato")
        self.assertEqual(novo.formato_folha.currentData(), "A4")
        self.assertTrue(novo.calcular())
        self.assertEqual(novo.dados["fingerprint_geometria"], fingerprint)

    def test_orientacao_e_tamanho_automaticos_persistem_como_escolhas_independentes(self):
        dialogo, iface, _, _ = self.dialogo()
        self.escolher(dialogo.formato_folha, "Automática")
        self.escolher(dialogo.orientacao_folha, "Retrato")
        self.assertEqual(dialogo.formato_folha.currentData(), "Automática")
        self.escolher(dialogo.orientacao_folha, "Automática")
        novo = self.reabrir(dialogo, iface)
        self.assertEqual(novo.formato_folha.currentData(), "Automática")
        self.assertEqual(novo.orientacao_folha.currentData(), "Automática")

    def test_servico_legado_sem_campo_de_orientacao_reabre_em_paisagem(self):
        dialogo, iface, _, _ = self.dialogo()
        self.escolher(dialogo.formato_folha, "A4")
        dialogo.close()
        estado = store.ler_estado(self.project)
        chave = estado["ativo"]
        estado["servicos"][chave]["opcoes"].pop("orientacao_folha")
        store.gravar_estado(self.project, estado)
        novo = modulo_dialogo.AgrimensuraDialog(iface)
        self.fixture.addCleanup(novo.close)
        self.assertEqual(novo.orientacao_folha.currentData(), "Paisagem")
        self.assertEqual(novo.formato_folha.currentData(), "A4")
        self.assertEqual(store.ler_estado(self.project)["servicos"][chave]["opcoes"]["orientacao_folha"], "Paisagem")

    def test_trocar_imovel_nao_mistura_orientacoes_e_reabre_ultimo_automatico(self):
        dialogo, iface, camada, ids = self.dialogo(duas_feicoes=True)
        self.escolher(dialogo.orientacao_folha, "Retrato")
        camada.selectByIds([ids[1]])
        self.assertEqual(dialogo.orientacao_folha.currentData(), "Automática")
        self.escolher(dialogo.orientacao_folha, "Paisagem")
        camada.selectByIds([ids[0]])
        self.assertEqual(dialogo.orientacao_folha.currentData(), "Retrato")
        camada.selectByIds([ids[1]])
        self.assertEqual(dialogo.orientacao_folha.currentData(), "Paisagem")
        self.escolher(dialogo.orientacao_folha, "Automática")
        novo = self.reabrir(dialogo, iface)
        self.assertEqual(novo.orientacao_folha.currentData(), "Automática")
        camada.selectByIds([ids[0]])
        self.assertEqual(novo.orientacao_folha.currentData(), "Retrato")

    def test_projeto_em_disco_preserva_preferencia_retrato_e_tamanho(self):
        dialogo, iface, _, _ = self.dialogo()
        self.escolher(dialogo.orientacao_folha, "Retrato")
        self.escolher(dialogo.formato_folha, "A4")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "servico.qgz"
            with patch.object(modulo_dialogo.QFileDialog, "getSaveFileName", return_value=(str(caminho), "")):
                self.assertTrue(dialogo.salvar_servico())
            dialogo.close()
            self.project.clear()
            self.assertTrue(self.project.read(str(caminho)))
            novo = modulo_dialogo.AgrimensuraDialog(iface)
            self.fixture.addCleanup(novo.close)
            self.assertEqual(novo.orientacao_folha.currentData(), "Retrato")
            self.assertEqual(novo.formato_folha.currentData(), "A4")
            self.assertTrue(novo.calcular())
            self.assertAlmostEqual(novo.dados["area_m2"], 100.0)

    def test_parcelas_guardam_preferencia_no_servico_e_no_geopackage_autossuficiente(self):
        for orientacao, formato in ((None, "A4"), ("Retrato", "A3"), ("Paisagem", "A4")):
            with self.subTest(orientacao=orientacao or "padrão Automática"):
                camada = self.preparar_parcelas(formato, orientacao)
                esperado = orientacao or "Automática"
                servicos = [s for s in store.ler_estado(self.project)["servicos"].values()
                            if s["camada_id"] == camada.id()]
                self.assertEqual(len(servicos), camada.featureCount())
                self.assertTrue(all(s["opcoes"]["orientacao_folha"] == esperado
                                    and s["opcoes"]["formato_folha"] == formato for s in servicos))
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
                    reaberta = self.gravar_e_reabrir_geopackage(camada, Path(pasta) / "parcelas.gpkg")
                    for feicao in reaberta.getFeatures():
                        registro = subdivision_fixtures.delivery.registro_da_parcela(reaberta, feicao)
                        self.assertIsNotNone(registro)
                        self.assertEqual(registro["opcoes"]["orientacao_folha"], esperado)
                        self.assertEqual(registro["opcoes"]["formato_folha"], formato)

    def test_geopackage_legado_sem_orientacao_recupera_paisagem(self):
        camada = self.preparar_parcelas("A4", "Retrato")
        indice = camada.fields().indexFromName(subdivision_fixtures.delivery.CAMPO_META)
        alteracoes = {}
        for feicao in camada.getFeatures():
            meta = json.loads(feicao[subdivision_fixtures.delivery.CAMPO_META])
            meta.pop("orientacao_folha")
            meta.pop("formato_folha")
            alteracoes[feicao.id()] = {indice: json.dumps(meta, ensure_ascii=False, allow_nan=False)}
        self.assertTrue(camada.dataProvider().changeAttributeValues(alteracoes))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            reaberta = self.gravar_e_reabrir_geopackage(camada, Path(pasta) / "legado.gpkg")
            for feicao in reaberta.getFeatures():
                registro = subdivision_fixtures.delivery.registro_da_parcela(reaberta, feicao)
                self.assertIsNotNone(registro)
                self.assertEqual(registro["opcoes"]["orientacao_folha"], "Paisagem")
                self.assertEqual(registro["opcoes"]["formato_folha"], "A3")

    def test_entrega_grava_preferencia_solicitada_sem_reutilizar_orientacao_da_origem(self):
        camada = self.preparar_parcelas("A3", "Paisagem")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            resultado = subdivision_fixtures.delivery.exportar_pecas_parcelas(camada, pasta,
                formato_folha="A4", projeto=self.project, orientacao_folha="Retrato")
            destino = Path(resultado["pasta"])
            relatorio = json.loads((destino / "relatorio_desmembramento.json").read_text(encoding="utf-8"))
            self.assertEqual(len(relatorio["parcelas"]), 2)
            for parcela in relatorio["parcelas"]:
                self.assertEqual(parcela["metadados"]["orientacao_folha"], "Retrato")
                self.assertEqual(parcela["metadados"]["formato_folha"], "A4")
            reaberta = QgsVectorLayer(f"{destino / 'parcelas.gpkg'}|layername=parcelas", "Entrega", "ogr")
            self.assertTrue(reaberta.isValid())
            for feicao in reaberta.getFeatures():
                registro = subdivision_fixtures.delivery.registro_da_parcela(reaberta, feicao)
                self.assertIsNotNone(registro)
                self.assertEqual(registro["opcoes"]["orientacao_folha"], "Retrato")
                self.assertEqual(registro["opcoes"]["formato_folha"], "A4")
            self.assertEqual(len(list(destino.glob("*.pdf"))), 2)


if __name__ == "__main__":
    unittest.main()
