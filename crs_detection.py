"""Sugestão explícita de UTM pela localização, sem modificar dados ou projeto.

O centro é o centroide de uma cópia em longitude/latitude WGS 84. Longitudes
são tornadas contínuas no menor arco antes do centroide, evitando Greenwich
para imóveis que cruzam o antimeridiano. Isto não calcula um centro geodésico
elipsoidal nem atesta adequação/precisão cadastral de uma projeção.
"""
from functools import lru_cache
import math
import re

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsCoordinateTransformContext, QgsCsException, QgsGeometry,
    QgsProject, QgsUnitTypes,
)


# Identificadores de registros EPSG, não definições PROJ inventadas. O nome,
# datum, unidade e área de uso são sempre consultados na base instalada QGIS.
# As extensões 26S/23N/24N não seguem a sequência histórica 31965--31985.
_EPSG_SIRGAS_UTM = (*range(31965, 31986), 5396, 6210, 6211)
_EPSILON = 1e-9


@lru_cache(maxsize=1)
def _catalogo_sirgas():
    catalogo = {}
    for codigo in _EPSG_SIRGAS_UTM:
        crs = QgsCoordinateReferenceSystem(f"EPSG:{codigo}")
        nome = re.fullmatch(r"SIRGAS 2000 / UTM zone (\d{1,2})([NS])", crs.description())
        if (crs.isValid() and nome and crs.geographicCrsAuthId() == "EPSG:4674"
                and crs.mapUnits() == QgsUnitTypes.DistanceUnit.DistanceMeters):
            catalogo[(int(nome[1]), nome[2])] = crs.authid()
    return catalogo


def _contexto(valor):
    if valor is None:
        return QgsProject.instance().transformContext()
    if isinstance(valor, QgsProject):
        return valor.transformContext()
    if isinstance(valor, QgsCoordinateTransformContext):
        return QgsCoordinateTransformContext(valor)
    raise ValueError("Informe um projeto QGIS ou contexto de transformação válido.")


def _normalizar_longitude(valor, negativos_no_antimeridiano=False):
    longitude = (valor + 180.0) % 360.0 - 180.0
    if abs(abs(longitude) - 180.0) <= _EPSILON:
        return -180.0 if negativos_no_antimeridiano else 180.0
    return round(longitude, 12)


def _fuso(longitude, latitude):
    """Faixas UTM; fronteiras vão para leste, salvo +180 que pertence ao 60."""
    if longitude == 180.0:
        return 60, None
    if 56.0 <= latitude < 64.0 and 3.0 <= longitude < 12.0:
        return 32, "noruega"
    if 72.0 <= latitude <= 84.0 and 0.0 <= longitude < 42.0:
        for limite, fuso in ((9.0, 31), (21.0, 33), (33.0, 35), (42.0, 37)):
            if longitude < limite:
                return fuso, "svalbard"
    posicao = (longitude + 180.0) / 6.0
    if abs(posicao - round(posicao)) < 1e-11:
        posicao = round(posicao)
    return max(1, min(60, int(math.floor(posicao)) + 1)), None


def _dentro_area(crs, longitude, latitude):
    area = crs.bounds()  # QGIS informa o retângulo aproximado em WGS 84.
    if area.isEmpty():
        return False
    return (area.xMinimum() - _EPSILON <= longitude <= area.xMaximum() + _EPSILON
            and area.yMinimum() - _EPSILON <= latitude <= area.yMaximum() + _EPSILON)


def _centro_geografico(geometria, crs_origem, contexto):
    copia = QgsGeometry(geometria)
    destino = QgsCoordinateReferenceSystem("EPSG:4326")
    if crs_origem != destino:
        try:
            operacao = QgsCoordinateTransform(crs_origem, destino, contexto)
            if copia.transform(operacao) != 0:
                raise ValueError("A transformação geográfica não foi concluída pelo QGIS.")
        except QgsCsException as erro:
            raise ValueError("Não foi possível localizar a geometria a partir do SRC informado.") from erro
    pontos = [(p.x(), p.y()) for p in copia.vertices()]
    if (not pontos or any(not math.isfinite(x) or not math.isfinite(y)
                          or abs(x) > 180 + _EPSILON or abs(y) > 90 + _EPSILON for x, y in pontos)):
        raise ValueError("A transformação produziu longitude/latitude inválida; confira o SRC de origem.")
    pontos = [(min(180.0, max(-180.0, x)), min(90.0, max(-90.0, y))) for x, y in pontos]
    if any(y < -80 - _EPSILON or y > 84 + _EPSILON for _, y in pontos):
        raise ValueError("A geometria está fora do intervalo UTM de latitude −80° a 84°.")
    circulares = sorted({x % 360.0 for x, _ in pontos})
    indice = max(range(len(circulares)), key=lambda i:
        (circulares[(i + 1) % len(circulares)] + (360 if i == len(circulares) - 1 else 0)) - circulares[i])
    inicio = circulares[(indice + 1) % len(circulares)]

    def longitude_continua(ponto):
        resultado = ponto.clone()
        longitude = min(180.0, max(-180.0, ponto.x())) % 360.0
        if longitude < inicio - _EPSILON:
            longitude += 360
        resultado.setX(longitude)
        return resultado

    # QgsGeometry.transformVertices não está exposto nos bindings Python de
    # algumas versões suportadas. Materializar os vértices antes das mudanças
    # também evita invalidar o iterador e conserva Z/M e a estrutura dos anéis.
    for indice_vertice, ponto in enumerate(list(copia.vertices())):
        if not copia.moveVertex(longitude_continua(ponto), indice_vertice):
            raise ValueError("Não foi possível preparar as longitudes da geometria.")
    centro = copia.centroid()
    if centro.isNull() or centro.isEmpty():
        raise ValueError("Não foi possível obter um centro para a geometria informada.")
    ponto_centro = centro.asPoint()
    if not math.isfinite(ponto_centro.x()) or not math.isfinite(ponto_centro.y()):
        raise ValueError("O centro da geometria não possui coordenadas finitas.")
    longitude = _normalizar_longitude(ponto_centro.x(), all(x <= 0 for x, _ in pontos))
    latitude = round(min(84.0, max(-80.0, ponto_centro.y())), 12)
    # A comparação é feita nas coordenadas originais, antes do desenrolamento.
    antimeridiano = max(x for x, _ in pontos) - min(x for x, _ in pontos) > 180.0
    amplitude = copia.boundingBox().width()
    return longitude, latitude, pontos, antimeridiano, amplitude


