"""Geração de planta técnica em QgsPrintLayout."""
from datetime import date
import base64
import json
import math
import re
import textwrap
import uuid
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QFontMetricsF
from qgis.core import (
    QgsProject, QgsPrintLayout, QgsLayoutItemMap, QgsLayoutItemLabel,
    QgsLayoutItemPolygon, QgsLayoutItemPolyline, QgsLayoutItemShape, QgsLayoutItemScaleBar,
    QgsLayoutItemLegend, QgsLayoutItemMapGrid,
    QgsLayoutItemAttributeTable, QgsLayoutFrame, QgsLayoutItemPage,
    QgsLayoutMultiFrame, QgsLayoutTable, QgsLayoutItem, QgsLayoutPoint,
    QgsLayoutSize, QgsUnitTypes, QgsVectorLayer, QgsField, QgsFeature,
    QgsGeometry, QgsPoint, QgsPointXY, QgsRectangle, QgsLayoutExporter, QgsWkbTypes,
    QgsFillSymbol, QgsMarkerSymbol, QgsSingleSymbolRenderer, QgsCsException,
    QgsLineSymbol, QgsTextFormat, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsLayoutUtils, QgsLayoutTableStyle, QgsLayoutItemMarker, QgsLayoutNorthArrowHandler, QgsLegendStyle,
    QgsSvgMarkerSymbolLayer, QgsExpression,
)
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QPolygonF
from .magnetic_model import declinacao_magnetica

COR_PRIMARIA = QColor("#344D42")
COR_DESTAQUE = QColor("#557563")
COR_LIMITE = QColor("#557563")
COR_PAINEL = QColor("#FFFFFF")
COR_BORDA = QColor("#D8DFDA")
COR_MOLDURA_MAPA = QColor("#D8DFDA")
COR_TEXTO = QColor("#303A34")
COR_TEXTO_SECUNDARIO = QColor("#6C776F")
COR_MARCO = QColor("#B38A63")
COR_SUPERFICIE = QColor("#F2F5F1")
COR_PREENCHIMENTO = QColor("#F3F6F1")
COR_CARIMBO = QColor("#F6F8F5")
NOME_IDENTIDADE = "VÉRTIA"
ASSINATURA_IDENTIDADE = "TOPOGRAFIA E TERRITÓRIO"
MARCADOR_CAMADA_TEMPORARIA = "agrimensura/layout_temporario"
LARGURA_MAPA_PRINCIPAL_MM = 245.0
REVISAO_GRADE_COORDENADAS = "1"
EXPRESSAO_COORDENADA_GRADE = (
    "format_number(@grid_number, {precisao}) || "
    "CASE WHEN @grid_axis = 'x' THEN ' E' ELSE ' N' END"
)


def _remover_camadas_temporarias(projeto):
    """Remove auxiliares órfãs, preservando as plantas ainda existentes."""
    referenciadas = set()
    for layout in projeto.layoutManager().printLayouts():
        for item in layout.items():
            if isinstance(item, QgsLayoutItemMap):
                referenciadas.update(camada.id() for camada in item.layers() if camada)
        for tabela in layout.multiFrames():
            if isinstance(tabela, QgsLayoutItemAttributeTable) and tabela.vectorLayer():
                referenciadas.add(tabela.vectorLayer().id())
    for camada in list(projeto.mapLayers().values()):
        if camada.customProperty(MARCADOR_CAMADA_TEMPORARIA, False) and camada.id() not in referenciadas:
            projeto.removeMapLayer(camada.id())


def _camada_vinculada_ao_layout(layout, papel):
    """Resolve auxiliares apenas do layout pedido, inclusive plantas antigas."""
    projeto = layout.project()
    identificador = layout.customProperty("agrimensura/camada_" + papel + "_id", "")
    if identificador:
        camada = projeto.mapLayer(identificador)
        if camada and camada.customProperty(MARCADOR_CAMADA_TEMPORARIA, "") == papel:
            return camada
    candidatas = []
    for item in layout.items():
        if isinstance(item, QgsLayoutItemMap):
            candidatas.extend(item.layers())
    for tabela in layout.multiFrames():
        if isinstance(tabela, QgsLayoutItemAttributeTable) and tabela.vectorLayer():
            candidatas.append(tabela.vectorLayer())
    return next((camada for camada in candidatas if camada and
                 camada.customProperty(MARCADOR_CAMADA_TEMPORARIA, "") == papel), None)


