"""Estado dos serviços no projeto QGIS e gravação dos vetores temporários."""
import copy
import json
import math
from pathlib import Path
import uuid

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsFeature, QgsField, QgsGeometry,
    QgsLayoutItemAttributeTable, QgsLayoutItemMap, QgsMapLayerStyle,
    QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, Qgis,
)
from qgis.PyQt.QtCore import QVariant


ESCOPO = "vertia"
CHAVE = "servicos_v1"
SCHEMA = "vertia/servicos/1"
CAMPO_FID = "vertia_fid_origem"


def _recusar_constante(valor):
    raise ValueError(f"Valor não finito no serviço: {valor}.")


def ler_estado(projeto):
    bruto, _ = projeto.readEntry(ESCOPO, CHAVE, "")
    vazio = {"schema": SCHEMA, "ativo": None, "servicos": {}}
    if not bruto:
        return vazio
    try:
        estado = json.loads(bruto, parse_constant=_recusar_constante)
        if not isinstance(estado, dict) or estado.get("schema") != SCHEMA or not isinstance(estado.get("servicos"), dict):
            raise ValueError("Estrutura de serviços desconhecida.")
        for s in estado["servicos"].values():
            if not isinstance(s, dict) or not isinstance(s.get("camada_id"), str) or not isinstance(s.get("identificacao", {}), dict) or not isinstance(s.get("opcoes", {}), dict):
                raise ValueError("Serviço salvo inválido.")
            fid = s.get("feicao_id")
            if fid is not None and (isinstance(fid, bool) or not isinstance(fid, int)):
                raise ValueError("Identificador de feição inválido.")
            if not isinstance(s.get("opcoes", {}).get("crs_wkt", ""), str):
                raise ValueError("SRC salvo inválido.")
        return estado
    except (TypeError, ValueError):
        # Conservar o conteúdo anterior antes de começar um novo estado.
        projeto.writeEntry(ESCOPO, "backup_estado_invalido", str(bruto))
        return vazio


def gravar_estado(projeto, estado):
    bruto = json.dumps(estado, ensure_ascii=False, allow_nan=False, sort_keys=True)
    anterior, _ = projeto.readEntry(ESCOPO, CHAVE, "")
    if anterior != bruto:
        if not projeto.writeEntry(ESCOPO, CHAVE, bruto):
            raise RuntimeError("Não foi possível guardar o serviço no projeto.")
        projeto.setDirty(True)


def chave_servico(camada_id, feicao_id=None):
    return f"{camada_id}:{'rascunho' if feicao_id is None else int(feicao_id)}"


def _anel_origem(feicao):
    anel = feicao.geometry().asPolygon()[0]
    if anel and anel[0] == anel[-1]:
        anel = anel[:-1]
    return [(float(p.x()), float(p.y())) for p in anel]


def capturar_perimetro(dados, feicao, crs_origem):
    anel = dados.get("anel_origem_servico") or _anel_origem(feicao)
    vertices = []
    for v in dados["vertices"]:
        indice = v["indice_origem"]
        vertices.append({
            "indice_origem": indice, "origem_xy": list(anel[indice]),
            "id": v["id"], "tipo": v.get("tipo", ""),
        })
    return {
        "crs_origem_wkt": dados.get("crs_origem_wkt") or crs_origem.toWkt(),
        "fingerprint_geometria": dados["fingerprint_geometria"],
        "codigo_credenciado": dados.get("codigo_credenciado", ""),
        "sequencia_inicial": dados.get("sequencia_inicial", 1),
        "vertices": vertices,
        "segmentos": [{
            "inicio": s["inicio"]["indice_origem"], "fim": s["fim"]["indice_origem"],
            "tipo_limite": s.get("tipo_limite", ""), "confrontante": s.get("confrontante", ""),
        } for s in dados["segmentos"]],
    }


