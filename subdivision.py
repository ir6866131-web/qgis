"""Desmembramento planimétrico, sem editar a geometria ou a camada de origem.

O azimute é o da divisa, contado do norte no sentido horário e normalizado
para [0, 360). O eixo normal é (cos A, -sin A): para A=0, menor/maior são
oeste/leste; para A=90, menor/maior são norte/sul. Áreas são planas, em m²,
no SRC projetado métrico recebido. As tolerâncias abaixo são numéricas.
"""
from hashlib import sha256
import math

from qgis.core import (
    QgsFeature, QgsGeometry, QgsLineString, QgsPoint, QgsPointXY, QgsPolygon,
    QgsRectangle, QgsSpatialIndex, QgsUnitTypes, QgsWkbTypes,
)


MAX_PARCELAS = 100


def fingerprint_geometria(geometria):
    return sha256(bytes(geometria.asWkb())).hexdigest()


def _numero(valor, nome):
    if isinstance(valor, bool):
        raise ValueError(f"{nome} deve ser um número finito.")
    try:
        numero = float(valor)
    except (TypeError, ValueError, OverflowError) as erro:
        raise ValueError(f"{nome} deve ser um número finito.") from erro
    if not math.isfinite(numero):
        raise ValueError(f"{nome} deve ser um número finito.")
    return numero


def _validar_crs(crs):
    if not (crs and crs.isValid() and not crs.isGeographic()
            and crs.mapUnits() == QgsUnitTypes.DistanceUnit.DistanceMeters
            and crs.toWkt().lstrip().startswith(("PROJCS[", "PROJCRS[", "DERIVEDPROJCRS["))):
        raise ValueError("O desmembramento exige um SRC projetado válido, com unidade em metros.")


def _validar_poligono(geometria, nome="O imóvel", permitir_container_unico=False):
    if not isinstance(geometria, QgsGeometry) or geometria.isNull() or geometria.isEmpty():
        raise ValueError(f"{nome} não possui uma geometria válida.")
    resultado = QgsGeometry(geometria)
    if QgsWkbTypes.geometryType(resultado.wkbType()) != QgsWkbTypes.GeometryType.PolygonGeometry:
        raise ValueError(f"{nome} deve ser um polígono.")
    if QgsWkbTypes.isCurvedType(resultado.wkbType()):
        raise ValueError(f"{nome} possui limites curvos; converta-os em segmentos com critério técnico antes de dividir.")
    if any(not math.isfinite(p.x()) or not math.isfinite(p.y()) for p in resultado.vertices()):
        raise ValueError(f"{nome} possui coordenadas não finitas.")
    if resultado.isMultipart():
        if permitir_container_unico and len(resultado.asMultiPolygon()) == 1:
            # Normalização do recipiente produzido pelo GEOS, sem alterar o anel.
            if not resultado.convertToSingleType():
                raise ValueError(f"{nome} não pôde ser representado como polígono simples.")
        else:
            raise ValueError(f"{nome} possui partes desconectadas. Altere a orientação ou a posição da divisa.")
    if not resultado.isGeosValid():
        raise ValueError(f"{nome} possui geometria inválida. Corrija a topologia antes de dividir.")
    aneis = resultado.asPolygon()
    if len(aneis) != 1:
        raise ValueError(f"{nome} possui furos; o desmembramento exige um polígono simples sem anéis internos.")
    pontos = aneis[0][:-1]
    if len(pontos) < 3 or len({(p.x(), p.y()) for p in pontos}) != len(pontos):
        raise ValueError(f"{nome} possui vértices coincidentes ou uma sequência de vértices inválida.")
    area, perimetro = resultado.area(), resultado.length()
    if not math.isfinite(area) or not math.isfinite(perimetro) or area <= 0 or perimetro <= 0:
        raise ValueError(f"{nome} tem área ou perímetro inválido.")
    return resultado


def _origem_local(geometria):
    caixa = geometria.boundingBox()
    largura, altura = caixa.width(), caixa.height()
    if not math.isfinite(largura) or not math.isfinite(altura):
        raise ValueError("A extensão do imóvel excede a capacidade numérica do cálculo.")
    return caixa.xMinimum() + largura / 2, caixa.yMinimum() + altura / 2


def _transladar(geometria, dx, dy):
    resultado = QgsGeometry(geometria)
    if resultado.translate(dx, dy) != 0:
        raise ValueError("Não foi possível preparar a geometria para o cálculo local.")
    return resultado


