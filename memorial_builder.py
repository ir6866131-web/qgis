"""Montagem e exportação do memorial descritivo em texto UTF-8."""
import csv
from datetime import date
from html import escape as escapar_xml
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def numero_br(valor, casas=2):
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def construir_memorial(dados, identificacao):
    """Devolve um memorial perimétrico com base em dados de processar_poligonal()."""
    vertices = dados["vertices"]
    segmentos = dados["segmentos"]
    if not vertices:
        raise ValueError("Não há vértices para descrever.")

    imovel = identificacao.get("imovel") or "Não informado"
    proprietario = identificacao.get("proprietario") or "Não informado"
    responsavel = identificacao.get("responsavel") or "Não informado"
    matricula = identificacao.get("matricula") or "Não informado"
    municipio = identificacao.get("municipio") or "Não informado"
    art_rrt = identificacao.get("art_rrt") or "Não informado"
    src = dados["crs_authid"] or "SRC projetado personalizado"
    nao_informado = "Não informado"
    meses = (
        "janeiro", "fevereiro", "março", "abril", "maio", "junho",
        "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
    )
    hoje = date.today()
    data_emissao = f"{hoje.day} de {meses[hoje.month - 1]} de {hoje.year}"
    fechamento = dados.get("fechamento_caderneta")
    if fechamento:
        precisao = fechamento.get("precisao_relativa")
        texto_precisao = (
            "sem resíduo linear significativo" if precisao is None
            else "1:" + f"{precisao:,.0f}".replace(",", ".")
        )
        controle_fechamento = (
            "Controle da poligonal: caderneta fechada; erro angular observado de "
            f"{numero_br(fechamento['erro_angular_segundos'], 2)}\"; "
            f"erro linear observado de {numero_br(fechamento['erro_linear_m'], 4)} m "
            f"(E {numero_br(fechamento['erro_leste_m'], 4)} m; "
            f"N {numero_br(fechamento['erro_norte_m'], 4)} m); "
            f"precisão relativa calculada {texto_precisao}. Ajuste: {fechamento['metodo_ajuste']}"
        )
    else:
        controle_fechamento = ""
    linhas = [
        "MEMORIAL DESCRITIVO",
        "",
        f"Imóvel: {imovel}",
        f"Proprietário: {proprietario}    CPF / CNPJ: {identificacao.get('cpf') or nao_informado}",
        f"Matrícula do imóvel: {matricula}    Cartório (CNS): {identificacao.get('cartorio') or nao_informado}",
        f"Município / UF: {municipio}    Código INCRA/SNCR: {identificacao.get('codigo_sncr') or nao_informado}",
        f"Responsável técnico: {responsavel}    CREA: {identificacao.get('crea') or nao_informado}",
        f"Formação: {identificacao.get('formacao') or nao_informado}    ART / RRT: {art_rrt}",
        f"Código de credenciamento: {identificacao.get('codigo_credenciado') or nao_informado}",
        f"Sistema de referência: {dados['crs_referencia']} ({src} — {dados['crs_descricao']})",
        f"Coordenadas geográficas: {dados.get('crs_geografico_descricao', 'SIRGAS 2000')} ({dados.get('crs_geografico_authid', 'EPSG:4674')})",
        *([
            "Definição do SRC personalizado: consulte o WKT completo no relatório técnico ou no roteiro CSV exportado desta poligonal."
        ] if not dados["crs_authid"] else []),
        f"Fontes cartográficas / levantamento: {identificacao.get('fontes') or nao_informado}",
        f"Data de referência do levantamento: {identificacao.get('data_referencia') or nao_informado}",
        "",
        f"Área planimétrica no SRC: {numero_br(dados['area_m2'], 2)} m² ({numero_br(dados['area_ha'], 4)} ha)",
        f"Perímetro planimétrico no SRC: {numero_br(dados['perimetro_m'], 2)} m",
        "Método de cálculo: " + dados.get(
            "descricao_metodo_calculo",
            "Área, perímetro, distâncias e azimutes de quadrícula no SRC projetado; "
            "não equivalem ao SGL/Puissant do SIGEF.",
        ),
        *([controle_fechamento] if controle_fechamento else []),
        (
            "A precisão posicional dos vértices não foi informada neste fluxo."
            if fechamento else
            "Precisões posicionais e métodos de levantamento por vértice não foram informados neste fluxo."
        ),
        "Peça de apoio técnico para conferência. Não representa certificação emitida pelo INCRA/SIGEF.",
        "",
    ]

    desmembramento = dados.get("desmembramento") or dados.get("desmembramento_historico")
    if desmembramento:
        origem = desmembramento.get("origem_identificacao", {})
        balanco = desmembramento.get("balanco", {})
        linhas.extend([
            "DESMEMBRAMENTO GEOMÉTRICO — PEÇA DE CONFERÊNCIA",
            f"Parte: {desmembramento.get('nome', imovel)} ({desmembramento.get('papel', 'parcela')}). "
            f"Imóvel de origem: {origem.get('imovel') or 'Não informado'}.",
            f"Matrícula de origem: {origem.get('matricula') or 'Não informada'}. "
            f"Operação: {desmembramento.get('operacao_id', '')}.",
            f"Área da matriz: {numero_br(desmembramento.get('area_origem_m2', 0), 4)} m². "
            f"Diferença no balanço original: {numero_br(balanco.get('diferenca_m2', 0), 6)} m².",
            ("Registro histórico: a geometria ou o SRC da parcela mudou; o conjunto exige nova conferência."
             if dados.get("desmembramento_historico") else
             "Divisas novas são projetadas; conferir cadastro e requisitos do desmembramento antes de protocolar."),
            "",
        ])

    primeiro = vertices[0]
    texto = (
        f"Inicia-se a descrição deste perímetro no vértice {primeiro['id']}, "
        f"de coordenadas N {numero_br(primeiro['norte'], 2)} m e "
        f"E {numero_br(primeiro['leste'], 2)} m, latitude {numero_br(primeiro['latitude'], 8)}° "
        f"e longitude {numero_br(primeiro['longitude'], 8)}°;"
    )
    for segmento in segmentos:
        destino = segmento["fim"]
        descricao_limite = segmento.get("tipo_limite") or "tipo de limite não informado"
        confrontante = segmento.get("confrontante") or "confrontante não informado"
        texto += (
            f" deste, segue pelo limite {descricao_limite}, confrontando com {confrontante}, "
            f"com azimute de quadrícula de {segmento['azimute_dms']} (rumo {segmento['rumo_dms']}) e distância plana de "
            f"{numero_br(segmento['distancia_m'], 2)} m, ângulo interno no vértice "
            f"{segmento['inicio']['id']} de {segmento['angulo_interno_dms']}, até o vértice {destino['id']}, "
            f"de coordenadas N {numero_br(destino['norte'], 2)} m e "
            f"E {numero_br(destino['leste'], 2)} m, latitude {numero_br(destino['latitude'], 8)}° "
            f"e longitude {numero_br(destino['longitude'], 8)}°;"
        )
    texto += " fechando assim o perímetro descrito."
    linhas.extend([
        texto, "",
        f"Sistema de coordenadas: {src} — {dados['crs_descricao']}",
        "",
        f"Local e data: {municipio}, {data_emissao}",
        "", "", "____________________________________________",
        f"Resp. Técnico: {responsavel}",
        f"{identificacao.get('formacao') or ''}  CREA: {identificacao.get('crea') or nao_informado}",
        f"ART / RRT nº {art_rrt}",
    ])
    return "\n".join(linhas)


