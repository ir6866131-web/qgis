"""Auditoria integrada de memorial, roteiro, relatório e planta após alterações.

O PDF real do diálogo usa glifos em contornos. O SVG nativo da mesma planta
permite conferir o texto efetivamente renderizado sem OCR nem alterar o PDF.
"""
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

from tests import test_workflows as fixtures
from tests import test_layout_outputs as layout_fixtures
from tests.test_geometry_logic import modulo_dialogo as dialog
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
    QgsGeometry, QgsLayoutExporter, QgsLayoutItemLabel, QgsPointXY, QgsProject,
    QgsVectorLayer,
)
from qgis.PyQt.QtWidgets import QPushButton, QTableWidget


def compacto(texto):
    return re.sub(r"\s+", "", texto)


def numero(valor, casas=2):
    return f"{valor:,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")


class DocumentFreshnessAuditTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = fixtures.WorkflowTests()
        self.fixture.setUp()
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        p = patch.object(dialog, "caminho_catalogo_clientes", return_value=self.base / "clientes.json")
        p.start()
        self.addCleanup(p.stop)
        self.avisos = {}
        for nome in ("critical", "warning", "information"):
            p = patch.object(dialog.QMessageBox, nome)
            self.avisos[nome] = p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.fixture.doCleanups()
        self.fixture.tearDown()
        self.project.clear()

    def retangulo(self, largura=20, altura=30, leste=500000):
        pontos = [QgsPointXY(leste, 7400000), QgsPointXY(leste, 7400000 + altura),
                  QgsPointXY(leste + largura, 7400000 + altura), QgsPointXY(leste + largura, 7400000)]
        return QgsGeometry.fromPolygonXY([pontos + pontos[:1]])

    def criar(self, orientacao="Retrato", duas=False):
        camada = QgsVectorLayer("Polygon?crs=EPSG:31983", "Imóveis fictícios QA", "memory")
        for geometria in ([self.retangulo(), self.retangulo(45, 20, 501000)] if duas else [self.retangulo()]):
            feicao = QgsFeature(camada.fields())
            feicao.setGeometry(geometria)
            self.assertTrue(camada.dataProvider().addFeatures([feicao])[0])
        camada.updateExtents()
        ids = [f.id() for f in camada.getFeatures()]
        camada.selectByIds([ids[0]])
        janela, iface = self.fixture.dialogo(camada)
        iface.openLayoutDesigner = lambda layout: None
        janela.formato_folha.setCurrentIndex(janela.formato_folha.findData("A4"))
        janela.orientacao_folha.setCurrentIndex(janela.orientacao_folha.findData(orientacao))
        janela.imovel.setText("Imóvel fictício Alfa")
        janela.proprietario.setText("Pessoa fictícia Alfa")
        janela.matricula.setText("REG-QA-ALFA")
        self.assertTrue(janela.calcular())
        return janela, camada, ids

    def planta(self, janela):
        janela.criar_layout()
        self.assertIsNotNone(janela.layout_gerado)
        self.assertFalse(self.avisos["critical"].called)
        return janela.layout_gerado

    def editar_limites(self, janela, limite="Cerca fictícia QA", confrontante="Vizinho fictício QA", tipo="M"):
        def aceitar(editor):
            tabela = editor.findChild(QTableWidget)
            self.assertIsNotNone(tabela)
            tabela.item(0, 3).setText(limite)
            tabela.item(0, 4).setText(confrontante)
            combo = tabela.cellWidget(0, 2)
            combo.setCurrentIndex(combo.findData(tipo))
            return dialog.QDialog.DialogCode.Accepted

        with patch.object(dialog.QDialog, "exec", new=aceitar):
            janela.editar_limites_confrontantes()

    def emitir(self, janela, tipo, nome="atual"):
        caminho = self.base / f"{nome}.{tipo}"
        with patch.object(dialog.QFileDialog, "getSaveFileName", return_value=(str(caminho), "")):
            if tipo == "docx":
                janela.exportar_memorial()
            elif tipo == "csv":
                janela.exportar_roteiro()
            elif tipo == "pdf":
                janela.exportar_pdf()
            elif tipo == "json":
                def salvar(editor):
                    botoes = [b for b in editor.findChildren(QPushButton) if b.text() == "Exportar JSON completo"]
                    self.assertEqual(len(botoes), 1)
                    botoes[0].click()
                    return dialog.QDialog.DialogCode.Accepted

                with patch.object(dialog.QDialog, "exec", new=salvar):
                    janela.conferir_relatorio_tecnico()
            else:
                self.fail("Tipo de peça não previsto pela auditoria.")
        self.assertTrue(caminho.is_file(), f"A peça {tipo} não foi emitida.")
        if tipo == "docx":
            with ZipFile(caminho) as pacote:
                xml = ElementTree.fromstring(pacote.read("word/document.xml"))
            return "\n".join(n.text or "" for n in xml.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
        if tipo == "csv":
            with caminho.open(encoding="utf-8-sig", newline="") as arquivo:
                return list(csv.DictReader(arquivo, delimiter=";"))
        if tipo == "json":
            return json.loads(caminho.read_text(encoding="utf-8"))
        conteudo = caminho.read_bytes()
        self.assertTrue(conteudo.startswith(b"%PDF-"))
        self.assertIn(b"%%EOF", conteudo[-100:])
        self.assertGreater(len(conteudo), 3000)
        return conteudo

    def texto_renderizado(self, layout, nome="planta"):
        caminho = self.base / f"{nome}.svg"
        configuracao = QgsLayoutExporter.SvgExportSettings()
        configuracao.textRenderFormat = Qgis.TextRenderFormat.AlwaysText
        self.assertEqual(QgsLayoutExporter(layout).exportToSvg(str(caminho), configuracao),
                         QgsLayoutExporter.ExportResult.Success)
        arquivos = list(self.base.glob(f"{nome}*.svg"))
        self.assertTrue(arquivos)
        textos = []
        for arquivo in arquivos:
            xml = ElementTree.parse(arquivo)
            textos.extend("".join(n.itertext()) for n in xml.iter() if n.tag.endswith("}text"))
        return compacto("\n".join(textos))

    def conferir_medidas(self, janela, geometria, nome="atual"):
        word = self.emitir(janela, "docx", nome)
        linhas = self.emitir(janela, "csv", nome)
        relatorio = self.emitir(janela, "json", nome)
        self.assertAlmostEqual(relatorio["medidas"]["area_m2"], geometria.area(), places=6)
        self.assertAlmostEqual(relatorio["medidas"]["perimetro_m"], geometria.length(), places=6)
        self.assertEqual(relatorio["geometria"]["sha256_wkb"], sha256(bytes(geometria.asWkb())).hexdigest())
        self.assertIn(compacto(numero(geometria.area()) + " m²"), compacto(word))
        self.assertEqual(len(linhas), len(geometria.asPolygon()[0]) - 1)
        pares = {(round(float(l["Leste final (m)"].replace(".", "").replace(",", ".")), 3),
                  round(float(l["Norte final (m)"].replace(".", "").replace(",", ".")), 3)) for l in linhas}
        self.assertEqual(pares, {(round(p.x(), 3), round(p.y(), 3)) for p in geometria.asPolygon()[0][:-1]})
        return word, linhas, relatorio

    def snapshot(self, layout):
        mapa = layout.itemById("agrimensura_mapa_principal")
        auxiliares = {}
        for tipo in ("vertices", "roteiro_completo", "limite_planta"):
            camada = layout_fixtures.modulo_layout._camada_vinculada_ao_layout(layout, tipo)
            auxiliares[tipo] = [(bytes(f.geometry().asWkb()), f.attributes()) for f in camada.getFeatures()]
        textos = sorted(i.text() for i in layout.items() if isinstance(i, QgsLayoutItemLabel))
        return mapa.extent().toString(12), mapa.scale(), auxiliares, textos

    def bloquear_pdf(self, janela, nome="protegido"):
        caminho = self.base / f"{nome}.pdf"
        caminho.write_bytes(b"PDF anterior protegido QA")
        self.avisos["warning"].reset_mock()
        with patch.object(dialog.QFileDialog, "getSaveFileName", return_value=(str(caminho), "")) as escolher:
            janela.exportar_pdf()
        escolher.assert_not_called()
        self.assertEqual(caminho.read_bytes(), b"PDF anterior protegido QA")
        self.avisos["warning"].assert_called()

    def test_cadastro_novo_bloqueia_pdf_antigo_e_nova_planta_contem_identificacao_atual(self):
        janela, _, _ = self.criar()
        anterior = self.planta(janela)
        snapshot = self.snapshot(anterior)
        janela.imovel.setText("Imóvel fictício revisado")
        janela.proprietario.setText("Pessoa fictícia revisada")
        janela.matricula.setText("REG-QA-REVISADO")
        word = self.emitir(janela, "docx")
        relatorio = self.emitir(janela, "json")
        for valor in ("Imóvel fictício revisado", "Pessoa fictícia revisada", "REG-QA-REVISADO"):
            self.assertIn(valor, word)
        self.assertEqual(relatorio["identificacao"]["matricula"], "REG-QA-REVISADO")
        self.bloquear_pdf(janela)
        self.assertFalse(janela.atualizar_planta())
        self.assertEqual(self.snapshot(anterior), snapshot)
        nova = self.planta(janela)
        self.emitir(janela, "pdf", "cadastro_revisado")
        texto = self.texto_renderizado(nova)
        for valor in ("Imóvel fictício revisado", "Pessoa fictícia revisada", "REG-QA-REVISADO"):
            self.assertIn(compacto(valor), texto)
        self.assertNotIn("REG-QA-ALFA", texto)

    def test_limites_editados_atualizam_word_csv_json_e_pdf_sem_mover_mapa_paisagem(self):
        janela, _, _ = self.criar("Paisagem")
        planta = self.planta(janela)
        antes = self.snapshot(planta)[:2]
        self.editar_limites(janela)
        word = self.emitir(janela, "docx")
        linhas = self.emitir(janela, "csv")
        relatorio = self.emitir(janela, "json")
        self.assertIn("Cerca fictícia QA", word)
        self.assertIn("Vizinho fictício QA", word)
        self.assertTrue(any("Vizinho fictício QA" in l.values() for l in linhas))
        self.assertEqual(relatorio["segmentos"][0]["tipo_limite"], "Cerca fictícia QA")
        self.assertEqual(relatorio["vertices"][0]["tipo"], "M")
        self.emitir(janela, "pdf")
        texto = self.texto_renderizado(planta)
        self.assertIn(compacto("Cerca fictícia QA"), texto)
        self.assertIn(compacto("Vizinho fictício QA"), texto)
        self.assertEqual(self.snapshot(planta)[:2], antes)

    def conferir_geometria_alterada(self, modo, orientacao):
        janela, camada, ids = self.criar(orientacao)
        self.editar_limites(janela)
        planta = self.planta(janela)
        mapa = planta.itemById("agrimensura_mapa_principal")
        mapa.setScale(mapa.scale() * 2)
        antes = self.snapshot(planta)[:2]
        geometria = self.retangulo(40)
        if modo == "buffer":
            self.assertTrue(camada.startEditing())
            self.assertTrue(camada.changeGeometry(ids[0], geometria))
        else:
            self.assertTrue(camada.dataProvider().changeGeometryValues({ids[0]: geometria}))
        camada.updateExtents()
        self.assertTrue(janela.atualizar_planta())
        word, _, relatorio = self.conferir_medidas(janela, geometria)
        self.assertIn("Vizinho fictício QA", word)
        self.assertEqual(relatorio["segmentos"][0]["confrontante"], "Vizinho fictício QA")
        self.emitir(janela, "pdf")
        texto = self.texto_renderizado(planta)
        self.assertIn(numero(1200), texto)
        self.assertIn(numero(140), texto)
        self.assertIn(compacto("Vizinho fictício QA"), texto)
        self.assertEqual(self.snapshot(planta)[:2], antes)
        limite = layout_fixtures.modulo_layout._camada_vinculada_ao_layout(planta, "limite_planta")
        self.assertEqual(bytes(next(limite.getFeatures()).geometry().asWkb()), bytes(geometria.asWkb()))

    def test_geometria_provider_retrato_mantem_medidas_divisas_escala_e_extensao(self):
        self.conferir_geometria_alterada("provider", "Retrato")

    def test_geometria_buffer_paisagem_mantem_medidas_divisas_escala_e_extensao(self):
        self.conferir_geometria_alterada("buffer", "Paisagem")

    def test_novo_vertice_emite_dados_atuais_mas_recusa_pdf_e_preserva_planta(self):
        janela, camada, ids = self.criar()
        planta = self.planta(janela)
        antes = self.snapshot(planta)
        geometria = QgsGeometry.fromWkt("POLYGON((500000 7400000,500000 7400030,500010 7400035,500020 7400030,500020 7400000,500000 7400000))")
        self.assertTrue(camada.dataProvider().changeGeometryValues({ids[0]: geometria}))
        camada.updateExtents()
        self.conferir_medidas(janela, geometria)
        self.bloquear_pdf(janela)
        self.assertEqual(self.snapshot(planta), antes)
        nova = self.planta(janela)
        self.emitir(janela, "pdf", "cinco_vertices")
        self.assertEqual(len(janela.dados["vertices"]), 5)
        self.assertIn("V-05", self.texto_renderizado(nova))

    def test_src_destino_epsg_e_personalizado_bloqueiam_pdf_ate_recriacao(self):
        janela, camada, ids = self.criar("Paisagem")
        personalizado = QgsCoordinateReferenceSystem.fromProj(
            "+proj=tmerc +lat_0=0 +lon_0=-45 +k=0.9996 +x_0=501234 +y_0=10000000 +ellps=GRS80 +units=m +no_defs")
        self.assertTrue(personalizado.isValid())
        self.assertEqual(personalizado.authid(), "")
        for indice, destino in enumerate((QgsCoordinateReferenceSystem("EPSG:31984"), personalizado)):
            with self.subTest(referencia="EPSG" if indice == 0 else "personalizada"):
                planta = self.planta(janela)
                antes = self.snapshot(planta)
                janela.src_calculo.setCrs(destino)
                geometria = QgsGeometry(camada.getFeature(ids[0]).geometry())
                geometria.transform(QgsCoordinateTransform(camada.crs(), destino, self.project))
                _, _, relatorio = self.conferir_medidas(janela, geometria, f"src_{indice}")
                # O widget normaliza nomes de conversões de um CRS fromProj.
                # A definição documentada deve ser a efetivamente selecionada;
                # coordenadas/medidas acima são conferidas contra o CRS original.
                self.assertEqual(relatorio["referencia_cartografica"]["definicao_wkt"],
                                 janela.src_calculo.crs().toWkt())
                self.bloquear_pdf(janela, f"src_{indice}")
                self.assertEqual(self.snapshot(planta), antes)
                nova = self.planta(janela)
                self.emitir(janela, "pdf", f"src_novo_{indice}")
                esperado = destino.authid() or "SRC projetado personalizado"
                self.assertIn(compacto(esperado), self.texto_renderizado(nova, f"src_render_{indice}"))

    def test_selecionar_outro_imovel_nao_contamina_planta_e_divisas_anteriores(self):
        janela, camada, ids = self.criar(duas=True)
        self.editar_limites(janela, confrontante="Vizinho exclusivo Alfa QA")
        primeira = self.planta(janela)
        antes = self.snapshot(primeira)
        camada.selectByIds([ids[1]])
        janela.imovel.setText("Imóvel fictício Beta")
        janela.proprietario.setText("Pessoa fictícia Beta")
        janela.matricula.setText("REG-QA-BETA")
        self.assertTrue(janela.calcular())
        self.assertTrue(all(not s["confrontante"] for s in janela.dados["segmentos"]))
        self.editar_limites(janela, confrontante="Vizinho exclusivo Beta QA")
        word, _, relatorio = self.conferir_medidas(janela, camada.getFeature(ids[1]).geometry())
        self.assertIn("Imóvel fictício Beta", word)
        self.assertNotIn("Vizinho exclusivo Alfa QA", word)
        self.assertEqual(relatorio["origem"]["feicao_id"], ids[1])
        self.emitir(janela, "pdf", "beta")
        segunda = janela.layout_para_pdf
        self.assertIsNot(segunda, primeira)
        texto = self.texto_renderizado(segunda)
        self.assertIn(compacto("Imóvel fictício Beta"), texto)
        self.assertIn(compacto("Vizinho exclusivo Beta QA"), texto)
        self.assertNotIn(compacto("Vizinho exclusivo Alfa QA"), texto)
        self.assertEqual(self.snapshot(primeira), antes)

    def test_pdf_restaura_area_e_tabela_vinculadas_alteradas_manualmente(self):
        janela, _, _ = self.criar()
        self.editar_limites(janela)
        planta = self.planta(janela)
        planta.itemById("agrimensura_area_perimetro").setText("AREA INCORRETA QA 999999")
        roteiro = layout_fixtures.modulo_layout._camada_vinculada_ao_layout(planta, "roteiro_completo")
        feicao = next(roteiro.getFeatures())
        indice = roteiro.fields().indexFromName("Confront")
        self.assertGreaterEqual(indice, 0)
        self.assertTrue(roteiro.dataProvider().changeAttributeValues({feicao.id(): {indice: "DIVISA INCORRETA QA"}}))
        self.emitir(janela, "pdf")
        texto = self.texto_renderizado(planta)
        self.assertNotIn("999999", texto)
        self.assertNotIn(compacto("DIVISA INCORRETA QA"), texto)
        self.assertIn(compacto("Vizinho fictício QA"), texto)
        self.assertIn(numero(600), texto)


if __name__ == "__main__":
    unittest.main()