def _tolerancia(geometria):
    caixa = geometria.boundingBox()
    return max(1e-7, geometria.area() * 1e-9,
               (caixa.width() ** 2 + caixa.height() ** 2) * 1e-12)


def _area_operacao(geometria, descricao):
    if geometria.isNull():
        raise ValueError(f"Falha geométrica ao {descricao}. Confira a topologia e a posição da divisa.")
    area = geometria.area()
    if not math.isfinite(area) or area < 0:
        raise ValueError(f"Área inválida ao {descricao}.")
    return area


def conferir_particao(original, parcelas):
    """Confere soma, sobreposição, partes externas e lacunas; não corrige dados."""
    origem = _validar_poligono(original)
    parcelas = list(parcelas)
    if not 2 <= len(parcelas) <= MAX_PARCELAS:
        raise ValueError(f"O desmembramento deve produzir entre 2 e {MAX_PARCELAS} parcelas.")
    validas = [_validar_poligono(g, f"A parcela {i}", True) for i, g in enumerate(parcelas, 1)]
    centro_x, centro_y = _origem_local(origem)
    base = _transladar(origem, -centro_x, -centro_y)
    locais = [_transladar(g, -centro_x, -centro_y) for g in validas]
    tolerancia = _tolerancia(base)
    areas = [g.area() for g in locais]
    if any(area <= tolerancia for area in areas):
        raise ValueError("Uma parcela tem área abaixo da resolução numérica do desmembramento. Ajuste a divisa.")
    uniao = QgsGeometry.unaryUnion(locais)
    area_uniao = _area_operacao(uniao, "unir as parcelas")
    if not uniao.isGeosValid():
        raise ValueError("A união das parcelas tem topologia inválida; o desmembramento foi recusado.")
    soma = math.fsum(areas)
    diferenca = soma - base.area()
    sobreposicao = max(0.0, soma - area_uniao)
    fora = _area_operacao(uniao.difference(base), "conferir áreas externas")
    faltante = _area_operacao(base.difference(uniao), "conferir áreas faltantes")
    diferenca_geometrica = _area_operacao(base.symDifference(uniao), "conferir a cobertura do imóvel")
    if (abs(diferenca) > tolerancia or sobreposicao > tolerancia
            or fora > tolerancia or faltante > tolerancia or diferenca_geometrica > tolerancia):
        raise ValueError(
            "O balanço geométrico foi recusado: há perda de área, sobreposição ou parcelas fora do imóvel. "
            f"Diferença da soma: {diferenca:.8f} m²; sobreposição: {sobreposicao:.8f} m²; "
            f"área externa: {fora:.8f} m²; área faltante: {faltante:.8f} m²."
        )
    return {
        "area_original_m2": base.area(), "areas_m2": areas,
        "perimetros_m": [g.length() for g in locais], "soma_areas_m2": soma,
        "diferenca_m2": diferenca, "tolerancia_m2": tolerancia,
        "sobreposicao_m2": sobreposicao, "area_fora_m2": fora,
        "area_faltante_m2": faltante,
    }


def _resultado(original, parcelas, metodo, parametros, indice_remanescente):
    parcelas = [_validar_poligono(g, f"A parcela {i}", True) for i, g in enumerate(parcelas, 1)]
    parcelas = _inserir_nos_compartilhados(original, parcelas)
    return dict(conferir_particao(original, parcelas), parcelas=parcelas,
                metodo=metodo, parametros=parametros,
                indice_remanescente=indice_remanescente)