def _completar_paginas_roteiro(layout, tabela, quantidade, formato_folha, fator):
    """Acrescenta folhas até o último alinhamento caber, usando a altura real."""
    tabela.refresh()
    contexto = QgsLayoutUtils.createRenderContextForLayout(layout, None)
    largura, altura = _dimensoes_base(layout)
    retrato = largura < altura
    while not tabela.frameCount() or tabela.rowRange(contexto, tabela.frameCount() - 1)[1] < quantidade:
        if tabela.frameCount() > 1:
            inicio, fim = tabela.rowRange(contexto, tabela.frameCount() - 1)
            if fim <= inicio:
                raise ValueError(
                    "Uma linha do roteiro não cabe na folha. Reduza o texto de limite/confrontante "
                    "ou escolha uma folha maior."
                )
        pagina = QgsLayoutItemPage(layout)
        pagina.setPageSize(formato_folha, _orientacao_qgis(layout))
        layout.pageCollection().addPage(pagina)
        y = pagina.pos().y()
        numero = layout.pageCollection().pageCount()
        titulo = ("ROTEIRO PERIMÉTRICO E COORDENADAS" if not tabela.frameCount()
                  else "CONTINUAÇÃO DO ROTEIRO PERIMÉTRICO")
        _adicionar_cabecalho(
            layout, f"FOLHA {numero} — {titulo}",
            10 * fator, y + 25 * fator if retrato else y + 10 * fator,
            (largura - 20 if retrato else 310) * fator, 10 * fator, (10 if retrato else 13) * fator,
        )
        if layout.customProperty("agrimensura/identidade", "") == "vertia":
            _adicionar_assinatura_identidade(layout, (largura - 87) * fator, y + 8 * fator, fator)
            _adicionar_rodape_identidade(layout, formato_folha, fator, y, numero)
        quadro = QgsLayoutFrame(layout, tabela)
        topo = 40 if retrato else 25
        quadro.attemptMove(QgsLayoutPoint(10 * fator, y + topo * fator, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
        quadro.attemptResize(QgsLayoutSize((largura - 20) * fator, (altura - topo - 22) * fator, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
        quadro.setFrameEnabled(False)
        quadro.setFrameStrokeColor(COR_BORDA)
        tabela.addFrame(quadro)
        tabela.refresh()
    folha = layout.itemById("agrimensura_folha")
    if folha:
        total = layout.pageCollection().pageCount()
        folha.setText(f"FOLHA 1/{total}" if total > 1 else "FOLHA ÚNICA")
        for item in layout.items():
            if isinstance(item, QgsLayoutItemLabel):
                numero = item.customProperty("agrimensura/rodape_folha", None)
                if numero is not None:
                    item.setText(f"{formato_folha}  ·  {int(numero):02d}/{total:02d}")


def _adicionar_rotulo(
    layout, texto, x, y, largura, altura, tamanho=9, negrito=False, moldura=False,
    alinhamento=Qt.AlignmentFlag.AlignLeft, fundo=None, cor_texto=None,
    alinhamento_vertical=Qt.AlignmentFlag.AlignVCenter,
):
    item = QgsLayoutItemLabel(layout)
    item.setText(texto)
    fonte = QFont("Arial")
    # A planta é um documento técnico: textos menores ficam difíceis de ler
    # quando impressos. Os quadros compactos abaixo acomodam este mínimo.
    fonte.setPointSizeF(max(float(tamanho), 7.0))
    fonte.setBold(negrito)
    item.setFont(fonte)
    item.setFontColor(cor_texto or COR_TEXTO)
    item.setHAlign(alinhamento)
    item.setVAlign(alinhamento_vertical)
    item.setMargin(0.3)
    item.adjustSizeToText()
    item.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    item.attemptResize(QgsLayoutSize(largura, altura, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    minimalista = layout.customProperty("agrimensura/estilo", "") == "minimalista"
    item.setFrameEnabled(moldura and not minimalista)
    if moldura:
        item.setFrameStrokeColor(COR_BORDA)
    if fundo:
        item.setBackgroundEnabled(True)
        item.setBackgroundColor(fundo)
    layout.addLayoutItem(item)
    return item


def _adicionar_regra(layout, x, y, largura, cor=None, espessura=0.15):
    """Separação vetorial fina, legível também em impressão monocromática."""
    item = QgsLayoutItemShape(layout)
    item.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
    item.setSymbol(QgsFillSymbol.createSimple({
        "color": (cor or COR_BORDA).name(), "outline_style": "no",
    }))
    layout.addLayoutItem(item)
    item.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    item.attemptResize(QgsLayoutSize(largura, espessura, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    return item


def _adicionar_cabecalho(layout, texto, x, y, largura, altura, tamanho=8):
    """Títulos discretos na planta cadastral, sem faixas de cor repetidas."""
    if layout.customProperty("agrimensura/estilo", "") == "minimalista":
        item = _adicionar_rotulo(
            layout, texto, x, y, largura, altura, max(7.0, tamanho), True,
            cor_texto=COR_PRIMARIA,
        )
        _adicionar_regra(layout, x, y + altura - 0.3, largura)
        if layout.customProperty("agrimensura/identidade", "") == "vertia":
            pagina = layout.pageCollection().page(0)
            fator = _fator_layout(layout)
            _adicionar_regra(layout, x, y + altura - 0.3, min(largura, 11 * fator), COR_DESTAQUE, 0.3 * fator)
        return item
    return _adicionar_rotulo(
        layout, texto, x, y, largura, altura, tamanho, True, True,
        Qt.AlignmentFlag.AlignHCenter, COR_PRIMARIA, QColor("#FFFFFF"),
    )


def _adicionar_assinatura_identidade(layout, x, y, fator=1.0):
    """Marca em vetores nativos: permanece portátil ao salvar o projeto."""
    destaque = layout.customProperty("agrimensura/revisao_visual", "") == "3"
    cor_marca = QColor("#FFFFFF") if destaque else COR_DESTAQUE
    if destaque:
        _adicionar_regra(layout, x - 2 * fator, y - 2 * fator,
            81 * fator, COR_PRIMARIA, 15.5 * fator)
        _adicionar_regra(layout, x - 2 * fator, y - 2 * fator, 1.0 * fator,
            COR_MARCO, 15.5 * fator)
    escala = 9.0 * fator / 34.0
    pontos = ((4, 25), (8, 10), (21, 4), (29, 16), (22, 29))
    poligonal = QPolygonF([QPointF((px - 4) * escala, (py - 4) * escala) for px, py in pontos])
    simbolo = QgsLayoutItemPolyline(poligonal, layout)
    simbolo.setSymbol(QgsLineSymbol.createSimple({
        "line_color": cor_marca.name(), "line_width": str(2.2 * escala),
        "line_width_unit": "MM", "joinstyle": "round", "capstyle": "round",
    }))
    layout.addLayoutItem(simbolo)
    simbolo.attemptMove(QgsLayoutPoint(x + 4 * escala, y + 4 * escala, QgsUnitTypes.LayoutUnit.LayoutMillimeters), False)
    simbolo.setCustomProperty("agrimensura/identidade_elemento", "poligonal")
    for indice, (px, py) in enumerate(pontos):
        diametro = (5.2 if indice == 0 else 3.3) * escala
        no = _adicionar_amostra_legenda(
            layout, x + px * escala - diametro / 2, y + py * escala - diametro / 2,
            diametro, diametro, COR_MARCO if indice == 0 else cor_marca, "circulo",
        )
        no.setCustomProperty("agrimensura/identidade_elemento", "marco")
    nome = _adicionar_rotulo(
        layout, NOME_IDENTIDADE, x + 12 * fator, y, 65 * fator, 5.1 * fator,
        11 * fator, True, cor_texto=QColor("#FFFFFF") if destaque else COR_PRIMARIA,
    )
    fonte = QFont("Arial")
    fonte.setPointSizeF(max(7.0, 11 * fator))
    fonte.setBold(True)
    fonte.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0 * fator)
    nome.setFont(fonte)
    nome.setCustomProperty("agrimensura/identidade_elemento", "nome")
    _adicionar_rotulo(
        layout, ASSINATURA_IDENTIDADE, x + 12 * fator, y + 5.0 * fator,
        65 * fator, 4.8 * fator, 7 * fator,
        cor_texto=QColor("#DFE8E0") if destaque else COR_TEXTO_SECUNDARIO,
    ).setCustomProperty("agrimensura/identidade_elemento", "assinatura")


def _adicionar_rodape_identidade(layout, formato, fator=1.0, y_pagina=0.0, numero=1):
    """Assinatura editorial fora da área de dados e do roteiro."""
    largura, altura = _dimensoes_base(layout)
    retrato = largura < altura
    y = y_pagina + (altura - 7.0) * fator
    _adicionar_regra(layout, 10 * fator, y - 1.5 * fator, (largura - 20) * fator)
    _adicionar_regra(layout, 10 * fator, y - 1.5 * fator, 9 * fator, COR_MARCO, 0.35 * fator)
    item = _adicionar_rotulo(
        layout, f"{NOME_IDENTIDADE}  ·  {ASSINATURA_IDENTIDADE}", 10 * fator, y, (165 if retrato else 220) * fator, 5 * fator,
        7 * fator, True, cor_texto=COR_TEXTO_SECUNDARIO,
    )
    item.setCustomProperty("agrimensura/identidade_elemento", "rodape")
    if layout.customProperty("agrimensura/revisao_visual", "") == "3":
        _adicionar_rotulo(layout, "EMISSÃO  " + date.today().strftime("%d/%m/%Y"),
            (180 if retrato else 265) * fator, y, (65 if retrato else 76) * fator, 5 * fator, 7 * fator,
            alinhamento=Qt.AlignmentFlag.AlignRight, cor_texto=COR_TEXTO_SECUNDARIO)
    folha = _adicionar_rotulo(
        layout, f"{formato}  /  {numero:02d}", (largura - 60) * fator, y, 50 * fator, 5 * fator,
        7 * fator, alinhamento=Qt.AlignmentFlag.AlignRight,
        cor_texto=COR_TEXTO_SECUNDARIO,
    )
    folha.setCustomProperty("agrimensura/rodape_folha", numero)


def _adicionar_amostra_legenda(layout, x, y, largura, altura, cor, forma="retangulo"):
    """Desenha símbolos de legenda vetoriais, sem depender de glifos especiais."""
    tipo = (
        QgsLayoutItemShape.Shape.Ellipse
        if forma == "circulo" else QgsLayoutItemShape.Shape.Rectangle
    )
    item = QgsLayoutItemShape(layout)
    item.setShapeType(tipo)
    item.setSymbol(QgsFillSymbol.createSimple({
        "color": cor.name(),
        "outline_color": cor.name(),
        "outline_width": "0.2",
    }))
    layout.addLayoutItem(item)
    item.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    item.attemptResize(QgsLayoutSize(
        largura, altura, QgsUnitTypes.LayoutUnit.LayoutMillimeters,
    ))
    return item


def _quebrar_texto(texto, largura=66):
    """Insere quebras previsíveis para campos longos em carimbos estreitos."""
    valor = str(texto or "Não informado").strip()
    return "\n".join(textwrap.wrap(valor, width=largura, break_long_words=True)) or "Não informado"


def _linhas_para_largura(texto, largura_mm, fonte):
    """Quebra campos pela largura física disponível, inclusive em A4."""
    linhas = []
    for paragrafo in str(texto).splitlines() or [""]:
        atual = ""
        palavras = []
        for palavra in paragrafo.split():
            pedaco = ""
            for caractere in palavra:
                if pedaco and QgsLayoutUtils.textWidthMM(fonte, pedaco + caractere) > largura_mm:
                    palavras.append(pedaco)
                    pedaco = ""
                pedaco += caractere
            palavras.append(pedaco)
        for palavra in palavras:
            candidato = (atual + " " + palavra).strip()
            if atual and QgsLayoutUtils.textWidthMM(fonte, candidato) > largura_mm:
                linhas.append(atual)
                atual = palavra
            else:
                atual = candidato
        linhas.append(atual)
    return linhas


def _campos_identificacao(identificacao):
    """Dados do carimbo; município e emissão têm lugares próprios na prancha."""
    campos = [
        ("PROPRIETÁRIO", identificacao.get("proprietario")),
        ("MATRÍCULA", identificacao.get("matricula")),
        ("RESP. TÉCNICO", identificacao.get("responsavel")),
    ]
    if identificacao.get("codigo_credenciado"):
        campos.append(("CÓDIGO INCRA", identificacao["codigo_credenciado"]))
    campos.extend([
        ("ART / RRT", identificacao.get("art_rrt")),
        ("FONTES", identificacao.get("fontes")),
        ("REFERÊNCIA", identificacao.get("data_referencia")),
    ])
    return campos


def _medir_identificacao(identificacao, largura, fator):
    fonte = QFont("Arial")
    fonte.setPointSizeF(max(8.0, 7.0 / fator))
    coluna_rotulo = 35.0
    entrelinha = max(3.8, 3.4 / fator, QgsLayoutUtils.fontHeightMM(fonte) + 0.5)
    linhas = [(rotulo, _linhas_para_largura(valor or "Não informado", largura - coluna_rotulo - 1, fonte))
              for rotulo, valor in _campos_identificacao(identificacao)]
    compactas = []
    for rotulo, valor in _campos_identificacao(identificacao):
        compactas.extend(_linhas_para_largura(f"{rotulo}: {valor or 'Não informado'}", largura - 0.6, fonte))
    return linhas, compactas, fonte, entrelinha


def _adicionar_identificacao(layout, identificacao, x, y, largura, altura, fator):
    """Mede a leitura final; cadastro extenso ganha folha própria sem cortes."""
    linhas, compactas, fonte, entrelinha = _medir_identificacao(identificacao, largura, fator)
    altura_colunas = sum(len(valor) for _, valor in linhas) * entrelinha
    altura_compacta = len(compactas) * entrelinha
    complementar = bool(layout.customProperty("agrimensura/titulo_extenso", False))
    if min(altura_colunas, altura_compacta) + 0.6 > altura:
        complementar = True
        aviso = _adicionar_rotulo(layout, "Cadastro extenso.\nIdentificação completa em folha complementar.",
            x, y, largura, altura, fonte.pointSizeF(), alinhamento_vertical=Qt.AlignmentFlag.AlignTop)
        aviso.setId("agrimensura_identificacao_complementar_aviso")
        aviso.setCustomProperty("agrimensura/cadastro_texto", True)
    elif altura_colunas + 0.6 > altura:
        _adicionar_rotulo(layout, "\n".join(compactas), x, y, largura, altura,
            fonte.pointSizeF(), alinhamento_vertical=Qt.AlignmentFlag.AlignTop).setCustomProperty("agrimensura/cadastro_texto", True)
    else:
        coluna_rotulo = 35.0
        for rotulo, valor in linhas:
            altura_linha = len(valor) * entrelinha
            _adicionar_rotulo(layout, rotulo, x, y, coluna_rotulo - 2, entrelinha, 7,
                cor_texto=COR_TEXTO_SECUNDARIO, alinhamento_vertical=Qt.AlignmentFlag.AlignTop).setCustomProperty("agrimensura/cadastro_texto", True)
            _adicionar_rotulo(layout, "\n".join(valor), x + coluna_rotulo, y, largura - coluna_rotulo,
                altura_linha, fonte.pointSizeF(), alinhamento_vertical=Qt.AlignmentFlag.AlignTop).setCustomProperty("agrimensura/cadastro_texto", True)
            y += altura_linha
    if complementar:
        campos = [("IMÓVEL", identificacao.get("imovel")), ("MUNICÍPIO / UF", identificacao.get("municipio")),
                  *_campos_identificacao(identificacao), ("EMISSÃO", date.today().strftime("%d/%m/%Y"))]
        layout.setCustomProperty("agrimensura/identificacao_complementar",
            "\n\n".join(f"{rotulo}: {valor or 'Não informado'}" for rotulo, valor in campos))


def _adicionar_identificacao_complementar(layout, formato_folha, fator):
    texto = layout.customProperty("agrimensura/identificacao_complementar", "")
    if not texto:
        return
    fonte = QFont("Arial")
    fonte.setPointSizeF(max(8.0 * fator, 7.0))
    entrelinha = QgsLayoutUtils.fontHeightMM(fonte) + 1.0 * fator
    largura_base, altura_base = _dimensoes_base(layout)
    retrato = largura_base < altura_base
    topo = 42 if retrato else 28
    largura, altura = (largura_base - 20) * fator, (altura_base - topo - 22) * fator
    linhas = _linhas_para_largura(texto, largura - 0.6, fonte)
    capacidade = max(1, int((altura - 0.6) / entrelinha))
    primeira = layout.pageCollection().pageCount() + 1
    for inicio in range(0, len(linhas), capacidade):
        pagina = QgsLayoutItemPage(layout)
        pagina.setPageSize(formato_folha, _orientacao_qgis(layout))
        layout.pageCollection().addPage(pagina)
        y_pagina = pagina.pos().y()
        numero = layout.pageCollection().pageCount()
        _adicionar_cabecalho(layout, "IDENTIFICAÇÃO COMPLETA DO IMÓVEL",
            10 * fator, y_pagina + (25 if retrato else 10) * fator,
            (largura_base - 20 if retrato else 310) * fator, 10 * fator, 12 * fator)
        _adicionar_assinatura_identidade(layout, (largura_base - 87) * fator, y_pagina + 8 * fator, fator)
        item = _adicionar_rotulo(layout, "\n".join(linhas[inicio:inicio + capacidade]),
            10 * fator, y_pagina + topo * fator, largura, altura,
            fonte.pointSizeF(), alinhamento_vertical=Qt.AlignmentFlag.AlignTop)
        item.setCustomProperty("agrimensura/identificacao_completa", True)
        _adicionar_rodape_identidade(layout, formato_folha, fator, y_pagina, numero)
    aviso = layout.itemById("agrimensura_identificacao_complementar_aviso")
    if aviso:
        aviso.setText(f"Cadastro extenso.\nIdentificação completa a partir da folha {primeira}.")


def _adicionar_titulo_planta(layout, identificacao, largura=310.0):
    fator, _ = _fator_folha(layout.customProperty("agrimensura/formato_folha", "A3"))
    _adicionar_regra(layout, 10, 8, 1.0, COR_MARCO, 19.5)
    _adicionar_rotulo(layout, "PLANTA CADASTRAL  /  LEVANTAMENTO PLANIMÉTRICO",
        15, 8, largura - 5, 5.5, 7, cor_texto=COR_DESTAQUE).setId("agrimensura_tipo_documento")
    titulo = str(identificacao.get("imovel") or "Planta cadastral")
    fonte = QFont("Arial")
    fonte.setBold(True)
    tamanho = 22.0
    largura_final = (largura - 5) * fator - 0.6
    fonte.setPointSizeF(max(tamanho * fator, 7.0))
    while tamanho > 11.0 and QgsLayoutUtils.textWidthMM(fonte, titulo) > largura_final:
        tamanho -= 0.5
        fonte.setPointSizeF(max(tamanho * fator, 7.0))
    if QgsLayoutUtils.textWidthMM(fonte, titulo) > largura_final:
        layout.setCustomProperty("agrimensura/titulo_extenso", True)
        while titulo and QgsLayoutUtils.textWidthMM(fonte, titulo + "…") > largura_final:
            titulo = titulo[:-1]
        titulo = titulo.rstrip() + "…"
    item = _adicionar_rotulo(layout, titulo, 15, 13, largura - 5, 10, tamanho, True, cor_texto=COR_PRIMARIA)
    item.setId("agrimensura_titulo_imovel")
    local = str(identificacao.get("municipio") or "Município / UF não informado")
    fonte.setBold(False)
    # Medir na dimensão final evita a quantização das métricas ao reduzir A4.
    fonte.setPointSizeF(max(8.0 * fator, 7.0))
    if QgsLayoutUtils.textWidthMM(fonte, local) > largura_final:
        layout.setCustomProperty("agrimensura/titulo_extenso", True)
        while local and QgsLayoutUtils.textWidthMM(fonte, local + "…") > largura_final:
            local = local[:-1]
        local = local.rstrip() + "…"
    _adicionar_rotulo(layout, local, 15, 24, largura - 5, 5, 8,
        cor_texto=COR_TEXTO_SECUNDARIO).setId("agrimensura_local_imovel")


def _adicionar_rotulo_alinhado(layout, texto, centro_x, centro_y, largura, altura, angulo, tamanho=4):
    """Adiciona uma anotação girada paralelamente ao lado correspondente."""
    item = QgsLayoutItemLabel(layout)
    item.setText(texto)
    fonte = QFont("Arial")
    fonte.setPointSizeF(tamanho)
    fonte.setBold(False)
    item.setFont(fonte)
    item.setFontColor(COR_TEXTO)
    item.setHAlign(Qt.AlignmentFlag.AlignHCenter)
    item.setVAlign(Qt.AlignmentFlag.AlignVCenter)
    item.setMargin(0.1)
    item.attemptMove(QgsLayoutPoint(
        centro_x - largura / 2, centro_y - altura / 2, QgsUnitTypes.LayoutUnit.LayoutMillimeters,
    ))
    item.attemptResize(QgsLayoutSize(largura, altura, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    layout.addLayoutItem(item)
    item.setItemRotation(angulo, True)
    return item


def _largura_texto_milimetros(texto, fonte):
    """Estima largura física do texto a partir da proporção das métricas da fonte."""
    metricas = QFontMetricsF(fonte)
    altura_metricas = metricas.height()
    if altura_metricas <= 0:
        return 0.0
    return (
        metricas.horizontalAdvance(texto) / altura_metricas
        * fonte.pointSizeF() * 25.4 / 72.0
        + 0.8
    )


def _ponto_para_layout(extensao, leste, norte, mapa_x=10, mapa_y=25, mapa_largura=190, mapa_altura=140):
    """Converte coordenadas UTM para milímetros na moldura do mapa principal."""
    if extensao.width() == 0 or extensao.height() == 0:
        return mapa_x, mapa_y
    x = mapa_x + (leste - extensao.xMinimum()) / extensao.width() * mapa_largura
    y = mapa_y + (extensao.yMaximum() - norte) / extensao.height() * mapa_altura
    return x, y


def _retangulo(x, y, largura, altura):
    return x, y, x + largura, y + altura


def _intersecta(a, b):
    return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def _poligono_retangulo(caixa):
    x1, y1, x2, y2 = caixa
    return [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]


def _poligono_rotacionado(centro_x, centro_y, largura, altura, angulo):
    radianos = math.radians(angulo)
    coseno, seno = math.cos(radianos), math.sin(radianos)
    pontos = []
    for dx, dy in (
        (-largura / 2, -altura / 2), (largura / 2, -altura / 2),
        (largura / 2, altura / 2), (-largura / 2, altura / 2),
    ):
        pontos.append((centro_x + dx * coseno - dy * seno,
                       centro_y + dx * seno + dy * coseno))
    return pontos


def _poligonos_sobrepostos(primeiro, segundo):
    """Testa sobreposição de caixas, inclusive quando os rótulos estão girados."""
    for poligono in (primeiro, segundo):
        for indice, ponto in enumerate(poligono):
            proximo = poligono[(indice + 1) % len(poligono)]
            eixo_x = -(proximo[1] - ponto[1])
            eixo_y = proximo[0] - ponto[0]
            modulo = math.hypot(eixo_x, eixo_y)
            if modulo == 0:
                continue
            eixo_x, eixo_y = eixo_x / modulo, eixo_y / modulo
            projecao_a = [x * eixo_x + y * eixo_y for x, y in primeiro]
            projecao_b = [x * eixo_x + y * eixo_y for x, y in segundo]
            if max(projecao_a) <= min(projecao_b) or max(projecao_b) <= min(projecao_a):
                return False
    return True


def _posicionar_rotulo(ocupados, ancora_x, ancora_y, largura, altura, candidatos, limites):
    """Escolhe a posição mais próxima da feição que não cubra outro texto.

    As coordenadas de um item de layout representam o seu canto superior
    esquerdo. Centralizar cada rótulo na âncora evita o deslocamento lateral
    que ocorria quando se somava uma distância fixa à coordenada do segmento.
    """
    melhor = None
    for ordem, (dx, dy) in enumerate(candidatos):
        esquerda, topo, direita, base = limites
        x = max(esquerda, min(direita - largura, ancora_x + dx - largura / 2))
        y = max(topo, min(base - altura, ancora_y + dy - altura / 2))
        caixa = _retangulo(x, y, largura, altura)
        colisões = sum(_intersecta(caixa, outra) for outra in ocupados)
        # Em empate, prioriza o primeiro candidato (o mais próximo da linha).
        nota = (colisões, ordem)
        if melhor is None or nota < melhor[0]:
            melhor = (nota, x, y, caixa)
            if colisões == 0 and ordem == 0:
                break
    ocupados.append(melhor[3])
    return melhor[1], melhor[2]


def _indices_rotulos_por_distancia(vertices, segmentos, maximo=18):
    """Espaça as identificações ao longo do perímetro, pela distância em metros."""
    if not vertices:
        return set()
    if len(vertices) <= 12:
        return set(range(len(vertices)))
    intervalo = sum(float(s.get("distancia_m", 0)) for s in segmentos) / maximo
    selecionados = {0}
    acumulada = 0.0
    proximo_rotulo = intervalo
    for indice, segmento in enumerate(segmentos):
        acumulada += float(segmento.get("distancia_m", 0))
        if acumulada >= proximo_rotulo:
            selecionados.add((indice + 1) % len(vertices))
            proximo_rotulo += intervalo
    selecionados.add(len(vertices) - 1)
    return selecionados


def _camada_vertices(vertices, crs):
    """Cria os marcadores de todos os vértices da poligonal para o mapa."""
    camada = QgsVectorLayer("Point", "Vértices da planta", "memory")
    camada.setCrs(crs)
    provedor = camada.dataProvider()
    provedor.addAttributes([QgsField("vertex_id", QVariant.String), QgsField("rotulo", QVariant.String)])
    camada.updateFields()

    feicoes = []
    for vertice in vertices:
        feicao = QgsFeature(camada.fields())
        feicao.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(vertice["leste"], vertice["norte"])))
        feicao.setAttributes([vertice["id"], vertice["id"]])
        feicoes.append(feicao)
    provedor.addFeatures(feicoes)
    camada.updateExtents()
    simbolo = QgsMarkerSymbol.createSimple({
        "name": "circle",
        "color": "#FFFFFF",
        "outline_color": COR_PRIMARIA.name(),
        "outline_width": "0.28",
        "size": "1.65",
    })
    camada.setRenderer(QgsSingleSymbolRenderer(simbolo))
    camada.setCustomProperty(MARCADOR_CAMADA_TEMPORARIA, "vertices")
    return camada


def _camada_limite_selecionado(camada_origem, dados):
    """Cria uma cópia de layout com somente a feição usada nos cálculos."""
    feicao_origem = camada_origem.getFeature(dados["feicao_origem_id"])
    if not feicao_origem.isValid() or not feicao_origem.hasGeometry():
        raise RuntimeError("A feição selecionada não está mais disponível para desenhar a planta.")
    crs = camada_origem.crs()
    tipo_geometria = QgsWkbTypes.displayString(camada_origem.wkbType())
    uri = tipo_geometria + (f"?crs={crs.authid()}" if crs.authid() else "")
    camada = QgsVectorLayer(uri, f"Limite do imóvel — {camada_origem.name()}", "memory")
    if not camada.isValid():
        raise RuntimeError("Não foi possível preparar a camada isolada do limite do imóvel.")
    camada.setCrs(crs)
    provedor = camada.dataProvider()
    provedor.addAttributes(list(camada_origem.fields()))
    camada.updateFields()
    feicao = QgsFeature(camada.fields())
    feicao.setGeometry(QgsGeometry(feicao_origem.geometry()))
    feicao.setAttributes(feicao_origem.attributes())
    if not provedor.addFeatures([feicao])[0]:
        raise RuntimeError("Não foi possível copiar a feição para a camada de desenho da planta.")
    renderer = camada_origem.renderer()
    if renderer:
        camada.setRenderer(renderer.clone())
    # Padroniza o limite cadastral no layout para que sua cor corresponda à
    # convenção impressa, sem alterar a simbologia da camada original do projeto.
    if camada.geometryType() == QgsWkbTypes.GeometryType.PolygonGeometry:
        simbolo_limite = QgsFillSymbol.createSimple({
            "style": "solid", "color": COR_PREENCHIMENTO.name(), "outline_style": "solid",
            "outline_color": COR_LIMITE.name(), "outline_width": "0.40", "joinstyle": "round",
        })
        camada.setRenderer(QgsSingleSymbolRenderer(simbolo_limite))
    elif camada.geometryType() == QgsWkbTypes.GeometryType.LineGeometry:
        simbolo_limite = QgsLineSymbol.createSimple({
            "line_color": COR_LIMITE.name(), "line_width": "0.35",
        })
        camada.setRenderer(QgsSingleSymbolRenderer(simbolo_limite))
    camada.setOpacity(camada_origem.opacity())
    camada.setBlendMode(camada_origem.blendMode())
    camada.setLabelsEnabled(False)
    camada.setCustomProperty(MARCADOR_CAMADA_TEMPORARIA, "limite_planta")
    camada.setCustomProperty("agrimensura/camada_origem_id", camada_origem.id())
    camada.setCustomProperty("agrimensura/feicao_origem_id", int(feicao_origem.id()))
    camada.updateExtents()
    return camada


def _adicionar_anotacoes_perimetricas(layout, mapa, dados, extensao_mapa):
    """Identifica vértices e distâncias; direções completas ficam no roteiro."""
    extensao = extensao_mapa
    ocupados = []
    pontos_layout = {}
    # O quadro do mapa acompanha o encaixe escolhido em gerar_layout.
    try:
        pos_mapa = mapa.positionWithUnits()
        tam_mapa = mapa.sizeWithUnits()
        mapa_x, mapa_y = float(pos_mapa.x()), float(pos_mapa.y())
        mapa_largura, mapa_altura = float(tam_mapa.width()), float(tam_mapa.height())
        if not (math.isfinite(mapa_largura) and mapa_largura > 0):
            raise ValueError("largura inválida")
    except (AttributeError, TypeError, ValueError):
        mapa_x, mapa_y, mapa_largura, mapa_altura = 10, 19, 245, 216
    limites = (mapa_x, mapa_y, mapa_x + mapa_largura, mapa_y + mapa_altura)
    centro_leste = sum(v["leste"] for v in dados["vertices"]) / len(dados["vertices"])
    centro_norte = sum(v["norte"] for v in dados["vertices"]) / len(dados["vertices"])
    rotulos_densos = len(dados["vertices"]) > 12
    indices_rotulados = _indices_rotulos_por_distancia(dados["vertices"], dados["segmentos"])
    largura_rotulo_vertice, altura_rotulo_vertice = 20, 5
    fator_folha, _ = _fator_folha(layout.customProperty("agrimensura/formato_folha", "A3"))
    fonte_codigo = QFont("Arial")
    fonte_codigo.setBold(True)
    fonte_codigo.setPointSizeF(max(7.0 if rotulos_densos else 8.0, 7.0 / fator_folha))
    # As caixas dos marcadores também são obstáculos: evitar que o texto do
    # ângulo atravesse o próprio vértice, mesmo quando não há outro rótulo perto.
    for vertice in dados["vertices"]:
        vx, vy = _ponto_para_layout(
            extensao, vertice["leste"], vertice["norte"],
            mapa_x, mapa_y, mapa_largura, mapa_altura,
        )
        raio = 1.1 / fator_folha
        ocupados.append(_retangulo(vx - raio, vy - raio, 2 * raio, 2 * raio))

    for indice, vertice in enumerate(dados["vertices"]):
        x, y = _ponto_para_layout(extensao, vertice["leste"], vertice["norte"], mapa_x, mapa_y, mapa_largura, mapa_altura)
        pontos_layout[vertice["id"]] = (x, y)
        if indice not in indices_rotulados:
            continue
        largura_rotulo_vertice = QgsLayoutUtils.textWidthMM(fonte_codigo, vertice["id"]) + 1.2 / fator_folha
        cx, cy = _ponto_para_layout(extensao, centro_leste, centro_norte, mapa_x, mapa_y, mapa_largura, mapa_altura)
        vx, vy = x - cx, y - cy
        modulo = math.hypot(vx, vy) or 1
        # Mantém as identificações junto aos marcadores. A caixa mais estreita
        # permite aproximar o texto sem afastá-lo para resolver colisões.
        distancias_rotulo = (4.5, 6.5, 9, 12, 15) if rotulos_densos else (5.5, 7, 8.5, 12, 15)
        candidatos = [(vx / modulo * d, vy / modulo * d) for d in distancias_rotulo]
        candidatos += [(-vy / modulo * d, vx / modulo * d) for d in distancias_rotulo]
        candidatos += [(vy / modulo * d, -vx / modulo * d) for d in distancias_rotulo]
        rx, ry = _posicionar_rotulo(
            ocupados, x, y, largura_rotulo_vertice, altura_rotulo_vertice, candidatos, limites,
        )
        # O mapa prioriza códigos legíveis. Os ângulos ficam no roteiro completo,
        # evitando que caixas de várias linhas atravessem o limite do imóvel.
        texto_vertice = vertice["id"]
        item_vertice = _adicionar_rotulo(
            layout, texto_vertice, rx, ry, largura_rotulo_vertice,
            5.0 if rotulos_densos else altura_rotulo_vertice,
            7.0 if rotulos_densos else 8, True, False,
            Qt.AlignmentFlag.AlignHCenter,
        )
        item_vertice.setId(f"vertex_label_{indice + 1}")
        item_vertice.setCustomProperty("agrimensura/vertex_id", vertice["id"])
        item_vertice.setCustomProperty("agrimensura/compact_vertex_label", False)
        item_vertice.setCustomProperty("agrimensura/anchor_x", rx)
        item_vertice.setCustomProperty("agrimensura/anchor_y", ry)
        item_vertice.setCustomProperty("agrimensura/offset_x", rx - x)
        item_vertice.setCustomProperty("agrimensura/offset_y", ry - y)

    respiro = 0.6 / fator_folha
    caixas_vertices = [_poligono_retangulo((caixa[0] - respiro, caixa[1] - respiro,
        caixa[2] + respiro, caixa[3] + respiro)) for caixa in ocupados]
    obstaculos_rotulos = [
        _poligono_retangulo(_retangulo(16, 16, 18, 22)),  # seta norte
    ]
    if extensao_mapa.width() > 0:
        metros_segmento = _passo_agradavel(
            extensao_mapa.width() * 15.0 / mapa_largura,
        )
        largura_barra = (
            metros_segmento * 4 * mapa_largura / extensao_mapa.width()
        )
        obstaculos_rotulos.append(
            _poligono_retangulo(_retangulo(
                mapa_x + 3, mapa_y + mapa_altura - 18, largura_barra + 20, 8,
            )),
        )
    poligonos_rotulos_alinhados = []
    coordenadas_anel = [pontos_layout[v["id"]] for v in dados["vertices"]]
    area_dobrada = sum(
        x1 * y2 - x2 * y1
        for (x1, y1), (x2, y2) in zip(
            coordenadas_anel, coordenadas_anel[1:] + coordenadas_anel[:1],
        )
    )
    sinal_area = 1 if area_dobrada >= 0 else -1

    # Em poligonais densas, os azimutes e as distâncias permanecem no roteiro;
    # o mapa identifica vértices selecionados por espaçamento métrico.
    if rotulos_densos:
        return

    for segmento in dados["segmentos"]:
        inicio, fim = segmento["inicio"], segmento["fim"]
        x1, y1 = pontos_layout[inicio["id"]]
        x2, y2 = pontos_layout[fim["id"]]
        dx, dy = x2 - x1, y2 - y1
        comprimento = math.hypot(dx, dy)
        if comprimento <= 0:
            continue

        distancia = f"{segmento['distancia_m']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        texto = f"{distancia} m"
        fator, _ = _fator_folha(layout.customProperty("agrimensura/formato_folha", "A3"))
        tamanho_fonte = max(8.0, 7.0 / fator)
        fonte = QFont("Arial")
        fonte.setPointSizeF(tamanho_fonte)
        largura_texto = _largura_texto_milimetros(texto, fonte) + 2.0
        largura_disponivel = comprimento - 1.5
        if largura_disponivel <= 0:
            continue
        if largura_texto > largura_disponivel:
            # Um lado curto permanece inteiramente descrito na tabela.
            continue
        largura = largura_texto
        altura = 5.0

        angulo = math.degrees(math.atan2(dy, dx))
        # Mantém a leitura da esquerda para a direita, sem texto de cabeça para baixo.
        if angulo > 90:
            angulo -= 180
        elif angulo < -90:
            angulo += 180

        # O sinal da área do anel indica qual lado de cada segmento é o exterior.
        nx, ny = sinal_area * dy / comprimento, -sinal_area * dx / comprimento
        centro_x_base, centro_y_base = (x1 + x2) / 2, (y1 + y2) / 2
        deslocamento_maximo = max(0, (comprimento - largura) / 2)
        deslocamentos_linha = (0, -min(3, deslocamento_maximo), min(3, deslocamento_maximo))
        deslocamentos_normais = (altura / 2 + 1.2, altura / 2 + 2.5, -(altura / 2 + 1.2))
        melhor = None
        ordem = 0
        for deslocamento_linha in deslocamentos_linha:
            for deslocamento_normal in deslocamentos_normais:
                centro_x = centro_x_base + dx / comprimento * deslocamento_linha + nx * deslocamento_normal
                centro_y = centro_y_base + dy / comprimento * deslocamento_linha + ny * deslocamento_normal
                caixa = _poligono_rotacionado(centro_x, centro_y, largura, altura, angulo)
                fora_do_mapa = any(
                    x < limites[0] or y < limites[1] or x > limites[2] or y > limites[3]
                    for x, y in caixa
                )
                obstaculos = caixas_vertices + obstaculos_rotulos + poligonos_rotulos_alinhados
                colisões = sum(_poligonos_sobrepostos(caixa, outra) for outra in obstaculos)
                nota = (colisões, fora_do_mapa, ordem)
                if melhor is None or nota < melhor[0]:
                    melhor = (nota, centro_x, centro_y, caixa)
                    if nota == (0, False, 0):
                        break
                ordem += 1
            if melhor[0] == (0, False, 0):
                break
        # Em perímetros densos, mantém os dados no desenho mesmo quando há
        # colisões inevitáveis em escala de prancha; o roteiro preserva a leitura exata.
        _, centro_x, centro_y, caixa = melhor
        poligonos_rotulos_alinhados.append(caixa)
        item_segmento = _adicionar_rotulo_alinhado(
            layout, texto, centro_x, centro_y, largura, altura, angulo, tamanho_fonte,
        )
        item_segmento.setId(f"segment_label_{inicio['id']}_{fim['id']}")
        item_segmento.setCustomProperty("agrimensura/segment_id", f"{inicio['id']}|{fim['id']}")
        item_segmento.setCustomProperty("agrimensura/anchor_x", centro_x - largura / 2)
        item_segmento.setCustomProperty("agrimensura/anchor_y", centro_y - altura / 2)
        item_segmento.setCustomProperty("agrimensura/segment_offset_x", centro_x - centro_x_base)
        item_segmento.setCustomProperty("agrimensura/segment_offset_y", centro_y - centro_y_base)
        item_segmento.setCustomProperty("agrimensura/anchor_x", item_segmento.pos().x())
        item_segmento.setCustomProperty("agrimensura/anchor_y", item_segmento.pos().y())


def _adicionar_escala_grafica(layout, mapa, x, y, extensao_mapa, largura_segmento=15.0):
    """Adiciona uma barra QGIS vinculada ao mapa e atualizada com sua escala."""
    largura_mapa = _largura_mapa_layout_mm(mapa)
    largura_extensao = extensao_mapa.width()
    if largura_mapa <= 0 or largura_extensao <= 0:
        return None
    metros_por_segmento = _passo_agradavel(largura_extensao * largura_segmento / largura_mapa)
    # A distância arredondada pode alongar a barra além de um mapa estreito.
    # Reserve espaço para o rótulo da unidade e escolha um passo que caiba.
    margem_direita = mapa.positionWithUnits().x() + largura_mapa - x - 6.0
    if margem_direita <= 0:
        return None
    maximo_segmento = margem_direita * largura_extensao / (4.0 * largura_mapa)
    if metros_por_segmento > maximo_segmento:
        ordem = 10 ** math.floor(math.log10(maximo_segmento))
        metros_por_segmento = max(passo * ordem for passo in (0.1, 0.2, 0.5, 1, 2, 5, 10)
                                 if passo * ordem <= maximo_segmento)
    barra = QgsLayoutItemScaleBar(layout)
    barra.setStyle("Single Box")
    barra.setLinkedMap(mapa)
    barra.setUnits(QgsUnitTypes.DistanceUnit.DistanceMeters)
    barra.setMapUnitsPerScaleBarUnit(1.0)
    barra.setUnitsPerSegment(float(metros_por_segmento))
    barra.setNumberOfSegments(4)
    barra.setNumberOfSegmentsLeft(0)
    barra.setUnitLabel("m")
    barra.setHeight(1.6)
    barra.setLineSymbol(QgsLineSymbol.createSimple({
        "line_color": "#222222", "line_width": "0.2", "line_style": "solid",
    }))
    barra.setFillSymbol(QgsFillSymbol.createSimple({
        "color": "#222222", "outline_color": "#222222", "outline_width": "0.2",
    }))
    barra.setAlternateFillSymbol(QgsFillSymbol.createSimple({
        "color": "#FFFFFF", "outline_color": "#222222", "outline_width": "0.2",
    }))
    fonte = QFont("Arial")
    fonte.setPointSizeF(5.3)
    formato_texto = QgsTextFormat()
    formato_texto.setFont(fonte)
    formato_texto.setSize(5.3)
    formato_texto.setSizeUnit(QgsUnitTypes.RenderUnit.RenderPoints)
    formato_texto.setColor(COR_TEXTO)
    barra.setTextFormat(formato_texto)
    layout.addLayoutItem(barra)
    barra.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    barra.update()
    return barra


def _configurar_grade_coordenadas(mapa, extensao_mapa, anotacoes=True):
    """Grade em cruz, com coordenadas métricas dos eixos E e N do mapa."""
    if extensao_mapa.width() <= 0 or extensao_mapa.height() <= 0:
        return None
    # Intervalos por eixo mantêm cruzes visíveis também em imóveis em faixa.
    intervalo = _passo_agradavel(extensao_mapa.width() / 5.0)
    intervalo_y = _passo_agradavel(extensao_mapa.height() / 5.0)
    grade = mapa.grid()
    grade.setEnabled(True)
    grade.setCrs(mapa.crs())
    grade.setUnits(QgsLayoutItemMapGrid.GridUnit.MapUnit)
    grade.setIntervalX(intervalo)
    grade.setIntervalY(intervalo_y)
    grade.setStyle(QgsLayoutItemMapGrid.GridStyle.Cross)
    grade.setCrossLength(1.8)
    grade.setGridLineColor(QColor("#8EA295"))
    grade.setGridLineWidth(0.16)
    grade.setAnnotationEnabled(bool(anotacoes))
    if anotacoes:
        # DecimalWithSuffix trata valores negativos como W/S. Aqui E e N
        # identificam eixos projetados: o sinal da coordenada deve permanecer.
        grade.setAnnotationFormat(QgsLayoutItemMapGrid.AnnotationFormat.CustomFormat)
        precisao = max(0, -math.floor(math.log10(min(intervalo, intervalo_y))))
        expressao = EXPRESSAO_COORDENADA_GRADE.format(precisao=precisao)
        if mapa.layout().customProperty("agrimensura/orientacao_folha", "") == "Retrato":
            # O contexto fornece a extensão sem giro. Reconstruir a moldura
            # visível e intersectar cada coordenada com sua borda mantém a
            # reserva de 10 mm também ao girar, ampliar ou redimensionar o mapa.
            # As variáveis e operações geométricas são nativas do QGIS 3.16.
            expressao = (
                "with_variable('vertia_moldura', rotate(@map_extent, -@map_rotation), "
                "with_variable('vertia_borda', make_line("
                "point_n(exterior_ring(@vertia_moldura), 4), "
                "point_n(exterior_ring(@vertia_moldura), if(@grid_axis = 'x', 3, 1))), "
                "with_variable('vertia_intersecao', intersection(@vertia_borda, "
                "if(@grid_axis = 'x', make_line("
                "make_point(@grid_number, y_min(@vertia_moldura) - @map_extent_width - @map_extent_height), "
                "make_point(@grid_number, y_max(@vertia_moldura) + @map_extent_width + @map_extent_height)), "
                "make_line("
                "make_point(x_min(@vertia_moldura) - @map_extent_width - @map_extent_height, @grid_number), "
                "make_point(x_max(@vertia_moldura) + @map_extent_width + @map_extent_height, @grid_number)))), "
                "if(distance(start_point(@vertia_borda), @vertia_intersecao) * 1000 / @map_scale >= 10 "
                "and distance(end_point(@vertia_borda), @vertia_intersecao) * 1000 / @map_scale >= 10, "
                + expressao + ", ''))))"
            )
        grade.setAnnotationExpression(expressao)
        grade.setAnnotationPrecision(precisao)
        fonte_grade = QFont("Arial")
        fonte_grade.setPointSizeF(7.0)
        formato_grade = QgsTextFormat()
        formato_grade.setFont(fonte_grade)
        formato_grade.setSize(7.0)
        formato_grade.setSizeUnit(QgsUnitTypes.RenderUnit.RenderPoints)
        formato_grade.setColor(QColor("#34403A"))
        grade.setAnnotationTextFormat(formato_grade)
        grade.setAnnotationFrameDistance(1.2)
        for lado in (
            QgsLayoutItemMapGrid.BorderSide.Left, QgsLayoutItemMapGrid.BorderSide.Right,
            QgsLayoutItemMapGrid.BorderSide.Top, QgsLayoutItemMapGrid.BorderSide.Bottom,
        ):
            grade.setAnnotationPosition(QgsLayoutItemMapGrid.AnnotationPosition.InsideMapFrame, lado)
        # A borda inferior fica livre para a escala gráfica e o carimbo.
        grade.setAnnotationDisplay(QgsLayoutItemMapGrid.DisplayMode.LongitudeOnly, QgsLayoutItemMapGrid.BorderSide.Top)
        grade.setAnnotationDisplay(QgsLayoutItemMapGrid.DisplayMode.LatitudeOnly, QgsLayoutItemMapGrid.BorderSide.Left)
        grade.setAnnotationDisplay(QgsLayoutItemMapGrid.DisplayMode.HideAll, QgsLayoutItemMapGrid.BorderSide.Right)
        grade.setAnnotationDisplay(QgsLayoutItemMapGrid.DisplayMode.HideAll, QgsLayoutItemMapGrid.BorderSide.Bottom)
        grade.setAnnotationDirection(QgsLayoutItemMapGrid.AnnotationDirection.Horizontal, QgsLayoutItemMapGrid.BorderSide.Top)
        direcao_norte = (QgsLayoutItemMapGrid.AnnotationDirection.Horizontal
                         if mapa.sizeWithUnits().height() < 70
                         else QgsLayoutItemMapGrid.AnnotationDirection.Vertical)
        grade.setAnnotationDirection(direcao_norte, QgsLayoutItemMapGrid.BorderSide.Left)
    mapa.setFrameEnabled(True)
    mapa.setCustomProperty("agrimensura/grade_coordenadas_revisao", REVISAO_GRADE_COORDENADAS)
    return intervalo


def _garantir_grade_coordenadas(layout):
    """Atualiza a grade legada uma vez, preservando escala e edições posteriores."""
    for identificador in ("agrimensura_mapa_principal", "agrimensura_mapa_tematico"):
        mapa = layout.itemById(identificador)
        if isinstance(mapa, QgsLayoutItemMap) and mapa.customProperty(
                "agrimensura/grade_coordenadas_revisao", "") != REVISAO_GRADE_COORDENADAS:
            _configurar_grade_coordenadas(mapa, mapa.extent())
            mapa.refresh()


def _denominador_escala(mapa, extensao_mapa):
    """Calcula escala nominal usando a largura real ou a largura conhecida do mapa."""
    largura_pagina_mm = _largura_mapa_layout_mm(mapa)
    if largura_pagina_mm <= 0 or extensao_mapa.width() <= 0:
        return None
    return extensao_mapa.width() * 1000.0 / largura_pagina_mm


def _largura_mapa_layout_mm(mapa):
    """Obtém a largura em milímetros, mesmo antes do primeiro render do item."""
    try:
        largura = float(mapa.sizeWithUnits().width())
        if math.isfinite(largura) and largura > 0:
            return largura
    except (AttributeError, TypeError, ValueError):
        pass
    try:
        largura = float(mapa.rect().width())
        if math.isfinite(largura) and largura > 0:
            return largura
    except (AttributeError, TypeError, ValueError):
        pass
    # O quadro principal do modelo A3 tem 245 mm de largura.
    return LARGURA_MAPA_PRINCIPAL_MM


def _fator_folha(formato_folha):
    """Retorna a proporção entre a largura ISO escolhida e a prancha A3-base."""
    larguras_iso = {"A4": 297.0, "A3": 420.0, "A2": 594.0, "A1": 841.0, "A0": 1189.0}
    formato = str(formato_folha or "A3").upper()
    if formato not in larguras_iso:
        formato = "A3"
    return larguras_iso[formato] / 420.0, formato


def _normalizar_orientacao(orientacao):
    valor = str(orientacao or "Automática").strip().upper()
    if valor in ("RETRATO", "PORTRAIT"):
        return "Retrato"
    if valor in ("PAISAGEM", "LANDSCAPE"):
        return "Paisagem"
    return "Automática"


def _dimensoes_base(layout):
    """Projetos antigos sem preferência mantêm a composição paisagem."""
    return ((297.0, 420.0) if layout.customProperty("agrimensura/orientacao_folha", "Paisagem") == "Retrato"
            else (420.0, 297.0))


def _orientacao_qgis(layout):
    return (QgsLayoutItemPage.Orientation.Portrait if _dimensoes_base(layout)[0] == 297
            else QgsLayoutItemPage.Orientation.Landscape)


def _fator_layout(layout):
    pagina = layout.pageCollection().page(0)
    return pagina.sizeWithUnits().width() / _dimensoes_base(layout)[0] if pagina else 1.0


def _caixas_retrato(identificacao, fator):
    """Mapa largo e rodapé dimensionado pela leitura real do cadastro."""
    linhas, compactas, _, entrelinha = _medir_identificacao(identificacao, 171, fator)
    altura_texto = min(sum(len(v) for _, v in linhas), len(compactas)) * entrelinha
    altura_identificacao = min(42.0, max(30.0, altura_texto + 1.2))
    y_carimbo = 355.0 - altura_identificacao
    y_tecnico = y_carimbo - 60.0
    return {
        "mapa": [10.0, 34.0, 277.0, y_tecnico - 40.0],
        "orientacao": [10.0, y_tecnico, 96.0, 54.0],
        "situacao": [112.0, y_tecnico, 86.0, 54.0],
        "medidas": [204.0, y_tecnico, 83.0, 54.0],
        "identificacao": [10.0, y_carimbo, 177.0, altura_identificacao + 10.0],
        "assinaturas": [193.0, y_carimbo, 94.0, 42.0],
        "referencia": [10.0, 369.0, 177.0, 31.0],
        "convencoes": [193.0, 369.0, 94.0, 31.0],
    }


def _dimensoes_mapa(dados, formato_folha, orientacao, tematico=False, identificacao=None):
    if tematico:
        return (277.0, 222.0) if orientacao == "Retrato" else (254.0, 209.0)
    if orientacao == "Retrato":
        fator, _ = _fator_folha(formato_folha)
        return tuple(_caixas_retrato(identificacao or {}, fator)["mapa"][2:])
    if formato_folha == "A4":
        return 245.0, 203.0
    caixa = _caixas_encaixe(dados["geometria"])["mapa"]
    return caixa["largura"], max(40.0, caixa["altura"] - 13.0)


def escolher_orientacao_automatica(dados, formato_folha="A3", tematico=False):
    """Acompanha a forma do imóvel, preservando paisagem nas formas neutras."""
    ext = dados["geometria"].boundingBox()
    return "Retrato" if ext.height() > ext.width() * 1.05 else "Paisagem"


# Passos de escala "arredondados" usados na escolha automática da folha.
_PASSOS_ESCALA = (
    100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 20000, 25000,
    50000, 100000, 200000, 250000, 500000, 1000000,
)
# Largura útil do quadro do mapa na prancha A3-base (245 mm), por formato ISO.
_LARGURAS_UTEIS_ISO = {"A4": 173.0, "A3": 245.0, "A2": 347.0, "A1": 490.0, "A0": 693.0}


def _passo_escala_bonito(denominador):
    """Menor passo de escala padrão >= denominador (nunca aperta a escala real)."""
    if denominador is None or not math.isfinite(denominador) or denominador <= 0:
        return _PASSOS_ESCALA[0]
    for passo in _PASSOS_ESCALA:
        if passo >= denominador:
            return passo
    return _PASSOS_ESCALA[-1]


def escolher_folha_automatica(dados, folha_minima="A3", folha_maxima="A0", orientacao_folha="Automática", tematico=False, identificacao=None):
    """Escolhe a menor folha ISO cujo quadro admite escala até 1:100.000.

    Regras:
    - Considera as duas dimensões da poligonal e o quadro da orientação.
    - A folha nunca é menor que ``folha_minima`` nem maior que ``folha_maxima``.
    - Mantém os limites de tamanho definidos pelo usuário.
    """
    ordem_iso = ("A4", "A3", "A2", "A1", "A0")
    minima = str(folha_minima or "A3").upper()
    maxima = str(folha_maxima or "A0").upper()
    if minima not in ordem_iso:
        minima = "A3"
    if maxima not in ordem_iso:
        maxima = "A0"
    inicio = max(0, ordem_iso.index(minima))
    fim = ordem_iso.index(maxima) if maxima in ordem_iso else len(ordem_iso) - 1
    if fim < inicio:
        fim = inicio

    ext = dados["geometria"].boundingBox()
    maior_m = max(ext.width(), ext.height())
    if not math.isfinite(maior_m) or maior_m <= 0:
        return minima
    # Legibilidade: denominador acima de 1:100.000 torna a prancha imprecisa
    # para leitura de vértices e afastamentos. Folha maior amplia o quadro
    # (em mm) e, portanto, reduz o denominador impresso.
    denom_max = 100000.0
    for formato in ordem_iso[inicio:fim + 1]:
        orientacao = _normalizar_orientacao(orientacao_folha)
        if orientacao == "Automática":
            orientacao = escolher_orientacao_automatica(dados, formato, tematico=tematico)
        largura, altura = _dimensoes_mapa(dados, formato, orientacao, tematico=tematico, identificacao=identificacao)
        fator, _ = _fator_folha(formato)
        quadro = _extensao_centralizada(dados["geometria"], largura, altura,
                                      margem=1.55 if tematico else 1.18)
        denom = quadro.width() * 1000.0 / (largura * fator)
        if denom <= denom_max:
            return formato
    return ordem_iso[fim]


def _caixas_encaixe(geometria):
    """Define o quadro do mapa e o encaixe do painel conforme a forma do imóvel.

    A prancha-base A3 reserva a coluna (10,19)-(255,235) para o mapa e a
    partir de x=262 fica o painel de dados. Para polígonos estreitos o quadro
    passa a abraçar o imóvel, eliminando a faixa vazia:

    - tira comprida (razão >= 3,4): o mapa ocupa a largura total da folha e o
      painel de dados é reorganizado em duas colunas abaixo dele;
    - tira vertical (razão <= 0,59): a largura do quadro encolhe e o painel de
      dados é deslocado para a esquerda, colado no mapa;
    - demais casos: quadro padrão A3 (245 x 216).
    """
    ext = geometria.boundingBox()
    razao = (ext.width() / ext.height()) if ext.height() > 0 else 999.0
    largura, altura = 245.0, 216.0
    largura_total = razao >= 3.4
    tira_vertical = razao <= 0.59
    if largura_total:
        largura = 400.0
        altura = min(80.0, max(40.0, 400.0 / razao + 6.0))
    elif tira_vertical:
        largura = min(245.0, max(60.0, 216.0 * razao + 8.0))
    return {
        "mapa": {"x": 10.0, "y": 19.0, "largura": largura, "altura": altura},
        "largura_total": largura_total,
        "tira_vertical": tira_vertical,
        "razao": razao,
    }


def _ajustar_layout_a_folha(layout, formato_folha, fator):
    """Redimensiona todos os itens da prancha A3-base para outro formato ISO."""
    if math.isclose(fator, 1.0, rel_tol=0, abs_tol=1e-9):
        return

    itens = []
    for item in layout.items():
        if not isinstance(item, QgsLayoutItem) or isinstance(item, QgsLayoutItemPage):
            continue
        itens.append((
            item, item.page(), item.pagePositionWithUnits(), item.sizeWithUnits(),
        ))

    for pagina in layout.pageCollection().pages():
        pagina.setPageSize(formato_folha, _orientacao_qgis(layout))

    for item, numero_pagina, posicao, tamanho in itens:
        item.attemptMove(QgsLayoutPoint(
            posicao.x() * fator, posicao.y() * fator, QgsUnitTypes.LayoutUnit.LayoutMillimeters,
        ), True, False, numero_pagina)
        item.attemptResize(QgsLayoutSize(
            tamanho.width() * fator, tamanho.height() * fator, QgsUnitTypes.LayoutUnit.LayoutMillimeters,
        ))
        if isinstance(item, QgsLayoutItemLabel):
            for propriedade in ("anchor_x", "anchor_y", "offset_x", "offset_y", "segment_offset_x", "segment_offset_y"):
                chave = "agrimensura/" + propriedade
                valor = item.customProperty(chave, None)
                if valor is not None:
                    item.setCustomProperty(chave, float(valor) * fator)
            fonte = item.font()
            # Não reduzir abaixo do mínimo de leitura, inclusive em A4.
            fonte.setPointSizeF(max(fonte.pointSizeF() * fator, 7.0))
            item.setFont(fonte)


def _texto_escala(mapa, extensao_mapa, fator_layout=1.0):
    denominador = _denominador_escala(mapa, extensao_mapa)
    if denominador is None:
        return "não calculada"
    if fator_layout > 0:
        denominador /= fator_layout
    if not math.isfinite(denominador) or denominador <= 0:
        return "não calculada"
    return f"1:{denominador:,.0f}".replace(",", ".")


def _angulo_assinado_dms(valor):
    """Formata um ângulo com sinal e precisão de segundos."""
    sinal = "−" if valor < 0 else "+"
    total_segundos = int(round(abs(valor) * 3600))
    graus, resto = divmod(total_segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    return f'{sinal}{graus:02d}°{minutos:02d}\'{segundos:02d}"'


def _texto_controle_fechamento(dados):
    fechamento = dados.get("fechamento_caderneta")
    if not fechamento:
        return ""
    precisao = fechamento.get("precisao_relativa")
    texto_precisao = (
        "sem resíduo linear significativo" if precisao is None
        else "1:" + f"{precisao:,.0f}".replace(",", ".")
    )
    return (
        f"\nFechamento angular observado: "
        f"{_angulo_assinado_dms(fechamento['erro_angular_graus'])}"
        f"\nErro linear observado: {_numero_tabela(fechamento['erro_linear_m'])} m"
        f"\nPrecisão relativa observada: {texto_precisao}"
    )


def _texto_referencia_da_planta(dados, escala):
    """Resumo cartográfico legível, com fechamento completo no relatório técnico."""
    linhas = [
        f"Sistema: {dados['crs_descricao']}",
        f"{dados['crs_authid'] or 'SRC projetado personalizado'} | metro | Escala aproximada: {escala}",
        "Azimutes de quadrícula; distâncias planas.",
    ]
    fechamento = dados.get("fechamento_caderneta")
    if fechamento:
        precisao = fechamento.get("precisao_relativa")
        texto_precisao = ("sem resíduo significativo" if precisao is None
                          else "1:" + f"{precisao:,.0f}".replace(",", "."))
        erro_linear = f"{fechamento['erro_linear_m']:.4f}".replace(".", ",")
        linhas.extend([
            f"Fechamento: eα {_angulo_assinado_dms(fechamento['erro_angular_graus'])}; "
            f"eL {erro_linear} m; {texto_precisao}.",
            "Peça de conferência; critérios e ajuste no relatório técnico.",
        ])
    else:
        linhas.append("Peça de conferência; não representa certificação SIGEF.")
    return "\n".join(linhas)


def _parametro_proj(texto_proj, nome):
    correspondencia = re.search(
        rf"(?:^|\s)\+{re.escape(nome)}=([-+]?(?:\d+(?:\.\d*)?|\.\d+))",
        texto_proj,
    )
    return float(correspondencia.group(1)) if correspondencia else None


def _informacoes_cartograficas(dados, escala_mapa):
    """Monta os dados do quadro pelo SRC e pelo centroide do imóvel."""
    crs = dados["crs"]
    proj = crs.toProj() if hasattr(crs, "toProj") else ""
    projecao_utm = bool(re.search(r"(?:^|\s)\+proj=utm(?:\s|$)", proj))
    zona = _parametro_proj(proj, "zone") if projecao_utm else None
    if projecao_utm and zona:
        zona = int(zona)
        descricao_projecao = f"UTM zona {zona}{'S' if re.search(r'(?:^|\s)\+south(?:\s|$)', proj) else 'N'}"
        meridiano_central = float(zona * 6 - 183)
        fator_origem = 0.9996
    else:
        descricao_projecao = crs.description() or "Projeção do SRC"
        meridiano_central = _parametro_proj(proj, "lon_0")
        fator_origem = _parametro_proj(proj, "k_0")
        if fator_origem is None:
            fator_origem = _parametro_proj(proj, "k")

    crs_geografico_id = crs.geographicCrsAuthId() if hasattr(crs, "geographicCrsAuthId") else ""
    if crs_geografico_id == "EPSG:4674":
        datum = "SIRGAS 2000"
    elif crs_geografico_id == "EPSG:4326":
        datum = "WGS 84"
    else:
        datum = crs_geografico_id or "conforme SRC"

    convergencia = None
    fator_local = None
    try:
        crs_geografico = crs.toGeographicCrs()
        if crs_geografico.isValid():
            centro = dados["geometria"].centroid().asPoint()
            ponto_geografico = QgsCoordinateTransform(
                crs, crs_geografico, QgsProject.instance(),
            ).transform(QgsPointXY(centro.x(), centro.y()))
            if hasattr(crs, "factors"):
                fatores = crs.factors(QgsPoint(ponto_geografico.x(), ponto_geografico.y()))
                if fatores.isValid():
                    valor_convergencia = float(fatores.meridianConvergence())
                    if math.isfinite(valor_convergencia):
                        convergencia = valor_convergencia
                    escalas = (float(fatores.meridionalScale()), float(fatores.parallelScale()))
                    escalas = [valor for valor in escalas if math.isfinite(valor) and valor > 0]
                    if escalas:
                        fator_local = sum(escalas) / len(escalas)
    except (QgsCsException, AttributeError, TypeError, ValueError, RuntimeError):
        # A ficha ainda mostra os parâmetros do SRC se a transformação local falhar.
        pass

    linhas = [
        f"Projeção: {descricao_projecao}",
        f"Datum: {datum}",
    ]
    if meridiano_central is not None:
        linhas.append(
            f"Meridiano central: {_coordenada_geografica_dms(meridiano_central, False)}",
        )
    if convergencia is not None:
        linhas.append(f"Convergência: {_angulo_assinado_dms(convergencia)}")
    else:
        linhas.append("Convergência: indisponível")
    if fator_local is not None:
        linhas.append(f"Fator local K: {fator_local:.6f}")
    elif fator_origem is not None:
        linhas.append(f"Fator na origem k₀: {fator_origem:.6f}")
    else:
        linhas.append("Fator de escala: indisponível")
    linhas.extend((
        f"SRC: {dados['crs_authid']} | Unidade: m",
        f"Escala inicial: {escala_mapa}",
    ))
    return linhas


def _dados_diagrama_orientacao(dados):
    """Calcula os ângulos locais dos nortes de quadrícula, geográfico e magnético."""
    crs = dados["crs"]
    centro = dados["geometria"].centroid().asPoint()
    crs_wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
    para_geografico = QgsCoordinateTransform(crs, crs_wgs84, QgsProject.instance())
    para_projetado = QgsCoordinateTransform(crs_wgs84, crs, QgsProject.instance())
    geografico = para_geografico.transform(QgsPointXY(centro.x(), centro.y()))
    latitude, longitude = float(geografico.y()), float(geografico.x())

    # Projeta um pequeno deslocamento ao norte geodésico para medir a direção
    # verdadeira no plano da quadrícula, sem depender do sinal da convergência.
    deslocamento_latitude = 0.001 if latitude < 89.999 else -0.001
    ponto_norte = para_projetado.transform(
        QgsPointXY(longitude, latitude + deslocamento_latitude),
    )
    gamma = math.degrees(math.atan2(ponto_norte.x() - centro.x(), ponto_norte.y() - centro.y()))
    gamma = (gamma + 180.0) % 360.0 - 180.0

    data_calculo = date.today()
    primeiro_dia = date(data_calculo.year, 1, 1)
    dias_ano = 366 if (date(data_calculo.year + 1, 1, 1) - primeiro_dia).days == 366 else 365
    ano_decimal = data_calculo.year + (data_calculo - primeiro_dia).days / dias_ano
    try:
        declinacao, intensidade_horizontal = declinacao_magnetica(
            latitude, longitude, ano_decimal,
        )
        if intensidade_horizontal < 2000:
            declinacao = None
            aviso = "Zona de baixa confiabilidade magnética"
        elif intensidade_horizontal < 6000:
            aviso = "Atenção: intensidade magnética reduzida"
        else:
            aviso = ""
    except (ValueError, ArithmeticError, OverflowError):
        declinacao, aviso = None, "NM indisponível (fora da validade do WMM-2025)"
    return {
        "convergencia": gamma,
        "declinacao": declinacao,
        "latitude": latitude,
        "longitude": longitude,
        "data": data_calculo,
        "aviso": aviso,
    }


def _angulo_com_ponto_cardinal(valor):
    """Formata ângulo assinado em DMS com a indicação leste/oeste."""
    if valor is None:
        return "indisponível"
    total_segundos = int(round(abs(valor) * 3600))
    graus, resto = divmod(total_segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    cardinal = "E" if valor >= 0 else "W"
    return f"{graus:02d}°{minutos:02d}′{segundos:02d}″ {cardinal}"


def _adicionar_seta_norte(layout, origem_x, origem_y, angulo, comprimento, rotulo, cor):
    """Desenha uma seta vetorial preenchida, com ponta gráfica (não caractere)."""
    radianos = math.radians(angulo)
    vx, vy = math.sin(radianos), -math.cos(radianos)
    nx, ny = math.cos(radianos), math.sin(radianos)
    ponta = (origem_x + vx * comprimento, origem_y + vy * comprimento)
    base_ponta = (ponta[0] - vx * 2.3, ponta[1] - vy * 2.3)
    meia_haste, meia_ponta = 0.24, 1.15
    coordenadas = [
        (origem_x + nx * meia_haste, origem_y + ny * meia_haste),
        (base_ponta[0] + nx * meia_haste, base_ponta[1] + ny * meia_haste),
        (base_ponta[0] + nx * meia_ponta, base_ponta[1] + ny * meia_ponta),
        ponta,
        (base_ponta[0] - nx * meia_ponta, base_ponta[1] - ny * meia_ponta),
        (base_ponta[0] - nx * meia_haste, base_ponta[1] - ny * meia_haste),
        (origem_x - nx * meia_haste, origem_y - ny * meia_haste),
    ]
    minimo_x = min(x for x, _ in coordenadas)
    minimo_y = min(y for _, y in coordenadas)
    poligono = QPolygonF([
        QPointF(x - minimo_x, y - minimo_y) for x, y in coordenadas
    ])
    item = QgsLayoutItemPolygon(poligono, layout)
    item.setSymbol(QgsFillSymbol.createSimple({
        "color": cor.name(), "outline_color": cor.name(), "outline_width": "0.15",
        "joinstyle": "round",
    }))
    layout.addLayoutItem(item)
    item.attemptMove(QgsLayoutPoint(minimo_x, minimo_y, QgsUnitTypes.LayoutUnit.LayoutMillimeters), False)

    # Rótulos curtos junto às pontas permitem identificar cada direção mesmo
    # quando os ângulos ficam muito próximos.
    if rotulo:
        rotulo_x = ponta[0] - 6.0 if vx >= 0 else ponta[0] + 0.8
        rotulo_y = ponta[1] - 2.0
        _adicionar_rotulo(
            layout, rotulo, rotulo_x, rotulo_y, 8.0, 5.0, 7.0, True,
            alinhamento=Qt.AlignmentFlag.AlignHCenter, cor_texto=cor,
        )


def _adicionar_arco_orientacao(layout, origem_x, origem_y, angulo_inicial, diferenca, raio, cor):
    """Desenha um arco fino com a diferença angular real, em graus."""
    if diferenca is None or abs(diferenca) < 0.15:
        return
    passos = max(4, min(48, int(abs(diferenca) * 1.5)))
    angulos = [angulo_inicial + diferenca * i / passos for i in range(passos + 1)]
    pontos = []
    for r in (raio + 0.22, raio - 0.22):
        sequencia = angulos if r > raio else list(reversed(angulos))
        pontos.extend(QPointF(
            origem_x + math.sin(math.radians(a)) * r,
            origem_y - math.cos(math.radians(a)) * r,
        ) for a in sequencia)
    minimo_x = min(p.x() for p in pontos)
    minimo_y = min(p.y() for p in pontos)
    poligono = QPolygonF([QPointF(p.x() - minimo_x, p.y() - minimo_y) for p in pontos])
    item = QgsLayoutItemPolygon(poligono, layout)
    item.setSymbol(QgsFillSymbol.createSimple({
        "color": cor.name(), "outline_color": cor.name(), "outline_width": "0.05",
    }))
    layout.addLayoutItem(item)
    item.attemptMove(QgsLayoutPoint(minimo_x, minimo_y, QgsUnitTypes.LayoutUnit.LayoutMillimeters), False)


def _adicionar_diagrama_orientacao(
    layout, dados, escala_mapa, mapa, extensao_mapa,
    ox=262.0, oy=19.0, largura=48.0, compacto=False,
):
    """Diagrama vetorial com chamadas e nortes vinculados ao mapa QGIS."""
    titulo = ("ORIENTAÇÃO" if layout.customProperty("agrimensura/formato_folha", "") == "A4"
              else "DIAGRAMA DE ORIENTAÇÃO")
    _adicionar_cabecalho(layout, titulo, ox, oy, largura, 6, 5.6).setId("agrimensura_titulo_orientacao")
    layout.setCustomProperty("agrimensura/orientacao_mapa_id", mapa.id())
    origem_x, origem_y = ox + 24.0, oy + 26.0
    # Recorta apenas o espaço transparente: o desenho mantém a escala 1:1.
    # A caixa antiga de 48 mm saía da margem esquerda do novo retrato ao girar.
    tamanho_svg = 40 if layout.customProperty("agrimensura/composicao_retrato", "") == "2" else 48
    metade_svg = tamanho_svg / 2
    estilos = (
        ("NQ", QColor("#404B44"), 8.0, "M0,-8 L10,-8 L10,-5", 14.0, -5.0),
        ("NG", COR_DESTAQUE, 11.0, "M0,-11 L0,-14", 0.0, -17.0),
        ("NM", QColor("#7D8880"), 14.0, "M0,-14 L-10,-14 L-10,-10", -14.0, -10.0),
    )
    for codigo, cor, comprimento, chamada, dx, dy in estilos:
        tracejado = 'stroke-dasharray="1.4 0.9"' if codigo == "NM" else ""
        origem = ('<circle cx="0" cy="0" r="0.55" fill="white" stroke="#404B44" stroke-width="0.22"/>'
                  if codigo == "NQ" else "")
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{tamanho_svg}" height="{tamanho_svg}" '
            f'viewBox="{-metade_svg} {-metade_svg} {tamanho_svg} {tamanho_svg}">'
            f'<path d="{chamada}" fill="none" stroke="{cor.name()}" stroke-width="0.14" stroke-linejoin="round"/>'
            f'<path d="M0,0 L0,{-comprimento + 1.6}" fill="none" stroke="{cor.name()}" '
            f'stroke-width="0.28" {tracejado}/>'
            f'<path d="M0,{-comprimento} L-0.8,{-comprimento + 1.8} L0.8,{-comprimento + 1.8} Z" fill="{cor.name()}"/>'
            f'{origem}</svg>'
        )
        fonte_svg = "base64:" + base64.b64encode(svg.encode("utf-8")).decode("ascii")
        simbolo = QgsMarkerSymbol([QgsSvgMarkerSymbolLayer(fonte_svg, tamanho_svg, 0)])
        simbolo.setSize(tamanho_svg)
        marcador = QgsLayoutItemMarker(layout)
        marcador.setId("agrimensura_norte_" + codigo)
        layout.addLayoutItem(marcador)
        marcador.setSymbol(simbolo)
        marcador.setReferencePoint(QgsLayoutItem.ReferencePoint.Middle)
        marcador.attemptMove(QgsLayoutPoint(origem_x, origem_y))
        marcador.setLinkedMap(mapa)
        marcador.setNorthMode(QgsLayoutNorthArrowHandler.NorthMode.GridNorth)
        marcador.setCustomProperty("agrimensura/norte/origem_x", origem_x)
        marcador.setCustomProperty("agrimensura/norte/origem_y", origem_y)
        marcador.setCustomProperty("agrimensura/norte/tamanho_svg", tamanho_svg)
        rotulo = _adicionar_rotulo(layout, codigo, origem_x, origem_y, 8, 5, 7, True,
            alinhamento=Qt.AlignmentFlag.AlignHCenter, cor_texto=cor)
        rotulo.setId("agrimensura_norte_rotulo_" + codigo)
        rotulo.setCustomProperty("agrimensura/norte/dx", dx)
        rotulo.setCustomProperty("agrimensura/norte/dy", dy)
        rotulo.setCustomProperty("agrimensura/norte/fator", 1.0)
    amplo = largura >= 80
    if amplo:
        for i, descricao in enumerate(("NQ · quadrícula", "NG · geográfico", "NM · magnético")):
            _adicionar_rotulo(layout, descricao, ox + 53, oy + 8 + i * 5, largura - 53, 5, 7,
                cor_texto=COR_TEXTO_SECUNDARIO)
    x_info = ox + 53 if amplo else ox
    w_info = min(largura - 53, 48) if amplo else largura
    y_info = oy + 25 if amplo else oy + 49
    for i, (nome, texto) in enumerate((("gamma", "γ · NG/NQ"), ("declinacao", "D · NM/NG"))):
        _adicionar_rotulo(layout, texto, x_info, y_info + i * 5, 21, 5, 7, True,
            cor_texto=COR_TEXTO_SECUNDARIO)
        valor = _adicionar_rotulo(layout, "", x_info + 21, y_info + i * 5, w_info - 21, 5, 7,
            alinhamento=Qt.AlignmentFlag.AlignRight)
        valor.setId("agrimensura_norte_" + nome)
    modelo = _adicionar_rotulo(layout, "", x_info, y_info + 10, w_info, 10, 7,
        cor_texto=COR_TEXTO_SECUNDARIO, alinhamento_vertical=Qt.AlignmentFlag.AlignTop)
    modelo.setId("agrimensura_norte_data")
    _atualizar_diagrama_orientacao(layout, dados)


def _atualizar_diagrama_orientacao(layout, dados):
    if layout.itemById("agrimensura_norte_NQ") is None:
        return
    orientacao = _dados_diagrama_orientacao(dados)
    gamma, declinacao = orientacao["convergencia"], orientacao["declinacao"]
    for codigo, angulo in (("NQ", 0.0), ("NG", gamma), ("NM", gamma + (declinacao or 0.0))):
        marcador = layout.itemById("agrimensura_norte_" + codigo)
        rotulo = layout.itemById("agrimensura_norte_rotulo_" + codigo)
        marcador.setNorthOffset(angulo)
        disponivel = codigo != "NM" or declinacao is not None
        marcador.setVisibility(disponivel)
        rotulo.setVisibility(disponivel)
    layout.itemById("agrimensura_norte_gamma").setText(_angulo_com_ponto_cardinal(gamma))
    layout.itemById("agrimensura_norte_declinacao").setText(_angulo_com_ponto_cardinal(declinacao))
    texto = f"WMM-2025 · {orientacao['data'].strftime('%d/%m/%Y')}"
    if orientacao["aviso"]:
        texto += "\n" + ("NM indisponível" if declinacao is None else "NM: baixa intensidade")
    layout.itemById("agrimensura_norte_data").setText(texto)


def _posicionar_siglas_orientacao(layout):
    """Mantém os textos horizontais nos extremos das chamadas giratórias."""
    for codigo in ("NQ", "NG", "NM"):
        marcador = layout.itemById("agrimensura_norte_" + codigo)
        rotulo = layout.itemById("agrimensura_norte_rotulo_" + codigo)
        if marcador is None or rotulo is None:
            continue
        fator = float(rotulo.customProperty("agrimensura/norte/fator", 1.0))
        dx = float(rotulo.customProperty("agrimensura/norte/dx", 0)) * fator
        dy = float(rotulo.customProperty("agrimensura/norte/dy", 0)) * fator
        radianos = math.radians(marcador.northArrowRotation())
        origem = marcador.positionWithUnits()
        tamanho = rotulo.sizeWithUnits()
        rotulo.attemptMove(QgsLayoutPoint(
            origem.x() + dx * math.cos(radianos) - dy * math.sin(radianos) - tamanho.width() / 2,
            origem.y() + dx * math.sin(radianos) + dy * math.cos(radianos) - tamanho.height() / 2,
        ))


def _posicionar_anotacoes_perimetricas(layout, segmentos_atualizados=None):
    """Ancora textos às coordenadas do mapa, incluindo os dois tipos de giro.

    As camadas auxiliares guardadas no projeto fornecem as coordenadas também
    após reabrir. O deslocamento manual é a diferença para a última âncora.
    """
    mapa = layout.itemById("agrimensura_mapa_principal")
    camada = _camada_vinculada_ao_layout(layout, "vertices")
    roteiro = _camada_vinculada_ao_layout(layout, "roteiro_completo")
    if mapa is None or camada is None or roteiro is None:
        return
    transformar = QgsCoordinateTransform(camada.crs(), mapa.crs(), layout.project())
    pontos = {}
    for feicao in camada.getFeatures():
        ponto = transformar.transform(feicao.geometry().asPoint())
        local = mapa.mapToItemCoords(QPointF(ponto.x(), ponto.y()))
        pontos[str(feicao["vertex_id"])] = mapa.mapToScene(local)
    lados = {f"{f['Ini']}|{f['Fim']}": (str(f["Ini"]), str(f["Fim"]))
             for f in roteiro.getFeatures()}
    radianos = math.radians(mapa.mapRotation() + mapa.rotation())
    seno, cosseno = math.sin(radianos), math.cos(radianos)
    minimalista = layout.customProperty("agrimensura/estilo", "") == "minimalista"
    for item in layout.items():
        if not isinstance(item, QgsLayoutItemLabel):
            continue
        vertice_id = item.customProperty("agrimensura/vertex_id", "")
        segmento_id = item.customProperty("agrimensura/segment_id", "")
        if not vertice_id and not segmento_id:
            continue
        dx = item.pos().x() - float(item.customProperty("agrimensura/anchor_x", item.pos().x()))
        dy = item.pos().y() - float(item.customProperty("agrimensura/anchor_y", item.pos().y()))
        if vertice_id:
            ponto = pontos.get(vertice_id)
            if ponto is None:
                continue
            x = ponto.x() + float(item.customProperty("agrimensura/offset_x", 5.5))
            y = ponto.y() + float(item.customProperty("agrimensura/offset_y", -1.75))
            item.attemptMove(QgsLayoutPoint(x + dx, y + dy))
            item.setCustomProperty("agrimensura/anchor_x", x)
            item.setCustomProperty("agrimensura/anchor_y", y)
            continue
        lado = lados.get(segmento_id)
        if lado is None or lado[0] not in pontos or lado[1] not in pontos:
            continue
        inicio, fim = pontos[lado[0]], pontos[lado[1]]
        largura, altura = item.sizeWithUnits().width(), item.sizeWithUnits().height()
        segmento = (segmentos_atualizados or {}).get(segmento_id)
        if segmento is not None:
            distancia = _numero_tabela(segmento["distancia_m"])
            linhas = ((f"{distancia} m",) if minimalista else (
                f"Az. {segmento['azimute_dms']}", f"R. {segmento['rumo_dms']}", f"D: {distancia} m",
            ))
            item.setText("\n".join(linhas))
            fonte = item.font()
            largura = max(largura, *(_largura_texto_milimetros(linha, fonte) + 0.4 for linha in linhas))
            if not minimalista:
                altura = max(altura, fonte.pointSizeF() * 25.4 / 72.0 * 4.0)
        # Recomeçar sem giro impede a acumulação de deslocamentos pela caixa
        # delimitadora de itens rotacionados nas atualizações sucessivas.
        item.setItemRotation(0.0, True)
        item.attemptResize(QgsLayoutSize(largura, altura))
        ox = float(item.customProperty("agrimensura/segment_offset_x", 0.0)) if minimalista else 0.0
        oy = float(item.customProperty("agrimensura/segment_offset_y", 0.0)) if minimalista else 0.0
        x = (inicio.x() + fim.x()) / 2 + ox * cosseno - oy * seno - largura / 2
        y = (inicio.y() + fim.y()) / 2 + ox * seno + oy * cosseno - altura / 2
        item.attemptMove(QgsLayoutPoint(x + dx, y + dy))
        angulo = math.degrees(math.atan2(fim.y() - inicio.y(), fim.x() - inicio.x()))
        if angulo > 90:
            angulo -= 180
        elif angulo < -90:
            angulo += 180
        item.setItemRotation(angulo, True)
        item.setCustomProperty("agrimensura/anchor_x", item.pos().x() - dx)
        item.setCustomProperty("agrimensura/anchor_y", item.pos().y() - dy)


def _vincular_rotacao_orientacao(layout):
    mapa_id = layout.customProperty("agrimensura/orientacao_mapa_id", "")
    mapa = layout.itemById(mapa_id) if mapa_id else None
    if mapa is None:
        return
    if not getattr(layout, "_vertia_vinculo_orientacao", None):
        def sincronizar(*args):
            if getattr(layout, "_vertia_sincronizando_anotacoes", False):
                return
            layout._vertia_sincronizando_anotacoes = True
            try:
                _posicionar_siglas_orientacao(layout)
                _posicionar_anotacoes_perimetricas(layout)
            except RuntimeError:
                pass  # A remoção do layout também remove os itens Qt.
            finally:
                layout._vertia_sincronizando_anotacoes = False
        mapa.mapRotationChanged.connect(sincronizar)
        mapa.rotationChanged.connect(sincronizar)
        mapa.extentChanged.connect(sincronizar)
        layout.refreshed.connect(sincronizar)
        layout._vertia_vinculo_orientacao = sincronizar
    _posicionar_siglas_orientacao(layout)
    _posicionar_anotacoes_perimetricas(layout)


def restaurar_vinculos_orientacao(projeto=None):
    projeto = projeto or QgsProject.instance()
    for layout in projeto.layoutManager().printLayouts():
        _vincular_rotacao_orientacao(layout)


def _ajustar_diagrama_orientacao(layout, fator):
    for codigo in ("NQ", "NG", "NM"):
        marcador = layout.itemById("agrimensura_norte_" + codigo)
        rotulo = layout.itemById("agrimensura_norte_rotulo_" + codigo)
        if marcador is None:
            continue
        marcador.symbol().setSize(float(marcador.customProperty("agrimensura/norte/tamanho_svg", 48)) * fator)
        marcador.setSymbol(marcador.symbol().clone())
        marcador.attemptMove(QgsLayoutPoint(
            float(marcador.customProperty("agrimensura/norte/origem_x")) * fator,
            float(marcador.customProperty("agrimensura/norte/origem_y")) * fator,
        ))
        rotulo.setCustomProperty("agrimensura/norte/fator", fator)
    _vincular_rotacao_orientacao(layout)


def _coordenada_geografica_dms(valor, latitude):
    hemisferio = ("S" if valor < 0 else "N") if latitude else ("W" if valor < 0 else "E")
    total_segundos = round(abs(valor) * 3600)
    graus, resto = divmod(total_segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    return f'{graus:02d}°{minutos:02d}\'{segundos:02d}" {hemisferio}'


def _numero_tabela(valor):
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _passo_agradavel(valor):
    """Arredonda para 1, 2 ou 5 × potência de dez, apropriado à escala gráfica."""
    if valor <= 0:
        return 1
    potencia = 10 ** math.floor(math.log10(valor))
    mantissa = valor / potencia
    base = 1 if mantissa <= 1 else 2 if mantissa <= 2 else 5 if mantissa <= 5 else 10
    return base * potencia


def _extensao_centralizada(geometria, largura_mm, altura_mm, margem=1.18):
    """Enquadra a geometria com folga para nunca tocar a moldura do mapa.

    A margem é aplicada antes de ajustar a proporção do quadro; assim, mesmo
    após o QGIS adequar a extensão ao retângulo do mapa, toda a poligonal fica
    dentro da grade, com espaço também para os rótulos dos vértices.
    """
    ext = QgsRectangle(geometria.boundingBox())
    ext.scale(margem)
    proporcao_quadro = largura_mm / altura_mm
    proporcao_ext = ext.width() / ext.height()
    cx, cy = ext.center().x(), ext.center().y()
    largura, altura = ext.width(), ext.height()
    if proporcao_ext > proporcao_quadro:
        altura = largura / proporcao_quadro
    else:
        largura = altura * proporcao_quadro
    return QgsRectangle(cx - largura / 2, cy - altura / 2, cx + largura / 2, cy + altura / 2)


def _texto_roteiro(segmentos):
    """Tabela textual estável, evitando a paginação automática de multiframes."""
    linhas = ["INICIAL | FINAL | AZIMUTE | RUMO | DISTÂNCIA (m) | LIMITE | CONFRONTANTE"]
    for segmento in segmentos:
        inicio, fim = segmento["inicio"], segmento["fim"]
        linhas.append(
            f"{inicio['id']} | {fim['id']} | {segmento['azimute_dms']} | {segmento['rumo_dms']} | "
            f"{_numero_tabela(segmento['distancia_m'])} | "
            f"{segmento.get('tipo_limite') or '—'} | {segmento.get('confrontante') or '—'}"
        )
    return "\n".join(linhas)


def _camada_roteiro(segmentos, crs):
    """Camada temporária apenas para alimentar a tabela de atributos do layout."""
    camada = QgsVectorLayer("LineString", "Roteiro perimétrico", "memory")
    camada.setCrs(crs)
    provedor = camada.dataProvider()
    provedor.addAttributes([
        QgsField("Linha", QVariant.String), QgsField("Azimute", QVariant.String),
        QgsField("Rumo", QVariant.String),
        QgsField("Dist_m", QVariant.String), QgsField("Norte_Y", QVariant.String),
        QgsField("Leste_X", QVariant.String), QgsField("Limite", QVariant.String),
        QgsField("Confront", QVariant.String),
    ])
    camada.updateFields()
    feicoes = []
    for s in segmentos:
        f = QgsFeature(camada.fields())
        ini, fim = s["inicio"], s["fim"]
        f.setGeometry(QgsGeometry.fromPolylineXY([
            QgsPointXY(ini["leste"], ini["norte"]), QgsPointXY(fim["leste"], fim["norte"])
        ]))
        f.setAttributes([
            f"{ini['id']} - {fim['id']}", s["azimute_dms"], s["rumo_dms"],
            _numero_tabela(s["distancia_m"]),
            _numero_tabela(fim["norte"]), _numero_tabela(fim["leste"]),
            s.get("tipo_limite") or "—", s.get("confrontante") or "—",
        ])
        feicoes.append(f)
    provedor.addFeatures(feicoes)
    camada.updateExtents()
    camada.setCustomProperty(MARCADOR_CAMADA_TEMPORARIA, "roteiro")
    QgsProject.instance().addMapLayer(camada, False)  # permanece somente no projeto, sem legenda
    return camada


def _camada_roteiro_completo(segmentos, crs):
    """Monta a tabela de rodapé com coordenadas planas e geográficas."""
    projeto = QgsProject.instance()
    geografico = QgsCoordinateReferenceSystem("EPSG:4674")
    transformar = QgsCoordinateTransform(crs, geografico, projeto)
    camada = QgsVectorLayer("LineString", "Roteiro perimétrico", "memory")
    camada.setCrs(crs)
    campos = [
        QgsField("Ini", QVariant.String), QgsField("Fim", QVariant.String),
        QgsField("Azimute", QVariant.String), QgsField("Rumo", QVariant.String),
        QgsField("Angulo", QVariant.String),
        QgsField("Dist_m", QVariant.String),
        QgsField("Norte_m", QVariant.String), QgsField("Leste_m", QVariant.String),
        QgsField("Latitude", QVariant.String), QgsField("Longitude", QVariant.String),
        QgsField("Limite", QVariant.String), QgsField("Confront", QVariant.String),
    ]
    provedor = camada.dataProvider()
    provedor.addAttributes(campos)
    camada.updateFields()
    feicoes = []
    for segmento in segmentos:
        inicio, fim = segmento["inicio"], segmento["fim"]
        geo = transformar.transform(QgsPointXY(fim["leste"], fim["norte"]))
        f = QgsFeature(camada.fields())
        f.setGeometry(QgsGeometry.fromPolylineXY([
            QgsPointXY(inicio["leste"], inicio["norte"]),
            QgsPointXY(fim["leste"], fim["norte"]),
        ]))
        f.setAttributes([
            inicio["id"], fim["id"], segmento["azimute_dms"], segmento["rumo_dms"],
            segmento.get("angulo_interno_dms", "—"),
            _numero_tabela(segmento["distancia_m"]), _numero_tabela(fim["norte"]),
            _numero_tabela(fim["leste"]),
            _coordenada_geografica_dms(geo.y(), True),
            _coordenada_geografica_dms(geo.x(), False),
            segmento.get("tipo_limite") or "—",
            segmento.get("confrontante") or "—",
        ])
        feicoes.append(f)
    provedor.addFeatures(feicoes)
    camada.updateExtents()
    camada.setCustomProperty(MARCADOR_CAMADA_TEMPORARIA, "roteiro_completo")
    projeto.addMapLayer(camada, False)
    return camada


def _configurar_identificadores_roteiro(tabela, largura_disponivel):
    """Reserva largura aos códigos e quebra só sua apresentação, sem cortar IDs.

    WrapText só quebra palavras separadas por espaços. Expressões nativas de
    coluna preservam os hífens e continuam portáteis ao salvar/reabrir a planta.
    As demais colunas cedem apenas espaço que seus tokens e cabeçalhos não usam.
    """
    colunas = tabela.columns()
    if len(colunas) < 2 or not tabela.vectorLayer():
        return
    fonte = tabela.contentTextFormat().font()
    fonte.setPointSizeF(tabela.contentTextFormat().size())
    fonte_cabecalho = tabela.headerTextFormat().font()
    fonte_cabecalho.setPointSizeF(tabela.headerTextFormat().size())
    valores = [[str(feicao[coluna.attribute()]) for coluna in colunas]
               for feicao in tabela.vectorLayer().getFeatures()]
    if not valores:
        return
    margem_seguranca = 0.4
    larguras = [coluna.width() for coluna in colunas]
    necessarias = [max(QgsLayoutUtils.textWidthMM(fonte, linha[i])
                      for linha in valores) + margem_seguranca for i in (0, 1)]
    demandas = [max(0.0, necessarias[i] - larguras[i]) for i in (0, 1)]
    demanda_total = sum(demandas)
    if demanda_total > 0:
        folgas = []
        for i, coluna in enumerate(colunas[2:], 2):
            palavras = [palavra for linha in valores for palavra in linha[i].split()]
            minimo = max(
                max((QgsLayoutUtils.textWidthMM(fonte, palavra) for palavra in palavras), default=0),
                max((QgsLayoutUtils.textWidthMM(fonte_cabecalho, palavra)
                     for palavra in coluna.heading().split()), default=0),
            ) + margem_seguranca
            folgas.append(max(0.0, larguras[i] - minimo))
        livre = max(0.0, largura_disponivel - sum(larguras)
                    - 2 * len(colunas) * tabela.cellMargin() - margem_seguranca)
        folga_total = sum(folgas)
        crescimento = min(demanda_total, livre + folga_total)
        for i in (0, 1):
            larguras[i] += crescimento * demandas[i] / demanda_total
        reduzir = max(0.0, crescimento - livre)
        if folga_total > 0:
            for i, folga in enumerate(folgas, 2):
                larguras[i] -= reduzir * folga / folga_total

    for i, coluna in enumerate(colunas):
        coluna.setWidth(larguras[i])
        if i > 1:
            continue
        largura_texto = max(0.5, larguras[i] - margem_seguranca)
        codigos = sorted({linha[i] for linha in valores})
        quebrados = {}
        for codigo in codigos:
            linhas = [""]
            for caractere in codigo:
                candidato = linhas[-1] + caractere
                if linhas[-1] and QgsLayoutUtils.textWidthMM(fonte, candidato) > largura_texto:
                    # Prefere uma separação após o hífen; códigos sem separador
                    # continuam quebrando por caracteres, sem descartar nenhum.
                    corte = linhas[-1].rfind("-") + 1
                    resto = linhas[-1][corte:] + caractere
                    if corte and QgsLayoutUtils.textWidthMM(fonte, resto) <= largura_texto:
                        linhas[-1], nova = linhas[-1][:corte], resto
                    else:
                        nova = caractere
                    linhas.append(nova)
                else:
                    linhas[-1] = candidato
            quebrados[codigo] = "\n".join(linhas)
        if any(codigo != valor for codigo, valor in quebrados.items()):
            campo = QgsExpression.quotedColumnRef(coluna.attribute())
            casos = " ".join(
                f"WHEN {campo} = {QgsExpression.quotedString(codigo)} THEN {QgsExpression.quotedString(valor)}"
                for codigo, valor in quebrados.items()
            )
            maior_caractere = max(QgsLayoutUtils.textWidthMM(fonte, c)
                                  for c in set("W" + "".join(codigos)))
            tamanho_bloco = max(1, int(largura_texto / max(maior_caractere, 0.1)))
            substituicao = QgsExpression.quotedString("\\1")
            fallback = f"regexp_replace({campo}, '(.{{{tamanho_bloco}}})(?=.)', {substituicao} || char(10))"
            coluna.setAttribute(f"CASE {casos} ELSE {fallback} END")
    tabela.setColumns(colunas)


def gerar_layout(dados, identificacao, nome="Planta_Agrimensura", formato_folha="A3", orientacao_folha="Automática"):
    """Cria uma planta ISO com composição própria para retrato ou paisagem."""
    # Folha automática: escolhe a menor folha legível para a poligonal.
    if str(formato_folha or "").strip().upper() in ("AUTOMÁTICA", "AUTOMATICA", "AUTO"):
        formato_folha = escolher_folha_automatica(dados, orientacao_folha=orientacao_folha, identificacao=identificacao)
    projeto = QgsProject.instance()
    fator_folha, formato_folha = _fator_folha(formato_folha)
    orientacao = _normalizar_orientacao(orientacao_folha)
    if orientacao == "Automática":
        orientacao = escolher_orientacao_automatica(dados, formato_folha)
    retrato = orientacao == "Retrato"
    caixas_retrato = _caixas_retrato(identificacao, fator_folha) if retrato else None
    gerente = projeto.layoutManager()
    for existente in gerente.printLayouts():
        if existente.name() == nome:
            gerente.removeLayout(existente)
    _remover_camadas_temporarias(projeto)

    layout = QgsPrintLayout(projeto)
    layout.initializeDefaults()
    layout.setCustomProperty("agrimensura/orientacao_folha", orientacao)
    layout.pageCollection().page(0).setPageSize("A3", _orientacao_qgis(layout))
    layout.setName(nome)
    layout.setCustomProperty("agrimensura/formato_folha", formato_folha)
    for chave in ("camada_origem_id", "feicao_origem_id"):
        if dados.get(chave) is not None:
            layout.setCustomProperty("agrimensura/" + chave, dados[chave])
    layout.setCustomProperty("agrimensura/estilo", "minimalista")
    layout.setCustomProperty("agrimensura/identidade", "vertia")
    layout.setCustomProperty("agrimensura/revisao_visual", "3")
    if retrato:
        layout.setCustomProperty("agrimensura/composicao_retrato", "2")
        layout.setCustomProperty("agrimensura/retrato_regioes", json.dumps({
            chave: [valor * fator_folha for valor in caixa]
            for chave, caixa in caixas_retrato.items()
        }))
    gerente.addLayout(layout)
    linhas_colunas, linhas_compactas, _, entrelinha_identificacao = _medir_identificacao(identificacao, 142, fator_folha)
    altura_identificacao = min(sum(len(v) for _, v in linhas_colunas), len(linhas_compactas)) * entrelinha_identificacao
    compacto_a4 = formato_folha == "A4" and altura_identificacao + 0.6 <= 35 and not dados.get("fechamento_caderneta")

    moldura_pagina = QgsLayoutItemShape(layout)
    moldura_pagina.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
    moldura_pagina.setSymbol(QgsFillSymbol.createSimple({
        "style": "no", "outline_style": "solid",
        "outline_color": COR_BORDA.name(), "outline_width": "0.15",
    }))
    moldura_pagina.attemptMove(QgsLayoutPoint(8, 6, QgsUnitTypes.LayoutUnit.LayoutMillimeters), False)
    moldura_pagina.attemptResize(QgsLayoutSize(281 if retrato else 404, 406 if retrato else 283, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    layout.addLayoutItem(moldura_pagina)

    mapa = QgsLayoutItemMap(layout)
    mapa.setId("agrimensura_mapa_principal")
    layout.addLayoutItem(mapa)
    mapa.setCrs(dados["crs"])
    # Encaixe: o quadro do mapa abraça a forma do imóvel (ver _caixas_encaixe).
    caixa = _caixas_encaixe(dados["geometria"])
    if formato_folha == "A4":
        # Em A4, uma coluna fixa reserva altura suficiente aos dados a 7 pt.
        caixa.update(mapa={"largura": 245.0, "altura": 216.0 if compacto_a4 else 229.0},
                     largura_total=False, tira_vertical=False)
    largura_mapa = caixa["mapa"]["largura"]
    mapa_y = 32.0
    altura_mapa = max(40.0, caixa["mapa"]["altura"] - (mapa_y - 19.0))
    if retrato:
        _, mapa_y, largura_mapa, altura_mapa = caixas_retrato["mapa"]
    tira_h = caixa["largura_total"]
    tira_v = caixa["tira_vertical"]
    y0_painel = mapa_y + altura_mapa + 5.0
    extensao_mapa = _extensao_centralizada(dados["geometria"], largura_mapa, altura_mapa)
    mapa.attemptMove(QgsLayoutPoint(10, mapa_y, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    mapa.attemptResize(QgsLayoutSize(largura_mapa, altura_mapa, QgsUnitTypes.LayoutUnit.LayoutMillimeters))

    # Coordenadas dos blocos do painel de dados (base A3). No modo de largura
    # total o painel vira duas colunas abaixo do mapa; em tira vertical desliza
    # para a esquerda colado no quadro; nos demais casos mantém a coluna padrão.
    y_roteiro = 239.0
    if tira_h:
        # A sobra vertical é dividida entre o espaço acima e abaixo da primeira
        # fileira do painel, mantendo o roteiro no rodapé e sem faixas vazias.
        y_row1 = y0_painel + max(0.0, (112.0 - y0_painel)) / 2.0
        # Coluna esquerda: diagrama + situação no topo, identificação no pé.
        x_diag, y_diag, w_diag = 10.0, y_row1, 96.0
        x_sit, y_sit, y_sit_hdr = 110.0, y_row1 + 7.0, y_row1
        x_ident, y_ident, w_ident = 10.0, 182.0, 196.0
        # Coluna direita: áreas + assinaturas, referência e convenções.
        x_ar, y_ar, w_ar = 214.0, y_row1, 72.0
        x_ass, y_ass, w_ass = 292.0, y_row1, 118.0
        x_ref, y_ref, w_ref = 214.0, 174.0, 196.0
        x_conv, y_conv, w_conv = 214.0, 215.0, 196.0
        dx_conv_esq = dx_conv_dir = x_conv - 262.0
    elif tira_v:
        # O painel inteiro desliza para colar no mapa estreito.
        px = 10.0 + largura_mapa + 5.0
        x_diag, y_diag, w_diag = px, 32.0, 308.0 - px
        x_sit, y_sit, y_sit_hdr = 314.0, 40.0, 32.0
        x_ident, y_ident, w_ident = px, 90.0, 410.0 - px
        x_ar, y_ar, w_ar = px, 136.0, min(100.0, 332.0 - px)
        x_ass, y_ass, w_ass = px + w_ar + 6.0, 136.0, 410.0 - px - w_ar - 6.0
        x_ref, y_ref, w_ref = px, 182.0, 410.0 - px
        x_conv, y_conv, w_conv = px, 213.0, 410.0 - px
        # Itens da direita das convenções permanecem junto à margem.
        dx_conv_esq, dx_conv_dir = px - 262.0, 0.0
    else:
        x_diag, y_diag, w_diag = 262.0, 19.0, 48.0
        x_sit, y_sit, y_sit_hdr = 314.0, 33.0, 25.0
        x_ident, y_ident, w_ident = 262.0, 90.0, 148.0
        x_ar, y_ar, w_ar = 262.0, 136.0, 72.0
        x_ass, y_ass, w_ass = 338.0, 136.0, 72.0
        x_ref, y_ref, w_ref = 262.0, 182.0, 148.0
        x_conv, y_conv, w_conv = 262.0, 213.0, 148.0
        dx_conv_esq = dx_conv_dir = 0.0
    if formato_folha == "A4":
        y_ar = y_ass = 154.0
        y_ref, y_conv, y_roteiro = 199.0, 234.0, 254.0
        if compacto_a4:
            y_ar = y_ass = 136.0
            y_ref, y_conv, y_roteiro = 182.0, 212.0, 240.0
    if retrato:
        tira_h = tira_v = False
        x_diag, y_diag, w_diag, _ = caixas_retrato["orientacao"]
        x_sit, y_sit_hdr, _, _ = caixas_retrato["situacao"]
        y_sit = y_sit_hdr + 8.0
        x_ar, y_ar, w_ar, _ = caixas_retrato["medidas"]
        x_ident, y_ident, w_ident, _ = caixas_retrato["identificacao"]
        x_ass, y_ass, w_ass, _ = caixas_retrato["assinaturas"]
        x_ref, y_ref, w_ref, _ = caixas_retrato["referencia"]
        x_conv, y_conv, w_conv, _ = caixas_retrato["convencoes"]
    dy_conv = (y_conv + 7.0) - 227.0
    # Um único fundo reúne o carimbo; as posições acompanham os três encaixes.
    carimbo = _adicionar_regra(layout, x_ident - 2, y_ident - 2,
        (281 if retrato else w_ident + 4), COR_CARIMBO, (402 - y_ident if retrato else y_conv + 20 - y_ident))
    carimbo.setId("agrimensura_carimbo")
    _adicionar_regra(layout, x_ident - 2, y_ident - 2, 0.7, COR_MARCO,
        (402 - y_ident if retrato else y_conv + 20 - y_ident))
    mapa.setBackgroundEnabled(True)
    mapa.setBackgroundColor(COR_PAINEL)
    mapa.setFrameEnabled(False)
    mapa.setFrameStrokeColor(COR_MOLDURA_MAPA)

    # O item de mapa usa a própria camada de trabalho do projeto. A geometria
    # não é copiada nem desenhada como um elemento gráfico do layout.
    camada_origem = projeto.mapLayer(dados.get("camada_origem_id", ""))
    if not camada_origem or not camada_origem.isValid():
        raise RuntimeError("A camada original da poligonal não está mais disponível no projeto.")
    camada_limite = _camada_limite_selecionado(camada_origem, dados)
    projeto.addMapLayer(camada_limite, False)
    layout.setCustomProperty("agrimensura/camada_limite_planta_id", camada_limite.id())
    vertices_planta = _camada_vertices(dados["vertices"], dados["crs"])
    QgsProject.instance().addMapLayer(vertices_planta, False)
    layout.setCustomProperty("agrimensura/camada_vertices_id", vertices_planta.id())
    # Os marcadores ficam à frente da poligonal original, desenhada pelo mapa QGIS.
    mapa.setLayers([vertices_planta, camada_limite])
    mapa.setKeepLayerSet(True)
    mapa.setFollowVisibilityPreset(False)
    mapa.setExtent(extensao_mapa)
    _configurar_grade_coordenadas(mapa, extensao_mapa)
    mapa.refresh()

    # Mapa de situação: usa as camadas atualmente visíveis, além do limite do imóvel.
    situacao = QgsLayoutItemMap(layout)
    situacao.setId("agrimensura_mapa_situacao")
    layout.addLayoutItem(situacao)
    situacao.attemptMove(QgsLayoutPoint(x_sit, y_sit, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    altura_situacao = 46.0 if retrato else (46.0 if tira_v else (59.0 if tira_h else 51.0))
    largura_situacao = 86.0 if retrato else 96.0
    situacao.attemptResize(QgsLayoutSize(largura_situacao, altura_situacao, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    situacao.setCrs(dados["crs"])
    situacao.setFollowVisibilityPreset(False)
    camadas_contexto = [
        camada for camada in projeto.layerTreeRoot().checkedLayers()
        if camada.isValid()
        and not camada.customProperty(MARCADOR_CAMADA_TEMPORARIA, False)
        and camada.id() != camada_origem.id()
    ]
    situacao.setLayers([camada_limite] + camadas_contexto)
    ext_situacao = _extensao_centralizada(dados["geometria"], largura_situacao, altura_situacao, margem=2.5)
    situacao.setKeepLayerSet(True)
    situacao.setExtent(ext_situacao)
    situacao.setFrameEnabled(True)
    situacao.setFrameStrokeColor(COR_BORDA)
    if not camadas_contexto:
        _adicionar_rotulo(
            layout, "Sem base cartográfica\nde contexto no projeto" if retrato else "Sem base cartográfica de contexto no projeto",
            x_sit + 4, y_sit + altura_situacao - (15 if retrato else 8), largura_situacao - 8, 12 if retrato else 6, 7, False, False, fundo=COR_PAINEL,
            cor_texto=COR_TEXTO_SECUNDARIO,
            alinhamento=Qt.AlignmentFlag.AlignHCenter,
        )
    _adicionar_titulo_planta(layout, identificacao, largura=190 if retrato else 245)
    _adicionar_regra(layout, 10, 30, 277 if retrato else 245)
    _adicionar_assinatura_identidade(layout, 210 if retrato else 333, 8)
    escala_referencia = _texto_escala(mapa, extensao_mapa, fator_folha)
    _adicionar_diagrama_orientacao(
        layout, dados, escala_referencia, mapa, extensao_mapa,
        ox=x_diag, oy=y_diag, largura=w_diag, compacto=True,
    )
    _adicionar_cabecalho(layout, "PLANTA DE SITUAÇÃO", x_sit, y_sit_hdr, largura_situacao, 6, 6)

    _adicionar_regra(layout, x_ident, y_ident, w_ident, COR_PRIMARIA, 8)
    _adicionar_rotulo(layout, "IDENTIFICAÇÃO DO IMÓVEL", x_ident + 3, y_ident,
        w_ident - 36, 8, 8, True, cor_texto=QColor("#FFFFFF")).setId("agrimensura_titulo_identificacao")
    rotulo_folha = "FOLHA 1" if len(dados["segmentos"]) > 8 else "FOLHA ÚNICA"
    item_folha = _adicionar_rotulo(
        layout, rotulo_folha, x_ident + w_ident - 31, y_ident, 28, 8, 7,
        cor_texto=QColor("#FFFFFF"),
    )
    item_folha.setId("agrimensura_folha")
    item_folha.setHAlign(Qt.AlignmentFlag.AlignRight)
    _adicionar_identificacao(layout, identificacao,
        x_ident + 3, y_ident + 10, w_ident - 6,
        (caixas_retrato["identificacao"][3] - 10) if retrato else ((y_roteiro - y_ident - 14) if tira_h else (y_ar - y_ident - 11)), fator_folha)

    _adicionar_cabecalho(layout, "ÁREA E PERÍMETRO", x_ar, y_ar, w_ar, 7, 7).setId("agrimensura_titulo_medidas")
    _adicionar_rotulo(layout, "", x_ar, y_ar + 8, w_ar, 43 if retrato else 33, fundo=COR_SUPERFICIE)
    _adicionar_rotulo(layout, "ÁREA TOTAL", x_ar + 3, y_ar + 9, w_ar - 6, 5, 7, True,
                      cor_texto=COR_DESTAQUE)
    item_area = _adicionar_rotulo(
        layout, f"{_numero_tabela(dados['area_m2'])} m²",
        x_ar + 3, y_ar + 14, w_ar - 6, 8 if retrato else 7, 14 if retrato else 12, True,
    )
    item_area.setId("agrimensura_area_perimetro")
    _adicionar_rotulo(layout, f"{_numero_tabela(dados['area_ha'])} ha",
        x_ar + 3, y_ar + (25 if retrato else 21), w_ar - 6, 5, 8, cor_texto=COR_TEXTO_SECUNDARIO).setId("agrimensura_area_hectares")
    _adicionar_rotulo(layout, "PERÍMETRO", x_ar + 3, y_ar + (34 if retrato else 27), w_ar - 6, 5, 7, True,
                      cor_texto=COR_DESTAQUE)
    item_perimetro = _adicionar_rotulo(
        layout, f"{_numero_tabela(dados['perimetro_m'])} m", x_ar + 3, y_ar + (40 if retrato else 32), w_ar - 6, 8 if retrato else 7, 11 if retrato else 10, True,
    )
    item_perimetro.setId("agrimensura_perimetro_valor")
    _adicionar_cabecalho(layout, "ASSINATURAS", x_ass, y_ass, w_ass, 7, 7).setId("agrimensura_titulo_assinaturas")
    _adicionar_regra(layout, x_ass + 1, y_ass + 14, w_ass - 3)
    _adicionar_rotulo(
        layout, "Proprietário(a)",
        x_ass + 1, y_ass + 15, w_ass - 3, 9, 7,
        cor_texto=COR_TEXTO_SECUNDARIO, alinhamento_vertical=Qt.AlignmentFlag.AlignTop,
    )
    _adicionar_regra(layout, x_ass + 1, y_ass + 27, w_ass - 3)
    _adicionar_rotulo(
        layout, "Responsável técnico" + (f"\nCREA: {identificacao['crea']}" if identificacao.get("crea") else ""),
        x_ass + 1, y_ass + 28, w_ass - 3, 13, 7,
        cor_texto=COR_TEXTO_SECUNDARIO, alinhamento_vertical=Qt.AlignmentFlag.AlignTop,
    )

    _adicionar_anotacoes_perimetricas(layout, mapa, dados, extensao_mapa)
    _adicionar_escala_grafica(
        layout, mapa, 14, mapa_y + altura_mapa - 8, extensao_mapa, largura_segmento=12.0,
    )

    if retrato:
        _adicionar_rotulo(layout, "ROTEIRO PERIMÉTRICO E COORDENADAS  ·  Consulte as folhas seguintes",
            10, 402, 277, 6, 7, cor_texto=COR_TEXTO_SECUNDARIO)
    else:
        _adicionar_cabecalho(layout, "ROTEIRO PERIMÉTRICO E COORDENADAS", 10, y_roteiro, 400, 6, 8)
    roteiro = _camada_roteiro_completo(dados["segmentos"], dados["crs"])
    layout.setCustomProperty("agrimensura/camada_roteiro_completo_id", roteiro.id())
    tabela = QgsLayoutItemAttributeTable(layout)
    layout.addMultiFrame(tabela)
    tabela.setResizeMode(QgsLayoutMultiFrame.ResizeMode.UseExistingFrames)
    tabela.setHeaderMode(QgsLayoutTable.HeaderMode.AllFrames)
    tabela.setWrapBehavior(QgsLayoutTable.WrapBehavior.WrapText)
    tabela.setVectorLayer(roteiro)
    tabela.setMaximumNumberOfFeatures(len(dados["segmentos"]))
    campos_roteiro = [
        "Ini", "Fim", "Azimute", "Rumo", "Angulo", "Dist_m", "Norte_m", "Leste_m",
        "Latitude", "Longitude", "Limite", "Confront",
    ]
    tabela.setDisplayedFields(campos_roteiro)
    # Mantém a tabela dentro da faixa imprimível, com margem extra à direita.
    aliases_roteiro = {
        "Ini": "Vértice inicial", "Fim": "Vértice final",
        "Azimute": "Azimute", "Rumo": "Rumo", "Angulo": "Ângulo interno",
        "Dist_m": "Distância (m)",
        "Norte_m": "Norte (m)", "Leste_m": "Leste (m)",
        "Latitude": "Latitude", "Longitude": "Longitude",
        "Limite": "Tipo de limite", "Confront": "Confrontante",
    }
    # As duas últimas colunas reservam espaço explícito para os dados
    # preenchidos em "Editar limites e confrontantes".
    larguras = ((12, 12, 22, 22, 21, 22, 25, 25, 24, 24, 19, 22) if retrato
                else (22, 22, 27, 25, 23, 26, 29, 30, 30, 30, 38, 70))
    larguras_roteiro = [largura * fator_folha for largura in larguras]
    colunas_roteiro = tabela.columns()
    for indice, campo in enumerate(campos_roteiro):
        colunas_roteiro[indice].setHeading(aliases_roteiro[campo])
        colunas_roteiro[indice].setWidth(larguras_roteiro[indice])
    tabela.setColumns(colunas_roteiro)
    # Um pequeno aumento melhora a leitura da tabela impressa sem comprometer
    # as colunas mais longas (confrontante e tipo de limite).
    tamanho_fonte_tabela = max(7.0, 8.0 * fator_folha)
    fonte_corpo_tabela = QFont("Arial")
    fonte_corpo_tabela.setPointSizeF(tamanho_fonte_tabela)
    fonte_cabecalho_tabela = QFont(fonte_corpo_tabela)
    fonte_cabecalho_tabela.setBold(True)
    for aplicar, fonte, cor in (
        (tabela.setContentTextFormat, fonte_corpo_tabela, COR_TEXTO),
        (tabela.setHeaderTextFormat, fonte_cabecalho_tabela, QColor("#FFFFFF")),
    ):
        formato = QgsTextFormat()
        formato.setFont(fonte)
        formato.setSize(tamanho_fonte_tabela)
        formato.setSizeUnit(QgsUnitTypes.RenderUnit.RenderPoints)
        formato.setColor(cor)
        aplicar(formato)
    tabela.setCellMargin(0.7 * fator_folha)
    _configurar_identificadores_roteiro(tabela, (277 if retrato else 400) * fator_folha)
    tabela.setShowGrid(True)
    tabela.setHorizontalGrid(True)
    tabela.setVerticalGrid(False)
    tabela.setGridStrokeWidth(0.10)
    tabela.setGridColor(COR_BORDA)
    for grupo, cor in (
        (QgsLayoutTable.CellStyleGroup.HeaderRow, COR_PRIMARIA),
        (QgsLayoutTable.CellStyleGroup.OddRows, QColor("#FAFCFA")),
    ):
        estilo = QgsLayoutTableStyle()
        estilo.enabled = True
        estilo.cellBackgroundColor = cor
        tabela.setCellStyle(grupo, estilo)
    quadro_tabela = QgsLayoutFrame(layout, tabela)
    quadro_tabela.attemptMove(QgsLayoutPoint(10, y_roteiro + 8, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    quadro_tabela.attemptResize(QgsLayoutSize(
        400, (39 if compacto_a4 else 25) if formato_folha == "A4" else 40, QgsUnitTypes.LayoutUnit.LayoutMillimeters,
    ))
    quadro_tabela.setFrameEnabled(False)
    quadro_tabela.setFrameStrokeColor(COR_BORDA)
    if retrato:
        # A folha inicial prioriza mapa e cadastro; a tabela começa inteira na próxima.
        layout.removeLayoutItem(quadro_tabela)
    else:
        tabela.addFrame(quadro_tabela)

    fechamento_presente = bool(dados.get("fechamento_caderneta"))
    titulo_referencia = _adicionar_cabecalho(
        layout,
        "REFERÊNCIA E FECHAMENTO" if fechamento_presente else "PROJEÇÃO CARTOGRÁFICA",
        x_ref, y_ref, w_ref, 7, 9,
    )
    titulo_referencia.setId("agrimensura_titulo_referencia")
    texto_referencia = _texto_referencia_da_planta(
        dados, _texto_escala(mapa, extensao_mapa, fator_folha),
    )
    item_referencia = _adicionar_rotulo(
        layout, texto_referencia,
        x_ref, y_ref + 7, w_ref,
        24 if retrato else ((19 if compacto_a4 else 24) if formato_folha == "A4" else (22 if fechamento_presente else 20)),
        5.5 if fechamento_presente else 6,
        False, True, fundo=COR_PAINEL,
        alinhamento_vertical=Qt.AlignmentFlag.AlignTop)
    item_referencia.setId("agrimensura_referencia_cartografica")

    _adicionar_cabecalho(layout, "CONVENÇÕES", x_conv, y_conv, w_conv, 7, 9).setId("agrimensura_titulo_convencoes")
    _adicionar_rotulo(layout, "", x_conv, y_conv + 7, w_conv, 22 if retrato else 11, 6, False, True, fundo=COR_PAINEL)
    if retrato:
        for i, texto in enumerate(("Limite cadastral", "Vértices", "Grade do SRC projetado")):
            yy = y_conv + 8 + i * 6
            if i == 0:
                _adicionar_amostra_legenda(layout, x_conv + 3, yy + 2, 8, 0.8, COR_LIMITE)
            elif i == 1:
                _adicionar_amostra_legenda(layout, x_conv + 5, yy + 1, 2.2, 2.2, COR_PRIMARIA, "circulo")
            else:
                _adicionar_amostra_legenda(layout, x_conv + 5.4, yy + 1, 0.7, 3.2, COR_DESTAQUE)
                _adicionar_amostra_legenda(layout, x_conv + 4.15, yy + 2.25, 3.2, 0.7, COR_DESTAQUE)
            _adicionar_rotulo(layout, texto, x_conv + 15, yy, w_conv - 18, 5, 7)
    else:
        _adicionar_convencoes_paisagem(layout, dados, formato_folha, dx_conv_esq, dx_conv_dir, dy_conv)

    _adicionar_rodape_identidade(layout, formato_folha)
    _ajustar_layout_a_folha(layout, formato_folha, fator_folha)
    _ajustar_diagrama_orientacao(layout, fator_folha)
    _completar_paginas_roteiro(layout, tabela, len(dados["segmentos"]), formato_folha, fator_folha)
    _adicionar_identificacao_complementar(layout, formato_folha, fator_folha)
    _completar_paginas_roteiro(layout, tabela, len(dados["segmentos"]), formato_folha, fator_folha)
    return layout


def _adicionar_convencoes_paisagem(layout, dados, formato_folha, dx_conv_esq, dx_conv_dir, dy_conv):
    _adicionar_amostra_legenda(layout, 266 + dx_conv_esq, 229 + dy_conv, 8, 0.8, COR_LIMITE)
    _adicionar_rotulo(
        layout, "Limite cadastral", 276 + dx_conv_esq, 227 + dy_conv, 55, 5, 7,
    )
    amostra_vertice = _adicionar_amostra_legenda(
        layout, 339 + dx_conv_dir, 228.5 + dy_conv, 2.2, 2.2, COR_PRIMARIA, "circulo",
    )
    amostra_vertice.setSymbol(QgsFillSymbol.createSimple({
        "color": "#FFFFFF", "outline_color": COR_PRIMARIA.name(), "outline_width": "0.28",
    }))
    _adicionar_rotulo(layout, "Vértices", 343 + dx_conv_dir, 227 + dy_conv, 63, 5, 7)
    legenda_grade = "UTM" if "+proj=utm" in (dados["crs"].toProj() or "") else "SRC"
    _adicionar_amostra_legenda(layout, 269.4 + dx_conv_esq, 234 + dy_conv, 0.7, 3.2, COR_DESTAQUE)
    _adicionar_amostra_legenda(layout, 268.15 + dx_conv_esq, 235.25 + dy_conv, 3.2, 0.7, COR_DESTAQUE)
    _adicionar_rotulo(
        layout, f"Grade de coordenadas ({legenda_grade})",
        276 + dx_conv_esq, 232.5 + dy_conv, 58, 5, 7,
    )
    _adicionar_rotulo(
        layout, ("Códigos espaçados no mapa" if formato_folha == "A4"
                 else "Identificações espaçadas; roteiro completo abaixo"),
        337 + dx_conv_dir, 232.5 + dy_conv, 69, 5, 7,
        alinhamento=Qt.AlignmentFlag.AlignRight,
    )

def gerar_layout_tematico(
    dados, identificacao, tema, titulo, fontes="", data_referencia="", formato_folha="A3",
    orientacao_folha="Automática",
):
    """Cria prancha temática a partir de um tema salvo no projeto QGIS."""
    if str(formato_folha or "").strip().upper() in ("AUTOMÁTICA", "AUTOMATICA", "AUTO"):
        formato_folha = escolher_folha_automatica(dados, orientacao_folha=orientacao_folha, tematico=True)
    projeto = QgsProject.instance()
    colecao_temas = projeto.mapThemeCollection()
    if not colecao_temas.hasMapTheme(tema):
        raise ValueError(f'O tema "{tema}" não existe mais neste projeto.')

    camada_origem = projeto.mapLayer(dados.get("camada_origem_id", ""))
    if not camada_origem or not camada_origem.isValid():
        raise RuntimeError("A camada da poligonal não está mais disponível no projeto.")
    camadas_tema = colecao_temas.mapThemeVisibleLayers(tema)
    ids_visiveis = {camada.id() for camada in camadas_tema if camada and camada.isValid()}
    if camada_origem.id() not in ids_visiveis:
        raise ValueError(
            f'O tema "{tema}" precisa incluir a camada "{camada_origem.name()}" '
            "para mostrar o limite do imóvel. Ative essa camada e atualize o tema no QGIS."
        )

    fator_folha, formato_folha = _fator_folha(formato_folha)
    orientacao = _normalizar_orientacao(orientacao_folha)
    if orientacao == "Automática":
        orientacao = escolher_orientacao_automatica(dados, formato_folha, tematico=True)
    identificador = re.sub(r"[^A-Za-z0-9_-]+", "_", str(tema)).strip("_")[:32] or "Tema"
    nome_layout = f"Mapa_Tematico_{identificador}_{uuid.uuid4().hex[:8]}"
    gerente = projeto.layoutManager()
    layout = QgsPrintLayout(projeto)
    layout.initializeDefaults()
    layout.setCustomProperty("agrimensura/orientacao_folha", orientacao)
    layout.pageCollection().page(0).setPageSize("A3", _orientacao_qgis(layout))
    layout.setName(nome_layout)
    layout.setCustomProperty("agrimensura/formato_folha", formato_folha)
    gerente.addLayout(layout)

    if orientacao == "Retrato":
        _compor_tematico_retrato(layout, dados, identificacao, tema, titulo, fontes, data_referencia, fator_folha)
        _ajustar_layout_a_folha(layout, formato_folha, fator_folha)
        _adicionar_identificacao_complementar(layout, formato_folha, fator_folha)
        total = layout.pageCollection().pageCount()
        for item in layout.items():
            if isinstance(item, QgsLayoutItemLabel) and item.customProperty("agrimensura/rodape_folha", None) is not None:
                item.setText(f"{formato_folha}  ·  {int(item.customProperty('agrimensura/rodape_folha')):02d}/{total:02d}")
        return layout

    moldura = QgsLayoutItemShape(layout)
    moldura.setShapeType(QgsLayoutItemShape.Shape.Rectangle)
    moldura.setSymbol(QgsFillSymbol.createSimple({
        "style": "no", "outline_style": "solid",
        "outline_color": COR_BORDA.name(), "outline_width": "0.35",
    }))
    moldura.attemptMove(QgsLayoutPoint(8, 8, QgsUnitTypes.LayoutUnit.LayoutMillimeters), False)
    moldura.attemptResize(QgsLayoutSize(404, 281, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    layout.addLayoutItem(moldura)

    largura_mapa, altura_mapa = 254.0, 209.0
    extensao_mapa = _extensao_centralizada(
        dados["geometria"], largura_mapa, altura_mapa, margem=1.55,
    )
    mapa = QgsLayoutItemMap(layout)
    mapa.setId("agrimensura_mapa_tematico")
    layout.addLayoutItem(mapa)
    mapa.setCrs(dados["crs"])
    mapa.attemptMove(QgsLayoutPoint(24, 38, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    mapa.attemptResize(QgsLayoutSize(largura_mapa, altura_mapa, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    mapa.setBackgroundEnabled(True)
    mapa.setBackgroundColor(COR_PAINEL)
    mapa.setFrameEnabled(True)
    mapa.setFrameStrokeColor(COR_MOLDURA_MAPA)
    mapa.setFollowVisibilityPresetName(tema)
    mapa.setFollowVisibilityPreset(True)
    mapa.setKeepLayerSet(False)
    mapa.setExtent(extensao_mapa)
    _configurar_grade_coordenadas(mapa, extensao_mapa, anotacoes=True)

    _adicionar_cabecalho(layout, str(titulo).strip() or tema, 10, 9, 400, 13, 14)
    local = identificacao.get("municipio") or "Município não informado"
    imovel = identificacao.get("imovel") or "Imóvel não informado"
    _adicionar_rotulo(
        layout,
        f"{imovel}  |  {local}  |  Tema do QGIS: {tema}",
        12, 24, 396, 8, 7, alinhamento=Qt.AlignmentFlag.AlignHCenter,
    )

    legenda = QgsLayoutItemLegend(layout)
    legenda.setId("agrimensura_legenda_tematico")
    legenda.setTitle("LEGENDA")
    legenda.setLinkedMap(mapa)
    legenda.setAutoUpdateModel(True)
    legenda.setColumnCount(1)
    legenda.setSymbolWidth(7.0)
    legenda.setSymbolHeight(4.0)
    legenda.setBackgroundEnabled(True)
    legenda.setBackgroundColor(COR_PAINEL)
    legenda.setFrameEnabled(True)
    legenda.setFrameStrokeColor(COR_BORDA)
    layout.addLayoutItem(legenda)
    legenda.attemptMove(QgsLayoutPoint(286, 38, QgsUnitTypes.LayoutUnit.LayoutMillimeters))
    legenda.attemptResize(QgsLayoutSize(124, 112, QgsUnitTypes.LayoutUnit.LayoutMillimeters))

    area_ha = _numero_tabela(dados["area_ha"])
    perimetro_m = _numero_tabela(dados["perimetro_m"])
    _adicionar_cabecalho(layout, "IMÓVEL E ÁREA DE ESTUDO", 286, 155, 124, 7, 7)
    _adicionar_rotulo(
        layout,
        f"Imóvel: {imovel}\nMunicípio/UF: {local}\nÁrea: {area_ha} ha ({_numero_tabela(dados['area_m2'])} m²)\n"
        f"Perímetro: {perimetro_m} m\nResponsável técnico: {identificacao.get('responsavel') or 'Não informado'}",
        286, 162, 124, 48, 6.2, False, True, fundo=COR_PAINEL,
        alinhamento_vertical=Qt.AlignmentFlag.AlignTop,
    )

    _adicionar_cabecalho(layout, "REFERÊNCIA CARTOGRÁFICA", 286, 215, 124, 7, 7)
    _adicionar_rotulo(
        layout,
        f"SRC: {dados['crs_authid']}\nProjeção: {dados['crs_descricao']}\n"
        f"Escala inicial: {_texto_escala(mapa, extensao_mapa, fator_folha)}\n"
        f"Fontes:\n{_quebrar_texto(fontes or identificacao.get('fontes'), 45)}\n"
        f"Data de referência: {data_referencia or identificacao.get('data_referencia') or 'Não informada'}",
        286, 222, 124, 34, 6.6, False, True, fundo=COR_PAINEL,
        alinhamento_vertical=Qt.AlignmentFlag.AlignTop,
    )
    _adicionar_escala_grafica(layout, mapa, 288, 261, extensao_mapa, largura_segmento=15.0)
    _adicionar_seta_norte(layout, 398, 272, 0.0, 13.0, "N", QColor("#222222"))

    _adicionar_rotulo(
        layout,
        f"Elaborado em {date.today().strftime('%d/%m/%Y')}  |  "
        "Mapa de apoio à análise técnica; confira fontes, escala e escopo definidos pelo órgão licenciador.",
        10, 273, 380, 9, 5.4, alinhamento=Qt.AlignmentFlag.AlignLeft,
    )
    _ajustar_layout_a_folha(layout, formato_folha, fator_folha)
    return layout


def _compor_tematico_retrato(layout, dados, identificacao, tema, titulo, fontes, data_referencia, fator):
    """Mapa amplo acima de uma faixa de legenda e informações técnicas."""
    from qgis.core import QgsLayerTreeGroup, QgsLegendRenderer, QgsMapLayerLegendUtils

    layout.setCustomProperty("agrimensura/estilo", "minimalista")
    layout.setCustomProperty("agrimensura/identidade", "vertia")
    layout.setCustomProperty("agrimensura/revisao_visual", "3")
    cadastro = dict(identificacao, fontes=fontes or identificacao.get("fontes"),
                    data_referencia=data_referencia or identificacao.get("data_referencia"))
    _adicionar_titulo_planta(layout, dict(cadastro, imovel=str(titulo).strip() or tema), largura=190)
    layout.itemById("agrimensura_tipo_documento").setText("MAPA TEMÁTICO  /  ANÁLISE TERRITORIAL")
    _adicionar_assinatura_identidade(layout, 210, 8)
    _adicionar_regra(layout, 10, 30, 277)
    mapa = QgsLayoutItemMap(layout)
    mapa.setId("agrimensura_mapa_tematico")
    layout.addLayoutItem(mapa)
    mapa.setCrs(dados["crs"])
    mapa.attemptMove(QgsLayoutPoint(10, 34))
    mapa.attemptResize(QgsLayoutSize(277, 222))
    mapa.setFollowVisibilityPresetName(tema)
    mapa.setFollowVisibilityPreset(True)
    mapa.setKeepLayerSet(False)
    mapa.setFrameEnabled(True)
    mapa.setFrameStrokeColor(COR_BORDA)
    extensao = _extensao_centralizada(dados["geometria"], 277, 222, margem=1.55)
    mapa.setExtent(extensao)
    _configurar_grade_coordenadas(mapa, extensao, anotacoes=True)
    _adicionar_escala_grafica(layout, mapa, 14, 247, extensao, largura_segmento=12)
    _adicionar_seta_norte(layout, 274, 65, 0, 13, "N", COR_PRIMARIA)

    legenda = QgsLayoutItemLegend(layout)
    legenda.setId("agrimensura_legenda_tematico")
    legenda.setTitle("LEGENDA")
    legenda.setLinkedMap(mapa)
    # Um modelo próprio permite quebrar os rótulos sem renomear as camadas
    # ou alterar o renderer e o tema salvos no projeto.
    legenda.setAutoUpdateModel(False)
    legenda.setColumnCount(1)
    legenda.setSymbolWidth(6)
    legenda.setSymbolHeight(3.5)
    legenda.setWrapString("\n")
    for componente in (QgsLegendStyle.Style.Title, QgsLegendStyle.Style.Group, QgsLegendStyle.Style.Subgroup, QgsLegendStyle.Style.SymbolLabel):
        fonte_legenda = QFont("Arial")
        fonte_legenda.setPointSizeF(max(7.0, (10 if componente == QgsLegendStyle.Style.Title else 8) * fator))
        fonte_legenda.setBold(componente == QgsLegendStyle.Style.Title)
        legenda.setStyleFont(componente, fonte_legenda)
    legenda.setFontColor(COR_TEXTO)
    modelo_legenda = legenda.model()
    temas = layout.project().mapThemeCollection()
    camadas_tema = set(temas.mapThemeVisibleLayerIds(tema))
    registros_tema = {camada.id(): registro
                     for registro in temas.mapThemeState(tema).layerRecords()
                     for camada in [registro.layer()] if camada}
    modelo_legenda.setLayerStyleOverrides(temas.mapThemeStyleOverrides(tema))
    # As fontes da legenda já estão no tamanho final: a geometria do item
    # ainda será reduzida para A4. Reservar símbolo, margens e separação.
    largura_texto = max(12.0, 88.0 * fator - 18.0)
    if hasattr(legenda, "setAutoWrapLinesAfter"):
        legenda.setAutoWrapLinesAfter(largura_texto)

    def quebrar_rotulo(texto, componente):
        return "\n".join(_linhas_para_largura(
            str(texto), largura_texto, legenda.style(componente).font()))

    def preparar_grupo(grupo):
        for no in list(grupo.children()):
            if isinstance(no, QgsLayerTreeGroup):
                preparar_grupo(no)
                if not no.children():
                    grupo.removeChildNode(no)
                else:
                    no.setName(quebrar_rotulo(no.name(), QgsLegendStyle.Style.Group))
                continue
            if no.layerId() not in camadas_tema:
                grupo.removeChildNode(no)
                continue
            no.setCustomProperty("legend/title-label", quebrar_rotulo(
                no.customProperty("legend/title-label", no.name()), QgsLegendStyle.Style.Subgroup))
            originais = modelo_legenda.layerOriginalLegendNodes(no)
            registro = registros_tema.get(no.layerId())
            if registro and registro.usingLegendItems:
                # Qt.UserRole é o identificador da regra nas APIs desde QGIS 2.
                ordem = [i for i, item in enumerate(originais)
                         if str(item.data(Qt.ItemDataRole.UserRole)) in registro.checkedLegendItems]
                QgsMapLayerLegendUtils.setLegendNodeOrder(no, ordem)
            for i, item in enumerate(originais):
                QgsMapLayerLegendUtils.setLegendNodeUserLabel(no, i, quebrar_rotulo(
                    item.data(Qt.ItemDataRole.DisplayRole), QgsLegendStyle.Style.SymbolLabel))
            modelo_legenda.refreshLayerLegend(no)

    preparar_grupo(modelo_legenda.rootGroup())
    contexto_legenda = QgsLayoutUtils.createRenderContextForLayout(layout, None)
    tamanho_legenda = QgsLegendRenderer(modelo_legenda, legenda.legendSettings()).minimumSize(contexto_legenda)
    if tamanho_legenda.width() > 88.0 * fator + 0.1 or tamanho_legenda.height() > 131.0 * fator + 0.1:
        gerente = layout.project().layoutManager()
        if layout in gerente.printLayouts():
            gerente.removeLayout(layout)
        raise ValueError(
            "A legenda do tema não cabe na área disponível da planta em retrato. "
            "Ajuste as classes visíveis no tema, experimente uma folha maior ou a orientação "
            "Paisagem e crie novamente o mapa temático. Nenhum texto foi cortado.")
    layout.addLayoutItem(legenda)
    legenda.attemptMove(QgsLayoutPoint(10, 266))
    legenda.attemptResize(QgsLayoutSize(88, 120))

    fonte = QFont("Arial")
    fonte.setPointSizeF(max(8.0, 7.0 / fator))
    entrelinha = QgsLayoutUtils.fontHeightMM(fonte) + 0.7
    texto_cadastro = (
        f"Imóvel: {cadastro.get('imovel') or 'Não informado'}\n"
        f"Área: {_numero_tabela(dados['area_m2'])} m² ({_numero_tabela(dados['area_ha'])} ha)\n"
        f"Perímetro: {_numero_tabela(dados['perimetro_m'])} m\n"
        f"Responsável: {cadastro.get('responsavel') or 'Não informado'}"
    )
    texto_referencia = (
        f"SRC: {dados['crs_authid']} — {dados['crs_descricao']}\n"
        f"Escala: {_texto_escala(mapa, extensao, fator)}\n"
        f"Fontes: {cadastro.get('fontes') or 'Não informadas'}\n"
        f"Referência: {cadastro.get('data_referencia') or 'Não informada'}"
    )
    altura_cadastro = min(42.0, max(24.0,
        len(_linhas_para_largura(texto_cadastro, 176.0, fonte)) * entrelinha + 0.6))
    y_referencia = 275.0 + altura_cadastro + 5.0
    y_texto_referencia = y_referencia + 9.0
    altura_referencia = min(394.0 - y_texto_referencia, max(27.0,
        len(_linhas_para_largura(texto_referencia, 176.0, fonte)) * entrelinha + 0.6))
    altura_painel = y_texto_referencia + altura_referencia + 3.0 - 264.0
    _adicionar_regra(layout, 103, 264, 184, COR_CARIMBO, altura_painel)
    _adicionar_regra(layout, 103, 264, 0.7, COR_MARCO, altura_painel)
    _adicionar_cabecalho(layout, "IMÓVEL E ÁREA DE ESTUDO", 107, 266, 177, 7, 8)

    def texto_medido(texto, y, altura):
        linhas = _linhas_para_largura(texto, 176.0, fonte)
        if len(linhas) * entrelinha + 0.6 > altura:
            capacidade = max(1, int((altura - 0.6) / entrelinha) - 2)
            visivel = "\n".join(linhas[:capacidade] + ["Dados completos em folha complementar."])
            complemento = layout.customProperty("agrimensura/identificacao_complementar", "")
            layout.setCustomProperty("agrimensura/identificacao_complementar", complemento + "\n\n" + texto)
        else:
            visivel = "\n".join(linhas)
        _adicionar_rotulo(layout, visivel, 107, y, 177, altura, fonte.pointSizeF(),
            alinhamento_vertical=Qt.AlignmentFlag.AlignTop)

    texto_medido(texto_cadastro, 275, altura_cadastro)
    _adicionar_cabecalho(layout, "REFERÊNCIA CARTOGRÁFICA", 107, y_referencia, 177, 7, 8)
    texto_medido(texto_referencia, y_texto_referencia, altura_referencia)
    if layout.customProperty("agrimensura/titulo_extenso", False):
        complemento = layout.customProperty("agrimensura/identificacao_complementar", "")
        layout.setCustomProperty("agrimensura/identificacao_complementar",
            f"MAPA TEMÁTICO: {titulo or tema}\nMUNICÍPIO / UF: {cadastro.get('municipio') or 'Não informado'}\n" + complemento)
    _adicionar_rotulo(layout, "Mapa de apoio à análise técnica. Confira fontes, escala e escopo exigidos pelo órgão competente.",
        10, 402, 277, 7, 7, cor_texto=COR_TEXTO_SECUNDARIO)
    _adicionar_rodape_identidade(layout, layout.customProperty("agrimensura/formato_folha", "A3"))


def validar_atualizacao_layout(layout, dados):
    """Confere a compatibilidade sem alterar camadas, itens ou paginação."""
    for chave in ("camada_origem_id", "feicao_origem_id"):
        origem = layout.customProperty("agrimensura/" + chave, None)
        if origem is not None and str(origem) != str(dados.get(chave)):
            raise ValueError("A planta pertence a outro imóvel; crie uma planta para o serviço atual.")
    projeto = layout.project()
    camada_vertices = _camada_vinculada_ao_layout(layout, "vertices")
    camada_limite = _camada_vinculada_ao_layout(layout, "limite_planta")
    camada_roteiro = _camada_vinculada_ao_layout(layout, "roteiro_completo")
    if camada_vertices is None or camada_roteiro is None:
        raise RuntimeError("As camadas vinculadas à planta não foram encontradas; recrie a planta uma vez.")
    if camada_vertices.crs() != dados["crs"] or camada_roteiro.crs() != dados["crs"]:
        raise ValueError("O SRC de cálculo mudou; recrie a planta para usar a nova referência cartográfica.")
    ids_anteriores = {str(feicao["vertex_id"]) for feicao in camada_vertices.getFeatures()}
    if ids_anteriores != {vertice["id"] for vertice in dados["vertices"]}:
        raise RuntimeError(
            "A quantidade ou identidade dos vértices mudou; recrie a planta para atualizar "
            "os rótulos e a paginação do roteiro."
        )

    mapa = layout.itemById("agrimensura_mapa_principal")
    if mapa is None:
        raise RuntimeError("O mapa principal não foi encontrado no layout atual.")
    itens = layout.items()
    labels_vertices = {
        item.customProperty("agrimensura/vertex_id", ""): item
        for item in itens if isinstance(item, QgsLayoutItemLabel)
        and item.customProperty("agrimensura/vertex_id", "")
    }
    rotulos_densos = len(dados["vertices"]) > 12
    indices_rotulados = _indices_rotulos_por_distancia(dados["vertices"], dados["segmentos"])
    faltantes = [
        vertice["id"] for indice, vertice in enumerate(dados["vertices"])
        if indice in indices_rotulados and vertice["id"] not in labels_vertices
    ]
    if faltantes:
        raise RuntimeError(
            "O layout atual não possui rótulos para: " + ", ".join(faltantes) +
            ". A quantidade ou identidade dos vértices mudou; recrie a planta para incluir os novos rótulos."
        )
    extensao = mapa.extent()
    if extensao.width() <= 0 or extensao.height() <= 0:
        raise ValueError("A extensão atual do mapa é inválida; os itens da prancha foram preservados.")

    return {
        "projeto": projeto, "vertices": camada_vertices, "limite": camada_limite,
        "roteiro": camada_roteiro, "mapa": mapa, "rotulos": labels_vertices,
        "denso": rotulos_densos, "indices": indices_rotulados, "extensao": extensao,
    }


def atualizar_layout(layout, dados):
    """Sincroniza dados preservando moldura, escala e deslocamentos manuais."""
    contexto = validar_atualizacao_layout(layout, dados)
    projeto, camada_vertices = contexto["projeto"], contexto["vertices"]
    camada_limite, camada_roteiro = contexto["limite"], contexto["roteiro"]
    mapa, labels_vertices = contexto["mapa"], contexto["rotulos"]
    rotulos_densos, indices_rotulados = contexto["denso"], contexto["indices"]
    extensao = contexto["extensao"]

    if camada_limite is not None:
        camada_origem = projeto.mapLayer(dados.get("camada_origem_id", ""))
        feicao_origem = (
            camada_origem.getFeature(dados.get("feicao_origem_id"))
            if camada_origem and camada_origem.isValid() else None
        )
        if feicao_origem and feicao_origem.isValid() and feicao_origem.hasGeometry():
            geometria_limite = QgsGeometry(feicao_origem.geometry())
            crs_geometria = camada_origem.crs()
            atributos_limite = feicao_origem.attributes()
        else:
            geometria_limite = QgsGeometry(dados["geometria"])
            crs_geometria = dados["crs"]
            atributos_limite = []
        if crs_geometria != camada_limite.crs():
            geometria_limite.transform(QgsCoordinateTransform(crs_geometria, camada_limite.crs(), projeto))
        feicoes_limite = list(camada_limite.getFeatures())
        if not feicoes_limite:
            raise RuntimeError("A feição isolada do limite não foi encontrada; recrie a planta.")
        feicao_limite = feicoes_limite[0]
        provedor_limite = camada_limite.dataProvider()
        # changeGeometryValues é a API do provedor; changeGeometry existe só na camada.
        if not provedor_limite.changeGeometryValues({feicao_limite.id(): geometria_limite}):
            raise RuntimeError("Não foi possível atualizar o limite isolado no layout.")
        if atributos_limite:
            valores = {
                indice: valor for indice, valor in enumerate(atributos_limite)
                if indice < len(camada_limite.fields())
            }
            provedor_limite.changeAttributeValues({feicao_limite.id(): valores})
        camada_limite.updateExtents()

    # Atualizar os pontos na mesma camada mantém a referência e a ordem de desenho do mapa.
    provedor = camada_vertices.dataProvider()
    provedor.deleteFeatures([f.id() for f in camada_vertices.getFeatures()])
    feicoes = []
    for vertice in dados["vertices"]:
        f = QgsFeature(camada_vertices.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(vertice["leste"], vertice["norte"])))
        f.setAttributes([vertice["id"], vertice["id"]])
        feicoes.append(f)
    if feicoes:
        provedor.addFeatures(feicoes)
    camada_vertices.updateExtents()

    # Atualizar as feições da tabela no datasource já ligado ao QgsLayoutItemAttributeTable.
    crs_geo = QgsCoordinateReferenceSystem("EPSG:4674")
    transformar = QgsCoordinateTransform(dados["crs"], crs_geo, projeto)
    provedor = camada_roteiro.dataProvider()
    provedor.deleteFeatures([f.id() for f in camada_roteiro.getFeatures()])
    feicoes = []
    for segmento in dados["segmentos"]:
        inicio, fim = segmento["inicio"], segmento["fim"]
        geo = transformar.transform(QgsPointXY(fim["leste"], fim["norte"]))
        f = QgsFeature(camada_roteiro.fields())
        f.setGeometry(QgsGeometry.fromPolylineXY([
            QgsPointXY(inicio["leste"], inicio["norte"]),
            QgsPointXY(fim["leste"], fim["norte"]),
        ]))
        f.setAttributes([
            inicio["id"], fim["id"], segmento["azimute_dms"], segmento["rumo_dms"],
            segmento.get("angulo_interno_dms", "—"),
            _numero_tabela(segmento["distancia_m"]), _numero_tabela(fim["norte"]),
            _numero_tabela(fim["leste"]), _coordenada_geografica_dms(geo.y(), True),
            _coordenada_geografica_dms(geo.x(), False),
            segmento.get("tipo_limite") or "—", segmento.get("confrontante") or "—",
        ])
        feicoes.append(f)
    if feicoes:
        provedor.addFeatures(feicoes)
    camada_roteiro.updateExtents()

    if rotulos_densos:
        for item in list(layout.items()):
            if isinstance(item, QgsLayoutItemLabel) and item.customProperty("agrimensura/segment_id", ""):
                layout.removeLayoutItem(item)
    for indice, vertice in enumerate(dados["vertices"]):
        item = labels_vertices.get(vertice["id"])
        if indice not in indices_rotulados and item is not None:
            layout.removeLayoutItem(item)
    _posicionar_anotacoes_perimetricas(layout, {
        f"{s['inicio']['id']}|{s['fim']['id']}": s for s in dados["segmentos"]
    })

    referencia_titulo = layout.itemById("agrimensura_titulo_referencia")
    referencia_item = layout.itemById("agrimensura_referencia_cartografica")
    if referencia_titulo and referencia_item:
        pagina = layout.pageCollection().page(0)
        fator_folha = _fator_layout(layout)
        fechamento_presente = bool(dados.get("fechamento_caderneta"))
        referencia_titulo.setText(
            "REFERÊNCIA E FECHAMENTO" if fechamento_presente else "PROJEÇÃO CARTOGRÁFICA"
        )
        texto_referencia = _texto_referencia_da_planta(
            dados, _texto_escala(mapa, extensao),
        )
        referencia_item.setText(texto_referencia)
        altura_ref = referencia_item.sizeWithUnits().height()
        referencia_item.attemptResize(QgsLayoutSize(
            referencia_item.sizeWithUnits().width(),
            max(altura_ref, (22 if fechamento_presente else 20) * fator_folha),
            QgsUnitTypes.LayoutUnit.LayoutMillimeters,
        ))

    area_item = layout.itemById("agrimensura_area_perimetro")
    if area_item:
        hectares_item = layout.itemById("agrimensura_area_hectares")
        if hectares_item:
            area_item.setText(f"{_numero_tabela(dados['area_m2'])} m²")
            hectares_item.setText(f"{_numero_tabela(dados['area_ha'])} ha")
        else:
            area_item.setText(f"{_numero_tabela(dados['area_m2'])} m²  ·  {_numero_tabela(dados['area_ha'])} ha")
    perimetro_item = layout.itemById("agrimensura_perimetro_valor")
    if perimetro_item:
        perimetro_item.setText(f"{_numero_tabela(dados['perimetro_m'])} m")
    # Confrontantes mais extensos podem aumentar as linhas da tabela mesmo
    # quando os vértices não mudam; acrescentar folhas evita perder alinhamentos.
    pagina = layout.pageCollection().page(0)
    fator_folha = _fator_layout(layout)
    formato_folha = layout.customProperty("agrimensura/formato_folha", "A3")
    for tabela in layout.multiFrames():
        if isinstance(tabela, QgsLayoutItemAttributeTable) and tabela.vectorLayer() == camada_roteiro:
            tabela.setMaximumNumberOfFeatures(len(dados["segmentos"]))
            _completar_paginas_roteiro(layout, tabela, len(dados["segmentos"]), formato_folha, fator_folha)
    _atualizar_diagrama_orientacao(layout, dados)
    _garantir_grade_coordenadas(layout)
    mapa.refresh()
    layout.refresh()
    return True


def exportar_pdf_alta_resolucao(layout, caminho):
    """Exporta PDF em alta resolução e saída vetorial sempre que possível."""
    _vincular_rotacao_orientacao(layout)
    _garantir_grade_coordenadas(layout)
    layout.refresh()
    configuracao = QgsLayoutExporter.PdfExportSettings()
    configuracao.dpi = 300
    # Mantém a saída vetorial padrão quando suportada, mas permite ao QGIS
    # rasterizar apenas os itens que não conseguem ser renderizados em vetor.
    configuracao.forceVectorOutput = False
    configuracao.rasterizeWholeImage = False
    resultado = QgsLayoutExporter(layout).exportToPdf(caminho, configuracao)
    if resultado != QgsLayoutExporter.ExportResult.Success:
        raise RuntimeError("O QGIS não conseguiu exportar o PDF da planta.")
    return caminho
