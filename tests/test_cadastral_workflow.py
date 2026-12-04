"""Cadastro, clientes e sugestões do QGIS integrados ao diálogo real."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests import test_workflows as fixtures
from tests.test_geometry_logic import modulo_dialogo as dialog
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt, QVariant
from qgis.PyQt.QtWidgets import QPushButton, QTableWidget


class CadastralWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = fixtures.WorkflowTests()
        self.fixture.setUp()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.catalogo = Path(self.temp.name) / "clientes.json"
        caminho = patch.object(dialog, "caminho_catalogo_clientes", return_value=self.catalogo)
        caminho.start()
        self.addCleanup(caminho.stop)
        for nome in ("warning", "information", "critical"):
            p = patch.object(dialog.QMessageBox, nome)
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.fixture.doCleanups()
        self.fixture.tearDown()
        self.project.clear()

    def criar(self, registros=None, selecionar=True, wkt=None):
        registros = registros or [{"nome_area": "Imóvel fictício", "registro_m": "12345"}]
        camada = QgsVectorLayer("Polygon?crs=EPSG:31983", "Cadastro de teste", "memory")
        nomes = sorted({k for registro in registros for k in registro})
        camada.dataProvider().addAttributes([QgsField(nome, QVariant.String) for nome in nomes])
        camada.updateFields()
        for i, atributos in enumerate(registros):
            origem = 500000 + i * 1000
            geometria = QgsGeometry.fromWkt(wkt or (
                f"POLYGON(({origem} 7400000,{origem} 7400030,{origem + 20} 7400030,"
                f"{origem + 20} 7400000,{origem} 7400000))"))
            feicao = QgsFeature(camada.fields())
            feicao.setGeometry(geometria)
            feicao.setAttributes([atributos.get(nome) for nome in nomes])
            self.assertTrue(camada.dataProvider().addFeatures([feicao])[0])
        camada.updateExtents()
        ids = [f.id() for f in camada.getFeatures()]
        if selecionar:
            camada.selectByIds([ids[0]])
        janela, iface = self.fixture.dialogo(camada)
        return janela, camada, ids, iface

    def test_cadastro_e_levantamento_estao_em_abas_distintas_e_resultado_continua_acessivel(self):
        janela, _, _, _ = self.criar()
        cadastro, levantamento = janela.abas.widget(0), janela.abas.widget(1)
        for campo in (janela.imovel, janela.proprietario, janela.cpf, janela.matricula, janela.telefone):
            self.assertTrue(cadastro.isAncestorOf(campo))
            self.assertFalse(levantamento.isAncestorOf(campo))
        for campo in (janela.src_calculo, janela.responsavel, janela.art_rrt, janela.codigo_credenciado):
            self.assertTrue(levantamento.isAncestorOf(campo))
        self.assertTrue(janela.calcular())
        self.assertIs(janela.abas.currentWidget(), janela.aba_resultados)
        self.assertIn("0 divergências", janela.resumo_validacao.text())

    def test_atributos_sigef_disponiveis_preenchem_novo_servico_sem_inventar_dados(self):
        janela, _, _, _ = self.criar([{"nome_area": "Fazenda fictícia", "registro_m": "0078",
            "codigo_imo": "1234567890123", "rt": "AB12", "art": "ART-TESTE", "municipio_": "1234567",
            "data_aprov": "2024-10-01", "parcela_co": "CODIGO-DE-PARCELA"}])
        self.assertEqual(janela.imovel.text(), "Fazenda fictícia")
        self.assertEqual(janela.matricula.text(), "0078")
        self.assertEqual(janela.codigo_sncr.text(), "1234567890123")
        self.assertEqual(janela.codigo_credenciado.text(), "AB12")
        self.assertEqual(janela.art_rrt.text(), "ART-TESTE")
        self.assertEqual(janela.municipio.text(), "")
        self.assertEqual(janela.data_referencia.text(), "")
        self.assertEqual(janela.proprietario.text(), "")
        self.assertEqual(janela._origens_cadastro["imovel"]["atributos"], ["nome_area"])

    def test_rascunho_antes_da_selecao_preenche_somente_vazios_ao_escolher_feicao(self):
        janela, camada, ids, _ = self.criar([{"nome_area": "Área A", "registro_m": "A"},
                                           {"nome_area": "Área B", "registro_m": "B"}], selecionar=False)
        janela.proprietario.setText("Pessoa informada no rascunho")
        camada.selectByIds([ids[0]])
        self.assertEqual(janela.imovel.text(), "Área A")
        self.assertEqual(janela.proprietario.text(), "Pessoa informada no rascunho")
        camada.selectByIds([ids[1]])
        self.assertEqual(janela.imovel.text(), "Área B")
        self.assertEqual(janela.proprietario.text(), "")

    def test_atributos_em_conflito_nao_sobrescrevem_e_informam_o_campo(self):
        janela, _, _, _ = self.criar([{"nome_area": "Área A", "proprietario": "Pessoa A", "titular": "Pessoa B"}])
        self.assertEqual(janela.proprietario.text(), "")
        self.assertIn("conflitantes", janela.status_atributos.text())

    def test_cadastro_manual_e_origem_persistem_sem_reimportar_ao_reabrir(self):
        janela, camada, ids, _ = self.criar()
        janela.imovel.setText("Nome revisado manualmente")
        janela.telefone.setText("Telefone fictício")
        self.assertNotIn("imovel", janela._origens_cadastro)
        janela.close()
        camada.dataProvider().changeAttributeValues({ids[0]: {camada.fields().indexFromName("nome_area"): "Outro valor da camada"}})
        reaberta, _ = self.fixture.dialogo(camada)
        self.assertEqual(reaberta.imovel.text(), "Nome revisado manualmente")
        self.assertEqual(reaberta.telefone.text(), "Telefone fictício")
        self.assertEqual(reaberta._origens_cadastro["matricula"]["atributos"], ["registro_m"])

    def test_previa_de_atributos_marca_apenas_vazios_e_cancelar_preserva_formulario(self):
        janela, _, _, _ = self.criar()
        janela.imovel.setText("Valor manual")
        janela.matricula.clear()

        def conferir(dialogo):
            tabela = dialogo.findChildren(QTableWidget)[0]
            self.assertEqual(tabela.item(0, 0).checkState(), Qt.CheckState.Unchecked)
            self.assertEqual(tabela.item(1, 0).checkState(), Qt.CheckState.Checked)
            return dialog.QDialog.DialogCode.Accepted

        with patch.object(dialog.QDialog, "exec", new=conferir):
            escolhidos = janela._revisar_preenchimento({"imovel": "Sugerido", "matricula": "98"})
        self.assertEqual(escolhidos, {"matricula": "98"})
        antes = janela._identificacao()
        with patch.object(janela, "_revisar_preenchimento", return_value=None):
            self.assertFalse(janela.preencher_atributos())
        self.assertEqual(janela._identificacao(), antes)

    def test_cliente_salvo_reutiliza_pessoa_sem_misturar_imoveis(self):
        janela, camada, ids, _ = self.criar([{"nome_area": "Área A", "registro_m": "A"},
                                           {"nome_area": "Área B", "registro_m": "B"}])
        janela.proprietario.setText("Pessoa fictícia")
        janela.cpf.setText("000.000.000-00")
        janela.telefone.setText("(00) 00000-0000")
        self.assertTrue(janela.salvar_cliente())
        cliente_id = janela._cliente_id
        cadastro = json.loads(self.catalogo.read_text(encoding="utf-8"))["clientes"][0]
        self.assertNotIn("imovel", cadastro)
        self.assertNotIn("matricula", cadastro)
        camada.selectByIds([ids[1]])
        self.assertIsNone(janela._cliente_id)
        janela.lista_clientes.setCurrentIndex(janela.lista_clientes.findData(cliente_id))
        dados = {"proprietario": "Pessoa fictícia", "cpf": "000.000.000-00", "telefone": "(00) 00000-0000", "email": "", "endereco": ""}
        with patch.object(janela, "_revisar_preenchimento", return_value=dados):
            self.assertTrue(janela.carregar_cliente())
        self.assertEqual(janela.imovel.text(), "Área B")
        self.assertEqual(janela.matricula.text(), "B")
        self.assertEqual(janela.proprietario.text(), "Pessoa fictícia")
        self.assertEqual(janela._cliente_id, cliente_id)

    def test_catalogo_corrompido_e_preservado_ao_tentar_salvar(self):
        janela, _, _, _ = self.criar()
        self.catalogo.write_text("conteúdo inválido", encoding="utf-8")
        janela.proprietario.setText("Pessoa fictícia")
        self.assertFalse(janela.salvar_cliente())
        self.assertEqual(self.catalogo.read_text(encoding="utf-8"), "conteúdo inválido")

    def test_utm_e_sugerido_sem_mudar_escolha_manual_e_aplicado_somente_no_calculo(self):
        janela, camada, ids, _ = self.criar()
        geometria = bytes(camada.getFeature(ids[0]).geometry().asWkb())
        origem = camada.crs().toWkt()
        janela.src_calculo.setCrs(QgsCoordinateReferenceSystem("EPSG:31982"))
        janela._atualizar_sugestao_utm()
        self.assertEqual(janela.src_calculo.crs().authid(), "EPSG:31982")
        self.assertIn("23S", janela.status_utm.text())
        self.assertTrue(janela.usar_utm_detectado())
        self.assertEqual(janela.src_calculo.crs().authid(), "EPSG:31983")
        self.assertEqual(camada.crs().toWkt(), origem)
        self.assertEqual(bytes(camada.getFeature(ids[0]).geometry().asWkb()), geometria)

    def test_geometria_invalida_emite_aviso_e_nao_e_reparada_automaticamente(self):
        wkt = "POLYGON((500000 7400000,500020 7400020,500000 7400020,500020 7400000,500000 7400000))"
        janela, camada, ids, _ = self.criar(wkt=wkt)
        original = bytes(camada.getFeature(ids[0]).geometry().asWkb())
        achados = janela.conferir_geometria()
        self.assertTrue(any(item["bloqueante"] for item in achados))
        self.assertFalse(janela.calcular())
        self.assertIsNone(janela.dados)
        self.assertEqual(bytes(camada.getFeature(ids[0]).geometry().asWkb()), original)

    def test_relatorio_html_e_exportado_pelo_dialogo_com_texto_escapado(self):
        janela, _, _, _ = self.criar()
        janela.proprietario.setText("Cliente <fictício> & exemplo")
        self.assertTrue(janela.calcular())
        caminho = Path(self.temp.name) / "validacao.html"

        def exportar(dialogo):
            botoes = [b for b in dialogo.findChildren(QPushButton) if b.text() == "Exportar relatório HTML"]
            self.assertEqual(len(botoes), 1)
            botoes[0].click()
            return dialog.QDialog.DialogCode.Accepted

        with patch.object(dialog.QFileDialog, "getSaveFileName", return_value=(str(caminho), "")), \
                patch.object(dialog.QDialog, "exec", new=exportar):
            janela.conferir_relatorio_tecnico()
        conteudo = caminho.read_text(encoding="utf-8")
        self.assertIn("&lt;fictício&gt;", conteudo)
        self.assertNotIn("Cliente <fictício>", conteudo)


if __name__ == "__main__":
    unittest.main()
