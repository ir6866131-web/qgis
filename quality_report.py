"""Relatório de conferência e rastreabilidade, sem dependências do QGIS."""
import configparser
import copy
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from html import escape
from pathlib import Path


def _numero_finito(valor):
    if isinstance(valor, bool):
        return None
    try:
        numero = float(valor)
        return numero if math.isfinite(numero) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _json_diagnostico(valor):
    """O diagnóstico de NaN/Inf continua sendo JSON estrito, sem mudar a entrada."""
    if isinstance(valor, float) and not math.isfinite(valor):
        return str(valor)
    if isinstance(valor, dict):
        return {str(k): _json_diagnostico(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_json_diagnostico(v) for v in valor]
    if valor is None or isinstance(valor, (str, int, float, bool)):
        return valor
    return str(valor)


def _angulo_documentado(texto):
    """Leitura independente do DMS documental; devolve graus e sufixo."""
    if not isinstance(texto, str):
        return None
    texto = texto.strip()
    if texto in ("N", "E", "S", "W"):
        return 0.0 if texto in ("N", "S") else 90.0, texto
    resultado = re.fullmatch(r"(\d+)°(\d{1,2})['′](\d{1,2}(?:\.\d+)?)[\"″]\s*([NSEW]{0,2})", texto)
    if not resultado:
        return None
    graus, minutos, segundos = map(float, resultado.groups()[:3])
    if minutos >= 60 or segundos >= 60:
        return None
    return graus + minutos / 60 + segundos / 3600, resultado.group(4)


def validar_calculos(dados):
    """Confere aritmética planimétrica por métodos independentes, sem PyQGIS.

    Não estima precisão de campo nem aplica tolerâncias de norma. Ausência de
    um valor necessário é explicitada; um resultado não é inventado para ele.
    As verificações opcionais de procedência não tornam um cálculo incompleto.
    """
    verificacoes = []
    dados = dados if isinstance(dados, dict) else {}
    vertices = dados.get("vertices") if isinstance(dados.get("vertices"), list) else []
    segmentos = dados.get("segmentos") if isinstance(dados.get("segmentos"), list) else []
    xy = [(_numero_finito(v.get("leste")), _numero_finito(v.get("norte")))
          if isinstance(v, dict) else (None, None) for v in vertices]
    coordenadas = [c for ponto in xy for c in ponto if c is not None]
    # A resolução dos números armazenados pode piorar em origens muito grandes.
    tolerancia_coord = max(1e-6, 32 * max((abs(c) * sys.float_info.epsilon for c in coordenadas), default=0.0))
    tolerancias = {
        "coordenadas_m": tolerancia_coord, "distancias_m": tolerancia_coord,
        "area_m2": 1e-5, "relativa": 1e-10, "angulos_graus": 1e-7,
        "arredondamento_dms_segundos": 0.500001,
        "criterio": "Tolerâncias computacionais para ponto flutuante e arredondamento documental; não são critérios de campo ou norma.",
    }

    def registrar(codigo, descricao, status, observado=None, esperado=None, unidade="",
                  criterio="", diferenca=None, tolerancia=None, obrigatorio=True):
        verificacoes.append(_json_diagnostico(dict(
            codigo=codigo, descricao=descricao, status=status, observado=observado,
            esperado=esperado, unidade=unidade, criterio=criterio, diferenca=diferenca,
            tolerancia=tolerancia, obrigatorio=obrigatorio)))

    def comparar(codigo, descricao, observado, esperado, absoluto, unidade="", circular=False, obrigatorio=True):
        numero = _numero_finito(observado)
        if observado is None or esperado is None:
            registrar(codigo, descricao, "nao_avaliavel", observado, esperado, unidade,
                      "Valor necessário ausente ou geometria sem condições de recomputação.", obrigatorio=obrigatorio)
            return
        if numero is None or _numero_finito(esperado) is None:
            registrar(codigo, descricao, "fail", observado, esperado, unidade,
                      "Valores numéricos devem ser finitos.", obrigatorio=obrigatorio)
            return
        diferenca = abs((numero - esperado + 180) % 360 - 180) if circular else abs(numero - esperado)
        limite = absoluto if circular else max(absoluto, tolerancias["relativa"] * max(abs(numero), abs(esperado)))
        registrar(codigo, descricao, "pass" if diferenca <= limite else "fail", observado, esperado, unidade,
                  "Diferença circular mínima." if circular else "Diferença absoluta ≤ máximo da tolerância absoluta e relativa.",
                  diferenca, limite, obrigatorio)

    n = len(vertices)
    registrar("quantidade_vertices", "Quantidade mínima de vértices", "pass" if n >= 3 else "fail", n, "pelo menos 3")
    registrar("quantidade_segmentos", "Um alinhamento para cada vértice", "pass" if len(segmentos) == n and n >= 3 else "fail", len(segmentos), n)
    finitos = n >= 3 and all(e is not None and norte is not None for e, norte in xy)
    registrar("coordenadas_finitas", "Coordenadas planas finitas", "pass" if finitos else "fail",
              [[v.get("leste"), v.get("norte")] if isinstance(v, dict) else v for v in vertices],
              "E e N finitos em todos os vértices", "m")
    ids = [v.get("id") if isinstance(v, dict) else None for v in vertices]
    ids_validos = all(isinstance(v, str) and v.strip() for v in ids) and len(set(str(v) for v in ids)) == n
    registrar("identificadores_vertices", "Identificadores preenchidos e únicos", "pass" if ids_validos and n >= 3 else "fail", ids, "códigos únicos")
    registrar("vertices_distintos", "Vértices com posições distintas", "pass" if finitos and len(set(xy)) == n else "fail",
              len(set(xy)) if finitos else None, n, criterio="Igualdade exata das coordenadas armazenadas; não é tolerância de levantamento.")
    geograficas = [(i + 1, v.get("latitude"), v.get("longitude")) for i, v in enumerate(vertices)
                   if isinstance(v, dict) and ("latitude" in v or "longitude" in v)]
    if geograficas:
        validas = all(_numero_finito(lat) is not None and -90 <= float(lat) <= 90
                      and _numero_finito(lon) is not None and -180 <= float(lon) <= 180
                      for _, lat, lon in geograficas)
        registrar("coordenadas_geograficas", "Domínio das coordenadas geográficas informadas", "pass" if validas else "fail",
                  geograficas, "latitude entre -90 e 90; longitude entre -180 e 180", "graus",
                  "Confere finitude e domínio; não verifica a transformação entre datums.", obrigatorio=False)
    area = perimetro = area_assinada = None
    comprimentos, azimutes, angulos = [], [], []
    if finitos:
        try:
            e0, n0 = xy[0]
            locais = [(e - e0, norte - n0) for e, norte in xy]
            area_assinada = math.fsum(a[0] * b[1] - b[0] * a[1]
                for a, b in zip(locais, locais[1:] + locais[:1])) / 2
            area = abs(area_assinada)
            for i, (e, norte) in enumerate(xy):
                de, dn = xy[(i + 1) % n][0] - e, xy[(i + 1) % n][1] - norte
                comprimento = math.hypot(de, dn)
                comprimentos.append(comprimento)
                # Referência pelo eixo leste, diferente da expressão de produção.
                azimutes.append((90 - math.degrees(math.atan2(dn, de))) % 360 if comprimento else None)
                a = (xy[i - 1][0] - e, xy[i - 1][1] - norte)
                b = (de, dn)
                la, lb = math.hypot(*a), comprimento
                if la and lb and area_assinada:
                    a, b = (a[0] / la, a[1] / la), (b[0] / lb, b[1] / lb)
                    orientacao = 1 if area_assinada > 0 else -1
                    angulos.append((-orientacao * math.degrees(math.atan2(
                        a[0] * b[1] - a[1] * b[0], a[0] * b[0] + a[1] * b[1]))) % 360)
                else:
                    angulos.append(None)
            perimetro = math.fsum(comprimentos)
            if not all(math.isfinite(v) for v in (area, perimetro)):
                raise ArithmeticError("Área ou perímetro fora da capacidade numérica.")
        except (ArithmeticError, ValueError, OverflowError):
            area = perimetro = area_assinada = None
            comprimentos, azimutes, angulos = [], [], []
            registrar("capacidade_numerica", "Capacidade numérica da recomputação", "fail", criterio="As operações devem produzir valores finitos.")
    registrar("area_positiva", "Área geométrica positiva", "pass" if area is not None and area > 0 else "fail" if area is not None else "nao_avaliavel", area, "maior que zero", "m²")
    comparar("area_m2", "Área pela fórmula de Gauss em origem local e math.fsum", dados.get("area_m2"), area, 1e-5, "m²")
    comparar("area_ha", "Conversão independente de m² para hectares", dados.get("area_ha"), area / 10000 if area is not None else None, 1e-9, "ha")
    comparar("perimetro_m", "Perímetro pela soma das distâncias entre coordenadas", dados.get("perimetro_m"), perimetro, tolerancia_coord, "m")
    deltas_e, deltas_n = [], []
    for i, segmento in enumerate(segmentos):
        if not isinstance(segmento, dict) or i >= n:
            registrar(f"segmento_{i + 1}_estrutura", f"Estrutura do alinhamento {i + 1}", "fail", segmento, "alinhamento correspondente ao vértice")
            continue
        inicio, fim = segmento.get("inicio"), segmento.get("fim")
        registros = isinstance(inicio, dict) and isinstance(fim, dict)
        id_inicio, id_fim = (inicio.get("id"), fim.get("id")) if registros else (None, None)
        esperado_ids = [ids[i], ids[(i + 1) % n]]
        registrar(f"segmento_{i + 1}_sequencia", f"Conectividade do alinhamento {i + 1}",
                  "pass" if registros and [id_inicio, id_fim] == esperado_ids else "fail",
                  [id_inicio, id_fim], esperado_ids, criterio="A ordem dos alinhamentos deve seguir a lista de vértices e retornar ao primeiro.")
        pontos_segmento = [(_numero_finito(v.get("leste")), _numero_finito(v.get("norte")))
                           for v in (inicio, fim)] if registros else []
        if finitos and pontos_segmento and all(None not in p for p in pontos_segmento):
            diferenca = max(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(pontos_segmento, (xy[i], xy[(i + 1) % n])))
            registrar(f"segmento_{i + 1}_coordenadas", f"Coordenadas do alinhamento {i + 1}",
                      "pass" if diferenca <= tolerancia_coord else "fail", pontos_segmento,
                      [xy[i], xy[(i + 1) % n]], "m", "Correspondência com os vértices canônicos.", diferenca, tolerancia_coord)
            deltas_e.append(pontos_segmento[1][0] - pontos_segmento[0][0])
            deltas_n.append(pontos_segmento[1][1] - pontos_segmento[0][1])
        else:
            invalidas = registros and all(k in v for v in (inicio, fim) for k in ("leste", "norte"))
            registrar(f"segmento_{i + 1}_coordenadas", f"Coordenadas do alinhamento {i + 1}", "fail" if invalidas else "nao_avaliavel", pontos_segmento,
                      criterio="Extremos precisam conter E e N finitos.")
        distancia = comprimentos[i] if i < len(comprimentos) else None
        azimute = azimutes[i] if i < len(azimutes) else None
        angulo = angulos[i] if i < len(angulos) else None
        comparar(f"segmento_{i + 1}_distancia", f"Distância do alinhamento {i + 1}", segmento.get("distancia_m"), distancia, tolerancia_coord, "m")
        for campo, nome, esperado, sufixo in (("azimute_graus", "Azimute", azimute, "azimute"),
                                            ("angulo_interno_graus", "Ângulo interno", angulo, "angulo")):
            valor = _numero_finito(segmento.get(campo))
            if valor is not None and not (0 <= valor < 360 if sufixo == "azimute" else 0 < valor < 360):
                registrar(f"segmento_{i + 1}_{sufixo}", f"{nome} do alinhamento {i + 1}", "fail",
                          segmento.get(campo), esperado, "graus", "Azimutes: [0, 360); ângulos internos: (0, 360).")
            else:
                comparar(f"segmento_{i + 1}_{sufixo}", f"{nome} do alinhamento {i + 1}", segmento.get(campo), esperado, 1e-7, "graus", True)
        for campo, esperado, rumo in (("azimute_dms", azimute, False), ("rumo_dms", azimute, True), ("angulo_interno_dms", angulo, False)):
            observado = segmento.get(campo)
            lido = _angulo_documentado(observado)
            valor = None
            valido = lido is not None
            if valido:
                valor, sufixo = lido
                if rumo:
                    valido = 0 <= valor <= 90 and sufixo in ("N", "E", "S", "W", "NE", "SE", "SW", "NW")
                    if valido:
                        valor = {"NE": valor, "SE": 180 - valor, "SW": 180 + valor, "NW": 360 - valor,
                                 "N": 0 if valor == 0 else None, "E": 90 if valor == 90 else None,
                                 "S": 180 if valor == 0 else None, "W": 270 if valor == 90 else None}[sufixo]
                        valido = valor is not None
                else:
                    valido = not sufixo and 0 <= valor < 360
            codigo = f"segmento_{i + 1}_{campo}"
            if observado is None or esperado is None:
                registrar(codigo, f"Representação {campo} do alinhamento {i + 1}", "nao_avaliavel", observado, esperado)
            elif not valido:
                registrar(codigo, f"Representação {campo} do alinhamento {i + 1}", "fail", observado, esperado,
                          criterio="DMS e quadrante precisam ser válidos.")
            else:
                comparar(codigo, f"Representação {campo} do alinhamento {i + 1}", valor, esperado,
                         tolerancias["arredondamento_dms_segundos"] / 3600, "graus", True)
                verificacoes[-1]["texto_observado"] = observado
    if len(deltas_e) == n and len(segmentos) == n and n >= 3:
        try:
            residuo = math.hypot(math.fsum(deltas_e), math.fsum(deltas_n))
            comparar("fechamento_geometrico", "Fechamento das projeções dos alinhamentos", residuo, 0, n * tolerancia_coord, "m")
        except (ArithmeticError, ValueError, OverflowError):
            registrar("fechamento_geometrico", "Fechamento das projeções dos alinhamentos", "fail",
                      criterio="As projeções excederam a capacidade numérica; não é possível comprovar fechamento.")
    else:
        registrar("fechamento_geometrico", "Fechamento das projeções dos alinhamentos", "nao_avaliavel",
                  criterio="Todos os alinhamentos precisam de extremos finitos; fechamento da figura não comprova precisão de campo.")
    soma = math.fsum(angulos) if angulos and all(v is not None for v in angulos) else None
    comparar("soma_angulos_geometricos", "Soma dos ângulos internos recomputados", soma,
             (n - 2) * 180 if n >= 3 else None, n * 1e-7, "graus")
    for campo, codigo, descricao, esperado, absoluto, unidade in (
            ("distancia_m", "soma_distancias_registradas", "Soma das distâncias registradas", perimetro, n * tolerancia_coord, "m"),
            ("angulo_interno_graus", "soma_angulos_registrados", "Soma dos ângulos internos registrados", (n - 2) * 180 if n >= 3 else None, n * 1e-7, "graus")):
        valores = [_numero_finito(s.get(campo)) if isinstance(s, dict) else None for s in segmentos]
        try:
            observado = math.fsum(valores) if len(valores) == n and valores and all(v is not None for v in valores) else None
        except OverflowError:
            observado = "soma fora da capacidade numérica"
        comparar(codigo, descricao, observado, esperado, absoluto, unidade)
    controle = dados.get("controle_geometrico") or {}
    if isinstance(controle, dict):
        for campo, esperado, limite in (("numero_vertices", n, 0), ("soma_angulos_internos_graus", soma, n * 1e-7),
                ("soma_teorica_angulos_graus", (n - 2) * 180 if n >= 3 else None, n * 1e-7),
                ("residuo_angular_geometrico_segundos", (soma - (n - 2) * 180) * 3600 if soma is not None else None, n * 1e-7 * 3600)):
            comparar("controle_" + campo, "Controle registrado: " + campo, controle.get(campo), esperado, limite, obrigatorio=False)
    camada_id, feicao_id = dados.get("camada_origem_id"), dados.get("feicao_origem_id")
    if camada_id is None and feicao_id is None:
        registrar("identificacao_origem", "Identificação da camada e feição de origem", "nao_avaliavel",
                  criterio="Não consulta a camada em tempo real; valida somente os identificadores registrados.", obrigatorio=False)
    else:
        valido = isinstance(camada_id, str) and bool(camada_id.strip()) and isinstance(feicao_id, int) and not isinstance(feicao_id, bool)
        registrar("identificacao_origem", "Identificação da camada e feição de origem", "pass" if valido else "fail",
                  [camada_id, feicao_id], "camada não vazia e identificador inteiro de feição", obrigatorio=False)
    geometria = dados.get("geometria")
    fingerprint = dados.get("fingerprint_geometria")
    if fingerprint and geometria is not None and hasattr(geometria, "asWkb"):
        calculado = hashlib.sha256(bytes(geometria.asWkb())).hexdigest()
        registrar("identificacao_geometria", "Identificação SHA256 da geometria registrada", "pass" if fingerprint == calculado else "fail",
                  fingerprint, calculado, criterio="SHA256 do WKB fornecido; não certifica a origem do levantamento.", obrigatorio=False)
    else:
        registrar("identificacao_geometria", "Identificação SHA256 da geometria registrada", "nao_avaliavel",
                  fingerprint, criterio="Objeto geométrico e SHA256 necessários para conferir o vínculo.", obrigatorio=False)
    wkt = dados.get("geometria_wkt")
    if wkt and finitos:
        correspondencia = re.fullmatch(r"\s*POLYGON\s*(?:ZM|Z|M)?\s*\(\s*\(([^()]*)\)\s*\)\s*", str(wkt), re.I)
        pontos_wkt = []
        if correspondencia:
            for ponto in correspondencia.group(1).split(","):
                campos = ponto.split()
                if len(campos) < 2 or any(_numero_finito(v) is None for v in campos):
                    pontos_wkt = []
                    break
                pontos_wkt.append(tuple(float(v) for v in campos[:2]))
        distancia_xy = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])
        fechamento_wkt = len(pontos_wkt) == n + 1 and distancia_xy(pontos_wkt[0], pontos_wkt[-1]) <= tolerancia_coord
        anel_wkt = pontos_wkt[:-1] if fechamento_wkt else []
        candidatos = [i for i, ponto in enumerate(anel_wkt) if distancia_xy(ponto, xy[0]) <= tolerancia_coord]
        coerente = any(all(distancia_xy(xy[j], anel_wkt[(i + sinal * j) % n]) <= tolerancia_coord
                            for j in range(n)) for i in candidatos for sinal in (1, -1))
        registrar("coerencia_geometria_vertices", "Correspondência dos vértices com o WKT da geometria", "pass" if coerente else "fail",
                  xy, pontos_wkt, "m", "Mesmo anel fechado, admitindo início e sentido documental diferentes.", tolerancia=tolerancia_coord, obrigatorio=False)
    else:
        registrar("coerencia_geometria_vertices", "Correspondência dos vértices com o WKT da geometria", "nao_avaliavel",
                  criterio="Necessários WKT de polígono simples e coordenadas finitas.", obrigatorio=False)
    resumo = {status: sum(v["status"] == status for v in verificacoes) for status in ("pass", "fail", "nao_avaliavel")}
    status = "fail" if resumo["fail"] else ("nao_avaliavel" if any(v["obrigatorio"] and v["status"] == "nao_avaliavel" for v in verificacoes) else "pass")
    return {"schema": "pyqgis_agrimensura/validacao_calculos/1", "status": status,
            "escopo": "Consistência matemática planimétrica e documental dos dados fornecidos.",
            "limites": "Não avalia precisão posicional, observações de campo, conformidade normativa ou certificação SIGEF.",
            "tolerancias_computacionais": tolerancias, "resumo": resumo, "verificacoes": verificacoes}


