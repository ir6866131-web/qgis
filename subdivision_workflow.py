"""Prepara cadastro, identificadores e rastreabilidade das parcelas calculadas."""
import copy
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re
import uuid

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY,
    QgsRectangle, QgsSpatialIndex,
)


SCHEMA = "vertia/desmembramento/1"
CAMPO_METADADOS = "vertia_desmembramento"


def _fingerprint(geometria):
    return sha256(bytes(geometria.asWkb())).hexdigest()


def _json_estrito(valor):
    def recusar_constante(texto):
        raise ValueError(f"Valor não finito nos metadados do desmembramento: {texto}.")
    return json.loads(json.dumps(valor, ensure_ascii=False, allow_nan=False), parse_constant=recusar_constante)


def _tolerancia_linear(geometria):
    caixa = geometria.boundingBox()
    return max(1e-7, math.hypot(caixa.width(), caixa.height()) * 1e-10)


def _xy(vertice):
    return float(vertice["leste"]), float(vertice["norte"])


def _caixa_segmento(a, b, tolerancia):
    return QgsRectangle(min(a[0], b[0]) - tolerancia, min(a[1], b[1]) - tolerancia,
                        max(a[0], b[0]) + tolerancia, max(a[1], b[1]) + tolerancia)


def _ponto_no_segmento(ponto, a, b, tolerancia):
    dx, dy = b[0] - a[0], b[1] - a[1]
    quadrado = dx * dx + dy * dy
    if quadrado <= 0:
        return False
    t = ((ponto[0] - a[0]) * dx + (ponto[1] - a[1]) * dy) / quadrado
    margem = tolerancia / math.sqrt(quadrado)
    if t < -margem or t > 1 + margem:
        return False
    return math.hypot(ponto[0] - (a[0] + t * dx), ponto[1] - (a[1] + t * dy)) <= tolerancia


class _IndiceSegmentos:
    def __init__(self, segmentos):
        self.indice = QgsSpatialIndex()
        self.segmentos = {}
        for identificador, segmento in enumerate(segmentos, 1):
            a, b = segmento["a"], segmento["b"]
            feicao = QgsFeature()
            feicao.setId(identificador)
            feicao.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(*a), QgsPointXY(*b)]))
            self.indice.addFeature(feicao)
            self.segmentos[identificador] = segmento

    def candidatos(self, a, b, tolerancia):
        return [self.segmentos[i] for i in self.indice.intersects(_caixa_segmento(a, b, tolerancia))]


class _CatalogoVertices:
    """Um identificador por posição, compartilhado pelas peças da mesma operação."""
    def __init__(self, dados, tolerancia):
        self.tolerancia = tolerancia
        self.codigo = str(dados.get("codigo_credenciado") or "")
        self.indice = QgsSpatialIndex()
        self.exatos = {}
        self.pontos = {}
        self.ids = set()
        sequencias = [int(dados.get("sequencia_inicial", 1)) - 1]
        for vertice in dados["vertices"]:
            posicao = _xy(vertice)
            codigo = str(vertice["id"])
            tipo = str(vertice.get("tipo") or "")
            if not codigo.strip() or codigo in self.ids or posicao in self.exatos:
                raise ValueError("Os vértices do imóvel de origem têm códigos ou posições duplicados.")
            if tipo not in ("", "M", "P", "V") or not all(math.isfinite(v) for v in posicao):
                raise ValueError("O imóvel de origem tem um vértice com dados inválidos.")
            self._inserir(posicao, codigo, tipo, False)
            numero = re.search(r"(?:^|-)(\d+)$", codigo)
            if numero:
                sequencias.append(int(numero.group(1)))
        self.proxima_sequencia = max(sequencias) + 1

    def _inserir(self, posicao, codigo, tipo, novo):
        registro = {"xy": posicao, "id": codigo, "tipo": tipo, "novo": novo}
        identificador = len(self.pontos) + 1
        feicao = QgsFeature()
        feicao.setId(identificador)
        feicao.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*posicao)))
        self.indice.addFeature(feicao)
        self.pontos[identificador] = registro
        self.exatos[posicao] = registro
        self.ids.add(codigo)
        return registro

    def obter(self, posicao):
        if posicao in self.exatos:
            return self.exatos[posicao]
        x, y = posicao
        tol = self.tolerancia
        proximos = [self.pontos[i] for i in self.indice.intersects(QgsRectangle(x - tol, y - tol, x + tol, y + tol))
                    if math.hypot(self.pontos[i]["xy"][0] - x, self.pontos[i]["xy"][1] - y) <= tol]
        if len(proximos) > 1:
            raise ValueError("Há vértices distintos próximos demais para associar os códigos com segurança.")
        if proximos:
            self.exatos[posicao] = proximos[0]
            return proximos[0]
        while True:
            numero = self.proxima_sequencia
            self.proxima_sequencia += 1
            codigo = f"{self.codigo}-V-{numero}" if self.codigo else f"V-{numero:02d}"
            if codigo not in self.ids:
                return self._inserir(posicao, codigo, "V", True)