def detectar_utm(geometria, crs_origem, contexto_transformacao=None):
    """Retorna uma sugestão de UTM e avisos, sem alterar entradas ou projeto.

    ``contexto_transformacao`` aceita QgsCoordinateTransformContext, QgsProject
    ou None (contexto do projeto atual). Uma origem válida é obrigatória; não
    se tenta adivinhar o referencial de coordenadas métricas.

    Retorno: ``crs`` (QgsCoordinateReferenceSystem), ``fuso`` (int),
    ``hemisferio`` (N/S), ``datum`` (nome), ``avisos`` e ``codigos_avisos``
    (listas), ``centro_geografico`` (longitude/latitude/crs),
    ``metodo_centro`` e ``fusos_amostrados``. SIRGAS 2000 é preferido somente
    quando o registro EPSG do fuso/hemisfério cobre o centro. A área de uso do
    catálogo é um retângulo aproximado, não uma delimitação política.
    """
    if (not isinstance(geometria, QgsGeometry) or geometria.isNull() or geometria.isEmpty()):
        raise ValueError("Informe uma geometria não vazia para sugerir o SRC UTM.")
    if not isinstance(crs_origem, QgsCoordinateReferenceSystem) or not crs_origem.isValid():
        raise ValueError("O SRC de origem precisa ser válido; coordenadas métricas não identificam o referencial.")
    if any(not math.isfinite(p.x()) or not math.isfinite(p.y()) for p in geometria.vertices()):
        raise ValueError("A geometria possui coordenadas não finitas.")
    longitude, latitude, pontos, antimeridiano, amplitude = _centro_geografico(
        geometria, crs_origem, _contexto(contexto_transformacao))
    fuso, excecao = _fuso(longitude, latitude)
    hemisferio = "N" if latitude >= 0 else "S"
    avisos, codigos = [], []

    def avisar(codigo, mensagem):
        codigos.append(codigo)
        avisos.append(mensagem)

    if antimeridiano:
        avisar("antimeridiano", "A geometria cruza o antimeridiano; o centro usa longitudes contínuas. Confira o fuso sugerido.")
    if amplitude > 180:
        avisar("geometria_ampla", "A geometria ocupa mais de 180° de longitude; uma única UTM pode ser inadequada e o centro exige conferência.")
    fusos = sorted({_fuso(round(x, 12), round(y, 12))[0] for x, y in pontos} | {fuso})
    if len(fusos) > 1:
        avisar("multiplos_fusos", "Há posições da geometria em fusos UTM diferentes; a sugestão corresponde apenas ao centro. Confira a projeção para toda a área.")
    if min(y for _, y in pontos) < -_EPSILON and max(y for _, y in pontos) > _EPSILON:
        avisar("cruza_equador", "A geometria atravessa o equador; o hemisfério sugerido é o do centro. Confira a convenção de coordenadas de toda a área.")
    if excecao:
        avisar("excecao_" + excecao, "O fuso considera a faixa UTM especial da " + ("Noruega." if excecao == "noruega" else "região de Svalbard."))
    identificador = _catalogo_sirgas().get((fuso, hemisferio))
    candidato = QgsCoordinateReferenceSystem(identificador) if identificador else QgsCoordinateReferenceSystem()
    if candidato.isValid() and _dentro_area(candidato, longitude, latitude):
        crs, datum = candidato, "SIRGAS 2000"
    else:
        crs = QgsCoordinateReferenceSystem(f"EPSG:{(32600 if hemisferio == 'N' else 32700) + fuso}")
        datum = "WGS 84"
        avisar("wgs84_por_area", "O registro SIRGAS 2000/UTM deste fuso e hemisfério não cobre o centro; foi sugerido WGS 84/UTM pela localização.")
    if not crs.isValid() or crs.mapUnits() != QgsUnitTypes.DistanceUnit.DistanceMeters:
        raise ValueError("O QGIS não encontrou um SRC UTM métrico válido para a localização.")
    if any(not _dentro_area(crs, x, y) for x, y in pontos):
        avisar("fora_area_uso", "Há posições fora da área de uso aproximada do SRC sugerido no catálogo EPSG; confira os limites e a projeção de toda a geometria.")
    referencia_origem = crs_origem.geographicCrsAuthId()
    if referencia_origem and referencia_origem != crs.geographicCrsAuthId():
        avisar("datum_sugerido_diferente", "O datum sugerido difere do referencial geográfico da origem; confira a operação de transformação do projeto antes de calcular medidas.")
    elif not referencia_origem:
        avisar("src_origem_personalizado", "O SRC de origem é personalizado; confira seu datum e a operação de transformação para o SRC sugerido.")
    return {"crs": crs, "fuso": fuso, "hemisferio": hemisferio, "datum": datum,
        "avisos": avisos, "codigos_avisos": codigos,
        "centro_geografico": {"longitude": longitude, "latitude": latitude, "crs": "EPSG:4326"},
        "metodo_centro": "centroide_geografico_longitude_continua", "fusos_amostrados": fusos}
