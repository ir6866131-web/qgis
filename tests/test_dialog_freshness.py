"""Peças emitidas pelo diálogo devem corresponder à feição e ao SRC atuais."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree
from zipfile import ZipFile

from tests import test_workflows as fixtures
from tests import test_layout_outputs as layout_fixtures
from tests.test_geometry_logic import modulo_dialogo
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY,
    QgsProject, QgsVectorLayer,
)
from qgis.PyQt.QtWidgets import QPushButton


class DialogFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = fixtures.WorkflowTests()
        self.fixture.setUp()
        self.crs = self.fixture.crs
        for nome in ("critical", "warning", "information"):
            substituicao = patch.object(modulo_dialogo.QMessageBox, nome)
            substituicao.start()
            self.addCleanup(substituicao.stop)

    def tearDown(self):
        self.fixture.doCleanups()
        self.fixture.tearDown()
        self.project.clear()

    def retangulo(self, largura=10, leste=500000):
        pontos = [QgsPointXY(leste, 7400000), QgsPointXY(leste, 7400010),
                  QgsPointXY(leste + largura, 7400010), QgsPointXY(leste + largura, 7400000)]
        return QgsGeometry.fromPolygonXY([pontos + [pontos[0]]])

    def dialogo(self, duas_feicoes=False):
        camada = QgsVectorLayer("Polygon?crs=EPSG:31983", "Imóveis", "memory")
        geometrias = [self.retangulo()]
        if duas_feicoes:
            geometrias.append(self.retangulo(20, 501000))
        feicoes = []
        for geometria in geometrias:
            feicao = QgsFeature(camada.fields())
            feicao.setGeometry(geometria)
            feicoes.append(feicao)
        self.assertTrue(camada.dataProvider().addFeatures(feicoes)[0])
        camada.updateExtents()
        ids = [feicao.id() for feicao in camada.getFeatures()]
        camada.selectByIds([ids[0]])
        dialogo, iface = self.fixture.dialogo(camada)
        iface.openLayoutDesigner = MagicMock()
        dialogo.formato_folha.setCurrentIndex(dialogo.formato_folha.findData("A4"))
        dialogo.imovel.setText("Imóvel A")
        self.assertTrue(dialogo.calcular())
        return dialogo, camada, ids

    def alterar(self, camada, fid, geometria, modo):
        if modo == "buffer":
            if not camada.isEditable():
                self.assertTrue(camada.startEditing())
            self.assertTrue(camada.changeGeometry(fid, geometria))
        else:
            self.assertTrue(camada.dataProvider().changeGeometryValues({fid: geometria}))
        camada.updateExtents()

    def exportar(self, dialogo, tipo, caminho):
        with patch.object(modulo_dialogo.QFileDialog, "getSaveFileName", return_value=(str(caminho), "")):
            if tipo == "csv":
                dialogo.exportar_roteiro()
            elif tipo == "docx":
                dialogo.exportar_memorial()
            else:
                def salvar_json(janela):
                    botoes = [botao for botao in janela.findChildren(QPushButton)
                              if botao.text() == "Exportar JSON completo"]
                    self.assertEqual(len(botoes), 1)
                    botoes[0].click()
                    return modulo_dialogo.QDialog.DialogCode.Accepted

                with patch.object(modulo_dialogo.QDialog, "exec", new=salvar_json):
                    dialogo.conferir_relatorio_tecnico()

    def conferir_peca(self, caminho, tipo, geometria):
        self.assertTrue(caminho.is_file(), f"A exportação {tipo} não gerou o arquivo esperado.")
        if tipo == "csv":
            with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
                linhas = list(csv.DictReader(arquivo, delimiter=";"))
            leste_maximo = max(float(linha["Leste final (m)"].replace(".", "").replace(",", "."))
                               for linha in linhas)
            self.assertAlmostEqual(leste_maximo, geometria.boundingBox().xMaximum(), places=3)
        elif tipo == "docx":
            with ZipFile(caminho) as pacote:
                xml = ElementTree.fromstring(pacote.read("word/document.xml"))
            texto = "\n".join(no.text or "" for no in xml.iter(
                "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
            area = f"{geometria.area():.2f}".replace(".", ",")
            self.assertIn(f"Área planimétrica no SRC\n{area} m²", texto)
        else:
            relatorio = json.loads(caminho.read_text(encoding="utf-8"))
            self.assertAlmostEqual(relatorio["medidas"]["area_m2"], geometria.area())
            self.assertEqual(relatorio["geometria"]["sha256_wkb"], sha256(bytes(geometria.asWkb())).hexdigest())

    def conferir_exportacoes_apos_edicao(self, modo):
        dialogo, camada, ids = self.dialogo()
        with tempfile.TemporaryDirectory() as pasta:
            for largura, tipo in ((20, "csv"), (30, "docx"), (40, "json")):
                with self.subTest(modo=modo, exportacao=tipo):
                    geometria = self.retangulo(largura)
                    self.alterar(camada, ids[0], geometria, modo)
                    caminho = Path(pasta) / f"atual.{tipo}"
                    self.exportar(dialogo, tipo, caminho)
                    self.conferir_peca(caminho, tipo, geometria)
                    self.assertAlmostEqual(dialogo.dados["area_m2"], geometria.area())

    def test_csv_word_json_releem_edicao_no_buffer_da_camada(self):
        self.conferir_exportacoes_apos_edicao("buffer")

    def test_csv_word_json_detectam_edicao_direta_no_provider(self):
        # O provider não precisa emitir o sinal de edição do QgsVectorLayer.
        self.conferir_exportacoes_apos_edicao("provider")

    def test_src_de_origem_alterado_recalcula_antes_da_exportacao(self):
        dialogo, camada, ids = self.dialogo()
        anterior = dialogo.dados["fingerprint_geometria"]
        camada.setCrs(QgsCoordinateReferenceSystem("EPSG:31984"))
        esperado = modulo_dialogo.processar_poligonal(camada.getFeature(ids[0]), camada.crs(), self.crs)
        self.assertNotEqual(esperado["fingerprint_geometria"], anterior)
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "src_atual.json"
            self.exportar(dialogo, "json", caminho)
            relatorio = json.loads(caminho.read_text(encoding="utf-8"))
        self.assertEqual(relatorio["referencia_cartografica"]["src_origem"], "EPSG:31984")
        self.assertEqual(relatorio["geometria"]["sha256_wkb"], esperado["fingerprint_geometria"])

    def test_exportacoes_apos_edicao_mantem_fechamento_da_caderneta_somente_como_historico(self):
        camada, calculo = self.fixture.camada_caderneta()
        dialogo, _ = self.fixture.dialogo(camada)
        self.assertTrue(dialogo.calcular())
        self.assertIn("fechamento_caderneta", dialogo.dados)
        fid = next(camada.getFeatures()).id()
        self.alterar(camada, fid, self.retangulo(25), "provider")
        with tempfile.TemporaryDirectory() as pasta:
            csv_atual = Path(pasta) / "atual.csv"
            self.exportar(dialogo, "csv", csv_atual)
            self.assertNotIn("fechamento_caderneta", dialogo.dados)
            self.assertNotIn("calculo_caderneta", dialogo.dados)
            self.assertEqual(dialogo.dados["calculo_caderneta_historico"]["fingerprint_geometria"],
                             calculo["fingerprint_geometria"])
            with csv_atual.open(encoding="utf-8-sig", newline="") as arquivo:
                linhas = list(csv.DictReader(arquivo, delimiter=";"))
            self.assertEqual(len(linhas), 4)
            for linha in linhas:
                self.assertEqual(linha['Erro angular da caderneta (")'], "")
                self.assertEqual(linha["Erro linear da caderneta (m)"], "")
                self.assertEqual(linha["Precisão relativa da caderneta"], "")

            relatorio_atual = Path(pasta) / "atual.json"
            self.exportar(dialogo, "json", relatorio_atual)
            relatorio = json.loads(relatorio_atual.read_text(encoding="utf-8"))
            self.assertIsNone(relatorio["fechamento_observado_caderneta"])
            self.assertIsNone(relatorio["calculo_caderneta"])
            self.assertEqual(relatorio["historico_caderneta"]["observacoes"], calculo["observacoes"])
            self.assertAlmostEqual(relatorio["medidas"]["area_m2"], 250)

            memorial_atual = Path(pasta) / "atual.docx"
            self.exportar(dialogo, "docx", memorial_atual)
            with ZipFile(memorial_atual) as pacote:
                xml = ElementTree.fromstring(pacote.read("word/document.xml"))
            texto = "\n".join(no.text or "" for no in xml.iter(
                "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
            self.assertIn("250,00 m²", texto)
            self.assertNotIn("erro angular observado", texto)
            self.assertNotIn("erro linear observado", texto)

    def test_falha_na_atualizacao_limpa_cache_e_impede_exportar_resultado_anterior(self):
        dialogo, camada, ids = self.dialogo()
        invalida = QgsGeometry.fromWkt(
            "POLYGON ((500000 7400000,500010 7400010,500010 7400000,"
            "500000 7400010,500000 7400000))")
        self.alterar(camada, ids[0], invalida, "provider")
        self.assertFalse(dialogo.atualizar_planta())
        self.assertIsNone(dialogo.dados)
        self.assertEqual(dialogo.saida.toPlainText(), "")
        with tempfile.TemporaryDirectory() as pasta:
            for tipo in ("csv", "docx", "json"):
                with self.subTest(exportacao=tipo):
                    caminho = Path(pasta) / f"invalido.{tipo}"
                    self.exportar(dialogo, tipo, caminho)
                    self.assertFalse(caminho.exists())
                    self.assertIsNone(dialogo.dados)

    def criar_planta(self, dialogo):
        dialogo.criar_layout()
        self.assertIsNotNone(dialogo.layout_gerado)
        return dialogo.layout_gerado

    def snapshot_auxiliares(self):
        return {camada.id(): [(feicao.id(), bytes(feicao.geometry().asWkb()), feicao.attributes())
                             for feicao in camada.getFeatures()]
                for camada in self.project.mapLayers().values()
                if camada.customProperty("agrimensura/layout_temporario", "")}

    def test_atualizar_imovel_b_nao_altera_planta_do_imovel_a_com_mesmos_codigos(self):
        dialogo, camada, ids = self.dialogo(duas_feicoes=True)
        self.assertEqual([v["id"] for v in dialogo.dados["vertices"]],
                         ["V-01", "V-02", "V-03", "V-04"])
        planta_a = self.criar_planta(dialogo)
        mapa = planta_a.itemById("agrimensura_mapa_principal")
        extensao_antes = mapa.extent().toString(12)
        auxiliares_antes = self.snapshot_auxiliares()
        self.assertTrue(auxiliares_antes)
        camada.selectByIds([ids[1]])
        dialogo.imovel.setText("Imóvel B")
        dialogo.atualizar_planta()
        self.assertEqual(mapa.extent().toString(12), extensao_antes)
        self.assertEqual(self.snapshot_auxiliares(), auxiliares_antes)
        self.assertEqual(self.project.layoutManager().layoutByName(planta_a.name()), planta_a)

    def test_pdf_depois_da_troca_de_imovel_nao_exporta_layout_anterior(self):
        dialogo, camada, ids = self.dialogo(duas_feicoes=True)
        planta_a = self.criar_planta(dialogo)
        nome_a = planta_a.name()
        mapa_a = planta_a.itemById("agrimensura_mapa_principal")
        extensao_a = mapa_a.extent().toString(12)
        auxiliares_a = self.snapshot_auxiliares()
        self.assertTrue(auxiliares_a)
        camada.selectByIds([ids[1]])
        dialogo.imovel.setText("Imóvel B")
        with tempfile.TemporaryDirectory() as pasta, \
                patch.object(modulo_dialogo.QFileDialog, "getSaveFileName", return_value=(str(Path(pasta) / "b.pdf"), "")), \
                patch.object(layout_fixtures.modulo_layout, "exportar_pdf_alta_resolucao") as exportar:
            dialogo.exportar_pdf()
        exportar.assert_called_once()
        planta_b = exportar.call_args.args[0]
        self.assertIsNot(planta_b, planta_a,
                         "O PDF do serviço B recebeu a planta ainda vinculada ao imóvel A.")
        limite_b = layout_fixtures.modulo_layout._camada_vinculada_ao_layout(planta_b, "limite_planta")
        self.assertIsNotNone(limite_b)
        self.assertEqual(bytes(next(limite_b.getFeatures()).geometry().asWkb()),
                         bytes(camada.getFeature(ids[1]).geometry().asWkb()))
        self.assertIs(self.project.layoutManager().layoutByName(nome_a), planta_a)
        self.assertEqual(mapa_a.extent().toString(12), extensao_a)
        auxiliares_depois = self.snapshot_auxiliares()
        for camada_id, conteudo in auxiliares_a.items():
            self.assertIn(camada_id, auxiliares_depois)
            self.assertEqual(auxiliares_depois[camada_id], conteudo)

    def test_pdf_apos_edicao_geometrica_valida_exporta_limite_atualizado(self):
        dialogo, camada, ids = self.dialogo()
        self.criar_planta(dialogo)
        geometria = self.retangulo(25)
        self.alterar(camada, ids[0], geometria, "provider")
        geometrias_exportadas = []

        def capturar_layout(layout, caminho):
            limite = layout_fixtures.modulo_layout._camada_vinculada_ao_layout(layout, "limite_planta")
            self.assertIsNotNone(limite)
            geometrias_exportadas.append(bytes(next(limite.getFeatures()).geometry().asWkb()))

        with tempfile.TemporaryDirectory() as pasta, \
                patch.object(modulo_dialogo.QFileDialog, "getSaveFileName", return_value=(str(Path(pasta) / "atual.pdf"), "")), \
                patch.object(layout_fixtures.modulo_layout, "exportar_pdf_alta_resolucao", side_effect=capturar_layout) as exportar:
            dialogo.exportar_pdf()
        exportar.assert_called_once()
        self.assertEqual(geometrias_exportadas, [bytes(geometria.asWkb())],
                         "O PDF recebeu a geometria antiga do imóvel.")


if __name__ == "__main__":
    unittest.main()
