"""Relatório de conferência e rastreabilidade, sem dependências do QGIS."""
import configparser
import copy
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path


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
        "vertices": vertices, "segmentos": segmentos,
        "fechamento_observado_caderneta": copy.deepcopy(fechamento),
        "calculo_caderneta": copy.deepcopy(dados.get("calculo_caderneta")),
        "historico_caderneta": copy.deepcopy(dados.get("calculo_caderneta_historico") or dados.get("fechamento_caderneta_historico")),
        "desmembramento": copy.deepcopy(dados.get("desmembramento")),
        "historico_desmembramento": copy.deepcopy(dados.get("desmembramento_historico")),
        "pendencias": pendencias,
        "status": "pendencias_para_conferencia" if pendencias else "pronto_para_conferencia",
    }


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