def _atribuir_limites(parcelas, dados_origem, nomes, tolerancia):
    originais = _IndiceSegmentos([
        {"a": _xy(s["inicio"]), "b": _xy(s["fim"]),
         "tipo_limite": str(s.get("tipo_limite") or ""), "confrontante": str(s.get("confrontante") or "")}
        for s in dados_origem["segmentos"]
    ])
    novos = _IndiceSegmentos([
        {"a": _xy(s["inicio"]), "b": _xy(s["fim"]), "parcela": i}
        for i, parcela in enumerate(parcelas) for s in parcela["dados"]["segmentos"]
    ])
    for indice, parcela in enumerate(parcelas):
        pendentes = []
        for segmento in parcela["dados"]["segmentos"]:
            a, b = _xy(segmento["inicio"]), _xy(segmento["fim"])
            coincidencias = [s for s in originais.candidatos(a, b, tolerancia)
                             if _ponto_no_segmento(a, s["a"], s["b"], tolerancia)
                             and _ponto_no_segmento(b, s["a"], s["b"], tolerancia)]
            if len(coincidencias) == 1:
                anterior = coincidencias[0]
                segmento["tipo_limite"] = anterior["tipo_limite"]
                segmento["confrontante"] = anterior["confrontante"]
                continue
            vizinhos = {s["parcela"] for s in novos.candidatos(a, b, tolerancia)
                        if s["parcela"] != indice
                        and _ponto_no_segmento(a, s["a"], s["b"], tolerancia)
                        and _ponto_no_segmento(b, s["a"], s["b"], tolerancia)}
            if not coincidencias and len(vizinhos) == 1:
                segmento["tipo_limite"] = "Divisa interna"
                segmento["confrontante"] = nomes[next(iter(vizinhos))]
            else:
                pendentes.append(segmento["inicio"]["id"])
        if pendentes:
            parcela["dados"]["avisos_tecnicos"].append(
                "Revisar limite e confrontante nos alinhamentos iniciados em: " + ", ".join(pendentes) + ".")


