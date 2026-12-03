"""Leitura e cálculo de poligonais a partir de caderneta de campo CSV."""
import csv
import math
import re
import unicodedata


def parse_angulo(valor):
    """Lê graus decimais ou DMS sem descartar caracteres inválidos.

    DMS aceita símbolos, espaços ou dois-pontos como separadores; apenas
    o primeiro componente pode ter sinal. O sinal de ``-0°30'`` é preservado.
    """
    texto = str(valor if valor is not None else "").strip()
    if not texto:
        raise ValueError("Há um ângulo vazio na caderneta.")
    decimal = r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?"
    if re.fullmatch(decimal + r"\s*[°º]?", texto):
        return _valor_finito(re.sub(r"[°º]$", "", texto).strip(), "ângulo")
    graus_padrao = r"([+-]?\d+)"
    componente = r"(\d+(?:[.,]\d+)?)"
    padroes = (
        graus_padrao + r"\s*[°º]\s*" + componente
        + r"(?:\s*['′’](?:\s*" + componente + r"\s*[\"″”]?)?)?",
        graus_padrao + r"\s*:\s*" + componente + r"(?:\s*:\s*" + componente + r")?",
        graus_padrao + r"\s+" + componente + r"(?:\s+" + componente + r")?",
    )
    correspondencia = None
    for padrao in padroes:
        correspondencia = re.fullmatch(padrao, texto)
        if correspondencia:
            break
    if not correspondencia:
        raise ValueError(f"Ângulo inválido: {valor!r}.")
    graus_texto, minutos_texto, segundos_texto = correspondencia.groups()
    graus = _valor_finito(graus_texto, "graus")
    minutos = _valor_finito(minutos_texto, "minutos")
    segundos = _valor_finito(segundos_texto, "segundos") if segundos_texto else 0.0
    if minutos >= 60 or segundos >= 60:
        raise ValueError(f"Minutos e segundos devem estar entre 0 e menos de 60: {valor!r}.")
    if segundos_texto and not minutos.is_integer():
        raise ValueError(f"Use minutos inteiros quando informar segundos: {valor!r}.")
    sinal = -1 if graus_texto.startswith("-") else 1
    return sinal * (abs(graus) + minutos / 60 + segundos / 3600)


def _valor_finito(valor, descricao):
    try:
        numero = float(str(valor).strip().replace(",", "."))
    except (TypeError, ValueError, OverflowError) as erro:
        raise ValueError(f"Valor inválido para {descricao}: {valor!r}.") from erro
    if not math.isfinite(numero):
        raise ValueError(f"O valor de {descricao} deve ser finito.")
    return numero


def _numero(valor, campo, linha):
    texto = str(valor if valor is not None else "").strip()
    if not texto:
        raise ValueError(f"A linha {linha} possui {campo} vazio.")
    try:
        return _valor_finito(texto, campo)
    except ValueError as erro:
        raise ValueError(f"Valor inválido para {campo} na linha {linha}: {valor!r}.") from erro


def _normalizar_cabecalho(valor):
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(caractere for caractere in texto if not unicodedata.combining(caractere))
    return re.sub(r"[^a-z0-9]+", "_", texto.casefold()).strip("_")