def versao_plugin():
    config = configparser.ConfigParser(interpolation=None)
    config.read(Path(__file__).with_name("metadata.txt"), encoding="utf-8")
    return config.get("general", "version", fallback="desconhecida")


def montar_relatorio_tecnico(dados, identificacao):
    """Cria snapshot JSON; pendências documentais não são aprovação normativa.

    O fechamento da geometria é separado dos resíduos observados em campo.
    Nunca deriva precisão posicional a partir do fechamento de uma figura.
    """
    if not dados or not dados.get("vertices") or not dados.get("segmentos"):
        raise ValueError("Calcule uma poligonal antes de gerar o relatório técnico.")
    pendencias = []

    def pendencia(codigo, descricao, nivel="conferencia"):
        pendencias.append({"codigo": codigo, "nivel": nivel, "descricao": descricao})

    validacao = validar_calculos(dados)
    if validacao["status"] == "fail":
        pendencia("divergencias_calculos", f"Há {validacao['resumo']['fail']} divergência(s) na validação matemática; confira os critérios e valores do relatório.", "atencao")
    elif validacao["status"] == "nao_avaliavel":
        pendencia("validacao_calculos_incompleta", "Uma ou mais verificações matemáticas não puderam ser avaliadas por falta de dados.")
    obrigatorios = {
        "imovel": "imóvel", "proprietario": "proprietário", "matricula": "matrícula/cadastro",
        "municipio": "município/UF", "responsavel": "responsável técnico", "crea": "registro profissional",
        "art_rrt": "ART/RRT", "fontes": "origem dos dados", "data_referencia": "data do levantamento",
    }
    faltantes = [rotulo for chave, rotulo in obrigatorios.items() if not str(identificacao.get(chave) or "").strip()]
    if faltantes:
        pendencia("identificacao_incompleta", "Preencher para conferência: " + ", ".join(faltantes) + ".")
    sem_limite = [s["inicio"]["id"] for s in dados["segmentos"] if not str(s.get("tipo_limite") or "").strip()]
    sem_confrontante = [s["inicio"]["id"] for s in dados["segmentos"] if not str(s.get("confrontante") or "").strip()]
    if sem_limite:
        pendencia("limites_incompletos", "Tipo de limite ausente nos alinhamentos iniciados em: " + ", ".join(sem_limite) + ".")
    if sem_confrontante:
        pendencia("confrontantes_incompletos", "Confrontante ausente nos alinhamentos iniciados em: " + ", ".join(sem_confrontante) + ".")
    pendencia("precisao_posicional_nao_avaliada", "Precisões posicionais e métodos por vértice precisam de avaliação própria; não são obtidos do fechamento da geometria.")
    for aviso in dados.get("avisos_tecnicos", []):
        pendencia("aviso_calculo", str(aviso), "atencao")
    fechamento = dados.get("fechamento_caderneta")
    if fechamento:
        avaliacao = fechamento.get("avaliacao_tolerancia", {})
        if avaliacao.get("aprovado") is False or any(
            avaliacao.get(chave) is False for chave in ("angular_dentro_tolerancia", "linear_dentro_tolerancia")
        ):
            pendencia("fechamento_fora_tolerancia", "Os resíduos observados excedem um ou mais critérios de fechamento informados.", "atencao")
        elif avaliacao.get("angular_dentro_tolerancia") is None or avaliacao.get("linear_dentro_tolerancia") is None:
            pendencia("tolerancias_incompletas", "Informe critérios angular e linear e sua referência para avaliar o fechamento observado.")
        if not fechamento.get("referencia_tolerancia"):
            pendencia("referencia_tolerancia_ausente", "Registrar a norma, especificação ou critério que fundamenta as tolerâncias.")
    else:
        pendencia("sem_caderneta_vinculada", "Não há observações de campo vinculadas à geometria atual; soma dos ângulos geométricos não comprova precisão do levantamento.")
    vertices = copy.deepcopy(dados["vertices"])
    segmentos = copy.deepcopy(dados["segmentos"])
    return {
        "schema": "pyqgis_agrimensura/relatorio_tecnico/1",
        "plugin": {"nome": "VÉRTIA — Agrimensura", "identificador": "pyqgis_agrimensura", "versao": versao_plugin()},
        "gerado_em_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "finalidade": "Conferência e rastreabilidade; não constitui certificação ou aprovação normativa.",
        "identificacao": copy.deepcopy(identificacao),
        "referencia_cartografica": {
            "src_calculo": dados.get("crs_authid", ""), "descricao": dados.get("crs_descricao", ""),
            "definicao_wkt": dados.get("crs_wkt", ""), "src_origem": dados.get("crs_origem_authid", ""),
            "src_geografico_coordenadas": dados.get("crs_geografico_authid", "EPSG:4674"),
        },
        "metodo_calculo": dados.get("metodo_calculo", "planar_no_src_projetado"),
        "descricao_metodo": dados.get("descricao_metodo_calculo", "Medidas planas no SRC projetado selecionado."),
        "medidas": {"area_m2": dados["area_m2"], "area_ha": dados["area_ha"], "perimetro_m": dados["perimetro_m"]},
        "origem": {"camada_id": dados.get("camada_origem_id"), "feicao_id": dados.get("feicao_origem_id")},
        "geometria": {"sha256_wkb": dados.get("fingerprint_geometria", ""), "wkt": dados.get("geometria_wkt", "")},
        "controle_geometrico": {
            **copy.deepcopy(dados.get("controle_geometrico", {})),
            "observacao": "Controle matemático da figura; não equivale a resíduos de observações de campo.",
        },
        "validacao_calculos": validacao,
        "diagnostico_geometrico": copy.deepcopy(dados.get("diagnostico_geometrico", dados.get("diagnosticos_geometria", []))),
        "vertices": vertices, "segmentos": segmentos,
        "fechamento_observado_caderneta": copy.deepcopy(fechamento),
        "calculo_caderneta": copy.deepcopy(dados.get("calculo_caderneta")),
        "historico_caderneta": copy.deepcopy(dados.get("calculo_caderneta_historico") or dados.get("fechamento_caderneta_historico")),
        "desmembramento": copy.deepcopy(dados.get("desmembramento")),
        "historico_desmembramento": copy.deepcopy(dados.get("desmembramento_historico")),
        "pendencias": pendencias,
        "status": "pendencias_para_conferencia" if pendencias else "pronto_para_conferencia",
    }