def preparar_parcelas(dados_origem, identificacao_origem, resultado_motor, nomes, indice_remanescente=None):
    """Prepara as peças sem adicionar camadas ao projeto nem gravar arquivos."""
    from .main_dialog import processar_poligonal
    from .subdivision import conferir_particao
    from .service_store import capturar_perimetro

    geometrias = [QgsGeometry(g) for g in resultado_motor["parcelas"]]
    nomes = [str(nome).strip() for nome in nomes]
    if len(nomes) != len(geometrias) or any(not nome for nome in nomes):
        raise ValueError("Informe um nome para cada parcela do desmembramento.")
    if len({nome.casefold() for nome in nomes}) != len(nomes):
        raise ValueError("Os nomes das parcelas precisam ser diferentes entre si.")
    if indice_remanescente is not None and (
            isinstance(indice_remanescente, bool) or not isinstance(indice_remanescente, int)
            or not 0 <= indice_remanescente < len(geometrias)):
        raise ValueError("O índice da área remanescente é inválido.")
    origem = QgsGeometry(dados_origem["geometria"])
    balanco = _json_estrito(conferir_particao(origem, geometrias))
    crs = dados_origem["crs"]
    tolerancia = _tolerancia_linear(origem)
    catalogo = _CatalogoVertices(dados_origem, tolerancia)
    metodo = str(resultado_motor.get("metodo") or "")
    parametros = _json_estrito(resultado_motor.get("parametros", {}))
    identificacao_base = _json_estrito(identificacao_origem)
    operacao_id = str(uuid.uuid4())
    operacao = {
        "schema": SCHEMA, "operacao_id": operacao_id,
        "gerado_em_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "origem_identificacao": identificacao_base,
        "geometria_origem_wkb_hex": bytes(origem.asWkb()).hex(),
        "fingerprint_origem": _fingerprint(origem), "crs_wkt": crs.toWkt(),
        "quantidade_parcelas": len(geometrias), "nomes": nomes,
        "indice_remanescente": indice_remanescente,
        "area_origem_m2": balanco["area_original_m2"], "metodo": metodo,
        "parametros": parametros, "balanco": balanco,
    }
    nome_origem = str(identificacao_base.get("imovel") or "Imóvel de origem")
    parcelas = []
    for indice, (nome, geometria) in enumerate(zip(nomes, geometrias)):
        feicao = QgsFeature()
        feicao.setGeometry(geometria)
        dados = processar_poligonal(feicao, crs, crs,
            codigo_credenciado=catalogo.codigo or None, tipo_vertice="V",
            sequencia_inicial=int(dados_origem.get("sequencia_inicial", 1)))
        novos_vertices = []
        for vertice in dados["vertices"]:
            registro = catalogo.obter(_xy(vertice))
            vertice["id"], vertice["tipo"] = registro["id"], registro["tipo"]
            if registro["novo"]:
                novos_vertices.append(vertice["id"])
        identificacao = copy.deepcopy(identificacao_base)
        identificacao["imovel"] = f"{nome_origem} — {nome}"
        identificacao["codigo_credenciado"] = catalogo.codigo
        matricula = str(identificacao.get("matricula") or "").strip()
        if matricula and not matricula.endswith("(origem)"):
            identificacao["matricula"] = matricula + " (origem)"
        papel = "remanescente" if indice == indice_remanescente else "parcela"
        metadados = {
            "schema": SCHEMA, "operacao_id": operacao_id, "indice": indice, "ordinal": indice + 1,
            "nome": nome, "papel": papel, "quantidade_parcelas": len(geometrias),
            "origem_identificacao": copy.deepcopy(identificacao_base),
            "area_origem_m2": balanco["area_original_m2"], "area_parcela_m2": dados["area_m2"],
            "metodo": metodo, "parametros": copy.deepcopy(parametros), "balanco": copy.deepcopy(balanco),
            "fingerprint_parcela": dados["fingerprint_geometria"], "crs_wkt": crs.toWkt(),
            "fingerprint_origem": operacao["fingerprint_origem"],
            "identificacao": copy.deepcopy(identificacao),
            "codigo_credenciado": catalogo.codigo,
            "sequencia_inicial": int(dados_origem.get("sequencia_inicial", 1)),
        }
        dados["desmembramento"] = copy.deepcopy(metadados)
        dados["identificadores_compartilhados"] = True
        dados["avisos_tecnicos"].append(
            "Parcela derivada de desmembramento geométrico; conferir identificação, limites e confrontantes antes de emitir as peças.")
        if novos_vertices:
            dados["avisos_tecnicos"].append(
                "Vértices novos de divisão classificados como V (virtual), sem precisão ou método de levantamento presumidos: "
                + ", ".join(novos_vertices) + ".")
        parcelas.append({"nome": nome, "papel": papel, "dados": dados,
                         "identificacao": identificacao, "metadados": metadados})
    _atribuir_limites(parcelas, dados_origem, nomes, tolerancia)
    for parcela in parcelas:
        dados = parcela["dados"]
        feicao = QgsFeature()
        feicao.setGeometry(QgsGeometry(dados["geometria"]))
        parcela["metadados"]["perimetro"] = capturar_perimetro(dados, feicao, crs)
        dados["desmembramento"] = copy.deepcopy(parcela["metadados"])
    return {"operacao": _json_estrito(operacao), "parcelas": parcelas}


