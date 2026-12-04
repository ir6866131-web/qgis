"""Grade projetada: cruz, números assinados E/N e migração sem alterar o mapa."""
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from tests import test_layout_outputs as fixtures
from tests.test_geometry_logic import QGIS_APP, modulo_dialogo
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsExpression, QgsExpressionContextScope, QgsGeometry,
    QgsLayerTreeModel, QgsLayoutExporter, QgsLayoutItemMapGrid,
    QgsMapThemeCollection, QgsPointXY, QgsProject, QgsTextFormat, QgsUnitTypes,
)
from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase


layouts = fixtures.modulo_layout
GRID = QgsLayoutItemMapGrid
REVISAO = "agrimensura/grade_coordenadas_revisao"


class CoordinateGridTests(unittest.TestCase):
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

    def dados(self, personalizado=False):
        dados = self.fixture._dados()
        if not personalizado:
            return dados
        camada = self.project.mapLayer(dados["camada_origem_id"])
        crs = QgsCoordinateReferenceSystem.fromProj(
            "+proj=tmerc +lat_0=-20 +lon_0=-45 +k=1 +x_0=0 +y_0=0 "
            "+ellps=GRS80 +units=m +no_defs")
        self.assertTrue(crs.isValid())
        self.assertEqual(crs.authid(), "")
        camada.setCrs(crs)
        fid = dados["feicao_origem_id"]
        pontos = [QgsPointXY(-800, -1400), QgsPointXY(-800, -800),
                  QgsPointXY(-400, -800), QgsPointXY(-400, -1400), QgsPointXY(-800, -1400)]
        self.assertTrue(camada.dataProvider().changeGeometryValues({fid: QgsGeometry.fromPolygonXY([pontos])}))
        camada.updateExtents()
        dados = modulo_dialogo.processar_poligonal(camada.getFeature(fid), crs, crs)
        dados.update(camada_origem_id=camada.id(), feicao_origem_id=fid)
        return dados

    def criar(self, dados, tipo="cadastral", formato="A4", orientacao="Retrato"):
        if tipo == "cadastral":
            layout = layouts.gerar_layout(dados, {"imovel": "Grade projetada"},
                nome=f"Grade {tipo} {formato} {orientacao}", formato_folha=formato,
                orientacao_folha=orientacao)
            return layout, layout.itemById("agrimensura_mapa_principal")
        nome_tema = "Grade tema " + str(len(self.project.mapThemeCollection().mapThemes()))
        raiz = self.project.layerTreeRoot()
        modelo = QgsLayerTreeModel(raiz)
        self.project.mapThemeCollection().insert(nome_tema,
            QgsMapThemeCollection.createThemeFromCurrentState(raiz, modelo))
        layout = layouts.gerar_layout_tematico(dados, {"imovel": "Grade projetada"},
            tema=nome_tema, titulo="Mapa para conferir coordenadas", formato_folha=formato,
            orientacao_folha=orientacao)
        return layout, layout.itemById("agrimensura_mapa_tematico")

    def conferir_grade(self, mapa, crs, precisao=0, direcao_esquerda=None):
        self.assertIsNotNone(mapa)
        grade = mapa.grid()
        self.assertTrue(grade.enabled())
        self.assertEqual(grade.style(), GRID.GridStyle.Cross)
        self.assertEqual(grade.crs(), crs)
        self.assertEqual(grade.units(), GRID.GridUnit.MapUnit)
        self.assertGreater(grade.intervalX(), 0)
        self.assertGreater(grade.intervalY(), 0)
        self.assertGreater(grade.crossLength(), 1.1)
        self.assertGreater(grade.lineSymbol().width(), 0.10)
        self.assertLess(grade.lineSymbol().color().lightnessF(), 0.90)
        self.assertGreaterEqual(grade.lineSymbol().color().alphaF(), 0.8)
        self.assertTrue(grade.annotationEnabled())
        self.assertEqual(grade.annotationFormat(), GRID.AnnotationFormat.CustomFormat)
        self.assertEqual(grade.annotationPrecision(), precisao)
        self.assertTrue(grade.annotationExpression())
        formato = grade.annotationTextFormat()
        self.assertEqual(formato.sizeUnit(), QgsUnitTypes.RenderUnit.RenderPoints)
        self.assertGreaterEqual(formato.size(), 7)
        self.assertGreaterEqual(formato.font().pointSizeF(), 7)
        self.assertEqual(grade.annotationDisplay(GRID.BorderSide.Top), GRID.DisplayMode.LongitudeOnly)
        self.assertEqual(grade.annotationDisplay(GRID.BorderSide.Left), GRID.DisplayMode.LatitudeOnly)
        self.assertEqual(grade.annotationDirection(GRID.BorderSide.Top), GRID.AnnotationDirection.Horizontal)
        if direcao_esquerda is None:
            direcao_esquerda = GRID.AnnotationDirection.Vertical
        self.assertEqual(grade.annotationDirection(GRID.BorderSide.Left), direcao_esquerda)
        for lado in (GRID.BorderSide.Top, GRID.BorderSide.Left):
            self.assertEqual(grade.annotationPosition(lado), GRID.AnnotationPosition.InsideMapFrame)
        for lado in (GRID.BorderSide.Bottom, GRID.BorderSide.Right):
            self.assertEqual(grade.annotationDisplay(lado), GRID.DisplayMode.HideAll)
        self.assertEqual(mapa.customProperty(REVISAO), "1")

    def assinatura_grade(self, mapa):
        grade = mapa.grid()
        formato = grade.annotationTextFormat()
        lados = (GRID.BorderSide.Top, GRID.BorderSide.Left, GRID.BorderSide.Bottom, GRID.BorderSide.Right)
        return (grade.enabled(), grade.style(), grade.crs().toWkt(), grade.units(),
            grade.intervalX(), grade.intervalY(), grade.crossLength(),
            grade.lineSymbol().width(), grade.lineSymbol().color().name(),
            grade.annotationEnabled(), grade.annotationFormat(), grade.annotationExpression(),
            grade.annotationPrecision(), formato.size(), formato.sizeUnit(),
            tuple((grade.annotationDisplay(lado), grade.annotationDirection(lado), grade.annotationPosition(lado))
                  for lado in lados))

    def assinatura_mapa(self, mapa):
        return (mapa.extent().toString(12), mapa.scale(), mapa.pos().x(), mapa.pos().y(),
                mapa.sizeWithUnits().width(), mapa.sizeWithUnits().height())

    def tornar_legada(self, mapa):
        grade = mapa.grid()
        grade.setEnabled(False)
        grade.setStyle(GRID.GridStyle.Solid)
        grade.setCrossLength(1.1)
        grade.setGridLineWidth(0.10)
        grade.setGridLineColor(QColor("#E7ECE8"))
        grade.setAnnotationEnabled(False)
        grade.setAnnotationFormat(GRID.AnnotationFormat.Decimal)
        formato = QgsTextFormat()
        formato.setFont(QFont("Arial", 5))
        formato.setSize(5)
        formato.setSizeUnit(QgsUnitTypes.RenderUnit.RenderPoints)
        grade.setAnnotationTextFormat(formato)
        mapa.removeCustomProperty(REVISAO)

    def test_grade_cadastral_visivel_e_anotada_em_a4_a3_retrato_e_paisagem(self):
        dados = self.dados()
        for formato in ("A4", "A3"):
            for orientacao in ("Retrato", "Paisagem"):
                with self.subTest(formato=formato, orientacao=orientacao):
                    _, mapa = self.criar(dados, formato=formato, orientacao=orientacao)
                    self.conferir_grade(mapa, dados["crs"])

    def test_grade_tematica_visivel_e_anotada_em_a4_a3_retrato_e_paisagem(self):
        dados = self.dados()
        for formato in ("A4", "A3"):
            for orientacao in ("Retrato", "Paisagem"):
                with self.subTest(formato=formato, orientacao=orientacao):
                    _, mapa = self.criar(dados, "tematico", formato, orientacao)
                    self.conferir_grade(mapa, dados["crs"])

    def valor_central_da_grade(self, minimo, maximo, intervalo, deslocamento):
        primeiro = math.ceil((minimo - deslocamento) / intervalo)
        ultimo = math.floor((maximo - deslocamento) / intervalo)
        self.assertLessEqual(primeiro, ultimo)
        indice = min(range(primeiro, ultimo + 1),
                     key=lambda i: abs(deslocamento + i * intervalo - (minimo + maximo) / 2))
        return deslocamento + indice * intervalo

    def numero_formatado(self, valor, precisao=0):
        expressao = QgsExpression(f"format_number({valor:.10f}, {precisao})")
        resultado = expressao.evaluate()
        self.assertFalse(expressao.hasEvalError(), expressao.evalErrorString())
        return str(resultado)

    def textos_svg(self, layout):
        configuracao = QgsLayoutExporter.SvgExportSettings()
        configuracao.textRenderFormat = Qgis.TextRenderFormat.AlwaysText
        configuracao.dpi = 96
        with tempfile.TemporaryDirectory() as pasta:
            destino = Path(pasta) / "grade.svg"
            self.assertEqual(QgsLayoutExporter(layout).exportToSvg(str(destino), configuracao),
                             QgsLayoutExporter.ExportResult.Success)
            arquivos = list(Path(pasta).glob("*.svg"))
            self.assertTrue(arquivos)
            textos = set()
            for arquivo in arquivos:
                raiz = ElementTree.fromstring(arquivo.read_text(encoding="utf-8"))
                textos.update("".join(no.itertext()).strip() for no in raiz.iter()
                              if no.tag.rsplit("}", 1)[-1] == "text")
        return textos

    def substituir_retangulo(self, dados, largura, altura):
        camada = self.project.mapLayer(dados["camada_origem_id"])
        fid = dados["feicao_origem_id"]
        pontos = [QgsPointXY(500000, 7000000), QgsPointXY(500000, 7000000 + altura),
                  QgsPointXY(500000 + largura, 7000000 + altura), QgsPointXY(500000 + largura, 7000000),
                  QgsPointXY(500000, 7000000)]
        self.assertTrue(camada.dataProvider().changeGeometryValues({fid: QgsGeometry.fromPolygonXY([pontos])}))
        camada.updateExtents()
        novos = modulo_dialogo.processar_poligonal(camada.getFeature(fid), camada.crs(), camada.crs())
        novos.update(camada_origem_id=camada.id(), feicao_origem_id=fid)
        return novos

    def test_svg_contem_valores_reais_com_e_n_inclusive_coordenadas_negativas_em_src_customizado(self):
        for personalizado in (False, True):
            dados = self.dados(personalizado)
            for tipo in ("cadastral", "tematico"):
                with self.subTest(personalizado=personalizado, tipo=tipo):
                    layout, mapa = self.criar(dados, tipo)
                    self.conferir_grade(mapa, dados["crs"])
                    grade, extensao = mapa.grid(), mapa.extent()
                    leste = self.valor_central_da_grade(extensao.xMinimum(), extensao.xMaximum(), grade.intervalX(), grade.offsetX())
                    norte = self.valor_central_da_grade(extensao.yMinimum(), extensao.yMaximum(), grade.intervalY(), grade.offsetY())
                    if personalizado:
                        self.assertLess(leste, 0)
                        self.assertLess(norte, 0)
                        self.assertEqual(grade.crs().authid(), "")
                    else:
                        self.assertEqual(grade.crs().authid(), "EPSG:31983")
                    textos = self.textos_svg(layout)
                    self.assertIn(self.numero_formatado(leste) + " E", textos)
                    self.assertIn(self.numero_formatado(norte) + " N", textos)

    def test_faixa_horizontal_mantem_n_visivel_com_intervalos_independentes(self):
        dados = self.substituir_retangulo(self.dados(), 1000, 10)
        layout, mapa = self.criar(dados, formato="A3", orientacao="Paisagem")
        self.conferir_grade(mapa, dados["crs"], direcao_esquerda=GRID.AnnotationDirection.Horizontal)
        grade, extensao = mapa.grid(), mapa.extent()
        self.assertLess(grade.intervalY(), grade.intervalX())
        norte = self.valor_central_da_grade(extensao.yMinimum(), extensao.yMaximum(), grade.intervalY(), grade.offsetY())
        self.assertIn(self.numero_formatado(norte) + " N", self.textos_svg(layout))

    def test_parcela_de_vinte_centimetros_nao_repete_coordenadas_por_arredondamento(self):
        dados = self.substituir_retangulo(self.dados(), 0.2, 0.2)
        layout, mapa = self.criar(dados)
        grade, extensao = mapa.grid(), mapa.extent()
        self.assertLess(grade.intervalX(), 1)
        self.assertLess(grade.intervalY(), 1)
        precisao = grade.annotationPrecision()
        self.assertGreater(precisao, 0)
        self.conferir_grade(mapa, dados["crs"], precisao=precisao)
        textos = self.textos_svg(layout)
        for eixo, minimo, maximo, intervalo, deslocamento in (
                ("E", extensao.xMinimum(), extensao.xMaximum(), grade.intervalX(), grade.offsetX()),
                ("N", extensao.yMinimum(), extensao.yMaximum(), grade.intervalY(), grade.offsetY())):
            with self.subTest(eixo=eixo):
                primeiro = math.ceil((minimo - deslocamento) / intervalo)
                ultimo = math.floor((maximo - deslocamento) / intervalo)
                valores = [deslocamento + i * intervalo for i in range(primeiro, ultimo + 1)]
                self.assertGreaterEqual(len(valores), 2)
                esperados = {self.numero_formatado(valor, precisao) + " " + eixo for valor in valores}
                self.assertEqual(len(esperados), len(valores), "Coordenadas distintas receberam o mesmo rótulo.")
                self.assertGreaterEqual(len(esperados.intersection(textos)), 2,
                                        "O SVG não contém pelo menos dois rótulos distintos para o eixo.")

    def test_reabertura_e_rotacao_preservam_configuracao_e_sufixos_da_grade(self):
        dados = self.dados()
        originais = []
        for tipo, orientacao in (("cadastral", "Retrato"), ("tematico", "Paisagem")):
            layout, mapa = self.criar(dados, tipo, "A4", orientacao)
            originais.append((layout.name(), mapa.id(), self.assinatura_grade(mapa)))
        with tempfile.TemporaryDirectory() as pasta:
            caminho = Path(pasta) / "grades.qgz"
            self.assertTrue(self.project.write(str(caminho)))
            reaberto = QgsProject()
            try:
                self.assertTrue(reaberto.read(str(caminho)))
                layouts.restaurar_vinculos_orientacao(reaberto)
                for nome, mapa_id, assinatura in originais:
                    with self.subTest(layout=nome):
                        mapa = reaberto.layoutManager().layoutByName(nome).itemById(mapa_id)
                        self.conferir_grade(mapa, dados["crs"])
                        self.assertEqual(self.assinatura_grade(mapa), assinatura)
                        escala = mapa.scale()
                        mapa.setMapRotation(31)
                        mapa.setItemRotation(7)
                        self.assertEqual(self.assinatura_grade(mapa), assinatura)
                        self.assertAlmostEqual(mapa.scale(), escala, places=7)
            finally:
                reaberto.clear()

    def test_atualizar_migra_grade_legada_uma_vez_sem_alterar_extensao_escala_ou_posicao(self):
        dados = self.dados()
        layout, mapa = self.criar(dados)
        self.tornar_legada(mapa)
        antes = self.assinatura_mapa(mapa)
        self.assertTrue(layouts.atualizar_layout(layout, dados))
        self.conferir_grade(mapa, dados["crs"])
        self.assertEqual(self.assinatura_mapa(mapa), antes)
        # Depois da migração, respeitar ajustes manuais em uma grade já atual.
        mapa.grid().setCrossLength(2.4)
        mapa.grid().setGridLineWidth(0.23)
        atual = self.assinatura_grade(mapa)
        self.assertTrue(layouts.atualizar_layout(layout, dados))
        self.assertEqual(self.assinatura_grade(mapa), atual)
        self.assertEqual(self.assinatura_mapa(mapa), antes)

    def test_exportar_migra_grade_tematica_legada_sem_modificar_o_enquadramento(self):
        dados = self.dados(personalizado=True)
        layout, mapa = self.criar(dados, "tematico")
        self.tornar_legada(mapa)
        antes = self.assinatura_mapa(mapa)
        with patch.object(QgsLayoutExporter, "exportToPdf", return_value=QgsLayoutExporter.ExportResult.Success) as exportar:
            resultado = layouts.exportar_pdf_alta_resolucao(layout, "grade_tematica.pdf")
        self.assertEqual(resultado, "grade_tematica.pdf")
        exportar.assert_called_once()
        self.conferir_grade(mapa, dados["crs"])
        self.assertEqual(self.assinatura_mapa(mapa), antes)

    def avaliar_rotulo(self, mapa, eixo, valor):
        contexto = mapa.grid().createExpressionContext()
        escopo = QgsExpressionContextScope()
        escopo.setVariable("grid_axis", eixo)
        escopo.setVariable("grid_number", valor)
        contexto.appendScope(escopo)
        expressao = QgsExpression(mapa.grid().annotationExpression())
        self.assertFalse(expressao.hasParserError(), expressao.parserErrorString())
        resultado = expressao.evaluate(contexto)
        self.assertFalse(expressao.hasEvalError(), expressao.evalErrorString())
        return resultado

    def test_margem_de_dez_milimetros_reage_a_zoom_e_giro_sem_reconfigurar_grade(self):
        dados = self.dados()
        for tipo in ("cadastral", "tematico"):
            _, mapa = self.criar(dados, tipo)
            escala = mapa.scale()
            expressao_original = mapa.grid().annotationExpression()
            for giro, ampliacao in ((0, 1), (31, 1.4), (-27, 0.7)):
                mapa.setScale(escala * ampliacao)
                mapa.setMapRotation(giro)
                cantos = mapa.visibleExtentPolygon()
                for eixo, fim, comprimento in (
                        ("x", cantos[1], mapa.sizeWithUnits().width()),
                        ("y", cantos[3], mapa.sizeWithUnits().height())):
                    for distancia, visivel in ((9.8, False), (10.2, True),
                                               (comprimento / 2, True),
                                               (comprimento - 10.2, True),
                                               (comprimento - 9.8, False)):
                        with self.subTest(tipo=tipo, giro=giro, eixo=eixo, distancia=distancia):
                            # Pontos independentes nas bordas nativas do QGIS,
                            # em distâncias físicas da folha já redimensionada.
                            fracao = distancia / comprimento
                            e = cantos[0].x() + (fim.x() - cantos[0].x()) * fracao
                            n = cantos[0].y() + (fim.y() - cantos[0].y()) * fracao
                            valor = e if eixo == "x" else n
                            rotulo = self.avaliar_rotulo(mapa, eixo, valor)
                            esperado = (self.numero_formatado(valor, mapa.grid().annotationPrecision())
                                        + (" E" if eixo == "x" else " N")) if visivel else ""
                            self.assertEqual(rotulo, esperado)
                self.assertEqual(mapa.grid().annotationExpression(), expressao_original)

    def test_svg_retrato_omite_coordenadas_dos_cantos_e_preserva_as_centrais(self):
        layout, mapa = self.criar(self.dados(), "tematico")
        grade = mapa.grid()
        expressao_com_margem = grade.annotationExpression()
        escala = mapa.scale()
        for giro, ampliacao in ((0, 1), (31, 1.4)):
            with self.subTest(giro=giro, ampliacao=ampliacao):
                mapa.setScale(escala * ampliacao)
                mapa.setMapRotation(giro)
                cantos = mapa.visibleExtentPolygon()
                e_canto = cantos[0].x() + (cantos[1].x() - cantos[0].x()) * 2 / mapa.sizeWithUnits().width()
                n_canto = cantos[0].y() + (cantos[3].y() - cantos[0].y()) * 2 / mapa.sizeWithUnits().height()
                grade.setOffsetX(e_canto % grade.intervalX())
                grade.setOffsetY(n_canto % grade.intervalY())
                e_meio = self.valor_central_da_grade(min(cantos[0].x(), cantos[1].x()),
                    max(cantos[0].x(), cantos[1].x()), grade.intervalX(), grade.offsetX())
                n_meio = self.valor_central_da_grade(min(cantos[0].y(), cantos[3].y()),
                    max(cantos[0].y(), cantos[3].y()), grade.intervalY(), grade.offsetY())
                rotulos_cantos = {self.numero_formatado(e_canto) + " E", self.numero_formatado(n_canto) + " N"}
                grade.setAnnotationExpression(layouts.EXPRESSAO_COORDENADA_GRADE.format(precisao=0))
                mapa.refresh()
                # Comprova que os rótulos realmente seriam desenhados sem a
                # margem, em vez de aceitar um SVG sem anotações como sucesso.
                self.assertTrue(rotulos_cantos.issubset(self.textos_svg(layout)))
                grade.setAnnotationExpression(expressao_com_margem)
                mapa.refresh()
                textos = self.textos_svg(layout)
                self.assertTrue(rotulos_cantos.isdisjoint(textos))
                self.assertIn(self.numero_formatado(e_meio) + " E", textos)
                self.assertIn(self.numero_formatado(n_meio) + " N", textos)

    def test_paisagem_e_layout_sem_orientacao_preservam_expressao_original(self):
        dados = self.dados()
        for tipo in ("cadastral", "tematico"):
            layout, mapa = self.criar(dados, tipo, orientacao="Paisagem")
            esperado = layouts.EXPRESSAO_COORDENADA_GRADE.format(precisao=mapa.grid().annotationPrecision())
            self.assertEqual(mapa.grid().annotationExpression(), esperado)
            layout.removeCustomProperty("agrimensura/orientacao_folha")
            layouts._configurar_grade_coordenadas(mapa, mapa.extent())
            self.assertEqual(mapa.grid().annotationExpression(), esperado)


if __name__ == "__main__":
    unittest.main()
