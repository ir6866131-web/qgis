"""Diagnóstico PyQGIS somente leitura; nunca repara ou substitui geometrias."""
import math

from qgis.core import (
    QgsCoordinateTransform, QgsGeometry, QgsProject, QgsUnitTypes, QgsWkbTypes,
)


def inspecionar_geometria(feicao, crs_origem, crs_calculo):
    """Lista problemas bloqueantes e indícios geométricos para revisão humana.

    Os limiares dos avisos são heurísticas explícitas, não critérios de norma,
    acurácia ou tolerância de levantamento. A transformação ocorre numa cópia.
    """
    achados = []

    def adicionar(codigo, descricao, bloqueante=True, detalhes=None, criterio=""):
        if not any(item["codigo"] == codigo for item in achados):
            achados.append(dict(codigo=codigo, nivel="erro" if bloqueante else "atencao",
                descricao=descricao, bloqueante=bloqueante, detalhes=detalhes or [], criterio=criterio))

    if not feicao or not feicao.hasGeometry():
        adicionar("geometria_ausente", "A feição não possui geometria. Selecione uma feição poligonal preenchida.")
        return achados
    geometria = QgsGeometry(feicao.geometry())
    if geometria.isNull() or geometria.isEmpty():
        adicionar("geometria_vazia", "A geometria está vazia; não há contorno para calcular.")
        return achados
    if QgsWkbTypes.geometryType(geometria.wkbType()) != QgsWkbTypes.GeometryType.PolygonGeometry:
        adicionar("tipo_nao_poligonal", "A feição não é um polígono. Use o limite do imóvel como camada poligonal.")
        return achados
    curva = QgsWkbTypes.isCurvedType(geometria.wkbType())
    if curva:
        adicionar("limites_curvos", "O contorno contém curvas. Converta-as em segmentos com critério técnico antes do cálculo.")
    if geometria.isMultipart():
        adicionar("geometria_multiparte", "A feição tem várias partes. Separe ou confira a parte que representa o imóvel antes de calcular.")
    pontos = list(geometria.vertices())
    nao_finitos = [i + 1 for i, ponto in enumerate(pontos)
                  if not math.isfinite(ponto.x()) or not math.isfinite(ponto.y())]
    if nao_finitos:
        adicionar("coordenadas_nao_finitas", "Há coordenadas E/N não finitas. Confira os vértices indicados e a origem dos dados.", detalhes=nao_finitos)
    origem_valida = crs_origem is not None and crs_origem.isValid()
    calculo_valido = (crs_calculo is not None and crs_calculo.isValid() and not crs_calculo.isGeographic()
        and crs_calculo.mapUnits() == QgsUnitTypes.DistanceUnit.DistanceMeters
        and crs_calculo.toWkt().lstrip().startswith(("PROJCS[", "PROJCRS[", "DERIVEDPROJCRS[")))
    if not origem_valida:
        adicionar("src_origem_invalido", "A camada precisa de um SRC de origem válido antes da transformação.")
    if not calculo_valido:
        adicionar("src_calculo_inadequado", "Escolha um SRC de cálculo projetado, válido e com unidade em metros.")
    if curva or nao_finitos:
        return achados  # Evita enviar NaN/Inf ou curvas ao validador planar.
    aneis = geometria.asMultiPolygon() if geometria.isMultipart() else [geometria.asPolygon()]
    quantidade_furos = sum(max(0, len(parte) - 1) for parte in aneis)
    if quantidade_furos:
        adicionar("aneis_internos", "O polígono contém furos. Confira os anéis internos; este cálculo trabalha com um único contorno externo.", detalhes=[quantidade_furos])
    try:
        erros = geometria.validateGeometry()
        if erros or not geometria.isGeosValid():
            detalhes = [erro.what() for erro in erros]
            adicionar("topologia_invalida", "A topologia é inválida. Confira cruzamentos, anéis e contatos do contorno antes do cálculo.", detalhes=detalhes)
    except (RuntimeError, ValueError) as erro:
        adicionar("validacao_topologica_indisponivel", "Não foi possível concluir a validação topológica desta geometria.", detalhes=[str(erro)])
    if origem_valida and calculo_valido and crs_origem != crs_calculo:
        try:
            resultado = geometria.transform(QgsCoordinateTransform(crs_origem, crs_calculo, QgsProject.instance()))
            if resultado != 0:
                raise ValueError("A operação de transformação não foi concluída.")
        except Exception as erro:
            adicionar("transformacao_src_falhou", "Não foi possível transformar uma cópia do contorno para o SRC de cálculo. Confira os sistemas de referência.", detalhes=[str(erro)])
            return achados
    if any(not math.isfinite(p.x()) or not math.isfinite(p.y()) for p in geometria.vertices()):
        adicionar("transformacao_nao_finita", "A transformação produziu coordenadas não finitas; confira o SRC e a localização.")
        return achados
    # Recolher os anéis da cópia transformada, sem tocar na camada original.
    aneis = geometria.asMultiPolygon() if geometria.isMultipart() else [geometria.asPolygon()]
    for parte in aneis:
        for anel in parte:
            if len(anel) < 4:
                adicionar("vertices_insuficientes", "O contorno precisa de pelo menos três vértices distintos e fechamento.")
                continue
            fechado = anel[0] == anel[-1]
            if not fechado:
                adicionar("anel_nao_fechado", "O primeiro e o último ponto do anel não coincidem. Confira o fechamento da geometria.")
            xy = [(p.x(), p.y()) for p in (anel[:-1] if fechado else anel)]
            repetidos, indices = [], {}
            for i, ponto in enumerate(xy):
                if ponto in indices:
                    repetidos.append([indices[ponto] + 1, i + 1])
                else:
                    indices[ponto] = i
            if repetidos:
                adicionar("vertices_coincidentes", "Há vértices repetidos na mesma posição. Confira os pares indicados; o ponto de fechamento do anel não é contado como duplicado.", detalhes=repetidos)
            comprimentos = [math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(xy, xy[1:] + xy[:1])]
            nulos = [i + 1 for i, distancia in enumerate(comprimentos) if distancia == 0]
            if nulos:
                adicionar("segmentos_nulos", "Há alinhamentos de comprimento zero entre vértices consecutivos.", detalhes=nulos)
            if not comprimentos or not all(math.isfinite(d) for d in comprimentos):
                adicionar("dimensoes_nao_finitas", "As dimensões da geometria excedem a capacidade numérica do cálculo.")
                continue
            try:
                perimetro = math.fsum(comprimentos)
            except OverflowError:
                adicionar("dimensoes_nao_finitas", "O perímetro excede a capacidade numérica do cálculo.")
                continue
            curtos = [i + 1 for i, d in enumerate(comprimentos) if d > 0 and perimetro > 0 and d / perimetro < 1e-8]
            if curtos:
                adicionar("segmentos_muito_curtos", "Há lados muito pequenos em relação ao contorno. Confira se são vértices necessários ou artefatos da edição.", False, curtos,
                    "Comprimento/perímetro menor que 1e-8; heurística de revisão, sem tolerância normativa.")
            bicos = []
            for i, (e, norte) in enumerate(xy):
                a, b = (xy[i - 1][0] - e, xy[i - 1][1] - norte), (xy[(i + 1) % len(xy)][0] - e, xy[(i + 1) % len(xy)][1] - norte)
                la, lb = math.hypot(*a), math.hypot(*b)
                if la and lb:
                    cosseno = a[0] / la * (b[0] / lb) + a[1] / la * (b[1] / lb)
                    angulo = math.degrees(math.acos(max(-1.0, min(1.0, cosseno))))
                    if angulo < 0.1:
                        bicos.append({"vertice": i + 1, "angulo_entre_lados_graus": angulo})
            if bicos:
                adicionar("bicos_estreitos", "Há bicos ou reentrâncias muito estreitos. Confira os vértices indicados antes de emitir as peças.", False, bicos,
                    "Ângulo entre lados menor que 0,1°; heurística geométrica de revisão, sem aprovação ou reprovação normativa.")
    if not math.isfinite(geometria.area()) or geometria.area() <= 0:
        adicionar("area_nula", "A geometria não possui área plana positiva para o cálculo.")
    return achados