def _rotulo_validacao(status):
    if status == "pass":
        return "Consistente"
    if status == "fail":
        return "Divergente"
    if status == "nao_avaliavel":
        return "Sem dados para avaliar"
    return str(status)


def formatar_relatorio_tecnico(relatorio):
    medidas = relatorio["medidas"]
    linhas = [
        "RELATÓRIO TÉCNICO DE CONFERÊNCIA", "", relatorio["finalidade"],
        f"Método: {relatorio['descricao_metodo']}",
        f"SRC: {relatorio['referencia_cartografica']['src_calculo']}",
        f"Área: {medidas['area_m2']:.4f} m²; perímetro: {medidas['perimetro_m']:.4f} m",
        f"Vértices: {len(relatorio['vertices'])}", "", "PENDÊNCIAS E CONFERÊNCIAS",
    ]
    linhas.extend(f"- {item['descricao']}" for item in relatorio["pendencias"])
    validacao = relatorio.get("validacao_calculos")
    if validacao:
        linhas.extend(["", "VALIDAÇÃO INDEPENDENTE DOS CÁLCULOS", validacao["escopo"], validacao["limites"],
                       validacao["tolerancias_computacionais"]["criterio"],
                       "Tolerâncias: " + json.dumps(validacao["tolerancias_computacionais"], ensure_ascii=False)])
        for item in validacao["verificacoes"]:
            linhas.extend([f"[{_rotulo_validacao(item['status']).upper()}] {item['descricao']} ({item['codigo']})",
                f"  Observado: {json.dumps(item['observado'], ensure_ascii=False)}; esperado: {json.dumps(item['esperado'], ensure_ascii=False)} {item['unidade']}",
                f"  Diferença: {item['diferenca']}; tolerância computacional: {item['tolerancia']}. {item['criterio']}"])
    for item in relatorio.get("diagnostico_geometrico", []):
        linhas.append(f"Geometria [{item.get('nivel', 'conferencia')}]: {item.get('descricao', '')}")
    return "\n".join(linhas)


