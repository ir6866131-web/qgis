"""Registro das parcelas no projeto e entrega conjunta das peças técnicas."""
import copy
import csv
import json
import math
from pathlib import Path
import re
import tempfile
import uuid

from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsCategorizedSymbolRenderer, QgsFeature, QgsField, QgsFillSymbol,
    QgsGeometry, QgsProject, QgsRendererCategory, QgsVectorFileWriter, QgsVectorLayer,
    QgsWkbTypes,
)

from .service_store import aplicar_perimetro, capturar_perimetro, chave_servico, gravar_estado, ler_estado
from .subdivision import conferir_particao
from .subdivision_workflow import anexar_desmembramento_aos_dados


CAMPO_META = "vertia_desmembramento"
CHAVE_OPERACAO = "vertia/desmembramento/operacao"
CORES = ("#789986", "#C5A27E", "#97AEB6", "#B2B985", "#C5A4A4", "#AAA4C0")


class ExportacaoCancelada(ValueError):
    pass


def registrar_parcelas(preparadas, projeto=None, formato_folha="A3", orientacao_folha="Automática"):
    """Cria camada e serviços somente após preparar todas as parcelas."""
    projeto = projeto or QgsProject.instance()
    registros = preparadas["parcelas"]
    if len(registros) < 2:
        raise ValueError("O desmembramento precisa de pelo menos duas partes.")
    tipo = QgsWkbTypes.displayString(registros[0]["dados"]["geometria"].wkbType())
    camada = QgsVectorLayer(tipo, "Desmembramento — " +
        (preparadas["operacao"].get("origem_identificacao", {}).get("imovel") or "Imóvel"), "memory")
    camada.setCrs(registros[0]["dados"]["crs"])
    camada.dataProvider().addAttributes([
        QgsField("parcela", QVariant.String), QgsField("papel", QVariant.String),
        QgsField("area_m2", QVariant.Double), QgsField("area_ha", QVariant.Double),
        QgsField("perimetro_m", QVariant.Double), QgsField("operacao_id", QVariant.String),
        QgsField(CAMPO_META, QVariant.String),
    ])
    camada.updateFields()
    feicoes, categorias = [], []
    for indice, registro in enumerate(registros):
        dados = registro["dados"]
        f = QgsFeature(camada.fields())
        f.setGeometry(QgsGeometry(dados["geometria"]))
        registro["metadados"].update(formato_folha=formato_folha, orientacao_folha=orientacao_folha)
        registro["metadados"]["operacao"] = copy.deepcopy(preparadas["operacao"])
        dados["desmembramento"] = copy.deepcopy(registro["metadados"])
        f.setAttributes([registro["nome"], registro["papel"], dados["area_m2"], dados["area_ha"],
            dados["perimetro_m"], preparadas["operacao"]["operacao_id"],
            json.dumps(registro["metadados"], ensure_ascii=False, allow_nan=False)])
        feicoes.append(f)
        simbolo = QgsFillSymbol.createSimple({"color": CORES[indice % len(CORES)],
            "outline_color": "#344D42", "outline_width": "0.35"})
        categorias.append(QgsRendererCategory(registro["nome"], simbolo, registro["nome"]))
    sucesso, adicionadas = camada.dataProvider().addFeatures(feicoes)
    if not sucesso or len(adicionadas) != len(registros):
        raise RuntimeError("Não foi possível preparar todas as parcelas; a matriz foi preservada.")
    camada.setRenderer(QgsCategorizedSymbolRenderer("parcela", categorias))
    camada.setCustomProperty(CHAVE_OPERACAO, json.dumps(preparadas["operacao"], ensure_ascii=False, allow_nan=False))
    camada.setCustomProperty("vertia/desmembramento", True)
    camada.updateExtents()
    estado_anterior = ler_estado(projeto)
    estado = copy.deepcopy(estado_anterior)
    por_nome = {f["parcela"]: f for f in camada.getFeatures()}
    for registro in registros:
        f = por_nome[registro["nome"]]
        dados = registro["dados"]
        dados["camada_origem_id"], dados["feicao_origem_id"] = camada.id(), f.id()
        estado["servicos"][chave_servico(camada.id(), f.id())] = {
            "camada_id": camada.id(), "feicao_id": f.id(),
            "identificacao": copy.deepcopy(registro["identificacao"]),
            "opcoes": {"crs_wkt": camada.crs().toWkt(), "tipo_vertice": "V",
                "sequencia_inicial": str(dados.get("sequencia_inicial", 1)),
                "formato_folha": formato_folha, "orientacao_folha": orientacao_folha,
                "camada_pontos_id": None, "campo_ordem": None},
            "perimetro": capturar_perimetro(dados, f, camada.crs()),
            "desmembramento": copy.deepcopy(registro["metadados"]),
        }
    primeira = por_nome[registros[0]["nome"]]
    estado["ativo"] = chave_servico(camada.id(), primeira.id())
    projeto.addMapLayer(camada)
    try:
        gravar_estado(projeto, estado)
    except Exception:
        projeto.removeMapLayer(camada.id())
        gravar_estado(projeto, estado_anterior)
        raise
    camada.selectByIds([primeira.id()])
    return camada


