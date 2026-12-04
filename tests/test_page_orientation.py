"""Orientação ISO, continuidade das folhas e atualização dos layouts."""
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from tests import test_layout_outputs as fixtures
from tests.test_geometry_logic import QGIS_APP, modulo_dialogo
from qgis.core import (
    QgsGeometry, QgsLayerTreeModel, QgsLayoutItem, QgsLayoutItemAttributeTable,
    QgsLayoutItemLabel, QgsLayoutItemPage, QgsLayoutUtils, QgsMapThemeCollection,
    QgsPointXY, QgsProject,
)
from qgis.PyQt.QtGui import QFont, QFontDatabase


layouts = fixtures.modulo_layout
ORIENTACAO = "agrimensura/orientacao_folha"
DIMENSOES_RETRATO = {"A4": (210.0, 297.0), "A3": (297.0, 420.0)}


class PageOrientationTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = fixtures.LayoutOutputsTests()
        fonte = Path("C:/Windows/Fonts/arial.ttf")
        if fonte.is_file():
            QFontDatabase.addApplicationFont(str(fonte))
            QGIS_APP.setFont(QFont("Arial", 9))

    def tearDown(self):
        self.project.clear()

    def dados_retangulo(self, largura, altura):
        dados = self.fixture._dados()
        camada = self.project.mapLayer(dados["camada_origem_id"])
        fid = dados["feicao_origem_id"]
        anel = [QgsPointXY(500000, 7000000), QgsPointXY(500000, 7000000 + altura),
                QgsPointXY(500000 + largura, 7000000 + altura), QgsPointXY(500000 + largura, 7000000),
                QgsPointXY(500000, 7000000)]
        self.assertTrue(camada.dataProvider().changeGeometryValues({fid: QgsGeometry.fromPolygonXY([anel])}))
        camada.updateExtents()
        atuais = modulo_dialogo.processar_poligonal(camada.getFeature(fid), camada.crs(), camada.crs())
        atuais.update(camada_origem_id=camada.id(), feicao_origem_id=fid)
        return atuais

    def tematico(self, dados, formato, **opcoes):
        nome_tema = "Tema " + str(len(self.project.mapThemeCollection().mapThemes()))
        raiz = self.project.layerTreeRoot()
        modelo = QgsLayerTreeModel(raiz)
        registro = QgsMapThemeCollection.createThemeFromCurrentState(raiz, modelo)
        self.project.mapThemeCollection().insert(nome_tema, registro)
        return layouts.gerar_layout_tematico(
            dados, {"imovel": "Área de teste", "municipio": "Município / UF"},
            tema=nome_tema, titulo="Mapa temático de orientação", formato_folha=formato, **opcoes,
        )

    def conferir_paginas(self, layout, formato, orientacao, conferir_propriedade=True):
        if conferir_propriedade:
            self.assertEqual(layout.customProperty(ORIENTACAO), orientacao)
        largura, altura = DIMENSOES_RETRATO[formato]
        if orientacao == "Paisagem":
            largura, altura = altura, largura
        self.assertGreater(layout.pageCollection().pageCount(), 0)
        for indice, pagina in enumerate(layout.pageCollection().pages()):
            with self.subTest(folha=indice + 1):
                self.assertAlmostEqual(pagina.sizeWithUnits().width(), largura, places=5)
                self.assertAlmostEqual(pagina.sizeWithUnits().height(), altura, places=5)

    def conferir_itens_dentro_das_paginas(self, layout):
        problemas = []
        quantidade = 0
        for item in layout.items():
            if not isinstance(item, QgsLayoutItem) or isinstance(item, QgsLayoutItemPage) or not item.isVisible():
                continue
            quantidade += 1
            indice = item.page()
            nome = item.id() or (item.text()[:40] if isinstance(item, QgsLayoutItemLabel) else type(item).__name__)
            if indice < 0 or indice >= layout.pageCollection().pageCount():
                problemas.append(f"{nome}: sem folha válida ({indice})")
                continue
            pagina = layout.pageCollection().page(indice)
            posicao = pagina.pos()
            tamanho = pagina.sizeWithUnits()
            caixa = item.sceneBoundingRect()
            tolerancia = 0.3  # Contorno vetorial e arredondamentos em mm.
            if (caixa.left() < posicao.x() - tolerancia or caixa.top() < posicao.y() - tolerancia
                    or caixa.right() > posicao.x() + tamanho.width() + tolerancia
                    or caixa.bottom() > posicao.y() + tamanho.height() + tolerancia):
                problemas.append(
                    f"{nome}, folha {indice + 1}: "
                    f"caixa ({caixa.left() - posicao.x():.2f},{caixa.top() - posicao.y():.2f})–"
                    f"({caixa.right() - posicao.x():.2f},{caixa.bottom() - posicao.y():.2f}) "
                    f"fora de {tamanho.width():.2f}×{tamanho.height():.2f} mm"
                )
        self.assertGreater(quantidade, 12)
        self.assertEqual(problemas, [], "\n".join(problemas))

    def test_retrato_cadastral_a4_a3_tem_dimensoes_iso_e_itens_dentro_da_folha(self):
        dados = self.dados_retangulo(100, 1000)
        for formato in DIMENSOES_RETRATO:
            with self.subTest(formato=formato):
                layout = layouts.gerar_layout(dados, {"imovel": "Imóvel vertical"},
                    nome="Retrato cadastral " + formato, formato_folha=formato, orientacao_folha="Retrato")
                self.conferir_paginas(layout, formato, "Retrato")
                self.conferir_itens_dentro_das_paginas(layout)

    def test_retrato_tematico_a4_a3_tem_dimensoes_iso_e_itens_dentro_da_folha(self):
        dados = self.dados_retangulo(100, 1000)
        for formato in DIMENSOES_RETRATO:
            with self.subTest(formato=formato):
                layout = self.tematico(dados, formato, orientacao_folha="Retrato")
                self.conferir_paginas(layout, formato, "Retrato")
                self.conferir_itens_dentro_das_paginas(layout)

    def test_padrao_automatico_cadastral_resolve_imovel_alto_e_largo(self):
        for largura, altura, esperado in ((100, 1000, "Retrato"), (1000, 100, "Paisagem")):
            dados = self.dados_retangulo(largura, altura)
            for formato in DIMENSOES_RETRATO:
                with self.subTest(largura=largura, altura=altura, formato=formato):
                    # O argumento omitido também deve significar Automática.
                    layout = layouts.gerar_layout(dados, {}, nome=f"Auto {formato} {esperado}", formato_folha=formato)
                    self.conferir_paginas(layout, formato, esperado)

    def test_padrao_automatico_tematico_resolve_imovel_alto_e_largo(self):
        for largura, altura, esperado in ((100, 1000, "Retrato"), (1000, 100, "Paisagem")):
            with self.subTest(largura=largura, altura=altura):
                layout = self.tematico(self.dados_retangulo(largura, altura), "A4")
                self.conferir_paginas(layout, "A4", esperado)

    def test_escolha_explicita_prevalece_sobre_forma_do_imovel(self):
        for largura, altura, escolha in ((100, 1000, "Paisagem"), (1000, 100, "Retrato")):
            with self.subTest(largura=largura, altura=altura, escolha=escolha):
                dados = self.dados_retangulo(largura, altura)
                layout = layouts.gerar_layout(dados, {}, nome="Forçada " + escolha,
                    formato_folha="A4", orientacao_folha=escolha)
                self.conferir_paginas(layout, "A4", escolha)
                self.conferir_itens_dentro_das_paginas(layout)

    def test_folha_automatica_considera_orientacao_e_margem_da_escala_impressa(self):
        dados = self.dados_retangulo(100, 20000)
        for orientacao, esperado in (("Retrato", "A2"), ("Paisagem", "A2")):
            with self.subTest(orientacao=orientacao):
                layout = layouts.gerar_layout(dados, {}, nome="Folha automática " + orientacao,
                    formato_folha="Automática", orientacao_folha=orientacao)
                self.assertEqual(layout.customProperty("agrimensura/formato_folha"), esperado)
                self.assertLessEqual(layout.itemById("agrimensura_mapa_principal").scale(), 100000)
        tematico = self.tematico(dados, "Automática", orientacao_folha="Automática")
        self.assertLessEqual(tematico.itemById("agrimensura_mapa_tematico").scale(), 100000)

    def test_continuacao_do_roteiro_e_identificacao_mantem_retrato_sem_compartilhar_paginas(self):
        dados = self.fixture._dados(80)
        fontes = "Levantamento GNSS, caderneta e documentação cadastral conferida. " * 80
        identificacao = {"imovel": "Cadastro completo em retrato", "proprietario": "Maria de Exemplo",
                         "fontes": fontes, "data_referencia": "02/12/2026"}
        layout = layouts.gerar_layout(dados, identificacao, nome="Continuações retrato",
                                     formato_folha="A4", orientacao_folha="Retrato")
        self.conferir_paginas(layout, "A4", "Retrato")
        complementos = sorted((item for item in layout.items() if isinstance(item, QgsLayoutItemLabel)
            and item.customProperty("agrimensura/identificacao_completa", False)), key=lambda item: item.page())
        self.assertTrue(complementos)
        texto_completo = "".join("".join(item.text().split()) for item in complementos)
        self.assertIn("".join(fontes.split()), texto_completo)
        tabelas = [item for item in layout.multiFrames() if isinstance(item, QgsLayoutItemAttributeTable)]
        self.assertEqual(len(tabelas), 1)
        tabela = tabelas[0]
        paginas_roteiro = {tabela.frame(i).page() for i in range(tabela.frameCount())}
        self.assertGreater(len(paginas_roteiro), 1)
        self.assertTrue(paginas_roteiro.isdisjoint({item.page() for item in complementos}))
        contexto = QgsLayoutUtils.createRenderContextForLayout(layout, None)
        faixas = [tabela.rowRange(contexto, i) for i in range(tabela.frameCount())]
        self.assertEqual(faixas[0][0], 0)
        self.assertEqual(faixas[-1][1], 80)
        for anterior, posterior in zip(faixas, faixas[1:]):
            self.assertEqual(anterior[1], posterior[0])
        self.conferir_itens_dentro_das_paginas(layout)

    def test_atualizacao_preserva_retrato_escala_real_e_referencia_textual(self):
        dados = self.dados_retangulo(100, 1000)
        for formato in DIMENSOES_RETRATO:
            with self.subTest(formato=formato):
                layout = layouts.gerar_layout(dados, {}, nome="Atualizar retrato " + formato,
                    formato_folha=formato, orientacao_folha="Retrato")
                mapa = layout.itemById("agrimensura_mapa_principal")
                escala = mapa.scale()
                extensao = mapa.extent().toString(12)
                tamanho = (mapa.sizeWithUnits().width(), mapa.sizeWithUnits().height())
                for _ in range(2):
                    self.assertTrue(layouts.atualizar_layout(layout, dados))
                    self.conferir_paginas(layout, formato, "Retrato")
                    self.assertAlmostEqual(mapa.scale(), escala, places=7)
                    self.assertEqual(mapa.extent().toString(12), extensao)
                    self.assertEqual((mapa.sizeWithUnits().width(), mapa.sizeWithUnits().height()), tamanho)
                    self.assertIn(f"1:{mapa.scale():,.0f}".replace(",", "."),
                                  layout.itemById("agrimensura_referencia_cartografica").text())

    def test_layout_legado_sem_propriedade_permanece_paisagem_ao_atualizar(self):
        dados = self.dados_retangulo(100, 1000)
        layout = layouts.gerar_layout(dados, {}, nome="Legado paisagem", formato_folha="A4",
                                     orientacao_folha="Paisagem")
        layout.removeCustomProperty(ORIENTACAO)
        mapa = layout.itemById("agrimensura_mapa_principal")
        escala = mapa.scale()
        self.assertTrue(layouts.atualizar_layout(layout, dados))
        self.conferir_paginas(layout, "A4", "Paisagem", conferir_propriedade=False)
        self.assertAlmostEqual(mapa.scale(), escala, places=7)
        self.conferir_itens_dentro_das_paginas(layout)

    def test_retrato_a2_a1_a0_mantem_dimensoes_iso_e_itens_dentro_das_paginas(self):
        dados = self.dados_retangulo(100, 1000)
        dimensoes = {"A2": (420.0, 594.0), "A1": (594.0, 841.0), "A0": (841.0, 1189.0)}
        for formato, (largura, altura) in dimensoes.items():
            with self.subTest(formato=formato):
                layout = layouts.gerar_layout(dados, {"imovel": "Imóvel vertical " + formato},
                    nome="Retrato grande " + formato, formato_folha=formato, orientacao_folha="Retrato")
                self.assertEqual(layout.customProperty(ORIENTACAO), "Retrato")
                for pagina in layout.pageCollection().pages():
                    self.assertAlmostEqual(pagina.sizeWithUnits().width(), largura, places=5)
                    self.assertAlmostEqual(pagina.sizeWithUnits().height(), altura, places=5)
                self.conferir_itens_dentro_das_paginas(layout)

    def test_reabrir_retrato_preserva_orientacao_escala_e_callbacks_do_diagrama(self):
        dados = self.dados_retangulo(100, 1000)
        layout = layouts.gerar_layout(dados, {"imovel": "Retrato persistente"},
            nome="Retrato reaberto", formato_folha="A4", orientacao_folha="Retrato")
        mapa_original = layout.itemById("agrimensura_mapa_principal")
        escala_original = mapa_original.scale()
        largura_original = mapa_original.sizeWithUnits().width()
        extensao_original = mapa_original.extent().toString(12)
        referencia_original = layout.itemById("agrimensura_referencia_cartografica").text()
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "retrato.qgz"
            self.assertTrue(self.project.write(str(caminho)))
            with ZipFile(caminho) as pacote:
                projeto_xml = next(nome for nome in pacote.namelist() if nome.endswith(".qgs"))
                raiz = ElementTree.fromstring(pacote.read(projeto_xml))
                mapas_xml = [item for item in raiz.iter() if item.attrib.get("id") == "agrimensura_mapa_principal"]
                self.assertEqual(len(mapas_xml), 1)
                largura_serializada = float(mapas_xml[0].attrib["size"].split(",")[0])
            reaberto = QgsProject()
            try:
                self.assertTrue(reaberto.read(str(caminho)))
                layouts.restaurar_vinculos_orientacao(reaberto)
                novo = reaberto.layoutManager().layoutByName("Retrato reaberto")
                self.assertIsNotNone(novo)
                self.conferir_paginas(novo, "A4", "Retrato")
                mapa = novo.itemById("agrimensura_mapa_principal")
                # O QGIS grava a dimensão física em mm com arredondamento.
                # O extent fica idêntico; a alteração de escala precisa ser
                # explicada exclusivamente pela largura registrada no XML.
                escala_reaberta = mapa.scale()
                self.assertAlmostEqual(escala_reaberta, escala_original,
                                       delta=max(0.01, escala_original * 5e-6))
                self.assertAlmostEqual(mapa.sizeWithUnits().width(), largura_serializada, places=8)
                self.assertEqual(mapa.extent().toString(12), extensao_original)
                self.assertAlmostEqual(escala_reaberta,
                                       escala_original * largura_original / largura_serializada, places=6)
                self.assertEqual(novo.itemById("agrimensura_referencia_cartografica").text(), referencia_original)
                self.assertEqual(round(escala_reaberta), round(escala_original))
                marcadores = {sigla: novo.itemById("agrimensura_norte_" + sigla)
                              for sigla in ("NQ", "NG", "NM")}
                rotulos = {sigla: novo.itemById("agrimensura_norte_rotulo_" + sigla)
                           for sigla in marcadores}
                antes = {sigla: (item.pos().x(), item.pos().y()) for sigla, item in rotulos.items()}
                offsets = {sigla: item.northOffset() for sigla, item in marcadores.items()}
                mapa.setMapRotation(31)
                mapa.setItemRotation(7)
                for sigla, marcador in marcadores.items():
                    with self.subTest(norte=sigla):
                        diferenca = (marcador.northArrowRotation() - (38 + offsets[sigla]) + 180) % 360 - 180
                        self.assertAlmostEqual(diferenca, 0, places=7)
                        self.assertEqual(marcador.linkedMap().id(), mapa.id())
                        self.assertNotEqual((rotulos[sigla].pos().x(), rotulos[sigla].pos().y()), antes[sigla])
                        self.assertAlmostEqual(rotulos[sigla].rotation(), 0, places=7)
                self.assertAlmostEqual(mapa.scale(), escala_reaberta, places=6)
                self.conferir_paginas(novo, "A4", "Retrato")
            finally:
                reaberto.clear()


if __name__ == "__main__":
    unittest.main()