def exportar_relatorio_json(relatorio, caminho):
    """Escreve JSON estrito sem truncar arquivo existente em caso de erro."""
    conteudo = json.dumps(relatorio, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    destino = Path(caminho)
    temporario = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destino.parent, prefix=".agrimensura_", suffix=".tmp", delete=False) as arquivo:
            temporario = Path(arquivo.name)
            arquivo.write(conteudo)
        os.replace(temporario, destino)
    finally:
        if temporario is not None and temporario.exists():
            temporario.unlink()
    return str(destino)


def exportar_relatorio_html(relatorio, caminho):
    """Relatório local autossuficiente, sem scripts, conteúdo externo ou HTML do usuário."""
    def texto(valor):
        if isinstance(valor, (dict, list)):
            valor = json.dumps(_json_diagnostico(valor), ensure_ascii=False)
        return escape(str(valor if valor is not None else "—"), quote=True)

    validacao = relatorio.get("validacao_calculos", {})
    linhas = []
    for item in validacao.get("verificacoes", []):
        valores = (item["descricao"], _rotulo_validacao(item["status"]), item["observado"], item["esperado"],
                   item["diferenca"], item["tolerancia"], item["unidade"], item["criterio"])
        linhas.append("<tr>" + "".join("<td>" + texto(v) + "</td>" for v in valores) + "</tr>")
    rotulos = {"imovel": "Imóvel", "proprietario": "Proprietário / cliente", "cpf": "CPF / CNPJ",
        "matricula": "Matrícula / cadastro", "municipio": "Município / UF", "cartorio": "Cartório (CNS)",
        "codigo_sncr": "Código INCRA / SNCR", "responsavel": "Responsável técnico", "crea": "Registro profissional",
        "formacao": "Formação", "art_rrt": "ART / RRT", "codigo_credenciado": "Credenciado INCRA",
        "fontes": "Fontes dos dados", "data_referencia": "Data de referência", "telefone": "Telefone",
        "email": "E-mail", "endereco": "Endereço do cliente"}
    identificacao = "".join(f"<dt>{texto(rotulos.get(k, k))}</dt><dd>{texto(v)}</dd>"
        for k, v in relatorio.get("identificacao", {}).items() if v)
    referencia = relatorio.get("referencia_cartografica", {})
    medidas = relatorio.get("medidas", {})
    resumo = validacao.get("resumo", {})
    pendencias = "".join("<li>" + texto(p.get("descricao", "")) + "</li>" for p in relatorio.get("pendencias", []))
    diagnosticos = "".join("<li>" + texto(p.get("descricao", "")) + "</li>" for p in relatorio.get("diagnostico_geometrico", []))
    conteudo = ("<!doctype html><html lang=\"pt-BR\"><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<title>VÉRTIA — Conferência técnica</title><style>"
        "body{font:15px Arial,sans-serif;color:#283c32;margin:2rem;line-height:1.45}"
        "h1,h2{color:#344d42}dt{font-weight:bold}dd{margin-bottom:.4rem;white-space:pre-wrap}"
        "table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:.6rem;border:1px solid #d6dfd7;text-align:left;vertical-align:top;overflow-wrap:anywhere}"
        "th{background:#344d42;color:white}tr:nth-child(even){background:#f4f7f3}"
        "@media print{body{margin:8mm;font-size:10pt}thead{display:table-header-group}tr{break-inside:avoid}}"
        "</style><h1>RELATÓRIO TÉCNICO DE CONFERÊNCIA</h1><p>" + texto(relatorio.get("finalidade", "")) + "</p>"
        "<h2>Identificação</h2><dl>" + identificacao + "</dl>"
        "<h2>Referência e resultados</h2><p>SRC: " + texto(referencia.get("src_calculo"))
        + " — " + texto(referencia.get("descricao")) + "<br>Método: " + texto(relatorio.get("descricao_metodo"))
        + "<br>Área: " + texto(medidas.get("area_m2")) + " m²; perímetro: " + texto(medidas.get("perimetro_m"))
        + " m.</p><p>Conferências consistentes: " + texto(resumo.get("pass", 0)) + "; divergências: "
        + texto(resumo.get("fail", 0)) + "; sem dados para avaliar: " + texto(resumo.get("nao_avaliavel", 0)) + ".</p>"
        "<h2>Pendências</h2><ul>" + pendencias + "</ul>"
        "<h2>Validação independente dos cálculos</h2><p>" + texto(validacao.get("escopo", "")) + "</p><p>"
        + texto(validacao.get("limites", "")) + "</p><p>Tolerâncias computacionais: "
        + texto(validacao.get("tolerancias_computacionais", {})) + "</p>"
        "<table><thead><tr>" + "".join("<th>" + v + "</th>" for v in (
            "Verificação", "Status", "Observado", "Esperado", "Diferença", "Tolerância", "Unidade", "Critério"))
        + "</tr></thead><tbody>" + "".join(linhas) + "</tbody></table>"
        "<h2>Diagnóstico geométrico</h2><ul>" + diagnosticos + "</ul></html>")
    destino, temporario = Path(caminho), None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destino.parent,
                prefix=".agrimensura_", suffix=".tmp", delete=False) as arquivo:
            temporario = Path(arquivo.name)
            arquivo.write(conteudo)
        os.replace(temporario, destino)
    finally:
        if temporario is not None and temporario.exists():
            temporario.unlink()
    return str(destino)