def _inserir_nos_compartilhados(original, parcelas):
    """Conserva vértices originais e os nós em T nos anéis vizinhos.

    Insere apenas pontos já existentes sobre um segmento; não move vértices,
    não arredonda coordenadas e não aplica correções de topologia.
    """
    centro_x, centro_y = _origem_local(original)
    base = _transladar(original, -centro_x, -centro_y)
    locais = [_transladar(g, -centro_x, -centro_y) for g in parcelas]
    nos = {(p.x(), p.y()) for g in [base, *locais] for p in g.vertices()}
    pontos = list(sorted(nos))
    feicoes = []
    for indice, (x, y) in enumerate(pontos):
        feicao = QgsFeature(indice)
        feicao.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(x, y)))
        feicoes.append(feicao)
    indice_espacial = QgsSpatialIndex()
    if not indice_espacial.addFeatures(feicoes):
        raise ValueError("Não foi possível conferir os nós compartilhados das parcelas.")
    caixa = base.boundingBox()
    caixa_global = original.boundingBox()
    magnitude = max(abs(v) for v in (caixa_global.xMinimum(), caixa_global.yMinimum(),
                                     caixa_global.xMaximum(), caixa_global.yMaximum()))
    # O retorno a coordenadas UTM tem resolução de double da ordem de nm.
    # Levar essa resolução em conta evita inserir duas representações do
    # mesmo nó, sem arredondar nem deslocar os vértices já existentes.
    _, expoente = math.frexp(magnitude)
    ulp_global = math.ldexp(1.0, expoente - 53)
    epsilon = max(1e-10, math.hypot(caixa.width(), caixa.height()) * 1e-12, 4 * ulp_global)
    id_por_xy = {xy: i for i, xy in enumerate(pontos)}
    resultado = []
    for geometria in locais:
        exterior = geometria.constGet().exteriorRing()
        anel = [exterior.pointN(i).clone() for i in range(exterior.numPoints())]
        existentes = {id_por_xy[(p.x(), p.y())] for p in anel}
        novo_anel, inseriu = [], False
        for a, b in zip(anel, anel[1:]):
            novo_anel.append(a.clone())
            dx, dy = b.x() - a.x(), b.y() - a.y()
            quadrado = dx * dx + dy * dy
            candidatos = indice_espacial.intersects(QgsRectangle(
                min(a.x(), b.x()) - epsilon, min(a.y(), b.y()) - epsilon,
                max(a.x(), b.x()) + epsilon, max(a.y(), b.y()) + epsilon,
            ))
            adicionais = []
            for identificador in candidatos:
                x, y = pontos[identificador]
                if identificador in existentes:
                    continue
                proximos = indice_espacial.intersects(QgsRectangle(x - epsilon, y - epsilon, x + epsilon, y + epsilon))
                if any(i in existentes and math.hypot(pontos[i][0] - x, pontos[i][1] - y) <= epsilon for i in proximos):
                    continue
                if (math.hypot(x - a.x(), y - a.y()) <= epsilon
                        or math.hypot(x - b.x(), y - b.y()) <= epsilon):
                    continue
                t = ((x - a.x()) * dx + (y - a.y()) * dy) / quadrado
                if not 0 < t < 1 or math.hypot(x - a.x() - t * dx, y - a.y() - t * dy) > epsilon:
                    continue
                ponto = a.clone()
                ponto.setX(x)
                ponto.setY(y)
                if a.is3D() and b.is3D():
                    ponto.setZ(a.z() + t * (b.z() - a.z()))
                if a.isMeasure() and b.isMeasure():
                    ponto.setM(a.m() + t * (b.m() - a.m()))
                adicionais.append((t, ponto))
            anteriores = []
            for _, ponto in sorted(adicionais, key=lambda item: item[0]):
                if anteriores and math.hypot(ponto.x() - anteriores[-1].x(), ponto.y() - anteriores[-1].y()) <= epsilon:
                    continue
                anteriores.append(ponto)
            novo_anel.extend(anteriores)
            inseriu = inseriu or bool(adicionais)
        if inseriu:
            novo_anel.append(anel[-1].clone())
            poligono = QgsPolygon()
            poligono.setExteriorRing(QgsLineString(novo_anel))
            geometria = QgsGeometry(poligono)
        resultado.append(_transladar(geometria, centro_x, centro_y))
    return resultado


def _validar_linha(geometria, indice):
    nome = f"A linha {indice}"
    if not isinstance(geometria, QgsGeometry) or geometria.isNull() or geometria.isEmpty():
        raise ValueError(f"{nome} não possui uma geometria válida.")
    if (QgsWkbTypes.geometryType(geometria.wkbType()) != QgsWkbTypes.GeometryType.LineGeometry
            or geometria.isMultipart() or QgsWkbTypes.isCurvedType(geometria.wkbType())):
        raise ValueError(f"{nome} deve ser uma linha simples de segmentos retos.")
    pontos = geometria.asPolyline()
    if len(pontos) < 2 or any(not math.isfinite(p.x()) or not math.isfinite(p.y()) for p in pontos):
        raise ValueError(f"{nome} possui coordenadas inválidas ou insuficientes.")
    if pontos[0] == pontos[-1] or len({(p.x(), p.y()) for p in pontos}) != len(pontos):
        raise ValueError(f"{nome} é fechada ou possui vértices coincidentes.")
    if not geometria.isSimple():
        raise ValueError(f"{nome} cruza a si própria. Use linhas de corte simples.")
    return QgsGeometry(geometria)


