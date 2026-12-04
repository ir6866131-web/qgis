"""Auditoria entre arquivos entregues e texto efetivamente renderizado pelo QGIS.

As tolerâncias são só de arredondamento documental: 2 casas na planta/TXT/Word,
3 no CSV, 8 decimais geográficos e meio segundo de arco no DMS da planta.
Não são critérios de precisão de levantamento. O oráculo plano usa os pontos
da geometria; nenhuma função de formatação de produção serve de esperado.
"""
import csv
from hashlib import sha256
import importlib
import json
import math
from pathlib import Path
import re
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from tests import test_layout_outputs as fixtures
from tests.test_geometry_logic import QGIS_APP, RAIZ_PLUGIN, modulo_dialogo
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
    QgsField, QgsGeometry, QgsLayoutExporter, QgsLayoutItemAttributeTable,
    QgsLayoutItemLabel, QgsLayoutUtils, QgsPointXY, QgsProject, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QFont, QFontDatabase, QFontMetricsF


memorial = importlib.import_module(f"{RAIZ_PLUGIN.name}.memorial_builder")
layouts = fixtures.modulo_layout
NS_WORD = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
CAMPOS_TABELA = (
    "Ini", "Fim", "Azimute", "Rumo", "Angulo", "Dist_m", "Norte_m", "Leste_m",
    "Latitude", "Longitude", "Limite", "Confront",
)
NUMERO = r"[-+\d.,]+"
NARRATIVA = re.compile(
    r"deste, segue pelo limite (?P<limite>.*?), confrontando com (?P<confrontante>.*?), "
    r"com azimute de quadrícula de (?P<azimute>.*?) \(rumo (?P<rumo>.*?)\) "
    rf"e distância plana de (?P<distancia>{NUMERO}) m, "
    r"ângulo interno no vértice (?P<inicio>\S+) de (?P<angulo>.*?), "
    r"até o vértice (?P<fim>\S+), "
    rf"de coordenadas N (?P<norte>{NUMERO}) m e E (?P<leste>{NUMERO}) m, "
    rf"latitude (?P<latitude>{NUMERO})° e longitude (?P<longitude>{NUMERO})°;"
)


def compacto(texto):
    """Desconsidera apenas quebras de linha/espaços criados pelo wrapping."""
    return re.sub(r"\s+", "", str(texto))


def decimal_br(texto):
    return float(str(texto).replace(".", "").replace(",", "."))


def dms(texto):
    resultado = re.fullmatch(r"(\d+)°(\d{2})['′](\d{2})[\"″](?: ([NSEW]{1,2}))?", texto)
    if not resultado:
        raise AssertionError(f"DMS ilegível/incompleto: {texto!r}")
    graus, minutos, segundos = map(int, resultado.groups()[:3])
    if not 0 <= minutos < 60 or not 0 <= segundos < 60:
        raise AssertionError(f"DMS sem normalização: {texto!r}")
    return graus + minutos / 60 + segundos / 3600, resultado.group(4)


class DocumentConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.projeto = QgsProject.instance()
        self.projeto.clear()
        self.temporario = tempfile.TemporaryDirectory()
        self.pasta = Path(self.temporario.name)
        fonte_anterior = QFont(QGIS_APP.font())
        self.addCleanup(QGIS_APP.setFont, fonte_anterior)
        for nome in ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"):
            caminho = Path("C:/Windows/Fonts") / nome
            if caminho.is_file():
                font_id = QFontDatabase.addApplicationFont(str(caminho))
                if font_id >= 0:
                    self.addCleanup(QFontDatabase.removeApplicationFont, font_id)
        QGIS_APP.setFont(QFont("Arial", 9))
        self.identificacao = {
            "imovel": "Sítio Ipê & Aroeira", "proprietario": "Lúcia & Filhos",
            "matricula": "23.456 / 7", "municipio": "Itapecerica / MG",
            "responsavel": "Ana Rios", "crea": "MG 123456", "art_rrt": "ART-2468",
            "fontes": "Levantamento de conferência", "data_referencia": "04/12/2026",
        }

    def tearDown(self):
        self.projeto.clear()
        self.temporario.cleanup()

    def criar_dados(self, deslocamentos=None, **opcoes):
        if deslocamentos is None:
            deslocamentos = [
                (0.1234, 0.2345), (135.7891, 19.8765), (187.4321, 121.5432),
                (121.9876, 236.7891), (-27.6543, 190.1234), (-78.7654, 73.4567),
            ]
        pontos = [QgsPointXY(500000 + e, 7400000 + n) for e, n in deslocamentos]
        camada = QgsVectorLayer("Polygon?crs=EPSG:31983", "Matriz documental", "memory")
        feicao = QgsFeature(camada.fields())
        feicao.setGeometry(QgsGeometry.fromPolygonXY([pontos + [pontos[0]]]))
        self.assertTrue(camada.dataProvider().addFeatures([feicao])[0])
        camada.updateExtents()
        self.projeto.addMapLayer(camada)
        feicao = next(camada.getFeatures())
        dados = modulo_dialogo.processar_poligonal(feicao, camada.crs(), camada.crs(), **opcoes)
        dados.update(camada_origem_id=camada.id(), feicao_origem_id=feicao.id())
        return dados, camada

    def numero(self, texto, esperado, casas):
        self.assertRegex(str(texto), rf"^-?\d[\d.]*,\d{{{casas}}}$")
        self.assertAlmostEqual(decimal_br(texto), esperado, delta=0.5 * 10 ** -casas + 1e-8)

    def angulo(self, texto, esperado, circular=False):
        observado, sufixo = dms(texto)
        self.assertIsNone(sufixo)
        diferenca = observado - esperado
        if circular:
            diferenca = (diferenca + 180) % 360 - 180
        self.assertLessEqual(abs(diferenca), 0.5 / 3600 + 1e-10)

    def rumo(self, texto, azimute):
        observado, quadrante = dms(texto)
        self.assertLessEqual(observado, 90)
        self.assertIn(quadrante, ("N", "E", "S", "W", "NE", "SE", "SW", "NW"))
        if quadrante in ("N", "S"):
            self.assertEqual(observado, 0)
        elif quadrante in ("E", "W"):
            self.assertEqual(observado, 90)
        por_quadrante = {
            "N": 0, "E": 90, "S": 180, "W": 270, "NE": observado,
            "SE": 180 - observado, "SW": 180 + observado, "NW": 360 - observado,
        }
        diferenca = (por_quadrante[quadrante] - azimute + 180) % 360 - 180
        self.assertLessEqual(abs(diferenca), 0.5 / 3600 + 1e-10)

    def oraculo(self, dados, camada):
        """Recalcula a partir do anel, usando turnos vetoriais para ângulos."""
        origem = camada.getFeature(dados["feicao_origem_id"]).geometry().asPolygon()[0][:-1]
        pontos = [(v["leste"], v["norte"]) for v in dados["vertices"]]
        self.assertEqual(set(pontos), {(p.x(), p.y()) for p in origem})
        e0, n0 = pontos[0]
        area_dupla = math.fsum(
            (e - e0) * (nn - n0) - (en - e0) * (n - n0)
            for (e, n), (en, nn) in zip(pontos, pontos[1:] + pontos[:1])
        )
        sentido = math.copysign(1, area_dupla)
        self.assertAlmostEqual(dados["area_m2"], abs(area_dupla) / 2, delta=1e-6)
        self.assertAlmostEqual(dados["area_ha"], abs(area_dupla) / 20000, delta=1e-10)
        transformacao = QgsCoordinateTransform(camada.crs(), QgsCoordinateReferenceSystem("EPSG:4674"), self.projeto)
        esperado = []
        for indice, ((e, n), (en, nn)) in enumerate(zip(pontos, pontos[1:] + pontos[:1])):
            anterior = pontos[indice - 1]
            entrada = (e - anterior[0], n - anterior[1])
            saida = (en - e, nn - n)
            turno = math.atan2(entrada[0] * saida[1] - entrada[1] * saida[0],
                               entrada[0] * saida[0] + entrada[1] * saida[1])
            interno = math.degrees(math.pi - sentido * turno)
            azimute = (90 - math.degrees(math.atan2(nn - n, en - e))) % 360
            geo = transformacao.transform(QgsPointXY(en, nn))
            segmento = dados["segmentos"][indice]
            self.assertEqual(segmento["inicio"]["id"], dados["vertices"][indice]["id"])
            self.assertEqual(segmento["fim"]["id"], dados["vertices"][(indice + 1) % len(pontos)]["id"])
            self.assertAlmostEqual(segmento["distancia_m"], math.dist((e, n), (en, nn)), delta=1e-8)
            self.assertAlmostEqual(segmento["angulo_interno_graus"], interno, delta=1e-8)
            self.assertLess(abs((segmento["azimute_graus"] - azimute + 180) % 360 - 180), 1e-8)
            self.assertAlmostEqual(segmento["fim"]["latitude"], geo.y(), delta=1e-12)
            self.assertAlmostEqual(segmento["fim"]["longitude"], geo.x(), delta=1e-12)
            esperado.append({
                "inicio": segmento["inicio"]["id"], "fim": segmento["fim"]["id"],
                "norte": nn, "leste": en, "distancia": math.dist((e, n), (en, nn)),
                "latitude": geo.y(), "longitude": geo.x(), "azimute": azimute,
                "angulo": interno, "limite": segmento["tipo_limite"],
                "confrontante": segmento["confrontante"],
            })
        self.assertAlmostEqual(dados["perimetro_m"], math.fsum(s["distancia"] for s in esperado), delta=1e-7)
        return esperado

    def conferir_narrativa(self, texto, esperado):
        trechos = [trecho.groupdict() for trecho in NARRATIVA.finditer(texto)]
        self.assertEqual(len(trechos), len(esperado), "Alinhamento ausente/repetido no arquivo do memorial")
        for indice, (trecho, linha) in enumerate(zip(trechos, esperado)):
            with self.subTest(alinhamento=indice, arquivo="memorial"):
                for chave in ("inicio", "fim", "limite", "confrontante"):
                    self.assertEqual(trecho[chave], linha[chave])
                for chave in ("norte", "leste", "distancia"):
                    self.numero(trecho[chave], linha[chave], 2)
                for chave in ("latitude", "longitude"):
                    self.numero(trecho[chave], linha[chave], 8)
                self.angulo(trecho["azimute"], linha["azimute"], circular=True)
                self.angulo(trecho["angulo"], linha["angulo"])
                self.rumo(trecho["rumo"], linha["azimute"])
        primeiro = re.search(
            r"Inicia-se a descrição deste perímetro no vértice (\S+), "
            rf"de coordenadas N ({NUMERO}) m e E ({NUMERO}) m, latitude ({NUMERO})° "
            rf"e longitude ({NUMERO})°;", texto)
        self.assertIsNotNone(primeiro)
        # O destino da última linha deve ser o mesmo primeiro ponto descrito.
        self.assertEqual(primeiro.group(1), esperado[0]["inicio"])
        for numero, chave in zip(primeiro.groups()[1:], ("norte", "leste", "latitude", "longitude")):
            self.numero(numero, esperado[-1][chave], 8 if chave in ("latitude", "longitude") else 2)

    def exportar_documentos(self, dados, esperado):
        conteudo = memorial.construir_memorial(dados, self.identificacao)
        memorial.exportar_txt(conteudo, self.pasta / "memorial.txt")
        memorial.exportar_docx(conteudo, self.pasta / "memorial.docx")
        memorial.exportar_roteiro_csv(dados, self.pasta / "roteiro.csv")
        txt = (self.pasta / "memorial.txt").read_text(encoding="utf-8")
        with ZipFile(self.pasta / "memorial.docx") as pacote:
            xml = pacote.read("word/document.xml")
            documento = ET.fromstring(xml)
        # Usa parágrafos reais do pacote Word; ignora apenas a disposição em células.
        docx = "\n".join("".join(t.text or "" for t in p.findall(".//w:t", NS_WORD))
                         for p in documento.findall(".//w:p", NS_WORD))
        self.assertIn(b"L\xc3\xbacia &amp; Filhos", xml)
        for tipo, texto in (("TXT", txt), ("DOCX XML", docx)):
            with self.subTest(documento=tipo):
                for chave in ("imovel", "proprietario", "matricula", "municipio"):
                    self.assertIn(self.identificacao[chave], texto)
                self.assertIn("EPSG:31983", texto)
                self.assertIn("EPSG:4674", texto)
                self.assertIn(dados["crs_descricao"], texto)
                resumo = re.search(rf"Área planimétrica no SRC:?\s+({NUMERO}) m² \(({NUMERO}) ha\)", texto)
                self.assertIsNotNone(resumo)
                self.numero(resumo.group(1), dados["area_m2"], 2)
                self.numero(resumo.group(2), dados["area_ha"], 4)
                perimetro = re.search(rf"Perímetro planimétrico no SRC:?\s+({NUMERO}) m", texto)
                self.assertIsNotNone(perimetro)
                self.numero(perimetro.group(1), dados["perimetro_m"], 2)
                self.conferir_narrativa(texto, esperado)
        with (self.pasta / "roteiro.csv").open(encoding="utf-8-sig", newline="") as arquivo:
            csv_linhas = list(csv.DictReader(arquivo, delimiter=";"))
        self.assertEqual(len(csv_linhas), len(esperado))
        for indice, (linha, item) in enumerate(zip(csv_linhas, esperado)):
            with self.subTest(alinhamento=indice, arquivo="CSV"):
                for coluna, chave in (("Vértice inicial", "inicio"), ("Vértice final", "fim"),
                        ("Tipo de limite", "limite"), ("Confrontante", "confrontante")):
                    self.assertEqual(linha[coluna], item[chave])
                for coluna, chave in (("Norte final (m)", "norte"), ("Leste final (m)", "leste"), ("Distância (m)", "distancia")):
                    self.numero(linha[coluna], item[chave], 3)
                for coluna, chave in (("Latitude final (graus decimais)", "latitude"), ("Longitude final (graus decimais)", "longitude")):
                    self.numero(linha[coluna], item[chave], 8)
                self.angulo(linha["Azimute"], item["azimute"], circular=True)
                self.rumo(linha["Rumo"], item["azimute"])
                self.angulo(linha["Ângulo interno no vértice inicial"], item["angulo"])
                self.assertEqual(linha["SRC das coordenadas planas"], "EPSG:31983")
                self.assertEqual(linha["SRC das coordenadas geográficas"], "EPSG:4674")
                self.assertEqual(linha["Definição WKT do SRC plano"], dados["crs"].toWkt())
                self.assertEqual(linha["Tipo do vértice inicial"], dados["segmentos"][indice]["inicio"]["tipo"])
                self.assertEqual(linha["Método de cálculo"], dados["metodo_calculo"])
        return txt, docx, csv_linhas

    def conferir_planta(self, dados, esperado, formato, orientacao):
        layout = layouts.gerar_layout(dados, self.identificacao,
            nome=f"Auditoria {formato} {orientacao}", formato_folha=formato, orientacao_folha=orientacao)
        mapa = layout.itemById("agrimensura_mapa_principal")
        self.assertEqual(mapa.crs(), dados["crs"])
        page = layout.pageCollection().page(0).pageSize()
        largura, altura = ((210, 297) if formato == "A4" else (297, 420))
        if orientacao == "Paisagem":
            largura, altura = altura, largura
        self.assertAlmostEqual(page.width(), largura, places=4)
        self.assertAlmostEqual(page.height(), altura, places=4)
        tabelas = [t for t in layout.multiFrames() if isinstance(t, QgsLayoutItemAttributeTable)]
        self.assertEqual(len(tabelas), 1)
        tabela = tabelas[0]
        camada = layouts._camada_vinculada_ao_layout(layout, "roteiro_completo")
        self.assertIsNotNone(camada)
        self.assertEqual(tabela.vectorLayer().id(), camada.id())
        self.assertEqual(camada.crs(), dados["crs"])
        colunas = tabela.columns()
        for indice, campo in enumerate(CAMPOS_TABELA):
            if indice < 2 and colunas[indice].attribute() != campo:
                self.assertTrue(colunas[indice].attribute().startswith(f'CASE WHEN "{campo}" = '))
            else:
                self.assertEqual(colunas[indice].attribute(), campo)
        self.assertTrue(all(c.heading() and c.width() > 0 for c in tabela.columns()))
        self.assertFalse(tabela.filterFeatures())
        self.assertEqual(tabela.featureFilter(), "")
        self.assertFalse(tabela.displayOnlyVisibleFeatures())
        self.assertFalse(tabela.filterToAtlasFeature())
        self.assertFalse(tabela.uniqueRowsOnly())
        self.assertEqual(len(tabela.sortColumns()), 0)
        self.assertEqual(tabela.maximumNumberOfFeatures(), len(esperado))
        registros = list(camada.getFeatures())
        self.assertEqual(len(registros), len(esperado))
        conteudo = tabela.contents()
        self.assertEqual(len(conteudo), len(esperado))
        for indice, (feicao, item) in enumerate(zip(registros, esperado)):
            with self.subTest(alinhamento=indice, arquivo="tabela real"):
                self.assertEqual([str(valor).replace("\n", "") for valor in conteudo[indice]],
                                 [feicao[campo] for campo in CAMPOS_TABELA])
                for coluna, chave in (("Ini", "inicio"), ("Fim", "fim"), ("Limite", "limite"), ("Confront", "confrontante")):
                    self.assertEqual(feicao[coluna], item[chave])
                for coluna, chave in (("Norte_m", "norte"), ("Leste_m", "leste"), ("Dist_m", "distancia")):
                    self.numero(feicao[coluna], item[chave], 2)
                self.angulo(feicao["Azimute"], item["azimute"], circular=True)
                self.rumo(feicao["Rumo"], item["azimute"])
                self.angulo(feicao["Angulo"], item["angulo"])
                for coluna, chave, sufixos in (("Latitude", "latitude", ("N", "S")), ("Longitude", "longitude", ("E", "W"))):
                    valor, sufixo = dms(feicao[coluna])
                    self.assertIn(sufixo, sufixos)
                    valor *= -1 if sufixo in ("S", "W") else 1
                    self.assertAlmostEqual(valor, item[chave], delta=0.5 / 3600 + 1e-10)
                pontos = feicao.geometry().asPolyline()
                self.assertEqual(len(pontos), 2)
                inicio = dados["vertices"][indice]
                self.assertAlmostEqual(pontos[0].x(), inicio["leste"], delta=1e-8)
                self.assertAlmostEqual(pontos[0].y(), inicio["norte"], delta=1e-8)
                self.assertAlmostEqual(pontos[1].x(), item["leste"], delta=1e-8)
                self.assertAlmostEqual(pontos[1].y(), item["norte"], delta=1e-8)

        # A presença do ID no XML SVG não prova que o pintor PDF não o cortou.
        # Mede cada linha apresentada em resolução alta, sem chamar o medidor
        # de produção, e exige que caiba no espaço físico da coluna impressa.
        formato_texto = tabela.contentTextFormat()
        self.assertGreaterEqual(formato_texto.size(), 7)
        fonte_medicao = QFont(formato_texto.font())
        fonte_medicao.setPixelSize(1000)
        metrica = QFontMetricsF(fonte_medicao)
        mm_por_pixel = formato_texto.size() * 25.4 / (72 * 1000)
        for linha in conteudo:
            for indice in (0, 1):
                for trecho in str(linha[indice]).splitlines():
                    largura_texto = metrica.horizontalAdvance(trecho) * mm_por_pixel
                    self.assertLessEqual(largura_texto, colunas[indice].width() - 0.1,
                        f"ID será cortado na impressão: {trecho!r} ({largura_texto:.3f}mm) "
                        f"na coluna de {colunas[indice].width():.3f}mm")

        settings = QgsLayoutExporter.SvgExportSettings()
        settings.textRenderFormat = Qgis.TextRenderFormat.AlwaysText
        settings.dpi = 96
        self.assertEqual(QgsLayoutExporter(layout).exportToSvg(str(self.pasta / "planta.svg"), settings), QgsLayoutExporter.ExportResult.Success)
        paginas = []
        for indice in range(layout.pageCollection().pageCount()):
            caminho = self.pasta / ("planta.svg" if indice == 0 else f"planta_{indice + 1}.svg")
            self.assertTrue(caminho.is_file(), f"Folha {indice + 1} não exportada")
            arvore = ET.parse(caminho)
            textos = ["".join(no.itertext()) for no in arvore.iter() if no.tag.rsplit("}", 1)[-1] == "text"]
            self.assertTrue(textos, "SVG não contém texto real para auditoria")
            paginas.append(compacto("".join(textos)))
        # Comprova cada linha inteira, na folha/frame efetivamente responsável por ela.
        contexto = QgsLayoutUtils.createRenderContextForLayout(layout, None)
        fim_anterior = 0
        for indice in range(tabela.frameCount()):
            inicio, fim = tabela.rowRange(contexto, indice)
            self.assertEqual(inicio, fim_anterior)
            self.assertGreater(fim, inicio)
            pagina = tabela.frame(indice).page()
            self.assertGreaterEqual(pagina, 0)
            frame = tabela.frame(indice)
            self.assertTrue(frame.isVisible())
            self.assertFalse(frame.excludeFromExports())
            posicao, tamanho = frame.pagePositionWithUnits(), frame.sizeWithUnits()
            folha = layout.pageCollection().page(pagina).pageSize()
            self.assertGreaterEqual(posicao.x(), -0.1)
            self.assertGreaterEqual(posicao.y(), -0.1)
            self.assertLessEqual(posicao.x() + tamanho.width(), folha.width() + 0.1)
            self.assertLessEqual(posicao.y() + tamanho.height(), folha.height() + 0.1)
            for linha in conteudo[inicio:fim]:
                self.assertIn(compacto("".join(map(str, linha))), paginas[pagina],
                    f"Linha {linha[0]} → {linha[1]} não foi integralmente renderizada na folha {pagina + 1}")
            fim_anterior = fim
        self.assertEqual(fim_anterior, len(esperado))

        for identificador, chave, unidade in (("agrimensura_area_perimetro", "area_m2", "m²"),
                ("agrimensura_area_hectares", "area_ha", "ha"), ("agrimensura_perimetro_valor", "perimetro_m", "m")):
            texto = layout.itemById(identificador).text()
            self.assertTrue(texto.endswith(" " + unidade))
            self.numero(texto[:-(len(unidade) + 1)], dados[chave], 2)
            self.assertIn(compacto(texto), paginas[0])
        cadastro = "\n".join(item.text() for item in layout.items() if isinstance(item, QgsLayoutItemLabel))
        todas_paginas = "\n".join(paginas)
        for chave in ("imovel", "proprietario", "matricula", "municipio"):
            self.assertIn(compacto(self.identificacao[chave]), compacto(cadastro))
            self.assertIn(compacto(self.identificacao[chave]), todas_paginas)
        referencia = layout.itemById("agrimensura_referencia_cartografica").text()
        self.assertIn("EPSG:31983", referencia)
        self.assertIn(compacto(dados["crs_descricao"]), paginas[0])
        self.assertIn("EPSG:31983", paginas[0])

        vertices = layouts._camada_vinculada_ao_layout(layout, "vertices")
        self.assertIn(vertices.id(), [camada.id() for camada in mapa.layers()])
        self.assertEqual({f["vertex_id"] for f in vertices.getFeatures()}, {v["id"] for v in dados["vertices"]})
        por_id = {v["id"]: v for v in dados["vertices"]}
        for feicao in vertices.getFeatures():
            ponto = feicao.geometry().asPoint()
            self.assertAlmostEqual(ponto.x(), por_id[feicao["vertex_id"]]["leste"], delta=1e-8)
            self.assertAlmostEqual(ponto.y(), por_id[feicao["vertex_id"]]["norte"], delta=1e-8)
        rotulos = [item for item in layout.items() if isinstance(item, QgsLayoutItemLabel)]
        ids_rotulados = set()
        segmentos_rotulados = set()
        for item in rotulos:
            vertex_id = item.customProperty("agrimensura/vertex_id", "")
            segmento_id = item.customProperty("agrimensura/segment_id", "")
            if vertex_id or segmento_id:
                self.assertTrue(item.isVisible())
                self.assertFalse(item.excludeFromExports())
            if vertex_id:
                ids_rotulados.add(vertex_id)
                self.assertEqual(item.text(), vertex_id)
                self.assertIn(compacto(item.text()), paginas[0])
            if segmento_id:
                segmentos_rotulados.add(segmento_id)
                segmento = next(s for s in esperado if f"{s['inicio']}|{s['fim']}" == segmento_id)
                self.numero(item.text().removesuffix(" m"), segmento["distancia"], 2)
                self.assertIn(compacto(item.text()), paginas[0])
        self.assertTrue(ids_rotulados)
        if len(esperado) <= 6:
            self.assertEqual(ids_rotulados, {v["id"] for v in dados["vertices"]})
            self.assertEqual(segmentos_rotulados, {f"{s['inicio']}|{s['fim']}" for s in esperado})
        return layout, paginas

    def auditar(self, dados, camada, formato="A4", orientacao="Retrato"):
        original = bytes(camada.getFeature(dados["feicao_origem_id"]).geometry().asWkb())
        for indice, segmento in enumerate(dados["segmentos"], 1):
            segmento.update(tipo_limite=f"Cerca{indice:03d}", confrontante=f"Vizinho{indice:03d}")
        esperado = self.oraculo(dados, camada)
        arquivos = self.exportar_documentos(dados, esperado)
        layout, paginas = self.conferir_planta(dados, esperado, formato, orientacao)
        self.assertEqual(original, bytes(camada.getFeature(dados["feicao_origem_id"]).geometry().asWkb()))
        return arquivos, layout, paginas

    def test_a4_retrato_arquivos_e_todas_as_linhas_renderizadas(self):
        self.auditar(*self.criar_dados(), "A4", "Retrato")

    def test_a4_paisagem_arquivos_e_todas_as_linhas_renderizadas(self):
        self.auditar(*self.criar_dados(), "A4", "Paisagem")

    def test_a3_retrato_arquivos_e_todas_as_linhas_renderizadas(self):
        self.auditar(*self.criar_dados(), "A3", "Retrato")

    def test_a3_paisagem_arquivos_e_todas_as_linhas_renderizadas(self):
        self.auditar(*self.criar_dados(), "A3", "Paisagem")

    def test_concavo_preserva_angulo_reflexo_limites_e_fechamento(self):
        dados, camada = self.criar_dados([
            (0.1234, 0.2345), (260.55, 0.2345), (260.55, 80.8765),
            (90.3456, 80.8765), (90.3456, 230.4321), (0.1234, 230.4321),
        ])
        reflexos = [s["angulo_interno_graus"] for s in dados["segmentos"] if s["angulo_interno_graus"] > 180]
        self.assertEqual(reflexos, [270.0])
        self.auditar(dados, camada)

    def test_credenciado_inicia_no_norte_em_sentido_horario_sem_mudar_origem(self):
        dados, camada = self.criar_dados(codigo_credenciado="ab12", tipo_vertice="M", sequencia_inicial=101)
        self.identificacao["codigo_credenciado"] = "AB12"
        vertices = dados["vertices"]
        self.assertEqual([v["id"] for v in vertices], [f"AB12-M-{i}" for i in range(101, 107)])
        self.assertEqual((vertices[0]["norte"], vertices[0]["leste"]), max((v["norte"], v["leste"]) for v in vertices))
        self.assertEqual([v["indice_origem"] for v in vertices], [3, 2, 1, 0, 5, 4])
        arquivos, _, paginas = self.auditar(dados, camada, "A4", "Retrato")
        for texto in (*arquivos[:2], *paginas):
            if "AB12" in texto:
                self.assertNotIn("ab12", texto)
        self.assertTrue(all(linha["Tipo do vértice inicial"] == "M" for linha in arquivos[2]))

    def test_identificador_extenso_quebra_apenas_apresentacao_sem_perder_caracteres(self):
        # O prefixo/código livre da caderneta não tem limite contratual de tamanho.
        prefixo = "WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW"
        dados, camada = self.criar_dados(prefixo=prefixo)
        _, layout, _ = self.auditar(dados, camada)
        tabela = next(t for t in layout.multiFrames() if isinstance(t, QgsLayoutItemAttributeTable))
        self.assertTrue(all("\n" in linha[0] and "\n" in linha[1] for linha in tabela.contents()))
        roteiro = layouts._camada_vinculada_ao_layout(layout, "roteiro_completo")
        self.assertTrue(all("\n" not in f["Ini"] and f["Ini"].startswith(prefixo) for f in roteiro.getFeatures()))
        # Exportar, atualizar e serializar a planta não pode restaurar colunas
        # brutas nem invalidar expressões nativas de apresentação.
        layouts.exportar_pdf_alta_resolucao(layout, str(self.pasta / "antes_atualizacao.pdf"))
        expressoes = [c.attribute() for c in tabela.columns()]
        larguras = [c.width() for c in tabela.columns()]
        dados["segmentos"][0]["confrontante"] = "Vizinho atualizado"
        self.assertTrue(layouts.atualizar_layout(layout, dados))
        tabela.refreshAttributes()
        self.assertEqual([c.attribute() for c in tabela.columns()], expressoes)
        self.assertEqual([c.width() for c in tabela.columns()], larguras)
        self.assertEqual(tabela.contents()[0][-1], "Vizinho atualizado")
        for indice, linha in enumerate(tabela.contents()):
            self.assertEqual(linha[0].replace("\n", ""), dados["segmentos"][indice]["inicio"]["id"])
            self.assertEqual(linha[1].replace("\n", ""), dados["segmentos"][indice]["fim"]["id"])
        layouts.exportar_pdf_alta_resolucao(layout, str(self.pasta / "apos_atualizacao.pdf"))
        copia = layout.clone()  # O clone usa a serialização XML nativa do layout.
        copia.setName("Auditoria de persistência das quebras")
        self.assertTrue(self.projeto.layoutManager().addLayout(copia))
        tabela_copia = next(t for t in copia.multiFrames() if isinstance(t, QgsLayoutItemAttributeTable))
        tabela_copia.refreshAttributes()
        self.assertEqual([c.attribute() for c in tabela_copia.columns()], expressoes)
        self.assertEqual(tabela_copia.contents(), tabela.contents())

    def test_caderneta_ajustada_preserva_codigos_residuos_e_geometria_nas_pecas(self):
        calculo = modulo_dialogo.calcular_caderneta([
            {"vertice": f"P{i + 1:03d}", "angulo_graus": angulo, "distancia_m": distancia}
            for i, (angulo, distancia) in enumerate(zip(
                (90.001, 89.998, 90.004, 89.999), (101.125, 100.089, 101.130, 100.083)))
        ], 500000, 7400000, 17.321)
        pontos = [QgsPointXY(v["leste"], v["norte"]) for v in calculo["vertices"]]
        geometria = QgsGeometry.fromPolygonXY([pontos + [pontos[0]]])
        camada = QgsVectorLayer("Polygon?crs=EPSG:31983", "Caderneta documental", "memory")
        calculo["fingerprint_geometria"] = sha256(bytes(geometria.asWkb())).hexdigest()
        calculo["crs_wkt"] = camada.crs().toWkt()
        camada.dataProvider().addAttributes([QgsField("agrimensura_caderneta", QVariant.String)])
        camada.updateFields()
        feicao = QgsFeature(camada.fields())
        feicao.setGeometry(geometria)
        feicao["agrimensura_caderneta"] = json.dumps(calculo, allow_nan=False)
        self.assertTrue(camada.dataProvider().addFeatures([feicao])[0])
        camada.updateExtents()
        self.projeto.addMapLayer(camada)
        feicao = next(camada.getFeatures())
        dados = modulo_dialogo.processar_poligonal(feicao, camada.crs(), camada.crs())
        dados.update(camada_origem_id=camada.id(), feicao_origem_id=feicao.id())
        modulo_dialogo.anexar_caderneta_aos_dados(dados, camada, feicao)
        self.assertEqual([v["id"] for v in dados["vertices"]], ["P001", "P002", "P003", "P004"])
        fechamento = dados["fechamento_caderneta"]
        self.assertGreater(fechamento["erro_linear_m"], 0.001)
        self.assertAlmostEqual(fechamento["erro_angular_segundos"], 7.2, delta=1e-6)
        precisao_esperada = math.fsum((101.125, 100.089, 101.130, 100.083)) / fechamento["erro_linear_m"]
        self.assertAlmostEqual(fechamento["precisao_relativa"], precisao_esperada, delta=1e-7)
        arquivos, layout, paginas = self.auditar(dados, camada)
        for texto in arquivos[:2]:
            erro_angular = re.search(rf"erro angular observado de ({NUMERO})\"", texto)
            erro_linear = re.search(rf"erro linear observado de ({NUMERO}) m", texto)
            self.assertIsNotNone(erro_angular)
            self.assertIsNotNone(erro_linear)
            self.numero(erro_angular.group(1), fechamento["erro_angular_segundos"], 2)
            self.numero(erro_linear.group(1), fechamento["erro_linear_m"], 4)
            precisao = re.search(r"precisão relativa calculada 1:([\d.]+)", texto)
            self.assertIsNotNone(precisao)
            self.assertAlmostEqual(int(precisao.group(1).replace(".", "")), precisao_esperada, delta=0.5)
        for linha in arquivos[2]:
            self.numero(linha['Erro angular da caderneta (")'], fechamento["erro_angular_segundos"], 2)
            self.numero(linha["Erro linear da caderneta (m)"], fechamento["erro_linear_m"], 4)
            precisao = re.fullmatch(r"1:([\d.]+)", linha["Precisão relativa da caderneta"])
            self.assertIsNotNone(precisao)
            self.assertAlmostEqual(int(precisao.group(1).replace(".", "")), precisao_esperada, delta=0.5)
        referencia = layout.itemById("agrimensura_referencia_cartografica").text()
        valor_linear = re.search(rf"eL ({NUMERO}) m", referencia)
        self.assertIsNotNone(valor_linear)
        self.numero(valor_linear.group(1), fechamento["erro_linear_m"], 4)
        self.assertIn(compacto(valor_linear.group(0)), paginas[0])
        self.assertIn("eα+00°00'07\"", paginas[0])
        precisao = re.search(r"; 1:([\d.]+)\.", referencia)
        self.assertIsNotNone(precisao)
        self.assertAlmostEqual(int(precisao.group(1).replace(".", "")), precisao_esperada, delta=0.5)
        self.assertIn(compacto(precisao.group(0)), paginas[0])

    def test_denso_120_vertices_renderiza_cada_linha_sem_omissao_na_paginacao(self):
        deslocamentos = [(310.345 * math.cos(i * 2 * math.pi / 120),
                          210.789 * math.sin(i * 2 * math.pi / 120)) for i in range(120)]
        dados, camada = self.criar_dados(deslocamentos)
        arquivos, layout, paginas = self.auditar(dados, camada)
        self.assertEqual(len(arquivos[2]), 120)
        self.assertEqual((arquivos[2][-1]["Vértice inicial"], arquivos[2][-1]["Vértice final"]), ("V-120", "V-01"))
        self.assertGreater(layout.pageCollection().pageCount(), 2)
        # Marcadores únicos comprovam a presença impressa, e não só a camada cheia.
        todos = "\n".join(paginas)
        for indice in range(1, 121):
            self.assertEqual(todos.count(f"Vizinho{indice:03d}"), 1)


if __name__ == "__main__":
    unittest.main()