def exportar_txt(conteudo, caminho):
    """Salva o memorial usando UTF-8, adequado para acentos em qualquer editor."""
    destino = Path(caminho)
    destino.write_text(conteudo, encoding="utf-8")
    return str(destino)


def exportar_docx(conteudo, caminho):
    """Salva o memorial em Word com quadros e hierarquia visual discreta."""
    destino = Path(caminho)
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    def tag(nome):
        return f"{{{ns}}}{nome}"

    class ElementoXml:
        def __init__(self, nome, atributos=None):
            self.nome = nome
            self.atributos = atributos or {}
            self.filhos = []
            self.texto = None

    def elemento(pai, nome, atributos=None):
        filho = ElementoXml(tag(nome), atributos)
        pai.filhos.append(filho)
        return filho

    def paragrafo(pai, texto="", alinhar="both", negrito=False, depois=100,
                  tamanho=24, cor=None, italico=False):
        p = elemento(pai, "p")
        props = elemento(p, "pPr")
        elemento(props, "jc", {"val": alinhar})
        elemento(props, "spacing", {"after": str(depois), "line": "276", "lineRule": "auto"})
        run = elemento(p, "r")
        rp = elemento(run, "rPr")
        elemento(rp, "rFonts", {"ascii": "Times New Roman", "hAnsi": "Times New Roman", "eastAsia": "Times New Roman"})
        if negrito:
            elemento(rp, "b")
        if italico:
            elemento(rp, "i")
        if cor:
            elemento(rp, "color", {"val": cor})
        elemento(rp, "sz", {"val": str(tamanho)})
        elemento(rp, "szCs", {"val": str(tamanho)})
        elemento(run, "t").texto = texto
        return p

    def celula_texto(celula, texto, destaque=False):
        tcpr = elemento(celula, "tcPr")
        elemento(tcpr, "tcW", {"w": "4500", "type": "dxa"})
        if destaque:
            elemento(tcpr, "shd", {"fill": "EAF0F5", "val": "clear"})
        paragrafo(celula, texto, "left", destaque, 40)

    def tabela(pai, linhas, duas_colunas=False):
        tbl = elemento(pai, "tbl")
        props = elemento(tbl, "tblPr")
        elemento(props, "tblW", {"w": "9000", "type": "dxa"})
        bordas = elemento(props, "tblBorders")
        for lado in ("top", "left", "bottom", "right", "insideH", "insideV"):
            elemento(bordas, lado, {"val": "single", "sz": "4", "space": "0", "color": "C8D1DA"})
        elemento(props, "tblCellMar")
        grade = elemento(tbl, "tblGrid")
        elemento(grade, "gridCol", {"w": "4500"})
        if duas_colunas:
            elemento(grade, "gridCol", {"w": "4500"})
        for esquerda, direita in linhas:
            tr = elemento(tbl, "tr")
            elemento(elemento(tr, "trPr"), "cantSplit")
            c1 = elemento(tr, "tc")
            celula_texto(c1, esquerda, True)
            c2 = elemento(tr, "tc")
            celula_texto(c2, direita, False)
        return tbl

    linhas = conteudo.splitlines()
    corpo = ElementoXml(tag("document"), {"xmlns:w": ns})
    body = elemento(corpo, "body")
    paragrafo(body, "MEMORIAL DESCRITIVO", "center", True, 180, tamanho=36, cor="173B4D")
    metadados = []
    resumo = []
    narrativa = ""
    observacoes = []
    rodape = []
    secao = "metadados"
    for linha in linhas[1:]:
        if linha.startswith("Área planimétrica"):
            secao = "resumo"
        if linha.startswith("Inicia-se a descrição"):
            secao = "corpo"
        if secao == "metadados" and linha.strip():
            if "    " in linha:
                esquerda, direita = linha.split("    ", 1)
                metadados.append((esquerda, direita))
            else:
                metadados.append((linha, ""))
        elif secao == "resumo" and (
            linha.startswith("Área planimétrica") or linha.startswith("Perímetro planimétrico")
        ):
            rotulo, valor = linha.split(":", 1)
            resumo.append((rotulo, valor.strip()))
        elif secao == "resumo" and linha.strip():
            observacoes.append(linha)
        elif secao == "corpo" and linha.startswith("Inicia-se a descrição"):
            narrativa = linha
            secao = "rodape"
        elif secao == "rodape" and linha.strip():
            rodape.append(linha)

    if metadados:
        tabela(body, metadados, True)
    if resumo:
        paragrafo(body, "RESUMO DA POLIGONAL", "left", True, 60)
        tabela(body, resumo, True)
    for observacao in observacoes:
        paragrafo(body, observacao, "center", False, 80,
                  tamanho=18, cor="52636B", italico=True)
    paragrafo(body, "", "left", False, 60)
    if narrativa:
        paragrafo(body, narrativa, "both", False, 180)
    for linha in rodape:
        if linha.startswith("Local e data:"):
            paragrafo(body, linha, "center", False, 300)
        elif linha.startswith("___"):
            paragrafo(body, linha, "center", False, 40)
        elif linha.startswith("Sistema de coordenadas:"):
            paragrafo(body, linha, "left", False, 100)
        else:
            paragrafo(body, linha, "center", False, 40)

    sect = elemento(body, "sectPr")
    elemento(sect, "pgSz", {"w": "11906", "h": "16838"})
    elemento(sect, "pgMar", {"top": "1134", "right": "1134", "bottom": "1134", "left": "1134", "header": "600", "footer": "600", "gutter": "0"})
    partes_xml = ['<?xml version="1.0" encoding="utf-8"?>']
    def escrever_elemento(no):
        nome_xml = no.nome.replace(f"{{{ns}}}", "w:")
        # O namespace padrão de elementos não se aplica aos atributos XML.
        # Sem w:val/w:w etc., Word ignora formatação, margens e tamanho da folha.
        atributos_xml = "".join(
            f' {chave if ":" in chave else "w:" + chave}="{escapar_xml(str(valor), quote=True)}"'
            for chave, valor in no.atributos.items()
        )
        if not no.filhos and no.texto is None:
            partes_xml.append(f"<{nome_xml}{atributos_xml}/>")
            return
        partes_xml.append(f"<{nome_xml}{atributos_xml}>")
        if no.texto is not None:
            partes_xml.append(escapar_xml(str(no.texto), quote=False))
        for filho in no.filhos:
            escrever_elemento(filho)
        partes_xml.append(f"</{nome_xml}>")

    escrever_elemento(corpo)
    document = "".join(partes_xml).encode("utf-8")
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>'
    )
    with ZipFile(destino, "w", ZIP_DEFLATED) as arquivo:
        arquivo.writestr("[Content_Types].xml", content_types)
        arquivo.writestr("_rels/.rels", rels)
        arquivo.writestr("word/document.xml", document)
    return str(destino)