def dividir_por_linhas(geometria, linhas, crs):
    """Aplica linhas completas que atravessam o imóvel; não prolonga segmentos."""
    _validar_crs(crs)
    original = _validar_poligono(geometria)
    linhas = list(linhas)
    if not linhas or len(linhas) >= MAX_PARCELAS:
        raise ValueError(f"Informe entre 1 e {MAX_PARCELAS - 1} linhas de corte.")
    linhas = [_validar_linha(linha, i) for i, linha in enumerate(linhas, 1)]
    centro_x, centro_y = _origem_local(original)
    parcelas = [_transladar(original, -centro_x, -centro_y)]
    for i, linha in enumerate(linhas, 1):
        corte = _transladar(linha, -centro_x, -centro_y)
        pontos = [QgsPoint(p.x(), p.y()) for p in corte.asPolyline()]
        novas, dividiu = [], False
        for parcela in parcelas:
            copia = QgsGeometry(parcela)
            codigo, partes, _ = copia.splitGeometry(pontos, False)
            # 1000 é NothingHappened na API QGIS 3; erros do motor não são
            # tratados como uma parcela que simplesmente não foi atravessada.
            if int(codigo) not in (0, 1000):
                raise ValueError(
                    f"Falha do motor geométrico ao aplicar a linha {i} (código {int(codigo)}). "
                    "Nenhuma parcela foi aceita; confira a topologia e a posição da divisa."
                )
            if int(codigo) == 0 and partes:
                dividiu = True
                novas.extend([copia, *partes])
            else:
                novas.append(QgsGeometry(parcela))
        if not dividiu:
            raise ValueError(
                f"A linha {i} não dividiu nenhuma parcela. Ela deve atravessar o interior "
                "e alcançar o limite do imóvel; linhas externas, tangentes, repetidas ou inteiramente internas não dividem."
            )
        if len(novas) > MAX_PARCELAS:
            raise ValueError(f"O corte ultrapassou o limite de {MAX_PARCELAS} parcelas por operação.")
        parcelas = [_validar_poligono(g, f"Uma parcela do corte {i}", True) for g in novas]
    parcelas = [_transladar(g, centro_x, centro_y) for g in parcelas]
    parcelas.sort(key=lambda g: (g.boundingBox().xMinimum(), g.boundingBox().yMinimum(), g.area()))
    return _resultado(original, parcelas, "linhas", {
        "linhas": [[[float(p.x()), float(p.y())] for p in linha.asPolyline()] for linha in linhas],
        "fingerprint_original": fingerprint_geometria(original),
    }, None)


def _mascara_semiplano(s_min, s_max, t_min, t_max, limiar, normal, direcao, lado):
    inicio, fim = (s_min, limiar) if lado == "menor" else (limiar, s_max)
    coordenadas = [(inicio, t_min), (fim, t_min), (fim, t_max), (inicio, t_max), (inicio, t_min)]
    pontos = [QgsPointXY(s * normal[0] + t * direcao[0], s * normal[1] + t * direcao[1])
              for s, t in coordenadas]
    return QgsGeometry.fromPolygonXY([pontos])