def anexar_desmembramento_aos_dados(dados, camada, feicao):
    """Vincula o registro persistido somente à mesma geometria e ao mesmo SRC."""
    if camada.fields().indexFromName(CAMPO_METADADOS) < 0:
        return
    bruto = feicao[CAMPO_METADADOS]
    if bruto is None or not str(bruto).strip():
        return
    dados["identificadores_compartilhados"] = True
    dados.pop("desmembramento", None)
    try:
        def recusar_constante(valor):
            raise ValueError(f"Valor não finito: {valor}.")
        def numero_finito(valor):
            numero = float(valor)
            if not math.isfinite(numero):
                raise ValueError("Número não finito nos metadados.")
            return numero
        meta = json.loads(str(bruto), parse_constant=recusar_constante, parse_float=numero_finito)
        if not isinstance(meta, dict) or meta.get("schema") != SCHEMA:
            raise ValueError("Estrutura desconhecida.")
        if not isinstance(meta.get("operacao_id"), str) or not meta["operacao_id"]:
            raise ValueError("Operação sem identificador.")
        if not isinstance(meta.get("crs_wkt"), str) or not isinstance(meta.get("origem_identificacao"), dict):
            raise ValueError("Referência de origem inválida.")
        for campo in ("indice", "ordinal", "quantidade_parcelas"):
            if isinstance(meta.get(campo), bool) or not isinstance(meta.get(campo), int):
                raise ValueError("Identificação de parcela inválida.")
        if not 0 <= meta["indice"] < meta["quantidade_parcelas"] or meta["ordinal"] != meta["indice"] + 1:
            raise ValueError("Ordem de parcela inválida.")
        if meta.get("papel") not in ("parcela", "remanescente") or not isinstance(meta.get("nome"), str):
            raise ValueError("Parcela sem identificação válida.")
        if not isinstance(meta.get("balanco"), dict) or not isinstance(meta.get("parametros"), dict):
            raise ValueError("Memória de cálculo inválida.")
        if not re.fullmatch(r"[0-9a-f]{64}", str(meta.get("fingerprint_parcela", ""))):
            raise ValueError("Identificação de geometria inválida.")
        for campo in ("area_origem_m2", "area_parcela_m2"):
            valor = meta.get(campo)
            if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor) or valor <= 0:
                raise ValueError("Área inválida.")
        crs = QgsCoordinateReferenceSystem(meta["crs_wkt"])
        if (meta["fingerprint_parcela"] != dados.get("fingerprint_geometria")
                or not crs.isValid() or crs != dados["crs"]):
            dados["desmembramento_historico"] = copy.deepcopy(meta)
            dados["avisos_tecnicos"].append(
                "A geometria ou o SRC da parcela mudou; o desmembramento salvo é histórico e exige nova conferência do conjunto.")
        else:
            codigo = meta.get("codigo_credenciado", "")
            sequencia = meta.get("sequencia_inicial", 1)
            perimetro = meta.get("perimetro")
            if (not isinstance(codigo, str) or codigo and not re.fullmatch(r"[A-Z0-9]{4}", codigo)
                    or isinstance(sequencia, bool) or not isinstance(sequencia, int) or sequencia < 1
                    or not isinstance(perimetro, dict)
                    or perimetro.get("fingerprint_geometria") != meta["fingerprint_parcela"]):
                raise ValueError("Cadastro dos vértices inválido.")
            # Um GeoPackage aberto em outro projeto não possui o formulário
            # nem o estado do projeto antigo. Recuperar as opções originais
            # antes de aplicar o cadastro evita renumerar os pontos comuns.
            from .service_store import aplicar_perimetro
            dados["codigo_credenciado"] = codigo
            dados["sequencia_inicial"] = sequencia
            aplicar_perimetro(dados, perimetro, feicao, camada.crs())
            dados["desmembramento"] = copy.deepcopy(meta)
    except (KeyError, TypeError, ValueError, OverflowError):
        dados["avisos_tecnicos"].append(
            "Os metadados do desmembramento estão inválidos; confira o registro original antes de emitir as peças.")