def _operacao(camada):
    try:
        bruto = camada.customProperty(CHAVE_OPERACAO, "")
        if bruto:
            operacao = json.loads(str(bruto))
        else:
            primeira = next(camada.getFeatures(), None)
            if primeira is None:
                raise ValueError()
            operacao = json.loads(str(primeira[CAMPO_META]))["operacao"]
        if not isinstance(operacao, dict) or not operacao.get("operacao_id"):
            raise ValueError()
        camada.setCustomProperty(CHAVE_OPERACAO, json.dumps(operacao, ensure_ascii=False, allow_nan=False))
        camada.setCustomProperty("vertia/desmembramento", True)
        return operacao
    except (KeyError, TypeError, ValueError):
        raise ValueError("Selecione uma camada de parcelas criada pelo módulo de desmembramento.")


def registro_da_parcela(camada, feicao):
    """Recupera o cadastro embutido ao abrir um GeoPackage em outro projeto."""
    from .main_dialog import processar_poligonal
    try:
        meta = json.loads(str(feicao[CAMPO_META]))
        codigo, sequencia = meta.get("codigo_credenciado", ""), meta.get("sequencia_inicial", 1)
        dados = processar_poligonal(feicao, camada.crs(), camada.crs(),
            codigo_credenciado=codigo or None, sequencia_inicial=sequencia)
        anexar_desmembramento_aos_dados(dados, camada, feicao)
        if not dados.get("desmembramento"):
            return None
        if isinstance(meta.get("operacao"), dict):
            _operacao(camada)
        return {"camada_id": camada.id(), "feicao_id": feicao.id(),
            "identificacao": dict(meta["identificacao"]), "desmembramento": meta,
            "opcoes": {"crs_wkt": camada.crs().toWkt(), "tipo_vertice": "V",
                "sequencia_inicial": str(sequencia), "formato_folha": meta.get("formato_folha", "A3"),
                "orientacao_folha": meta.get("orientacao_folha", "Paisagem"),
                "camada_pontos_id": None, "campo_ordem": None},
            "perimetro": capturar_perimetro(dados, feicao, camada.crs())}
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def carregar_pecas_parcelas(camada, projeto=None):
    """Relê a camada inteira, inclusive feições ocultas, e confere a partição."""
    from .main_dialog import processar_poligonal
    projeto = projeto or QgsProject.instance()
    operacao = _operacao(camada)
    if camada.isEditable() and camada.isModified():
        raise ValueError("Conclua ou descarte as edições pendentes nas parcelas antes de exportar.")
    filtro = camada.subsetString()
    if filtro and not camada.setSubsetString(""):
        raise ValueError("Não foi possível conferir todas as parcelas da operação.")
    try:
        feicoes = list(camada.getFeatures())
    finally:
        if filtro and not camada.setSubsetString(filtro):
            raise RuntimeError("Não foi possível restaurar o filtro da camada de parcelas.")
    if len(feicoes) != operacao["quantidade_parcelas"]:
        raise ValueError("O conjunto de parcelas foi alterado. Refaça ou confira o desmembramento antes da entrega.")
    estado = ler_estado(projeto)
    registros = []
    for f in feicoes:
        chave = chave_servico(camada.id(), f.id())
        servico = estado["servicos"].get(chave) or registro_da_parcela(camada, f)
        if not servico:
            raise ValueError("Há parcela sem serviço associado no projeto. Abra o projeto original do desmembramento.")
        opcoes = servico.get("opcoes", {})
        identificacao = dict(servico["identificacao"])
        dados = processar_poligonal(f, camada.crs(), camada.crs(),
            codigo_credenciado=identificacao.get("codigo_credenciado") or None,
            tipo_vertice=opcoes.get("tipo_vertice", "V"),
            sequencia_inicial=int(opcoes.get("sequencia_inicial", "1")))
        dados.update(camada_origem_id=camada.id(), feicao_origem_id=f.id())
        anexar_desmembramento_aos_dados(dados, camada, f)
        if not dados.get("desmembramento") or dados.get("desmembramento_historico"):
            raise ValueError("Uma parcela teve sua geometria ou referência alterada. Refaça a conferência do desmembramento antes da entrega conjunta.")
        meta = dados["desmembramento"]
        if meta["operacao_id"] != operacao["operacao_id"]:
            raise ValueError("A camada mistura parcelas de operações diferentes.")
        aplicar_perimetro(dados, servico.get("perimetro"), f, camada.crs())
        meta = copy.deepcopy(meta)
        meta.update(identificacao=copy.deepcopy(identificacao),
            codigo_credenciado=dados.get("codigo_credenciado", ""),
            sequencia_inicial=dados.get("sequencia_inicial", 1),
            formato_folha=opcoes.get("formato_folha", meta.get("formato_folha", "A3")),
            orientacao_folha=opcoes.get("orientacao_folha", meta.get("orientacao_folha", "Paisagem")),
            perimetro=capturar_perimetro(dados, f, camada.crs()))
        dados["desmembramento"] = copy.deepcopy(meta)
        registros.append({"nome": meta["nome"], "papel": meta["papel"], "dados": dados,
            "identificacao": identificacao, "metadados": meta})
    registros.sort(key=lambda r: r["metadados"]["indice"])
    if [r["metadados"]["indice"] for r in registros] != list(range(len(registros))):
        raise ValueError("Há parcelas duplicadas ou ausentes na operação.")
    original = QgsGeometry()
    original.fromWkb(bytes.fromhex(operacao["geometria_origem_wkb_hex"]))
    if original.isNull() or original.isEmpty() or not original.isGeosValid():
        raise ValueError("A geometria de origem da operação não está disponível para conferência.")
    if camada.crs().toWkt() != operacao["crs_wkt"]:
        from qgis.core import QgsCoordinateReferenceSystem
        if camada.crs() != QgsCoordinateReferenceSystem(operacao["crs_wkt"]):
            raise ValueError("O SRC das parcelas foi alterado desde o desmembramento.")
    balanco = conferir_particao(original, [r["dados"]["geometria"] for r in registros])
    _conferir_catalogo_vertices(registros, original)
    return {"operacao": operacao, "parcelas": registros, "balanco": balanco, "geometria_origem": original}