def dividir_por_areas(geometria, areas_m2, azimute_graus, lado, crs):
    """Destaca áreas sucessivas por divisas paralelas, seguidas do remanescente."""
    _validar_crs(crs)
    original = _validar_poligono(geometria)
    if lado not in ("menor", "maior"):
        raise ValueError("Escolha o lado menor ou maior no eixo normal à divisa.")
    azimute_informado = _numero(azimute_graus, "O azimute da divisa")
    azimute = azimute_informado % 360.0
    alvos = [_numero(area, f"A área da parcela {i}") for i, area in enumerate(areas_m2, 1)]
    if not alvos or len(alvos) > MAX_PARCELAS:
        raise ValueError(f"Informe entre 1 e {MAX_PARCELAS} áreas a destacar.")
    centro_x, centro_y = _origem_local(original)
    restante = _transladar(original, -centro_x, -centro_y)
    tolerancia = _tolerancia(restante)
    if any(area <= tolerancia for area in alvos):
        raise ValueError("Cada área a destacar deve ser positiva e superar a resolução numérica do cálculo.")
    try:
        soma_alvos = math.fsum(alvos)
    except OverflowError as erro:
        raise ValueError("A soma das áreas solicitadas excede a capacidade do cálculo.") from erro
    area_original = restante.area()
    if soma_alvos > area_original + tolerancia:
        raise ValueError("A soma das áreas a destacar ultrapassa a área do imóvel.")
    tem_remanescente = area_original - soma_alvos > tolerancia
    quantidade = len(alvos) + int(tem_remanescente)
    if not 2 <= quantidade <= MAX_PARCELAS:
        raise ValueError(f"O desmembramento deve produzir entre 2 e {MAX_PARCELAS} parcelas.")
    radianos = math.radians(azimute)
    normal = (math.cos(radianos), -math.sin(radianos))
    direcao = (math.sin(radianos), math.cos(radianos))
    locais = list(restante.vertices())
    coordenadas_s = [p.x() * normal[0] + p.y() * normal[1] for p in locais]
    coordenadas_t = [p.x() * direcao[0] + p.y() * direcao[1] for p in locais]
    margem = max(max(coordenadas_s) - min(coordenadas_s), max(coordenadas_t) - min(coordenadas_t), 1.0) * 2 + 1
    s_min, s_max = min(coordenadas_s) - margem, max(coordenadas_s) + margem
    t_min, t_max = min(coordenadas_t) - margem, max(coordenadas_t) + margem
    parcelas, limiares = [], []
    precisao_busca = max(1e-9, tolerancia * 0.02)
    for i, alvo in enumerate(alvos):
        if not tem_remanescente and i == len(alvos) - 1:
            if abs(restante.area() - alvo) > tolerancia:
                raise ValueError("A área final não confere com a área solicitada. Ajuste os valores e repita.")
            parcelas.append(_validar_poligono(restante, f"A parcela {i + 1}", True))
            restante = None
            break
        inferior, superior = s_min, s_max
        melhor, erro_melhor, limiar_melhor = None, float("inf"), None
        for _ in range(100):
            limiar = inferior + (superior - inferior) / 2
            mascara = _mascara_semiplano(s_min, s_max, t_min, t_max, limiar, normal, direcao, lado)
            candidata = restante.intersection(mascara)
            area = _area_operacao(candidata, f"buscar a área da parcela {i + 1}")
            erro = abs(area - alvo)
            if erro < erro_melhor:
                melhor, erro_melhor, limiar_melhor = candidata, erro, limiar
            if erro <= precisao_busca:
                break
            if (area < alvo) == (lado == "menor"):
                inferior = limiar
            else:
                superior = limiar
            if inferior == superior:
                break
        if melhor is None or erro_melhor > tolerancia:
            raise ValueError(f"Não foi possível atingir a área da parcela {i + 1} dentro da resolução numérica.")
        parcela = _validar_poligono(melhor, f"A parcela {i + 1}", True)
        # Obter os dois lados diretamente do mesmo semiplano evita subtrair
        # uma interseção já arredondada, que pode deixar agulhas de área
        # quase nula sobre as arestas oblíquas da matriz.
        mascara_complementar = _mascara_semiplano(
            s_min, s_max, t_min, t_max, limiar_melhor, normal, direcao,
            "maior" if lado == "menor" else "menor",
        )
        complemento = restante.intersection(mascara_complementar)
        restante = _validar_poligono(complemento, "O remanescente", True)
        if abs(parcela.area() - alvo) > tolerancia:
            raise ValueError(f"A área da parcela {i + 1} não confere após a operação geométrica.")
        parcelas.append(parcela)
        limiares.append(limiar_melhor)
    if restante is not None:
        parcelas.append(_validar_poligono(restante, "O remanescente", True))
    parcelas = [_transladar(g, centro_x, centro_y) for g in parcelas]
    return _resultado(original, parcelas, "areas_alvo", {
        "areas_solicitadas_m2": alvos, "azimute_divisa_graus": azimute,
        "azimute_informado_graus": azimute_informado, "lado": lado,
        "normal": list(normal), "origem_calculo": [centro_x, centro_y],
        "limiares_normais_m": limiares,
        "convencao": "Azimute da divisa; normal=(cos A,-sin A). Menor: oeste em A0, norte em A90.",
        "fingerprint_original": fingerprint_geometria(original),
    }, len(parcelas) - 1 if tem_remanescente else None)
