"""Sugestões cadastrais conservadoras a partir dos atributos de uma feição.

Não consulta serviços, não importa QGIS e não pressupõe que uma camada SIGEF
publique detentor ou documento. O resultado destina-se à conferência na UI.

Referências de significado e de nomes de campos:
https://sigef.incra.gov.br/documentos/manual/
https://pamgia.ibama.gov.br/server/rest/services/01_Publicacoes_Bases/lim_imovel_sigef_publico_a/FeatureServer/10?f=pjson
"""
from datetime import date, datetime
import math
from numbers import Real
import re
import unicodedata


_ALIASES = {
    "imovel": ("imovel", "nome_imovel", "denominacao", "denominaca", "nome_area", "nome_propriedade"),
    "proprietario": ("proprietario", "nome_proprietario", "proprietar", "detentor", "nome_detentor",
                     "titular", "nome_titular", "razao_social_detentor"),
    "matricula": ("matricula", "matricula_imovel", "numero_matricula", "num_matricula", "n_matricula",
                  "no_matricula", "registro_m", "matricula_transcricao"),
    "municipio": ("municipio", "nome_municipio", "municipio_nome", "municipio_uf"),
    "cpf": ("cpf", "cpf_cnpj", "cnpj", "cpf_detentor", "cpf_cnpj_detentor", "cpf_proprietario",
            "cpf_cnpj_proprietario", "documento_proprietario"),
    "cartorio": ("cartorio", "cns", "codigo_cns", "cod_cns", "cartorio_cns"),
    "codigo_sncr": ("codigo_sncr", "cod_sncr", "sncr", "codigo_imovel_incra", "codigo_incra",
                    "cod_incra", "codigo_imo", "cod_imov"),
    "responsavel": ("responsavel", "responsavel_tecnico", "nome_responsavel", "nome_tecnico"),
    "crea": ("crea", "numero_crea", "registro_crea", "crea_responsavel"),
    "formacao": ("formacao", "formacao_profissional", "profissao_responsavel"),
    "art_rrt": ("art_rrt", "art", "rrt", "numero_art", "numero_rrt", "n_art", "n_rrt"),
    "codigo_credenciado": ("codigo_credenciado", "cod_credenciado", "codigo_cred", "rt"),
    "fontes": ("fontes", "fontes_dados", "fonte_dados", "origem_dados"),
    "data_referencia": ("data_referencia", "data_levantamento"),
}
CAMPOS_CADASTRAIS = tuple(_ALIASES)
_CAMPOS_NUMERICOS = {"matricula", "cpf", "cartorio", "codigo_sncr", "crea", "art_rrt"}
_VAZIOS = {"", "null", "<null>", "none", "nan", "n/a", "na", "-"}


def _nome_atributo(nome):
    decomposicao = unicodedata.normalize("NFKD", nome)
    sem_acentos = "".join(c for c in decomposicao if not unicodedata.combining(c))
    normalizado = re.sub(r"[^a-z0-9]+", "_", sem_acentos.casefold()).strip("_")
    # Prefixos explícitos de namespace, sem adivinhar campos de joins ou IDs.
    for prefixo in ("sigef_", "snci_"):
        if normalizado.startswith(prefixo):
            return normalizado[len(prefixo):]
    return normalizado


_CAMPO_POR_ALIAS = {_nome_atributo(alias): campo for campo, aliases in _ALIASES.items() for alias in aliases}


def _texto_atributo(valor, campo):
    if valor is None or isinstance(valor, bool):
        return None
    # QVariant/NULL podem chegar da UI, sem tornar este módulo dependente do Qt.
    is_null = getattr(valor, "isNull", None)
    if callable(is_null):
        try:
            if is_null():
                return None
        except (TypeError, ValueError, RuntimeError):
            return None
    if isinstance(valor, str):
        texto = unicodedata.normalize("NFC", valor).strip()
    elif isinstance(valor, Real):
        if campo not in _CAMPOS_NUMERICOS:
            return None
        try:
            if not math.isfinite(valor) or int(valor) != valor:
                return None
            texto = str(int(valor))
        except (OverflowError, TypeError, ValueError):
            return None
    elif campo == "data_referencia" and isinstance(valor, (date, datetime)):
        texto = valor.isoformat()
    else:
        return None
    if texto.casefold() in _VAZIOS or any(ord(c) < 32 and c not in "\n\r\t" for c in texto):
        return None
    # Códigos IBGE e uf_id não se tornam nomes de município sem uma base própria.
    if campo == "municipio" and re.fullmatch(r"[0-9]+", texto):
        return None
    if campo == "codigo_credenciado":
        texto = texto.upper()
        if not re.fullmatch(r"[A-Z0-9]{4}", texto):
            return None
    return texto


def mapear_atributos_cadastrais(atributos):
    """Retorna ``dados``, ``origens`` e ``ambiguidades`` para uma prévia.

    ``dados`` contém somente valores sem conflito. ``origens[campo]`` lista
    os atributos que concordam. ``ambiguidades[campo]`` lista os candidatos
    como ``{"atributo": nome, "valor": texto}``, sem escolher um deles.

    Código da parcela/certificação, CCIR, CAR e identificadores genéricos não
    são usados como matrícula ou SNCR. Datas de aprovação/registro também não
    são assumidas como data de levantamento. Nenhum atributo é modificado.
    """
    if not isinstance(atributos, dict) or any(not isinstance(nome, str) for nome in atributos):
        raise TypeError("Os atributos cadastrais devem formar um dicionário com nomes em texto.")
    candidatos = {}
    for nome, valor in atributos.items():
        alias = _nome_atributo(nome)
        campo = _CAMPO_POR_ALIAS.get(alias)
        if campo is None:
            continue
        texto = _texto_atributo(valor, campo)
        if texto is None:
            continue
        if campo == "codigo_sncr" and alias in {"codigo_imo", "cod_imov"}:
            # Esses campos públicos do SIGEF guardam o código rural de 13 dígitos;
            # não reutilizar um UUID ou outro identificador colocado na coluna.
            digitos = re.sub(r"[.\-/\s]", "", texto)
            if not re.fullmatch(r"[0-9]{13}", digitos):
                continue
        candidatos.setdefault(campo, []).append({"atributo": nome, "valor": texto})
    dados, origens, ambiguidades = {}, {}, {}
    for campo in CAMPOS_CADASTRAIS:
        opcoes = candidatos.get(campo, [])
        if not opcoes:
            continue
        distintos = {" ".join(opcao["valor"].split()).casefold() for opcao in opcoes}
        if len(distintos) > 1:
            ambiguidades[campo] = opcoes
        else:
            dados[campo] = opcoes[0]["valor"]
            origens[campo] = [opcao["atributo"] for opcao in opcoes]
    return {"dados": dados, "origens": origens, "ambiguidades": ambiguidades}