def exportar_roteiro_csv(dados, caminho):
    """Exporta vértices e alinhamentos em CSV UTF-8 compatível com Excel."""
    destino = Path(caminho)
    with destino.open("w", encoding="utf-8-sig", newline="") as arquivo:
        escritor = csv.writer(arquivo, delimiter=";")
        escritor.writerow([
            "Vértice inicial", "Vértice final", "Tipo do vértice inicial",
            "Norte final (m)", "Leste final (m)", "Latitude final (graus decimais)",
            "Longitude final (graus decimais)", "Azimute", "Rumo", "Ângulo interno no vértice inicial",
            "Distância (m)", "Tipo de limite", "Confrontante",
            "Erro angular da caderneta (\")", "Erro linear da caderneta (m)",
            "Precisão relativa da caderneta",
            "SRC das coordenadas planas", "SRC das coordenadas geográficas",
            "Método de cálculo", "Definição WKT do SRC plano",
        ])
        for segmento in dados["segmentos"]:
            fim = segmento["fim"]
            escritor.writerow([
                segmento["inicio"]["id"], fim["id"], segmento["inicio"].get("tipo", ""),
                numero_br(fim["norte"], 3), numero_br(fim["leste"], 3),
                numero_br(fim["latitude"], 8), numero_br(fim["longitude"], 8),
                segmento["azimute_dms"], segmento["rumo_dms"], segmento.get("angulo_interno_dms", ""),
                numero_br(segmento["distancia_m"], 3),
                segmento.get("tipo_limite", ""), segmento.get("confrontante", ""),
                numero_br(dados["fechamento_caderneta"]["erro_angular_segundos"], 2)
                if dados.get("fechamento_caderneta") else "",
                numero_br(dados["fechamento_caderneta"]["erro_linear_m"], 4)
                if dados.get("fechamento_caderneta") else "",
                ("1:" + f"{dados['fechamento_caderneta']['precisao_relativa']:,.0f}".replace(",", "."))
                if dados.get("fechamento_caderneta") and dados["fechamento_caderneta"].get("precisao_relativa")
                else ("sem resíduo significativo" if dados.get("fechamento_caderneta") else ""),
                dados.get("crs_authid", ""),
                dados.get("crs_geografico_authid", "EPSG:4674"),
                dados.get("metodo_calculo", "planar_no_src_projetado"),
                dados.get("crs_wkt", ""),
            ])
    return str(destino)