def ler_caderneta_csv(caminho):
    """Lê linhas Vértice, Ângulo interno e Distância horizontal até o próximo."""
    with open(caminho, "r", encoding="utf-8-sig", newline="") as arquivo:
        amostra = arquivo.read(4096)
        arquivo.seek(0)
        try:
            delimitador = csv.Sniffer().sniff(amostra, delimiters=";,\t").delimiter
        except csv.Error:
            delimitador = ";"
        leitor = csv.DictReader(arquivo, delimiter=delimitador)
        if not leitor.fieldnames:
            raise ValueError("A caderneta CSV precisa ter uma linha de cabeçalho.")
        cabecalhos = [_normalizar_cabecalho(nome) for nome in leitor.fieldnames]
        if any(not nome for nome in cabecalhos) or len(set(cabecalhos)) != len(cabecalhos):
            raise ValueError("A caderneta contém cabeçalhos vazios ou repetidos.")
        nomes = dict(zip(cabecalhos, leitor.fieldnames))

        def localizar(candidatos, descricao):
            encontrados = [nomes[candidato] for candidato in candidatos if candidato in nomes]
            if len(encontrados) > 1:
                raise ValueError(f"Há mais de uma coluna para {descricao}; mantenha apenas uma.")
            if encontrados:
                return encontrados[0]
            raise ValueError(
                f"Não encontrei a coluna {descricao}. Use os cabeçalhos: "
                "vertice;angulo_interno;distancia_horizontal_m."
            )

        coluna_vertice = localizar(("vertice", "estacao", "ponto", "station", "vertex"), "do vértice")
        coluna_angulo = localizar(("angulo_interno", "angulo", "alpha", "interior_angle"), "do ângulo interno")
        coluna_distancia = localizar(
            ("distancia_horizontal_m", "distancia_m", "distancia_horizontal", "distancia", "dh", "distance_m"),
            "da distância horizontal",
        )
        observacoes = []
        for registro in leitor:
            numero_linha = leitor.line_num
            if None in registro:
                raise ValueError(f"A linha {numero_linha} tem mais colunas que o cabeçalho; confira o delimitador CSV.")
            vertice = str(registro.get(coluna_vertice) or "").strip()
            if not vertice:
                raise ValueError(f"A linha {numero_linha} possui vértice vazio.")
            try:
                angulo = parse_angulo(registro.get(coluna_angulo))
            except ValueError as erro:
                raise ValueError(f"Linha {numero_linha}: {erro}") from erro
            distancia = _numero(registro.get(coluna_distancia), "distância horizontal", numero_linha)
            if not 0 < angulo < 360:
                raise ValueError(f"O ângulo interno da linha {numero_linha} deve estar entre 0° e 360°.")
            if distancia <= 0:
                raise ValueError(f"A distância horizontal da linha {numero_linha} deve ser positiva.")
            observacoes.append({"vertice": vertice, "angulo_graus": angulo, "distancia_m": distancia})
    if len(observacoes) < 3:
        raise ValueError("A caderneta precisa conter pelo menos três vértices.")
    ids = [item["vertice"].casefold() for item in observacoes]
    if len(set(ids)) != len(ids):
        raise ValueError("A caderneta contém códigos de vértice repetidos.")
    return observacoes


def avaliar_tolerancia_fechamento(resumo, tolerancia_angular_segundos=None, tolerancia_relativa_denominador=None):
    """Avalia fechamento de forma informativa. Tolerâncias são opcionais e definidas pelo usuário/norma."""
    avaliacao = {
        "angular_dentro_tolerancia": None,
        "linear_dentro_tolerancia": None,
        "observacoes": [],
    }
    if tolerancia_angular_segundos is not None:
        tolerancia_angular_segundos = _valor_finito(tolerancia_angular_segundos, "tolerância angular")
        if tolerancia_angular_segundos < 0:
            raise ValueError("A tolerância angular não pode ser negativa.")
        erro_angular_abs = abs(_valor_finito(resumo.get("erro_angular_segundos"), "erro angular"))
        avaliacao["tolerancia_angular_segundos"] = tolerancia_angular_segundos
        # Conversão graus -> segundos pode introduzir ~1e-10" no limite.
        avaliacao["angular_dentro_tolerancia"] = (
            erro_angular_abs <= tolerancia_angular_segundos
            or math.isclose(erro_angular_abs, tolerancia_angular_segundos, rel_tol=1e-12, abs_tol=1e-7)
        )
        if not avaliacao["angular_dentro_tolerancia"]:
            avaliacao["observacoes"].append(
                f"Erro angular ({erro_angular_abs:.2f}\") excede tolerância informada ({tolerancia_angular_segundos:.2f}\")."
            )
    else:
        avaliacao["observacoes"].append(
            "Tolerância angular não informada; comparar erro angular com a especificação do serviço/norma (ex.: NBR 13133)."
        )

    precisao = resumo.get("precisao_relativa")
    if precisao is not None:
        precisao = _valor_finito(precisao, "precisão relativa")
        if precisao <= 0:
            raise ValueError("O denominador da precisão relativa deve ser positivo.")
    if tolerancia_relativa_denominador is not None:
        tolerancia_relativa_denominador = _valor_finito(
            tolerancia_relativa_denominador, "tolerância relativa",
        )
        if tolerancia_relativa_denominador <= 0:
            raise ValueError("O denominador da tolerância relativa deve ser positivo.")
        avaliacao["tolerancia_relativa_denominador"] = tolerancia_relativa_denominador
        if precisao is None:
            erro_linear = _valor_finito(resumo.get("erro_linear_m"), "erro linear")
            if not 0 <= erro_linear <= 1e-12:
                raise ValueError("Precisão relativa ausente com resíduo linear significativo.")
            avaliacao["linear_dentro_tolerancia"] = True
        else:
            avaliacao["linear_dentro_tolerancia"] = (
                precisao >= tolerancia_relativa_denominador
                or math.isclose(precisao, tolerancia_relativa_denominador, rel_tol=1e-12, abs_tol=1e-9)
            )
            if not avaliacao["linear_dentro_tolerancia"]:
                avaliacao["observacoes"].append(
                    f"Precisão relativa (1:{precisao:,.0f}) inferior à tolerância informada (1:{tolerancia_relativa_denominador:,.0f}).".replace(",", ".")
                )
    else:
        if precisao is None:
            avaliacao["observacoes"].append("Sem resíduo linear significativo.")
        else:
            avaliacao["observacoes"].append(
                f"Precisão relativa calculada 1:{precisao:,.0f}; comparar com a tolerância do serviço/norma.".replace(",", ".")
            )
    resultados = (avaliacao["angular_dentro_tolerancia"], avaliacao["linear_dentro_tolerancia"])
    avaliacao["aprovado"] = False if False in resultados else (True if all(item is True for item in resultados) else None)
    return avaliacao