def _conferir_catalogo_vertices(registros, original):
    caixa = original.boundingBox()
    tolerancia = max(1e-7, math.hypot(caixa.width(), caixa.height()) * 1e-10)
    por_codigo, celulas = {}, {}
    for registro in registros:
        for v in registro["dados"]["vertices"]:
            x, y, codigo, tipo = v["leste"], v["norte"], v["id"], v.get("tipo", "")
            anterior = por_codigo.get(codigo)
            if anterior and (math.hypot(x - anterior[0], y - anterior[1]) > tolerancia or tipo != anterior[2]):
                raise ValueError(f"O código {codigo} diverge entre parcelas. Confira os vértices compartilhados antes da entrega.")
            chave = (math.floor(x / tolerancia), math.floor(y / tolerancia))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for outro in celulas.get((chave[0] + dx, chave[1] + dy), []):
                        if math.hypot(x - outro[0], y - outro[1]) <= tolerancia and (codigo != outro[2] or tipo != outro[3]):
                            raise ValueError("Um vértice compartilhado tem códigos ou tipos diferentes entre as parcelas. Confira o cadastro antes da entrega.")
            if not anterior:
                celulas.setdefault(chave, []).append((x, y, codigo, tipo))
                por_codigo[codigo] = (x, y, tipo)


def _nome_arquivo(nome):
    texto = re.sub(r"[^\w .-]", "_", str(nome), flags=re.UNICODE).strip(" ._")
    return (texto or "parcela")[:70]


def _gravar_geopackage(camada, caminho, nome, projeto, anexar=False):
    opcoes = QgsVectorFileWriter.SaveVectorOptions()
    opcoes.driverName, opcoes.layerName = "GPKG", nome
    if anexar:
        opcoes.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
    erro = QgsVectorFileWriter.writeAsVectorFormatV2(camada, str(caminho), projeto.transformContext(), opcoes)
    if erro[0] != QgsVectorFileWriter.WriterError.NoError:
        raise RuntimeError(f"Não foi possível salvar o GeoPackage das parcelas: {erro[1]}")
    # GDAL fecha a conexão aqui; evita o pool OGR do QGIS manter o arquivo
    # temporário aberto e impedir a publicação da pasta no Windows.
    from osgeo import ogr
    base = ogr.Open(str(caminho), 0)
    try:
        tabela = base.GetLayerByName(nome) if base else None
        if tabela is None or tabela.GetFeatureCount() != camada.featureCount():
            raise RuntimeError("O GeoPackage de entrega não passou pela conferência das feições.")
    finally:
        tabela = None
        base = None


