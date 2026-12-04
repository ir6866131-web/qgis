"""Cadastro local de pessoas, independente de imóveis e da instalação do QGIS."""
import json
import os
from pathlib import Path
import tempfile
import unicodedata
import uuid


SCHEMA = "vertia/clientes/1"
CAMPOS_CLIENTE = ("nome", "documento", "telefone", "email", "endereco")
LIMITES_CLIENTE = {"nome": 200, "documento": 40, "telefone": 40, "email": 254, "endereco": 500}


def _objeto_sem_duplicatas(pares):
    objeto = {}
    for chave, valor in pares:
        if chave in objeto:
            raise ValueError("O cadastro contém uma chave JSON duplicada.")
        objeto[chave] = valor
    return objeto


def _constante_invalida(_valor):
    raise ValueError("O cadastro contém uma constante JSON inválida.")


def _id_cliente(valor):
    if not isinstance(valor, str):
        raise ValueError("O identificador do cliente deve ser um UUID em texto.")
    try:
        return str(uuid.UUID(valor))
    except (ValueError, AttributeError) as erro:
        raise ValueError("O identificador do cliente deve ser um UUID válido.") from erro


def _dados_cliente(dados):
    if not isinstance(dados, dict) or set(dados) - set(CAMPOS_CLIENTE):
        raise ValueError("Informe somente nome, documento, telefone, email e endereco do cliente.")
    resultado = {}
    for campo in CAMPOS_CLIENTE:
        valor = dados.get(campo, "")
        if not isinstance(valor, str):
            raise ValueError(f"O campo {campo} do cliente deve ser texto.")
        valor = unicodedata.normalize("NFC", valor).strip()
        permitidos = "\n\r\t" if campo == "endereco" else ""
        if any((ord(c) < 32 or ord(c) == 127) and c not in permitidos for c in valor):
            raise ValueError(f"O campo {campo} do cliente contém caracteres de controle.")
        if len(valor) > LIMITES_CLIENTE[campo]:
            raise ValueError(f"O campo {campo} do cliente excede {LIMITES_CLIENTE[campo]} caracteres.")
        resultado[campo] = valor
    if not resultado["nome"]:
        raise ValueError("Informe o nome do cliente.")
    return resultado


def carregar_clientes(caminho):
    """Retorna os clientes; arquivo ausente é vazio, conteúdo inválido é erro.

    Erros de leitura e de esquema são propagados. Nenhuma recuperação ou
    substituição silenciosa do arquivo existente é realizada.
    """
    origem = Path(caminho)
    try:
        bruto = origem.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return []
    try:
        estado = json.loads(bruto, object_pairs_hook=_objeto_sem_duplicatas,
                            parse_constant=_constante_invalida)
        if (not isinstance(estado, dict) or set(estado) != {"schema", "clientes"}
                or estado["schema"] != SCHEMA or not isinstance(estado["clientes"], list)):
            raise ValueError("Esquema de cadastro de clientes desconhecido ou inválido.")
        clientes, ids = [], set()
        for registro in estado["clientes"]:
            if not isinstance(registro, dict) or set(registro) != {"id", *CAMPOS_CLIENTE}:
                raise ValueError("Registro de cliente inválido.")
            identificador = _id_cliente(registro["id"])
            if identificador in ids:
                raise ValueError("O cadastro contém identificadores de cliente duplicados.")
            ids.add(identificador)
            dados = _dados_cliente({campo: registro[campo] for campo in CAMPOS_CLIENTE})
            clientes.append(dict(id=identificador, **dados))
        return clientes
    except (ValueError, TypeError, RecursionError) as erro:
        raise ValueError("O cadastro de clientes está inválido; o arquivo foi preservado.") from erro


def _gravar_clientes(caminho, clientes):
    destino = Path(caminho)
    conteudo = json.dumps({"schema": SCHEMA, "clientes": clientes}, ensure_ascii=False,
                          allow_nan=False, sort_keys=True, indent=2) + "\n"
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destino.parent,
                                         prefix=".vertia_clientes_", suffix=".tmp", delete=False) as arquivo:
            temporario = Path(arquivo.name)
            arquivo.write(conteudo)
            arquivo.flush()
            os.fsync(arquivo.fileno())
        os.replace(temporario, destino)
    finally:
        if temporario is not None and temporario.exists():
            temporario.unlink()


def salvar_cliente(caminho, dados, cliente_id=None):
    """Cria uma pessoa com UUID novo ou atualiza um UUID já existente.

    Nomes iguais não são usados como chave. ``dados`` contém exclusivamente os
    campos de pessoa; matrícula, imóvel e demais dados do serviço não entram.
    A gravação só substitui o destino após concluir a escrita temporária.
    """
    novos_dados = _dados_cliente(dados)
    clientes = carregar_clientes(caminho)
    if cliente_id is None:
        registro = dict(id=str(uuid.uuid4()), **novos_dados)
        clientes.append(registro)
    else:
        identificador = _id_cliente(cliente_id)
        indice = next((i for i, cliente in enumerate(clientes) if cliente["id"] == identificador), None)
        if indice is None:
            raise ValueError("O cliente selecionado não existe neste cadastro.")
        registro = dict(id=identificador, **novos_dados)
        clientes[indice] = registro
    _gravar_clientes(caminho, clientes)
    return dict(registro)


def excluir_cliente(caminho, cliente_id):
    """Exclui somente o UUID indicado; retorna False quando ele não existe."""
    identificador = _id_cliente(cliente_id)
    clientes = carregar_clientes(caminho)
    restantes = [cliente for cliente in clientes if cliente["id"] != identificador]
    if len(restantes) == len(clientes):
        return False
    _gravar_clientes(caminho, restantes)
    return True
