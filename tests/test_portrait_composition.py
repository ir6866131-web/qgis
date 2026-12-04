"""Contratos da planta cadastral em retrato, sem fixar coordenadas de desenho."""
import json
import math
from pathlib import Path
import re
import tempfile
import unittest
from xml.etree import ElementTree

from tests import test_layout_outputs as fixtures
from tests.test_geometry_logic import QGIS_APP, modulo_dialogo
from qgis.core import (
    Qgis, QgsExpression, QgsGeometry, QgsLayoutExporter, QgsLayoutItemAttributeTable,
    QgsLayoutItemLabel, QgsLayoutItemMapGrid, QgsLayoutUtils, QgsPointXY, QgsProject,
)
from qgis.PyQt.QtCore import QRectF
from qgis.PyQt.QtGui import QFont, QFontDatabase


layouts = fixtures.modulo_layout


def normalizar(texto):
    return "".join(str(texto).split())


class PortraitCompositionTests(unittest.TestCase):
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

    def identificacao(self):
        return {"imovel": "Fazenda de teste", "proprietario": "Maria de Oliveira",
            "matricula": "12345-R6", "municipio": "Município de Exemplo / SP",
            "responsavel": "João de Almeida", "codigo_credenciado": "AB12",
            "art_rrt": "ART-2026-87654321", "fontes": "Levantamento GNSS RTK e caderneta de campo",
            "data_referencia": "03/12/2026", "crea": "123456/D-SP"}

    def dados_retangulo(self, largura=100, altura=100):
        dados = self.fixture._dados()
        camada = self.project.mapLayer(dados["camada_origem_id"])
        fid = dados["feicao_origem_id"]
        pontos = [QgsPointXY(500000, 7000000), QgsPointXY(500000, 7000000 + altura),
            QgsPointXY(500000 + largura, 7000000 + altura), QgsPointXY(500000 + largura, 7000000),
            QgsPointXY(500000, 7000000)]
        self.assertTrue(camada.dataProvider().changeGeometryValues({fid: QgsGeometry.fromPolygonXY([pontos])}))
        camada.updateExtents()
        return self.recalcular(camada, fid)

    def recalcular(self, camada, fid):
        dados = modulo_dialogo.processar_poligonal(camada.getFeature(fid), camada.crs(), camada.crs())
        dados.update(camada_origem_id=camada.id(), feicao_origem_id=fid)
        return dados

    def criar(self, dados, identificacao=None, formato="A4", orientacao="Retrato", nome="Composição"):
        return layouts.gerar_layout(dados, identificacao or self.identificacao(), nome=nome,
            formato_folha=formato, orientacao_folha=orientacao)

    def rotulos(self, layout, complemento=False):
        return sorted((item for item in layout.items() if isinstance(item, QgsLayoutItemLabel)
            and item.isVisible() and (not complemento or item.customProperty("agrimensura/identificacao_completa", False))),
            key=lambda item: (item.page(), item.pagePositionWithUnits().y(), item.pagePositionWithUnits().x()))

    def conferir_metadados(self, layout, identificacao, complemento=False):
        rotulos = self.rotulos(layout, complemento)
        self.assertTrue(rotulos)
        texto = normalizar("\n".join(item.text() for item in rotulos))
        for campo, valor in identificacao.items():
            if complemento and campo == "crea":
                continue  # O registro continua no quadro de assinaturas da primeira folha.
            self.assertIn(normalizar(valor), texto, f"Conteúdo do campo {campo} não foi preservado.")

    def conferir_medidas(self, layout, dados):
        for identificador, chave in (("agrimensura_area_perimetro", "area_m2"),
                ("agrimensura_area_hectares", "area_ha"), ("agrimensura_perimetro_valor", "perimetro_m")):
            with self.subTest(campo=chave):
                item = layout.itemById(identificador)
                self.assertIsNotNone(item)
                numero = re.search(r"[-+]?\d[\d.,]*", item.text())
                self.assertIsNotNone(numero, item.text())
                valor = float(numero.group().replace(".", "").replace(",", "."))
                self.assertAlmostEqual(valor, dados[chave], delta=0.0051)

    def conferir_legibilidade_cadastro(self, layout):
        ids = {"agrimensura_area_perimetro", "agrimensura_area_hectares", "agrimensura_perimetro_valor",
            "agrimensura_titulo_imovel", "agrimensura_local_imovel", "agrimensura_identificacao_complementar_aviso",
            "agrimensura_norte_gamma", "agrimensura_norte_declinacao", "agrimensura_norte_data"}
        itens = [item for item in self.rotulos(layout) if item.id() in ids
            or item.customProperty("agrimensura/cadastro_texto", False)
            or item.customProperty("agrimensura/identificacao_completa", False)]
        self.assertGreaterEqual(len(itens), 5)
        for item in itens:
            with self.subTest(rotulo=item.id() or item.text()[:30]):
                fonte = item.font()
                self.assertGreaterEqual(fonte.pointSizeF(), 7)
                largura = item.sizeWithUnits().width() - 2 * item.marginX()
                altura = item.sizeWithUnits().height() - 2 * item.marginY()
                quantidade_linhas, maior_largura = 0, 0
                for paragrafo in item.text().split("\n"):
                    atual = ""
                    for palavra in paragrafo.split():
                        candidato = (atual + " " + palavra).strip()
                        if atual and QgsLayoutUtils.textWidthMM(fonte, candidato) > largura:
                            quantidade_linhas += 1
                            maior_largura = max(maior_largura, QgsLayoutUtils.textWidthMM(fonte, atual))
                            atual = palavra
                        else:
                            atual = candidato
                    quantidade_linhas += 1
                    maior_largura = max(maior_largura, QgsLayoutUtils.textWidthMM(fonte, atual))
                self.assertLessEqual(maior_largura, largura + 0.15)
                self.assertLessEqual(quantidade_linhas * QgsLayoutUtils.fontHeightMM(fonte), altura + 0.15)

    def assinatura_elementos_principais(self, layout):
        resultado = {}
        for identificador in ("agrimensura_mapa_principal", "agrimensura_titulo_imovel",
                "agrimensura_local_imovel", "agrimensura_area_perimetro", "agrimensura_area_hectares",
                "agrimensura_perimetro_valor", "agrimensura_referencia_cartografica"):
            item = layout.itemById(identificador)
            self.assertIsNotNone(item)
            posicao, tamanho = item.pagePositionWithUnits(), item.sizeWithUnits()
            fonte = (item.font().family(), item.font().pointSizeF(), item.font().bold()) if isinstance(item, QgsLayoutItemLabel) else None
            resultado[identificador] = (item.page(), posicao.x(), posicao.y(), tamanho.width(), tamanho.height(), fonte)
        return resultado

    def conferir_mapa_dominante_e_regioes(self, layout):
        pagina = layout.pageCollection().page(0)
        mapa = layout.itemById("agrimensura_mapa_principal")
        carimbo = layout.itemById("agrimensura_carimbo")
        self.assertIsNotNone(carimbo)
        regioes_brutas = json.loads(layout.customProperty("agrimensura/retrato_regioes", "{}"))
        nomes = {"mapa", "orientacao", "situacao", "medidas", "identificacao", "assinaturas", "referencia", "convencoes"}
        self.assertEqual(set(regioes_brutas), nomes)
        regioes = {}
        for nome, valores in regioes_brutas.items():
            self.assertEqual(len(valores), 4)
            self.assertTrue(all(math.isfinite(valor) for valor in valores))
            self.assertGreater(valores[2], 0)
            self.assertGreater(valores[3], 0)
            regioes[nome] = QRectF(*valores)
        # O carimbo ocupa a faixa útil da folha. Assim o contrato usa a área
        # real do documento, sem cristalizar margens ou coordenadas em mm.
        largura_util = carimbo.sizeWithUnits().width()
        self.assertGreaterEqual(largura_util, pagina.sizeWithUnits().width() * 0.90)
        self.assertGreaterEqual(mapa.sizeWithUnits().width(), largura_util * 0.90)
        for nome, caixa in regioes.items():
            self.assertGreaterEqual(caixa.left(), -0.3, nome)
            self.assertGreaterEqual(caixa.top(), -0.3, nome)
            self.assertLessEqual(caixa.right(), pagina.sizeWithUnits().width() + 0.3, nome)
            self.assertLessEqual(caixa.bottom(), pagina.sizeWithUnits().height() + 0.3, nome)
        nomes_ordenados = sorted(regioes)
        for i, nome in enumerate(nomes_ordenados):
            for outro in nomes_ordenados[i + 1:]:
                intersecao = regioes[nome].intersected(regioes[outro])
                self.assertFalse(intersecao.width() > 0.3 and intersecao.height() > 0.3,
                                 f"Regiões {nome} e {outro} se sobrepõem.")
        ids_por_regiao = {
            "mapa": ("agrimensura_mapa_principal",),
            "orientacao": ("agrimensura_titulo_orientacao", "agrimensura_norte_gamma", "agrimensura_norte_declinacao", "agrimensura_norte_data"),
            "situacao": ("agrimensura_mapa_situacao",),
            "medidas": ("agrimensura_titulo_medidas", "agrimensura_area_perimetro", "agrimensura_area_hectares", "agrimensura_perimetro_valor"),
            "identificacao": ("agrimensura_titulo_identificacao",),
            "assinaturas": ("agrimensura_titulo_assinaturas",),
            "referencia": ("agrimensura_titulo_referencia", "agrimensura_referencia_cartografica"),
            "convencoes": ("agrimensura_titulo_convencoes",),
        }
        for nome, identificadores in ids_por_regiao.items():
            limite = regioes[nome].adjusted(-0.3, -0.3, 0.3, 0.3)
            for identificador in identificadores:
                item = layout.itemById(identificador)
                self.assertIsNotNone(item, identificador)
                self.assertEqual(item.page(), 0)
                self.assertTrue(limite.contains(item.sceneBoundingRect()),
                                f"O item {identificador} ultrapassa a região {nome}.")
        limite_cadastro = regioes["identificacao"].adjusted(-0.3, -0.3, 0.3, 0.3)
        for item in self.rotulos(layout):
            if item.page() == 0 and item.customProperty("agrimensura/cadastro_texto", False):
                self.assertTrue(limite_cadastro.contains(item.sceneBoundingRect()),
                                f"Texto cadastral fora de sua região: {item.text()[:45]}")

    def test_retrato_a4_a3_tem_mapa_dominante_paineis_separados_e_dados_preservados(self):
        for forma, largura, altura in (("alto", 100, 1000), ("quadrado", 100, 100), ("largo", 1000, 100)):
            dados = self.dados_retangulo(largura, altura)
            for formato in ("A4", "A3"):
                with self.subTest(forma=forma, formato=formato):
                    identificacao = self.identificacao()
                    layout = self.criar(dados, identificacao, formato, nome=f"Retrato {forma} {formato}")
                    self.assertEqual(layout.customProperty("agrimensura/orientacao_folha"), "Retrato")
                    self.conferir_mapa_dominante_e_regioes(layout)
                    self.conferir_medidas(layout, dados)
                    self.conferir_metadados(layout, identificacao)
                    self.conferir_legibilidade_cadastro(layout)

    def test_automatico_reconhece_proporcoes_moderadas_sem_mudar_quadrado_para_retrato(self):
        for largura, altura, esperado in ((200, 300, "Retrato"), (300, 200, "Paisagem"), (200, 200, "Paisagem")):
            dados = self.dados_retangulo(largura, altura)
            for formato in ("A4", "A3"):
                with self.subTest(largura=largura, altura=altura, formato=formato):
                    layout = self.criar(dados, formato=formato, orientacao="Automática",
                                        nome=f"Proporção automática {largura} {altura} {formato}")
                    self.assertEqual(layout.customProperty("agrimensura/orientacao_folha"), esperado)
                    if esperado == "Retrato":
                        self.conferir_mapa_dominante_e_regioes(layout)
                    else:
                        pagina = layout.pageCollection().page(0).sizeWithUnits()
                        self.assertGreater(pagina.width(), pagina.height())

    def test_gerar_retrato_nao_contamina_geometria_ou_fontes_da_composicao_paisagem(self):
        dados = self.dados_retangulo()
        for formato in ("A4", "A3"):
            with self.subTest(formato=formato):
                anterior = self.criar(dados, formato=formato, orientacao="Paisagem", nome="Paisagem anterior " + formato)
                assinatura = self.assinatura_elementos_principais(anterior)
                self.criar(dados, formato=formato, nome="Retrato intermediário " + formato)
                posterior = self.criar(dados, formato=formato, orientacao="Paisagem", nome="Paisagem posterior " + formato)
                self.assertEqual(self.assinatura_elementos_principais(anterior), assinatura)
                self.assertEqual(self.assinatura_elementos_principais(posterior), assinatura)
                self.assertGreater(posterior.pageCollection().page(0).sizeWithUnits().width(),
                                   posterior.pageCollection().page(0).sizeWithUnits().height())
                for item in self.rotulos(posterior):
                    if item.customProperty("agrimensura/cadastro_texto", False):
                        self.assertEqual(item.font().family(), "Arial")
                        self.assertGreaterEqual(item.font().pointSizeF(), 7)

    def test_atualizar_retrato_mantem_escala_e_estrutura_mas_atualiza_medidas(self):
        for formato in ("A4", "A3"):
            with self.subTest(formato=formato):
                dados = self.dados_retangulo()
                layout = self.criar(dados, formato=formato, nome="Atualizar composição " + formato)
                mapa = layout.itemById("agrimensura_mapa_principal")
                antes = self.assinatura_elementos_principais(layout)
                escala, extensao = mapa.scale(), mapa.extent().toString(12)
                camada = self.project.mapLayer(dados["camada_origem_id"])
                fid = dados["feicao_origem_id"]
                geometria = QgsGeometry(camada.getFeature(fid).geometry())
                ponto = list(geometria.vertices())[2]
                self.assertTrue(geometria.moveVertex(ponto.x() + 5, ponto.y(), 2))
                self.assertTrue(camada.dataProvider().changeGeometryValues({fid: geometria}))
                novos = self.recalcular(camada, fid)
                self.assertTrue(layouts.atualizar_layout(layout, novos))
                self.assertAlmostEqual(mapa.scale(), escala, places=7)
                self.assertEqual(mapa.extent().toString(12), extensao)
                self.assertEqual(self.assinatura_elementos_principais(layout), antes)
                self.assertEqual(layout.customProperty("agrimensura/orientacao_folha"), "Retrato")
                self.conferir_medidas(layout, novos)
                referencia = layout.itemById("agrimensura_referencia_cartografica").text()
                self.assertIn(f"1:{mapa.scale():,.0f}".replace(",", "."), referencia)

    def test_cadastro_extenso_permanece_integro_em_suplemento_separado_do_roteiro(self):
        dados = self.dados_retangulo(100, 1000)
        identificacao = self.identificacao()
        identificacao.update(imovel="FAZENDA_" + "SANTAHELENA" * 35,
            proprietario="Associação dos Proprietários e Herdeiros da Comunidade de Exemplo " * 18,
            matricula="REGISTRO_" + "1234567890ABCDEF" * 24,
            fontes="Levantamento GNSS, caderneta original e bases oficiais para conferência. " * 60)
        for formato in ("A4", "A3"):
            with self.subTest(formato=formato):
                layout = self.criar(dados, identificacao, formato, nome="Cadastro extenso " + formato)
                complementos = self.rotulos(layout, complemento=True)
                self.assertTrue(complementos)
                self.conferir_metadados(layout, identificacao, complemento=True)
                self.conferir_medidas(layout, dados)
                self.conferir_legibilidade_cadastro(layout)
                tabelas = [item for item in layout.multiFrames() if isinstance(item, QgsLayoutItemAttributeTable)]
                self.assertEqual(len(tabelas), 1)
                paginas_roteiro = {tabelas[0].frame(i).page() for i in range(tabelas[0].frameCount())}
                self.assertTrue(paginas_roteiro.isdisjoint({item.page() for item in complementos}))

    def test_grade_e_n_continua_visivel_na_saida_vetorial_do_retrato(self):
        layout = self.criar(self.dados_retangulo(100, 1000))
        mapa = layout.itemById("agrimensura_mapa_principal")
        grade = mapa.grid()
        self.assertTrue(grade.enabled())
        self.assertTrue(grade.annotationEnabled())
        self.assertEqual(grade.style(), QgsLayoutItemMapGrid.GridStyle.Cross)
        self.assertGreaterEqual(grade.annotationTextFormat().size(), 7)
        configuracao = QgsLayoutExporter.SvgExportSettings()
        configuracao.textRenderFormat = Qgis.TextRenderFormat.AlwaysText
        configuracao.dpi = 96
        with tempfile.TemporaryDirectory() as pasta:
            self.assertEqual(QgsLayoutExporter(layout).exportToSvg(str(Path(pasta) / "retrato.svg"), configuracao),
                             QgsLayoutExporter.ExportResult.Success)
            textos = set()
            for arquivo in Path(pasta).glob("*.svg"):
                raiz = ElementTree.fromstring(arquivo.read_text(encoding="utf-8"))
                textos.update("".join(no.itertext()).strip() for no in raiz.iter() if no.tag.rsplit("}", 1)[-1] == "text")
        extensao = mapa.extent()
        for sufixo, centro, intervalo, deslocamento in (
                ("E", extensao.center().x(), grade.intervalX(), grade.offsetX()),
                ("N", extensao.center().y(), grade.intervalY(), grade.offsetY())):
            valor = deslocamento + math.floor((centro - deslocamento) / intervalo + 0.5) * intervalo
            expressao = QgsExpression(f"format_number({valor:.10f}, {grade.annotationPrecision()})")
            esperado = str(expressao.evaluate()) + " " + sufixo
            self.assertFalse(expressao.hasEvalError(), expressao.evalErrorString())
            self.assertIn(esperado, textos)


if __name__ == "__main__":
    unittest.main()