def exportar_pecas_parcelas(camada, pasta_raiz, formato_folha="A3", projeto=None, progresso=None,
                          orientacao_folha="Automática"):
    """Entrega Word, CSV, JSON, PDF e balanço, sem sobrescrever outra entrega."""
    filtro = camada.subsetString()
    selecao = camada.selectedFeatureIds()
    # As plantas e o GeoPackage também consultam as feições por ID. Manter
    # acesso integral até o fim evita ocultar parcelas depois da conferência.
    # O progresso processa eventos Qt: sinais da mudança temporária não podem
    # disparar troca de serviço ou atualizar o formulário durante a entrega.
    sinais_bloqueados = camada.blockSignals(True)
    try:
        if filtro and not camada.setSubsetString(""):
            raise ValueError("Não foi possível acessar todas as parcelas para a entrega.")
        return _exportar_pecas_parcelas_sem_filtro(
            camada, pasta_raiz, formato_folha, projeto, progresso, orientacao_folha)
    finally:
        try:
            if camada.subsetString() != filtro and not camada.setSubsetString(filtro):
                raise RuntimeError("Não foi possível restaurar o filtro da camada de parcelas.")
            camada.selectByIds(selecao)
        finally:
            camada.blockSignals(sinais_bloqueados)


def _exportar_pecas_parcelas_sem_filtro(camada, pasta_raiz, formato_folha, projeto, progresso,
                                     orientacao_folha="Automática"):
    from .layout_generator import gerar_layout, exportar_pdf_alta_resolucao, _remover_camadas_temporarias
    from .memorial_builder import construir_memorial, exportar_docx, exportar_roteiro_csv
    from .quality_report import montar_relatorio_tecnico, exportar_relatorio_json
    projeto = projeto or QgsProject.instance()
    conjunto = carregar_pecas_parcelas(camada, projeto)
    raiz = Path(pasta_raiz).resolve()
    if not raiz.is_dir():
        raise ValueError("Escolha uma pasta existente para a entrega das parcelas.")
    entrega_id = uuid.uuid4().hex[:8]
    destino = raiz / ("desmembramento_" + conjunto["operacao"]["operacao_id"][:8] + "_" + entrega_id)
    if destino.exists():
        raise FileExistsError("Já existe uma entrega com esse identificador. Repita a exportação para criar uma nova pasta.")
    layouts_criados, nomes_layouts, arquivos = [], [], []
    try:
        with tempfile.TemporaryDirectory(prefix=".vertia_entrega_", dir=raiz) as pasta:
            temporario = Path(pasta) / "conteudo"
            temporario.mkdir()
            for i, registro in enumerate(conjunto["parcelas"], 1):
                if progresso and progresso(i - 1, len(conjunto["parcelas"]), registro["nome"]) is False:
                    raise ExportacaoCancelada("Exportação cancelada; nenhuma entrega parcial foi publicada.")
                prefixo = f"{i:02d}_" + _nome_arquivo(registro["nome"])
                dados, identificacao = registro["dados"], registro["identificacao"]
                registro["metadados"].update(formato_folha=formato_folha, orientacao_folha=orientacao_folha)
                dados["desmembramento"] = copy.deepcopy(registro["metadados"])
                exportar_docx(construir_memorial(dados, identificacao), str(temporario / (prefixo + ".docx")))
                exportar_roteiro_csv(dados, str(temporario / (prefixo + ".csv")))
                exportar_relatorio_json(montar_relatorio_tecnico(dados, identificacao), str(temporario / (prefixo + ".json")))
                nome_layout = f"Desmembramento {entrega_id} — {i:02d} — {registro['nome']}"
                if projeto.layoutManager().layoutByName(nome_layout) is not None:
                    raise FileExistsError("Já existe uma planta com o identificador desta entrega. Repita a exportação.")
                nomes_layouts.append(nome_layout)
                layout = gerar_layout(dados, identificacao, nome=nome_layout,
                    formato_folha=formato_folha, orientacao_folha=orientacao_folha)
                layouts_criados.append(layout)
                exportar_pdf_alta_resolucao(layout, str(temporario / (prefixo + ".pdf")))
                arquivos.extend(prefixo + extensao for extensao in (".docx", ".csv", ".json", ".pdf"))
            with (temporario / "balanco_areas.csv").open("w", encoding="utf-8-sig", newline="") as arquivo:
                tabela = csv.writer(arquivo, delimiter=";")
                tabela.writerow(["Parcela", "Papel", "Área (m²)", "Área (ha)", "Perímetro (m)"])
                for registro in conjunto["parcelas"]:
                    d = registro["dados"]
                    tabela.writerow([registro["nome"], registro["papel"], f"{d['area_m2']:.6f}".replace(".", ","),
                        f"{d['area_ha']:.8f}".replace(".", ","), f"{d['perimetro_m']:.4f}".replace(".", ",")])
                tabela.writerow(["MATRIZ", "", f"{conjunto['balanco']['area_original_m2']:.6f}".replace(".", ",")])
                tabela.writerow(["SOMA DAS PARCELAS", "", f"{conjunto['balanco']['soma_areas_m2']:.6f}".replace(".", ",")])
                tabela.writerow(["DIFERENÇA (m²)", "", f"{conjunto['balanco']['diferenca_m2']:.6f}".replace(".", ",")])
            exportar_relatorio_json({"schema": "vertia/entrega_desmembramento/1",
                "operacao": conjunto["operacao"], "balanco_atual": conjunto["balanco"],
                "parcelas": [{"nome": r["nome"], "papel": r["papel"], "metadados": r["metadados"]}
                    for r in conjunto["parcelas"]]}, str(temporario / "relatorio_desmembramento.json"))
            integral = QgsVectorLayer(QgsWkbTypes.displayString(camada.wkbType()), "parcelas", "memory")
            integral.setCrs(camada.crs())
            integral.dataProvider().addAttributes(list(camada.fields()))
            integral.updateFields()
            fs = []
            for r in conjunto["parcelas"]:
                origem = camada.getFeature(r["dados"]["feicao_origem_id"])
                f = QgsFeature(integral.fields())
                f.setGeometry(QgsGeometry(origem.geometry()))
                f.setAttributes(origem.attributes())
                meta_entrega = copy.deepcopy(r["metadados"])
                meta_entrega.update(identificacao=copy.deepcopy(r["identificacao"]),
                    codigo_credenciado=r["dados"].get("codigo_credenciado", ""),
                    sequencia_inicial=r["dados"].get("sequencia_inicial", 1),
                    perimetro=capturar_perimetro(r["dados"], origem, camada.crs()),
                    operacao=copy.deepcopy(conjunto["operacao"]))
                f.setAttribute(CAMPO_META, json.dumps(meta_entrega, ensure_ascii=False, allow_nan=False))
                f.setAttribute("area_m2", r["dados"]["area_m2"])
                f.setAttribute("area_ha", r["dados"]["area_ha"])
                f.setAttribute("perimetro_m", r["dados"]["perimetro_m"])
                fs.append(f)
            if not integral.dataProvider().addFeatures(fs)[0]:
                raise RuntimeError("Não foi possível reunir as parcelas para o GeoPackage de entrega.")
            _gravar_geopackage(integral, temporario / "parcelas.gpkg", "parcelas", projeto)
            matriz = QgsVectorLayer(QgsWkbTypes.displayString(conjunto["geometria_origem"].wkbType()), "matriz", "memory")
            matriz.setCrs(camada.crs())
            f = QgsFeature()
            f.setGeometry(conjunto["geometria_origem"])
            matriz.dataProvider().addFeatures([f])
            _gravar_geopackage(matriz, temporario / "parcelas.gpkg", "matriz", projeto, True)
            arquivos.extend(["balanco_areas.csv", "relatorio_desmembramento.json", "parcelas.gpkg"])
            temporario.rename(destino)
            if progresso:
                progresso(len(conjunto["parcelas"]), len(conjunto["parcelas"]), "Concluído")
    except Exception:
        gerente = projeto.layoutManager()
        for nome_layout in nomes_layouts:
            layout = gerente.layoutByName(nome_layout)
            if layout is not None:
                gerente.removeLayout(layout)
        _remover_camadas_temporarias(projeto)
        raise
    return {"pasta": str(destino), "arquivos": arquivos, "parcelas": len(conjunto["parcelas"]),
            "layouts": layouts_criados, "balanco": conjunto["balanco"]}