def aplicar_perimetro(dados, snapshot, feicao, crs_origem):
    """Restaura atributos por vértice/aresta; não transfere divisas por posição cega."""
    if not snapshot:
        return
    try:
        antigos = snapshot["vertices"]
        limites = snapshot["segmentos"]
        if not isinstance(antigos, list) or not isinstance(limites, list):
            raise ValueError("Perímetro salvo inválido.")
        if QgsCoordinateReferenceSystem(snapshot["crs_origem_wkt"]) != crs_origem:
            dados["avisos_tecnicos"].append("O SRC de origem mudou; os limites salvos precisam ser revistos antes de reutilização.")
            return
        anel = _anel_origem(feicao)
        por_xy, por_indice = {}, {}
        for v in antigos:
            xy = tuple(float(c) for c in v["origem_xy"])
            if len(xy) != 2 or not all(math.isfinite(c) for c in xy) or not isinstance(v["id"], str):
                raise ValueError("Vértice salvo inválido.")
            por_xy[xy] = v
            por_indice[int(v["indice_origem"])] = v
        if len(por_indice) != len(antigos) or len(por_xy) != len(antigos):
            raise ValueError("Vértices salvos duplicados.")
        codigos = [v["id"] for v in antigos]
        if any(not c.strip() for c in codigos) or len(set(codigos)) != len(codigos):
            raise ValueError("Identificadores salvos duplicados.")
        associados = {}
        for v in dados["vertices"]:
            antigo = por_xy.get(anel[v["indice_origem"]])
            if antigo:
                associados[v["indice_origem"]] = antigo
        # Mover vértices sem inserir/remover conserva os índices do anel. Se
        # houver reordenação detectável, usar somente correspondências exatas.
        indices_estaveis = all(i == int(v["indice_origem"]) for i, v in associados.items())
        if len(antigos) == len(anel) and indices_estaveis:
            for v in dados["vertices"]:
                associados.setdefault(v["indice_origem"], por_indice[v["indice_origem"]])
        pares = {}
        for s in limites:
            a, b = int(s["inicio"]), int(s["fim"])
            if a not in por_indice or b not in por_indice:
                raise ValueError("Alinhamento salvo inválido.")
            pares[(a, b)] = (str(s.get("tipo_limite", "")), str(s.get("confrontante", "")))
        tipos = {"", "M", "P", "V"}
        if any(v.get("tipo", "") not in tipos for v in antigos):
            raise ValueError("Tipo de vértice salvo inválido.")
        # Preparar tudo antes de modificar os dados atuais.
        mesmos_codigos = (
            dados.get("codigo_credenciado", "") == snapshot.get("codigo_credenciado", "")
            and dados.get("sequencia_inicial", 1) == snapshot.get("sequencia_inicial", 1)
        )
        usados = set()
        for v in dados["vertices"]:
            antigo = associados.get(v["indice_origem"])
            if antigo:
                v["tipo"] = antigo.get("tipo", "")
                if mesmos_codigos:
                    v["id"] = antigo["id"]
                    usados.add(v["id"])
        sequencia = int(dados.get("sequencia_inicial", 1))
        codigo = dados.get("codigo_credenciado", "")
        for v in dados["vertices"]:
            antigo = associados.get(v["indice_origem"])
            if antigo and mesmos_codigos:
                continue
            tipo = v.get("tipo") or "V"
            candidato = f"{codigo}-{tipo}-{sequencia}" if codigo else f"V-{sequencia:02d}"
            while candidato in usados:
                sequencia += 1
                candidato = f"{codigo}-{tipo}-{sequencia}" if codigo else f"V-{sequencia:02d}"
            v["id"] = candidato
            usados.add(candidato)
            sequencia += 1
        for s in dados["segmentos"]:
            a = associados.get(s["inicio"]["indice_origem"])
            b = associados.get(s["fim"]["indice_origem"])
            if a and b:
                par = (int(a["indice_origem"]), int(b["indice_origem"]))
                valores = pares.get(par, pares.get(tuple(reversed(par))))
                if valores:
                    s["tipo_limite"], s["confrontante"] = valores
        if snapshot.get("fingerprint_geometria") != dados["fingerprint_geometria"]:
            dados["avisos_tecnicos"].append("A geometria mudou; confira os códigos, tipos e confrontantes restaurados. Alinhamentos novos precisam de preenchimento.")
    except (KeyError, IndexError, TypeError, ValueError, OverflowError):
        dados["avisos_tecnicos"].append("O perímetro salvo está inválido; a geometria foi calculada sem reutilizar esses atributos.")


def _ids_camadas_do_servico(projeto, estado):
    ids = {s.get("camada_id") for s in estado["servicos"].values() if isinstance(s, dict)}
    ids.update(s.get("opcoes", {}).get("camada_pontos_id")
        for s in estado["servicos"].values() if isinstance(s, dict))
    for layout in projeto.layoutManager().printLayouts():
        if not layout.customProperty("agrimensura/formato_folha", ""):
            continue
        for item in layout.items():
            if isinstance(item, QgsLayoutItemMap):
                ids.update(c.id() for c in item.layers() if c)
        for tabela in layout.multiFrames():
            if isinstance(tabela, QgsLayoutItemAttributeTable) and tabela.vectorLayer():
                ids.add(tabela.vectorLayer().id())
    return ids