def calcular_caderneta(
    observacoes, leste_inicial, norte_inicial, azimute_inicial, sentido="horario",
    tolerancia_angular_segundos=None, tolerancia_relativa_denominador=None,
):
    """Compensa erros angular e linear de uma poligonal fechada pelo método Bowditch.

    Os ângulos são internos e a distância de cada linha vai do vértice listado
    ao próximo, fechando o último alinhamento no primeiro vértice.
    """
    numero_vertices = len(observacoes)
    if numero_vertices < 3:
        raise ValueError("A caderneta precisa conter pelo menos três vértices.")
    codigos = []
    for indice, item in enumerate(observacoes, start=1):
        if not isinstance(item, dict) or not all(
            campo in item for campo in ("vertice", "angulo_graus", "distancia_m")
        ):
            raise ValueError(f"A observação {indice} precisa conter vértice, ângulo e distância.")
        codigo = str(item["vertice"] if item["vertice"] is not None else "").strip()
        if not codigo:
            raise ValueError(f"A observação {indice} possui vértice vazio.")
        codigos.append(codigo)
    if len(set(codigo.casefold() for codigo in codigos)) != numero_vertices:
        raise ValueError("A caderneta contém códigos de vértice repetidos.")
    angulos = [_valor_finito(item["angulo_graus"], "ângulo interno") for item in observacoes]
    distancias = [_valor_finito(item["distancia_m"], "distância horizontal") for item in observacoes]
    if any(not 0 < angulo < 360 for angulo in angulos):
        raise ValueError("Todos os ângulos internos devem estar entre 0° e 360°.")
    if any(not math.isfinite(distancia) or distancia <= 0 for distancia in distancias):
        raise ValueError("Todas as distâncias horizontais devem ser positivas e finitas.")
    if sentido not in {"horario", "anti-horario"}:
        raise ValueError("O sentido da poligonal deve ser horário ou anti-horário.")

    angulo_teorico = (numero_vertices - 2) * 180.0
    soma_angular = math.fsum(angulos)
    erro_angular_graus = soma_angular - angulo_teorico
    correcao_angular_graus = -erro_angular_graus / numero_vertices
    angulos_corrigidos = [angulo + correcao_angular_graus for angulo in angulos]
    if any(not 0 < angulo < 360 for angulo in angulos_corrigidos):
        raise ValueError("A correção angular resultou em ângulo inválido; confira as observações.")

    azimutes = [parse_angulo(azimute_inicial) % 360.0]
    sinal_sentido = 1.0 if sentido == "horario" else -1.0
    for indice in range(1, numero_vertices):
        deflexao = sinal_sentido * (180.0 - angulos_corrigidos[indice])
        azimutes.append((azimutes[-1] + deflexao) % 360.0)

    leste_inicial = _valor_finito(leste_inicial, "coordenada leste inicial")
    norte_inicial = _valor_finito(norte_inicial, "coordenada norte inicial")
    projecoes = [
        (distancias[i] * math.sin(math.radians(azimutes[i])),
         distancias[i] * math.cos(math.radians(azimutes[i])))
        for i in range(numero_vertices)
    ]
    try:
        erro_leste = math.fsum(projecao[0] for projecao in projecoes)
        erro_norte = math.fsum(projecao[1] for projecao in projecoes)
        perimetro = math.fsum(distancias)
    except OverflowError as erro:
        raise ValueError("As distâncias excedem a capacidade numérica do cálculo.") from erro
    erro_linear = math.hypot(erro_leste, erro_norte)
    if not all(math.isfinite(valor) for valor in (erro_leste, erro_norte, erro_linear, perimetro)):
        raise ValueError("As distâncias excedem a capacidade numérica do cálculo.")
    vertices = []
    segmentos = []
    leste, norte = leste_inicial, norte_inicial
    for indice, observacao in enumerate(observacoes):
        vertices.append({
            "id": codigos[indice], "leste": leste, "norte": norte,
        })
        peso = distancias[indice] / perimetro
        correcao_leste = -erro_leste * peso
        correcao_norte = -erro_norte * peso
        delta_leste = projecoes[indice][0] + correcao_leste
        delta_norte = projecoes[indice][1] + correcao_norte
        azimute_ajustado = math.degrees(math.atan2(delta_leste, delta_norte)) % 360.0
        # Um desvio negativo sub-ULP pode arredondar o módulo para 360 exatos.
        if azimute_ajustado >= 360.0:
            azimute_ajustado = 0.0
        segmentos.append({
            "inicio": codigos[indice],
            "fim": codigos[(indice + 1) % numero_vertices],
            # Chaves históricas: direção após ajuste angular, distância observada.
            "azimute_graus": azimutes[indice], "distancia_m": distancias[indice],
            "angulo_observado_graus": angulos[indice],
            "angulo_corrigido_graus": angulos_corrigidos[indice],
            "correcao_angular_segundos": correcao_angular_graus * 3600.0,
            "azimute_apos_ajuste_angular_graus": azimutes[indice],
            "distancia_observada_m": distancias[indice],
            "projecao_leste_antes_bowditch_m": projecoes[indice][0],
            "projecao_norte_antes_bowditch_m": projecoes[indice][1],
            "correcao_leste_m": correcao_leste, "correcao_norte_m": correcao_norte,
            "delta_leste_ajustado_m": delta_leste,
            "delta_norte_ajustado_m": delta_norte,
            "distancia_ajustada_m": math.hypot(delta_leste, delta_norte),
            "azimute_ajustado_graus": azimute_ajustado,
        })
        leste += delta_leste
        norte += delta_norte
        if not all(math.isfinite(valor) for valor in (leste, norte)):
            raise ValueError("As coordenadas compensadas excedem a capacidade numérica do cálculo.")
    # O fechamento matemático após a distribuição deve retornar à origem.
    vertices[-1]["fechamento_estimado_leste"] = leste
    vertices[-1]["fechamento_estimado_norte"] = norte
    precisao_relativa = perimetro / erro_linear if erro_linear > 1e-12 else None
    if precisao_relativa is not None and not math.isfinite(precisao_relativa):
        raise ValueError("A precisão relativa excede a capacidade numérica do cálculo.")
    resumo = {
        "numero_vertices": numero_vertices,
        "soma_angular_observada_graus": soma_angular,
        "soma_angular_teorica_graus": angulo_teorico,
        "erro_angular_graus": erro_angular_graus,
        "erro_angular_segundos": erro_angular_graus * 3600.0,
        "correcao_angular_por_vertice_segundos": correcao_angular_graus * 3600.0,
        "erro_leste_m": erro_leste, "erro_norte_m": erro_norte,
        "erro_linear_m": erro_linear, "perimetro_m": perimetro,
        "perimetro_ajustado_m": math.fsum(item["distancia_ajustada_m"] for item in segmentos),
        "residuo_fechamento_leste_m": math.fsum(item["delta_leste_ajustado_m"] for item in segmentos),
        "residuo_fechamento_norte_m": math.fsum(item["delta_norte_ajustado_m"] for item in segmentos),
        "etapa_erro_linear": "Após a compensação angular e antes de Bowditch.",
        "precisao_relativa": precisao_relativa,
        "metodo_ajuste": "Distribuição angular uniforme e compensação linear proporcional às distâncias (Bowditch).",
        "sentido": sentido,
    }
    resumo["avaliacao_tolerancia"] = avaliar_tolerancia_fechamento(
        resumo,
        tolerancia_angular_segundos=tolerancia_angular_segundos,
        tolerancia_relativa_denominador=tolerancia_relativa_denominador,
    )
    return {
        "vertices": vertices, "segmentos": segmentos, "resumo": resumo,
        "observacoes": [
            {"vertice": codigos[i], "angulo_graus": angulos[i], "distancia_m": distancias[i]}
            for i in range(numero_vertices)
        ],
        "parametros": {
            "leste_inicial_m": leste_inicial, "norte_inicial_m": norte_inicial,
            "azimute_inicial_graus": azimutes[0], "sentido": sentido,
        },
    }