def _camadas_do_servico(projeto, estado):
    ids = _ids_camadas_do_servico(projeto, estado)
    resultado = []
    for camada in projeto.mapLayers().values():
        if not isinstance(camada, QgsVectorLayer) or not camada.isValid():
            continue
        curva = bool(camada.customProperty("agrimensura/curvas/algoritmo", ""))
        auxiliar = bool(camada.customProperty("agrimensura/layout_temporario", ""))
        if (camada.id() in ids or curva or auxiliar) and (
            camada.providerType() == "memory" or (curva and not camada.customProperty("vertia/persistida", False))
        ):
            resultado.append(camada)
    return resultado


def salvar_projeto_servico(projeto, caminho):
    """Grava fontes temporárias em GeoPackage e mantém IDs/estilos dos layouts.

    As bases permanentes externas permanecem referenciadas. Nunca sobrescreve
    GeoPackages existentes; novas camadas temporárias recebem um arquivo novo.
    """
    destino = Path(caminho).resolve()
    if destino.suffix.lower() not in (".qgz", ".qgs"):
        destino = destino.with_suffix(".qgz")
    if not destino.parent.is_dir():
        raise ValueError("A pasta de destino do serviço não existe.")
    estado = ler_estado(projeto)
    camadas = _camadas_do_servico(projeto, estado)
    ids = _ids_camadas_do_servico(projeto, estado)
    relacionadas = [c for c in projeto.mapLayers().values() if isinstance(c, QgsVectorLayer) and (
        c.id() in ids or c.customProperty("agrimensura/curvas/algoritmo", "") or c.customProperty("agrimensura/layout_temporario", ""))]
    if any(c.isEditable() and c.isModified() for c in relacionadas):
        raise ValueError("Conclua ou descarte as edições pendentes nas camadas do serviço antes de salvar.")
    if any(c.isEditable() for c in camadas):
        raise ValueError("Saia do modo de edição das camadas temporárias antes de salvar o serviço.")
    dados_path = None
    preparados = []
    if camadas:
        pasta = destino.parent / (destino.stem + "_vertia")
        pasta.mkdir(exist_ok=True)
        dados_path = pasta / ("dados_" + uuid.uuid4().hex[:12] + ".gpkg")
        for indice, camada in enumerate(camadas, start=1):
            copia = QgsVectorLayer(QgsWkbTypes.displayString(camada.wkbType()), camada.name(), "memory")
            copia.setCrs(camada.crs())
            campos = list(camada.fields())
            campo_fid = CAMPO_FID
            while campo_fid in camada.fields().names():
                campo_fid += "_"
            copia.dataProvider().addAttributes(campos + [QgsField(campo_fid, QVariant.LongLong)])
            copia.updateFields()
            feicoes = []
            filtro = camada.subsetString()
            selecao = camada.selectedFeatureIds()
            if filtro and not camada.setSubsetString(""):
                raise RuntimeError(f"Não foi possível ler todas as feições de {camada.name()}.")
            try:
                for f in camada.getFeatures():
                    novo = QgsFeature(copia.fields())
                    novo.setGeometry(QgsGeometry(f.geometry()))
                    novo.setAttributes(f.attributes() + [f.id()])
                    feicoes.append(novo)
            finally:
                if filtro and not camada.setSubsetString(filtro):
                    raise RuntimeError(f"Não foi possível restaurar o filtro de {camada.name()}.")
            if not copia.dataProvider().addFeatures(feicoes)[0]:
                raise RuntimeError(f"Não foi possível preparar a camada {camada.name()}.")
            nome_tabela = f"camada_{indice:03d}"
            opcoes = QgsVectorFileWriter.SaveVectorOptions()
            opcoes.driverName, opcoes.layerName = "GPKG", nome_tabela
            if dados_path.exists():
                opcoes.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            resultado = QgsVectorFileWriter.writeAsVectorFormatV2(copia, str(dados_path), projeto.transformContext(), opcoes)
            if resultado[0] != QgsVectorFileWriter.WriterError.NoError:
                raise RuntimeError(f"Falha ao salvar {camada.name()}: {resultado[1]}")
            uri = f"{dados_path}|layername={nome_tabela}"
            verificada = QgsVectorLayer(uri, camada.name(), "ogr")
            if not verificada.isValid() or verificada.featureCount() != len(feicoes):
                raise RuntimeError(f"A cópia persistente de {camada.name()} não passou pela verificação.")
            mapa_fids = {int(f[campo_fid]): f.id() for f in verificada.getFeatures()}
            if filtro and not verificada.setSubsetString(filtro):
                raise ValueError(f"O filtro de {camada.name()} não é compatível com GeoPackage. Ajuste ou remova o filtro antes de salvar.")
            estilo = QgsMapLayerStyle()
            estilo.readFromLayer(camada)
            propriedades = {str(k): camada.customProperty(k) for k in camada.customPropertyKeys()}
            preparados.append((camada, uri, mapa_fids, estilo, propriedades, camada.metadata(), selecao, campo_fid, filtro))
    # Só trocar os provedores após todas as cópias passarem pela verificação.
    mapas = {}
    for camada, uri, fids, estilo, propriedades, metadados, selecao, campo_fid, filtro in preparados:
        camada.setDataSource(uri, camada.name(), "ogr")
        if not camada.isValid():
            raise RuntimeError(f"Não foi possível vincular {camada.name()} à cópia persistente.")
        estilo.writeToLayer(camada)
        camada.setMetadata(metadados)
        for k, v in propriedades.items():
            camada.setCustomProperty(k, v)
        if filtro and not camada.setSubsetString(filtro):
            raise RuntimeError(f"Os dados foram preservados, mas o filtro de {camada.name()} precisa ser reaplicado.")
        camada.setCustomProperty("vertia/persistida", True)
        indice_fid = camada.fields().indexFromName(campo_fid)
        camada.setEditorWidgetSetup(indice_fid, QgsEditorWidgetSetup("Hidden", {}))
        tabela = camada.attributeTableConfig()
        colunas = tabela.columns()
        for coluna in colunas:
            if coluna.name == campo_fid:
                coluna.hidden = True
        tabela.setColumns(colunas)
        camada.setAttributeTableConfig(tabela)
        camada.selectByIds([fids[i] for i in selecao if i in fids])
        mapas[camada.id()] = fids
    novos = {}
    ativo_anterior = estado.get("ativo")
    novo_ativo = ativo_anterior
    for chave, servico in estado["servicos"].items():
        servico = copy.deepcopy(servico)
        fids = mapas.get(servico.get("camada_id"), {})
        fid = servico.get("feicao_id")
        if servico.get("camada_id") in mapas and fid is not None and int(fid) not in fids:
            # Feições removidas não podem colidir com IDs novos do GeoPackage.
            estado.setdefault("historico_feicoes_removidas", []).append(servico)
            if ativo_anterior == chave:
                novo_ativo = None
            continue
        if fid is not None and int(fid) in fids:
            servico["feicao_id"] = fids[int(fid)]
        nova_chave = chave_servico(servico.get("camada_id", ""), servico.get("feicao_id"))
        novos[nova_chave] = servico
        if ativo_anterior == chave:
            novo_ativo = nova_chave
    estado["servicos"] = novos
    estado["ativo"] = novo_ativo
    for objeto in [*projeto.mapLayers().values(), *projeto.layoutManager().printLayouts()]:
        origem_id = objeto.customProperty("agrimensura/camada_origem_id", "")
        origem_fid = objeto.customProperty("agrimensura/feicao_origem_id", None)
        if origem_id not in mapas or origem_fid is None:
            continue  # Layouts antigos sem origem explícita continuam compatíveis.
        try:
            fid_anterior = int(origem_fid)
        except (TypeError, ValueError):
            continue  # Uma origem já removida não volta a apontar para outra feição.
        # O GeoPackage pode reutilizar o número de uma feição removida. Conservar
        # esse número ligaria a planta a outro imóvel; marcar a origem sem alvo.
        novo_fid = mapas[origem_id].get(fid_anterior, f"removida:{fid_anterior}")
        objeto.setCustomProperty("agrimensura/feicao_origem_id", novo_fid)
    gravar_estado(projeto, estado)
    nome_anterior = projeto.fileName()
    if hasattr(projeto, "setFilePathStorage") and hasattr(Qgis, "FilePathType"):
        projeto.setFilePathStorage(Qgis.FilePathType.Relative)
    else:
        projeto.writeEntry("Paths", "Absolute", False)
    if not projeto.write(str(destino)):
        projeto.setFileName(nome_anterior)
        raise RuntimeError("Os dados foram preservados, mas não foi possível gravar o arquivo do projeto QGIS.")
    return {"projeto": str(destino), "geopackage": str(dados_path) if dados_path else None,
            "camadas_persistidas": len(preparados), "mapas_fids": mapas}
