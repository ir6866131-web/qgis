"""Interface e lógica principal do processamento da poligonal."""
import math
import json
import os
import re
import traceback
from hashlib import sha256
from pathlib import Path
from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QComboBox, QLineEdit, QPushButton,
    QTextEdit, QFileDialog, QMessageBox, QDialogButtonBox, QCheckBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QLabel, QScrollArea, QWidget, QGridLayout, QTabWidget,
    QProgressDialog, QApplication, QHBoxLayout,
)
from qgis.PyQt.QtCore import Qt, QVariant, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.core import (
    QgsProject, QgsWkbTypes, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsFeature, QgsGeometry, QgsMessageLog, QgsPointXY, QgsUnitTypes,
    QgsVectorFileWriter, QgsVectorLayer, QgsField, Qgis, QgsApplication,
)
from qgis.gui import QgsProjectionSelectionWidget
from .memorial_builder import construir_memorial, exportar_docx, exportar_roteiro_csv
from .polygon_preview import PolygonOrderPreviewDialog
from .fieldbook import calcular_caderneta, ler_caderneta_csv, parse_angulo
from .quality_report import (
    montar_relatorio_tecnico, exportar_relatorio_json, formatar_relatorio_tecnico,
    validar_calculos, exportar_relatorio_html,
)
from .geometry_checks import inspecionar_geometria
from .client_registry import carregar_clientes, salvar_cliente
from .cadastral_import import mapear_atributos_cadastrais
from .crs_detection import detectar_utm
from .subdivision_workflow import anexar_desmembramento_aos_dados
from .service_store import (
    ler_estado, gravar_estado, chave_servico, capturar_perimetro,
    aplicar_perimetro, salvar_projeto_servico,
)


ROTULOS_CADASTRO = {
    "imovel": "Imóvel", "proprietario": "Proprietário / cliente", "cpf": "CPF / CNPJ",
    "telefone": "Telefone", "email": "E-mail", "endereco": "Endereço do cliente",
    "matricula": "Matrícula / cadastro", "municipio": "Município / UF",
    "cartorio": "Cartório (CNS)", "codigo_sncr": "Código INCRA / SNCR",
    "responsavel": "Responsável técnico", "crea": "Registro profissional",
    "formacao": "Formação", "art_rrt": "ART / RRT", "codigo_credenciado": "Credenciado INCRA",
    "fontes": "Fontes cartográficas", "data_referencia": "Data de referência",
}


def caminho_catalogo_clientes():
    return Path(QgsApplication.qgisSettingsDirPath()) / "vertia" / "clientes.json"


def src_projetado_metrico(crs):
    """Inclui SRCs personalizados e exclui graus, pés e coordenadas geocêntricas."""
    return (
        crs.isValid() and not crs.isGeographic()
        and crs.mapUnits() == QgsUnitTypes.DistanceUnit.DistanceMeters
        and crs.toWkt().lstrip().startswith(("PROJCS[", "PROJCRS[", "DERIVEDPROJCRS["))
    )


def azimute_dms(delta_e, delta_n):
    """Azimute 0° no norte, positivo no sentido horário, com arredondamento a segundo."""
    if not all(math.isfinite(v) for v in (delta_e, delta_n)) or (delta_e == 0 and delta_n == 0):
        raise ValueError("O azimute exige um alinhamento não nulo com coordenadas finitas.")
    graus = math.degrees(math.atan2(delta_e, delta_n)) % 360.0
    if graus >= 360.0:
        graus = 0.0
    segundos_total = int(round(graus * 3600)) % (360 * 3600)
    g, resto = divmod(segundos_total, 3600)
    m, s = divmod(resto, 60)
    return graus, f'{g:03d}°{m:02d}\'{s:02d}"'


def rumo_dms(azimute_graus):
    """Converte azimute contado do norte em rumo quadrantal (0° a 90°)."""
    azimute = float(azimute_graus)
    if not math.isfinite(azimute):
        raise ValueError("O azimute do rumo deve ser finito.")
    azimute %= 360.0
    if math.isclose(azimute, 0.0, abs_tol=1e-10) or math.isclose(azimute, 360.0, abs_tol=1e-10):
        return '000°00\'00" N'
    if math.isclose(azimute, 90.0, abs_tol=1e-10):
        return '090°00\'00" E'
    if math.isclose(azimute, 180.0, abs_tol=1e-10):
        return '000°00\'00" S'
    if math.isclose(azimute, 270.0, abs_tol=1e-10):
        return '090°00\'00" W'
    if azimute < 90.0:
        angulo, quadrante = azimute, 'NE'
    elif azimute < 180.0:
        angulo, quadrante = 180.0 - azimute, 'SE'
    elif azimute < 270.0:
        angulo, quadrante = azimute - 180.0, 'SW'
    else:
        angulo, quadrante = 360.0 - azimute, 'NW'
    segundos = int(round(angulo * 3600))
    graus, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    return f'{graus:03d}°{minutos:02d}\'{segundos:02d}" {quadrante}'


def processar_poligonal(
    feicao, crs_origem, crs_destino, prefixo="V", codigo_credenciado=None,
    tipo_vertice="V", sequencia_inicial=1,
):
    """Transforma e calcula geometria; espera uma única feição poligonal simples.

    Quando ``codigo_credenciado`` é informado, os vértices recebem o padrão
    ``CCCC-T-N`` usado pelo INCRA: código do credenciado, tipo e sequencial.
    O parâmetro ``prefixo`` é preservado para compatibilidade com chamadas
    antigas do plugin.
    """
    if not feicao or not feicao.hasGeometry() or feicao.geometry().isNull() or feicao.geometry().isEmpty():
        raise ValueError("A feição escolhida não possui uma geometria válida.")
    if QgsWkbTypes.geometryType(feicao.geometry().wkbType()) != QgsWkbTypes.GeometryType.PolygonGeometry:
        raise ValueError("A feição escolhida não é um polígono.")
    if not src_projetado_metrico(crs_destino):
        raise ValueError("O SRC de cálculo deve ser projetado, válido e ter unidade em metros.")
    if not crs_origem.isValid():
        raise ValueError("A camada de origem precisa ter um SRC válido antes da transformação.")
    geometria = QgsGeometry(feicao.geometry())
    if QgsWkbTypes.isCurvedType(geometria.wkbType()):
        raise ValueError("Limites curvos precisam ser convertidos em segmentos com critério técnico antes do cálculo.")
    if any(not math.isfinite(p.x()) or not math.isfinite(p.y()) for p in geometria.vertices()):
        raise ValueError("A geometria possui coordenadas não finitas.")
    if crs_origem != crs_destino:
        transformacao = QgsCoordinateTransform(crs_origem, crs_destino, QgsProject.instance())
        resultado = geometria.transform(transformacao)
        if resultado != 0:
            raise ValueError("Não foi possível transformar a geometria para o SRC de cálculo.")
    if any(not math.isfinite(p.x()) or not math.isfinite(p.y()) for p in geometria.vertices()):
        raise ValueError("A transformação produziu coordenadas não finitas; confira o SRC e a localização.")
    if geometria.isMultipart():
        raise ValueError("Polígonos multiparte não são suportados; separe a área antes de processar.")
    if not geometria.isGeosValid():
        raise ValueError("A poligonal possui geometria inválida. Corrija a topologia antes de processar.")
    poligono = geometria.asPolygon()
    if len(poligono) != 1:
        raise ValueError("Polígonos com furos não são suportados; trate os anéis internos antes de processar.")
    anel = poligono[0]
    if len(anel) < 4:
        raise ValueError("A poligonal precisa ter ao menos três vértices.")
    pontos = anel[:-1] if anel[0] == anel[-1] else anel
    indices_origem = {(p.x(), p.y()): i for i, p in enumerate(pontos)}
    if codigo_credenciado:
        codigo_credenciado = codigo_credenciado.upper().strip()
        tipo_vertice = tipo_vertice.upper().strip()
        if not re.fullmatch(r"[A-Z0-9]{4}", codigo_credenciado):
            raise ValueError("O código do credenciado deve possuir exatamente quatro caracteres alfanuméricos.")
        if tipo_vertice not in {"M", "P", "V"}:
            raise ValueError("O tipo de vértice deve ser M, P ou V.")
        if isinstance(sequencia_inicial, bool) or not isinstance(sequencia_inicial, int) or sequencia_inicial < 1:
            raise ValueError("A sequência inicial dos vértices deve ser maior que zero.")
        # A sequência das peças SIGEF começa no extremo norte e segue no
        # sentido horário. A geometria original do projeto permanece intacta;
        # apenas a ordem documental dos vértices e alinhamentos é normalizada.
        indice_norte = max(
            range(len(pontos)), key=lambda indice: (pontos[indice].y(), pontos[indice].x()),
        )
        pontos = pontos[indice_norte:] + pontos[:indice_norte]
        origem_e, origem_n = pontos[0].x(), pontos[0].y()
        area_anel = math.fsum(
            (pontos[i].x() - origem_e) * (pontos[(i + 1) % len(pontos)].y() - origem_n)
            - (pontos[(i + 1) % len(pontos)].x() - origem_e) * (pontos[i].y() - origem_n)
            for i in range(len(pontos))
        )
        if area_anel > 0:  # Shoelace positivo = anti-horário em E/N.
            pontos = [pontos[0], *reversed(pontos[1:])]
        vertices = [
            {
                "id": f"{codigo_credenciado}-{tipo_vertice}-{sequencia_inicial + indice}",
                "tipo": tipo_vertice,
                "norte": ponto.y(),
                "leste": ponto.x(),
            }
            for indice, ponto in enumerate(pontos)
        ]
    else:
        vertices = [
            {"id": f"{prefixo}-{i:02d}", "tipo": "", "norte": p.y(), "leste": p.x()}
            for i, p in enumerate(pontos, start=1)
        ]
    for vertice in vertices:
        vertice["indice_origem"] = indices_origem[(vertice["leste"], vertice["norte"])]
    segmentos = []
    for i, inicio in enumerate(vertices):
        fim = vertices[(i + 1) % len(vertices)]
        de = fim["leste"] - inicio["leste"]
        dn = fim["norte"] - inicio["norte"]
        distancia = math.hypot(de, dn)
        if not math.isfinite(distancia) or distancia <= 0:
            raise ValueError(f"Há vértices coincidentes: {inicio['id']} e {fim['id']}.")
        az, dms = azimute_dms(de, dn)
        segmentos.append({
            "inicio": inicio, "fim": fim, "distancia_m": distancia,
            "azimute_graus": az, "azimute_dms": dms,
            "rumo_dms": rumo_dms(az),
            "tipo_limite": "", "confrontante": "",
        })
    # Ângulo interno no vértice inicial de cada alinhamento, respeitando o
    # sentido (horário/anti-horário) do anel e também vértices côncavos.
    origem_e, origem_n = vertices[0]["leste"], vertices[0]["norte"]
    area_assinada = math.fsum(
        (vertices[i]["leste"] - origem_e) * (vertices[(i + 1) % len(vertices)]["norte"] - origem_n)
        - (vertices[(i + 1) % len(vertices)]["leste"] - origem_e) * (vertices[i]["norte"] - origem_n)
        for i in range(len(vertices))
    )
    sentido = 1 if area_assinada > 0 else -1
    for i, segmento in enumerate(segmentos):
        az_entrada = segmentos[i - 1]["azimute_graus"]
        diferenca = (segmento["azimute_graus"] - az_entrada + 180) % 360 - 180
        angulo = (180 + sentido * diferenca) % 360
        segundos = int(round(angulo * 3600)) % (360 * 3600)
        graus, resto = divmod(segundos, 3600)
        minutos, segundos = divmod(resto, 60)
        segmento["angulo_interno_graus"] = angulo
        segmento["angulo_interno_dms"] = f"{graus:03d}°{minutos:02d}'{segundos:02d}\""
    crs_geografico = QgsCoordinateReferenceSystem("EPSG:4674")
    transformacao_geo = QgsCoordinateTransform(crs_destino, crs_geografico, QgsProject.instance())
    for vertice in vertices:
        ponto_geo = transformacao_geo.transform(QgsPointXY(vertice["leste"], vertice["norte"]))
        if not all(math.isfinite(v) for v in (ponto_geo.x(), ponto_geo.y())):
            raise ValueError("Não foi possível obter coordenadas geográficas válidas em SIRGAS 2000.")
        vertice["latitude"] = ponto_geo.y()
        vertice["longitude"] = ponto_geo.x()
    area = geometria.area()
    if not math.isfinite(area) or area <= 0:
        raise ValueError("A poligonal tem área nula e não pode gerar memorial ou planta.")
    soma_angulos = math.fsum(s["angulo_interno_graus"] for s in segmentos)
    avisos = []
    if crs_destino.authid() in {"EPSG:3857", "EPSG:3395"}:
        avisos.append("O SRC Mercator selecionado pode distorcer medidas cadastrais; escolha uma projeção local adequada.")
    limites_src = crs_destino.bounds()
    if not limites_src.isEmpty():
        para_wgs84 = QgsCoordinateTransform(crs_destino, QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
        if any(not limites_src.contains(para_wgs84.transform(QgsPointXY(v["leste"], v["norte"]))) for v in vertices):
            avisos.append("Há vértices fora da área de uso do SRC de cálculo. Confira o fuso e a projeção antes de emitir peças.")
    return {
        "geometria": geometria, "vertices": vertices, "segmentos": segmentos,
        "area_m2": area, "area_ha": area / 10000.0, "perimetro_m": geometria.length(),
        "crs": crs_destino, "crs_authid": crs_destino.authid(), "crs_descricao": crs_destino.description(),
        "crs_referencia": crs_destino.geographicCrsAuthId() or "conforme SRC selecionado",
        "codigo_credenciado": codigo_credenciado or "", "sequencia_inicial": sequencia_inicial,
        "crs_wkt": crs_destino.toWkt(), "crs_origem_authid": crs_origem.authid(),
        "crs_origem_wkt": crs_origem.toWkt(),
        "anel_origem_servico": [[p.x(), p.y()] for p in feicao.geometry().asPolygon()[0][:-1]],
        "crs_geografico_authid": "EPSG:4674", "crs_geografico_descricao": "SIRGAS 2000",
        "metodo_calculo": "planar_no_src_projetado",
        "descricao_metodo_calculo": "Área, perímetro, distâncias e azimutes de quadrícula no SRC projetado; não equivalem ao SGL/Puissant do SIGEF.",
        "fingerprint_geometria": sha256(bytes(geometria.asWkb())).hexdigest(),
        "geometria_wkt": geometria.asWkt(17),
        "controle_geometrico": {
            "numero_vertices": len(vertices), "sentido": "anti-horario" if sentido == 1 else "horario",
            "soma_angulos_internos_graus": soma_angulos,
            "soma_teorica_angulos_graus": (len(vertices) - 2) * 180.0,
            "residuo_angular_geometrico_segundos": (soma_angulos - (len(vertices) - 2) * 180.0) * 3600.0,
        },
        "avisos_tecnicos": avisos,
    }


def campo_ordem_automatico(camada):
    """Encontra o campo mais provável para ordenar os vértices de uma camada."""
    nomes = {campo.name().casefold(): campo.name() for campo in camada.fields()}
    for candidato in ("ordem", "sequencia", "sequência", "seq", "numero", "número", "num", "vertice", "vértice"):
        if candidato in nomes:
            return nomes[candidato]
    return None


def ordenar_pontos_para_poligono(feicoes, campo_ordem=None):
    """Extrai e ordena pontos para formar o anel de uma poligonal.

    Um campo de ordem é a forma confiável de preservar o levantamento. Sem ele,
    a ordem é estimada pelo ângulo em torno do centróide, adequada apenas para
    contornos convexos ou aproximadamente convexos.
    """
    pontos = []
    for feicao in feicoes:
        if not feicao.hasGeometry() or feicao.geometry().isNull() or feicao.geometry().isEmpty():
            raise ValueError("Há uma feição de ponto sem geometria válida.")
        if QgsWkbTypes.geometryType(feicao.geometry().wkbType()) != QgsWkbTypes.GeometryType.PointGeometry:
            raise ValueError("A camada escolhida deve conter apenas geometrias de ponto.")
        if feicao.geometry().isMultipart():
            raise ValueError("Pontos multiparte não são suportados para criar a poligonal.")
        ponto = QgsPointXY(feicao.geometry().asPoint())
        if not math.isfinite(ponto.x()) or not math.isfinite(ponto.y()):
            raise ValueError("Há um ponto com coordenadas não finitas.")
        pontos.append((feicao, ponto))
    if len(pontos) < 3:
        raise ValueError("Selecione ou carregue pelo menos três pontos para criar a poligonal.")
    coordenadas = [(ponto.x(), ponto.y()) for _, ponto in pontos]
    if len(set(coordenadas)) != len(coordenadas):
        raise ValueError("Há pontos coincidentes. Remova ou corrija as duplicidades antes de criar a poligonal.")

    if campo_ordem:
        def chave(item):
            valor = item[0][campo_ordem]
            if valor is None or (hasattr(valor, "isNull") and valor.isNull()) or str(valor).strip() == "":
                raise ValueError(f"O campo de ordem '{campo_ordem}' possui valor vazio.")
            try:
                numero = float(str(valor).replace(",", "."))
            except (TypeError, ValueError):
                return (1, str(valor).casefold())
            if not math.isfinite(numero):
                raise ValueError(f"O campo de ordem '{campo_ordem}' possui valor não finito.")
            return (0, numero)
        ordenados = sorted(pontos, key=chave)
        chaves = [chave(item) for item in ordenados]
        if len(set(chaves)) != len(chaves):
            raise ValueError(f"O campo de ordem '{campo_ordem}' possui valores repetidos.")
        return [ponto for _, ponto in ordenados], campo_ordem

    centro_x = sum(ponto.x() for _, ponto in pontos) / len(pontos)
    centro_y = sum(ponto.y() for _, ponto in pontos) / len(pontos)
    ordenados = sorted(
        pontos,
        key=lambda item: math.atan2(item[1].y() - centro_y, item[1].x() - centro_x),
    )
    return [ponto for _, ponto in ordenados], None


def escolher_feicao_poligonal(camada):
    """Evita emitir documentos de um imóvel escolhido implicitamente."""
    if not camada or not camada.isValid():
        raise ValueError("Selecione uma camada poligonal válida.")
    selecionadas = camada.selectedFeatures()
    if len(selecionadas) > 1:
        raise ValueError("Selecione somente uma feição do imóvel para calcular.")
    if selecionadas:
        return selecionadas[0]
    feicoes = camada.getFeatures()
    primeira = next(feicoes, None)
    if primeira is None:
        raise ValueError("A camada não possui feições. Desenhe ou carregue a poligonal antes.")
    if next(feicoes, None) is not None:
        raise ValueError("A camada contém vários imóveis. Selecione a feição que deseja calcular.")
    return primeira


def _rejeitar_constante_json(valor):
    raise ValueError(f"Constante não finita em JSON: {valor}.")


def anexar_caderneta_aos_dados(dados, camada, feicao):
    """Só vincula resíduos à figura e ao SRC usados no ajuste original."""
    bruto = None
    if feicao.fields().indexFromName("agrimensura_caderneta") >= 0:
        bruto = feicao["agrimensura_caderneta"]
    if not isinstance(bruto, str) or not bruto:
        bruto = camada.customProperty("agrimensura/calculo_caderneta", "")
    if bruto:
        try:
            calculo = json.loads(bruto, parse_constant=_rejeitar_constante_json)
            if not isinstance(calculo, dict) or not isinstance(calculo.get("resumo"), dict):
                raise ValueError("Estrutura de caderneta inválida.")
            crs_ajuste = QgsCoordinateReferenceSystem(calculo.get("crs_wkt", ""))
            if (
                calculo.get("fingerprint_geometria") != dados["fingerprint_geometria"]
                or not crs_ajuste.isValid() or crs_ajuste != dados["crs"]
            ):
                dados["calculo_caderneta_historico"] = calculo
                dados["avisos_tecnicos"].append("A geometria ou o SRC mudou desde o ajuste da caderneta; os resíduos anteriores constam somente como histórico.")
                return
            resumo = calculo["resumo"]
            for chave in ("erro_angular_segundos", "erro_linear_m", "erro_leste_m", "erro_norte_m", "perimetro_m"):
                if not math.isfinite(float(resumo[chave])):
                    raise ValueError("O resumo da caderneta contém valores não finitos.")
            if resumo.get("precisao_relativa") is not None and (
                not math.isfinite(float(resumo["precisao_relativa"])) or float(resumo["precisao_relativa"]) <= 0
            ):
                raise ValueError("A precisão relativa da caderneta é inválida.")
            if not isinstance(resumo.get("metodo_ajuste"), str) or not resumo["metodo_ajuste"].strip():
                raise ValueError("O resumo da caderneta não registra o método de ajuste.")
            originais = calculo.get("vertices", [])
            if not isinstance(originais, list) or len(originais) != len(dados["vertices"]):
                raise ValueError("O número de vértices da memória de cálculo é incompatível com a figura.")
            codigos = [v["id"] for v in originais]
            if any(not isinstance(c, str) or not c.strip() for c in codigos) or len(set(codigos)) != len(codigos):
                raise ValueError("Os códigos da caderneta são inválidos.")
            dados["calculo_caderneta"] = calculo
            dados["fechamento_caderneta"] = calculo["resumo"]
            for vertice in dados["vertices"]:
                indice = vertice["indice_origem"]
                if indice < len(originais):
                    vertice["codigo_caderneta"] = originais[indice]["id"]
                    if not dados.get("codigo_credenciado"):
                        vertice["id"] = originais[indice]["id"]
            return
        except (ValueError, TypeError, KeyError, IndexError, OverflowError):
            dados["avisos_tecnicos"].append("Metadados de caderneta inválidos; revise o arquivo original antes de avaliar o fechamento.")
            return
    legado = camada.customProperty("agrimensura/fechamento_caderneta", "")
    if legado:
        try:
            dados["fechamento_caderneta_historico"] = json.loads(legado, parse_constant=_rejeitar_constante_json)
        except (ValueError, TypeError):
            pass
        dados["avisos_tecnicos"].append("O fechamento legado não tem vínculo verificável com esta geometria; reimporte a caderneta para rastrear o ajuste.")


class AgrimensuraDialog(QDialog):
    def __init__(self, iface):
        super().__init__(iface.mainWindow())
        self.iface, self.dados, self.layout_gerado = iface, None, None
        self.layout_tematico = None
        self.layout_para_pdf = None
        self.formato_layout_pdf = None
        self._restaurando_servico = True
        self._contexto_servico = None
        self._camada_observada = None
        self._origem_calculada = None
        self._cliente_id = None
        self._origens_cadastro = {}
        self._arquivo_clientes = caminho_catalogo_clientes()
        self.setWindowTitle("VÉRTIA — Memorial e Planta")
        tela = self.iface.mainWindow().screen().availableGeometry()
        largura = min(820, max(620, int(tela.width() * 0.82)))
        altura = min(700, max(500, int(tela.height() * 0.82)))
        self.resize(largura, altura)
        layout = QVBoxLayout(self)
        contexto = QFormLayout()
        layout.addLayout(contexto)
        formulario = QWidget(self)
        form = QFormLayout(formulario)
        formulario_cadastro = QWidget(self)
        cadastro = QFormLayout(formulario_cadastro)
        self.camadas = QComboBox()
        for camada in QgsProject.instance().mapLayers().values():
            if camada.type() == camada.VectorLayer and not camada.customProperty("agrimensura/layout_temporario", "") and QgsWkbTypes.geometryType(camada.wkbType()) == QgsWkbTypes.GeometryType.PolygonGeometry:
                self.camadas.addItem(camada.name(), camada.id())
        contexto.addRow("Imóvel na camada:", self.camadas)
        self.lista_clientes = QComboBox()
        cadastro.addRow("Clientes salvos:", self.lista_clientes)
        acoes_clientes = QHBoxLayout()
        self.carregar_cliente_btn = QPushButton("Carregar cliente")
        self.salvar_cliente_btn = QPushButton("Salvar novo cliente")
        self.novo_cliente_btn = QPushButton("Novo cliente")
        for botao in (self.carregar_cliente_btn, self.salvar_cliente_btn, self.novo_cliente_btn):
            acoes_clientes.addWidget(botao)
        cadastro.addRow(acoes_clientes)
        self.status_clientes = QLabel()
        self.status_clientes.setWordWrap(True)
        cadastro.addRow(self.status_clientes)
        self.camadas_pontos = QComboBox()
        for camada in QgsProject.instance().mapLayers().values():
            if camada.type() == camada.VectorLayer and not camada.customProperty("agrimensura/layout_temporario", "") and QgsWkbTypes.geometryType(camada.wkbType()) == QgsWkbTypes.GeometryType.PointGeometry:
                self.camadas_pontos.addItem(camada.name(), camada.id())
        self.campo_ordem = QComboBox()
        self.atualizar_campos_ordem()
        self.gerar_poligono_btn = QPushButton("Gerar polígono e calcular")
        self.planta_pontos_btn = QPushButton("Planta automática dos pontos")
        self.planta_pontos_btn.setToolTip(
            "Gera a poligonal a partir dos pontos, calcula azimutes/rumos/área/perímetro e cria a planta automática no Layout."
        )
        self.gerar_poligono_btn.setToolTip(
            "Usa os pontos selecionados (ou todos os pontos da camada) e cria uma nova camada poligonal. "
            "Confira e, se necessário, reordene os pontos na prévia antes de confirmar."
        )
        form.addRow("Camada de pontos:", self.camadas_pontos)
        form.addRow("Campo de ordem dos pontos:", self.campo_ordem)
        form.addRow("Poligonal automática:", self.gerar_poligono_btn)
        form.addRow("Planta automática (pontos):", self.planta_pontos_btn)
        self.caderneta_btn = QPushButton("Importar caderneta CSV e ajustar")
        self.caderneta_btn.setToolTip(
            "Lê ângulos internos e distâncias horizontais, verifica o fechamento e "
            "aplica a compensação angular e linear pelo método de Bowditch."
        )
        form.addRow("Caderneta de campo:", self.caderneta_btn)
        self.conferir_geometria_btn = QPushButton("Conferir geometria do imóvel")
        self.conferir_geometria_btn.clicked.connect(self.conferir_geometria)
        form.addRow(self.conferir_geometria_btn)
        self.src_calculo = QgsProjectionSelectionWidget(self)
        crs_projeto = QgsProject.instance().crs()
        crs_padrao = (
            crs_projeto
            if src_projetado_metrico(crs_projeto)
            else QgsCoordinateReferenceSystem("EPSG:31983")
        )
        self.src_calculo.setCrs(crs_padrao)
        self.src_calculo.setToolTip(
            "Selecione o SRC projetado adequado ao imóvel. O cálculo exige unidade em metros."
        )
        form.addRow("SRC projetado de cálculo:", self.src_calculo)
        self.usar_utm_btn = QPushButton("Usar UTM detectado")
        self.usar_utm_btn.setToolTip("Determina o fuso pela geometria do imóvel e aplica a sugestão somente ao SRC de cálculo.")
        form.addRow("Fuso pela localização:", self.usar_utm_btn)
        self.status_utm = QLabel()
        self.status_utm.setWordWrap(True)
        form.addRow(self.status_utm)
        self.imovel, self.proprietario, self.responsavel = QLineEdit(), QLineEdit(), QLineEdit()
        cadastro.addRow("Imóvel:", self.imovel)
        cadastro.addRow("Proprietário / cliente:", self.proprietario)
        form.addRow("Responsável técnico:", self.responsavel)
        self.matricula, self.municipio, self.art_rrt = QLineEdit(), QLineEdit(), QLineEdit()
        self.cpf = QLineEdit()
        self.cartorio = QLineEdit()
        self.codigo_sncr = QLineEdit()
        self.crea = QLineEdit()
        self.formacao = QLineEdit()
        self.telefone, self.email_cliente, self.endereco_cliente = QLineEdit(), QLineEdit(), QLineEdit()
        self.matricula.setPlaceholderText("Opcional: matrícula, CCIR ou código interno")
        self.municipio.setPlaceholderText("Opcional: município / UF")
        self.art_rrt.setPlaceholderText("Opcional: número da ART ou RRT")
        self.fontes_dados = QLineEdit()
        self.fontes_dados.setPlaceholderText("Ex.: GNSS RTK, CAR/SICAR, MDE, imagem orbital")
        self.data_referencia = QLineEdit()
        self.data_referencia.setPlaceholderText("Ex.: 15/09/2026")
        cadastro.addRow("CPF / CNPJ:", self.cpf)
        cadastro.addRow("Telefone:", self.telefone)
        cadastro.addRow("E-mail:", self.email_cliente)
        cadastro.addRow("Endereço do cliente:", self.endereco_cliente)
        cadastro.addRow("Matrícula / cadastro:", self.matricula)
        cadastro.addRow("Município / UF:", self.municipio)
        form.addRow("ART / RRT:", self.art_rrt)
        cadastro.addRow("Cartório (CNS):", self.cartorio)
        cadastro.addRow("Código INCRA / SNCR:", self.codigo_sncr)
        form.addRow("CREA:", self.crea)
        form.addRow("Formação:", self.formacao)
        form.addRow("Fontes cartográficas:", self.fontes_dados)
        form.addRow("Data de referência:", self.data_referencia)
        self.preencher_atributos_btn = QPushButton("Conferir e preencher pelos atributos da camada")
        cadastro.addRow(self.preencher_atributos_btn)
        self.status_atributos = QLabel("Selecione uma feição. Atributos reconhecidos preenchem campos vazios de novos serviços.")
        self.status_atributos.setWordWrap(True)
        cadastro.addRow(self.status_atributos)
        self.formato_folha = QComboBox()
        self.formato_folha.addItem("Automática — folha ideal para o imóvel", "Automática")
        for formato in ("A4", "A3", "A2", "A1", "A0"):
            self.formato_folha.addItem(formato, formato)
        self.formato_folha.setCurrentIndex(self.formato_folha.findData("A3"))
        self.formato_folha.setToolTip(
            "Redimensiona a planta e o roteiro para a folha escolhida. Automática escolhe a "
            "menor folha legível para o tamanho do imóvel. A3 mantém o modelo de referência; "
            "A3 ou maior é recomendado para leitura confortável do roteiro completo."
        )
        form.addRow("Formato da folha:", self.formato_folha)
        self.orientacao_folha = QComboBox()
        for orientacao in ("Automática", "Retrato", "Paisagem"):
            self.orientacao_folha.addItem(orientacao, orientacao)
        self.orientacao_folha.setToolTip(
            "Define a orientação das novas plantas. Automática escolhe o melhor encaixe "
            "entre retrato e paisagem para o imóvel e o tamanho da folha."
        )
        form.addRow("Orientação da folha:", self.orientacao_folha)
        self.codigo_credenciado = QLineEdit()
        self.codigo_credenciado.setMaxLength(4)
        self.codigo_credenciado.setPlaceholderText("Ex.: ABCD")
        self.codigo_credenciado.setToolTip("Código de quatro caracteres atribuído pelo INCRA ao profissional credenciado.")
        self.tipo_vertice = QComboBox()
        self.tipo_vertice.addItem("V - Virtual", "V")
        self.tipo_vertice.addItem("M - Marco", "M")
        self.tipo_vertice.addItem("P - Ponto", "P")
        self.sequencia_inicial = QLineEdit("1")
        self.sequencia_inicial.setToolTip("Primeiro número disponível na sequência de vértices do credenciado.")
        form.addRow("Código do credenciado INCRA (opcional):", self.codigo_credenciado)
        form.addRow("Tipo inicial dos vértices:", self.tipo_vertice)
        form.addRow("Sequência inicial:", self.sequencia_inicial)
        area_formulario = QScrollArea(self)
        area_formulario.setWidgetResizable(True)
        area_formulario.setFrameShape(QScrollArea.Shape.NoFrame)
        area_formulario.setWidget(formulario)
        area_cadastro = QScrollArea(self)
        area_cadastro.setWidgetResizable(True)
        area_cadastro.setFrameShape(QScrollArea.Shape.NoFrame)
        area_cadastro.setWidget(formulario_cadastro)
        self.abas = QTabWidget(self)
        self.abas.addTab(area_cadastro, "Dados cadastrais")
        self.abas.addTab(area_formulario, "Dados do levantamento")
        resultados = QWidget(self)
        self.aba_resultados = resultados
        layout_resultados = QVBoxLayout(resultados)
        self.abas.addTab(resultados, "Resultados e documentos")
        self.aba_desmembramento = QWidget(self)
        desm_layout = QVBoxLayout(self.aba_desmembramento)
        desm_titulo = QLabel("Desmembramento do imóvel")
        desm_titulo.setStyleSheet("font-size:17px; font-weight:600; color:#344D42;")
        desm_layout.addWidget(desm_titulo)
        desm_texto = QLabel("Divida a matriz por linhas de corte ou áreas desejadas. Confira a prévia e o balanço antes de criar as parcelas. Depois, complete os dados e exporte as peças de todas as partes.")
        desm_texto.setWordWrap(True)
        desm_layout.addWidget(desm_texto)
        self.desmembrar_btn = QPushButton("Desmembrar imóvel / conferir prévia")
        self.desmembrar_btn.clicked.connect(self.desmembrar_imovel)
        desm_layout.addWidget(self.desmembrar_btn)
        self.pecas_parcelas_btn = QPushButton("Exportar peças de todas as parcelas")
        self.pecas_parcelas_btn.clicked.connect(self.exportar_pecas_desmembramento)
        desm_layout.addWidget(self.pecas_parcelas_btn)
        self.resumo_desmembramento = QTextEdit(self)
        self.resumo_desmembramento.setReadOnly(True)
        self.resumo_desmembramento.setPlainText("Selecione a matriz em Dados do levantamento e use Desmembrar imóvel. A camada original será preservada.\n\nPara retomar uma operação, selecione sua camada de parcelas; o botão de exportação confere novamente o conjunto completo.")
        desm_layout.addWidget(self.resumo_desmembramento, 1)
        self.abas.addTab(self.aba_desmembramento, "Desmembramento")
        layout.addWidget(self.abas, 1)
        calcular_dados = QPushButton("Calcular e conferir resultados")
        calcular_dados.clicked.connect(self.calcular)
        calcular_dados.setDefault(True)
        self.calcular_principal_btn = calcular_dados
        self.tematico_btn = QPushButton("Criar mapa temático")
        self.tematico_btn.setToolTip(
            "Cria uma prancha a partir de um tema salvo no QGIS, mantendo as camadas e a simbologia do tema."
        )
        self.tematico_btn.clicked.connect(self.criar_layout_tematico)
        layout_resultados.addWidget(self.tematico_btn)
        self.auto_btn = QPushButton("Prancha automática (1 clique)")
        self.auto_btn.setToolTip(
            "Escolhe a folha ideal para o tamanho do imóvel, encaixa o mapa na forma do "
            "polígono (inclusive tiras estreitas), gera a planta completa e abre o "
            "designer do QGIS para conferência."
        )
        self.auto_btn.clicked.connect(self.prancha_automatica)
        layout_resultados.addWidget(self.auto_btn)
        acoes = QGridLayout()
        for indice, (atributo, texto) in enumerate((
            ("calcular_btn", "Calcular"), ("limites_btn", "Editar limites e confrontantes"),
            ("txt_btn", "Exportar memorial Word"), ("csv_btn", "Exportar roteiro CSV"),
            ("layout_btn", "Criar planta no Layout"), ("atualizar_planta_btn", "Atualizar Planta"),
            ("pdf_btn", "Exportar último layout PDF (300 dpi)"), ("curvas_btn", "Gerar curvas de nível"),
            ("relatorio_btn", "Conferir / exportar relatório técnico"), ("checklist_btn", "Checklist técnico"),
            ("salvar_servico_btn", "Salvar serviço e projeto"),
        )):
            botao = QPushButton(texto)
            setattr(self, atributo, botao)
            acoes.addWidget(botao, indice // 2, indice % 2)
        self.calcular_btn.clicked.connect(self.calcular)
        self.gerar_poligono_btn.clicked.connect(self.gerar_poligono_dos_pontos)
        self.planta_pontos_btn.clicked.connect(self.planta_automatica_dos_pontos)
        self.caderneta_btn.clicked.connect(self.importar_caderneta)
        self.camadas_pontos.currentIndexChanged.connect(self.atualizar_campos_ordem)
        self.txt_btn.clicked.connect(self.exportar_memorial)
        self.csv_btn.clicked.connect(self.exportar_roteiro)
        self.limites_btn.clicked.connect(self.editar_limites_confrontantes)
        self.layout_btn.clicked.connect(self.criar_layout)
        self.atualizar_planta_btn.clicked.connect(self.atualizar_planta)
        self.pdf_btn.clicked.connect(self.exportar_pdf)
        self.curvas_btn.clicked.connect(self.gerar_curvas_nivel)
        self.checklist_btn.clicked.connect(self.mostrar_checklist_tecnico)
        self.relatorio_btn.clicked.connect(self.conferir_relatorio_tecnico)
        self.carregar_cliente_btn.clicked.connect(self.carregar_cliente)
        self.salvar_cliente_btn.clicked.connect(self.salvar_cliente)
        self.novo_cliente_btn.clicked.connect(self.novo_cliente)
        self.preencher_atributos_btn.clicked.connect(self.preencher_atributos)
        self.usar_utm_btn.clicked.connect(self.usar_utm_detectado)
        self.camadas.currentIndexChanged.connect(self._trocar_servico)
        self.src_calculo.crsChanged.connect(self._invalidar_calculo)
        self.codigo_credenciado.textChanged.connect(self._invalidar_calculo)
        self.tipo_vertice.currentIndexChanged.connect(self._invalidar_calculo)
        self.sequencia_inicial.textChanged.connect(self._invalidar_calculo)
        layout_resultados.addLayout(acoes)
        self.saida = QTextEdit(); self.saida.setReadOnly(True); layout_resultados.addWidget(self.saida, 1)
        self.resumo_validacao = QLabel()
        self.resumo_validacao.setWordWrap(True)
        layout_resultados.addWidget(self.resumo_validacao)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        botoes.button(QDialogButtonBox.StandardButton.Close).setText("Fechar")
        botoes.rejected.connect(self.reject)
        rodape = QHBoxLayout()
        rodape.addWidget(calcular_dados)
        rodape.addStretch()
        rodape.addWidget(botoes)
        layout.addLayout(rodape)
        self.salvar_servico_btn.clicked.connect(self.salvar_servico)
        self.salvar_servico_btn.setToolTip("Grava o projeto QGIS e guarda as camadas temporárias do serviço em GeoPackage ao lado dele.")
        self._campos_servico = {
            "imovel": self.imovel, "proprietario": self.proprietario, "responsavel": self.responsavel,
            "matricula": self.matricula, "municipio": self.municipio, "art_rrt": self.art_rrt,
            "cpf": self.cpf, "cartorio": self.cartorio, "codigo_sncr": self.codigo_sncr,
            "crea": self.crea, "formacao": self.formacao, "codigo_credenciado": self.codigo_credenciado,
            "fontes": self.fontes_dados, "data_referencia": self.data_referencia,
            "telefone": self.telefone, "email": self.email_cliente, "endereco": self.endereco_cliente,
        }
        for campo in self._campos_servico.values():
            campo.textChanged.connect(self._guardar_servico)
        self.formato_folha.currentIndexChanged.connect(self._guardar_servico)
        self.orientacao_folha.currentIndexChanged.connect(self._guardar_servico)
        self.camadas_pontos.currentIndexChanged.connect(self._guardar_servico)
        self.campo_ordem.currentIndexChanged.connect(self._guardar_servico)
        estado = ler_estado(QgsProject.instance())
        ativo = estado["servicos"].get(estado.get("ativo"), {})
        indice = self.camadas.findData(ativo.get("camada_id"))
        if indice >= 0:
            self.camadas.setCurrentIndex(indice)
            camada = QgsProject.instance().mapLayer(ativo["camada_id"])
            fid = ativo.get("feicao_id")
            if camada and not camada.selectedFeatureCount() and fid is not None and camada.getFeature(int(fid)).isValid():
                camada.selectByIds([int(fid)])
        self._restaurando_servico = False
        self._atualizar_lista_clientes()
        self._trocar_servico()
        QgsProject.instance().aboutToBeCleared.connect(self._fechar_por_troca_de_projeto)

    def _atualizar_lista_clientes(self, cliente_id=None):
        self.lista_clientes.clear()
        self.lista_clientes.addItem("Selecione um cliente", None)
        try:
            self._clientes = carregar_clientes(self._arquivo_clientes)
            for cliente in self._clientes:
                complemento = " — " + cliente["documento"] if cliente.get("documento") else ""
                self.lista_clientes.addItem(cliente["nome"] + complemento, cliente["id"])
            self.status_clientes.setText("Cadastros disponíveis neste perfil do QGIS, inclusive em outros projetos.")
            if cliente_id:
                self.lista_clientes.setCurrentIndex(max(0, self.lista_clientes.findData(cliente_id)))
        except (OSError, ValueError, TypeError) as erro:
            self._clientes = []
            self.status_clientes.setText(f"Não foi possível ler o catálogo de clientes: {erro}")

    def _dados_cliente(self):
        return {"nome": self.proprietario.text().strip(), "documento": self.cpf.text().strip(),
            "telefone": self.telefone.text().strip(), "email": self.email_cliente.text().strip(),
            "endereco": self.endereco_cliente.text().strip()}

    def salvar_cliente(self):
        try:
            cliente = salvar_cliente(self._arquivo_clientes, self._dados_cliente(), self._cliente_id)
            self._cliente_id = cliente["id"]
            self._atualizar_lista_clientes(cliente["id"])
            self.salvar_cliente_btn.setText("Atualizar cliente")
            self.status_clientes.setText("Cliente salvo. Os dados do imóvel permanecem vinculados ao serviço atual.")
            return True
        except (OSError, ValueError, TypeError) as erro:
            QMessageBox.warning(self, "Salvar cliente", str(erro))
            return False

    def novo_cliente(self):
        self._cliente_id = None
        self.lista_clientes.setCurrentIndex(0)
        self.salvar_cliente_btn.setText("Salvar novo cliente")
        self._aplicar_campos({campo: "" for campo in ("proprietario", "cpf", "telefone", "email", "endereco")})
        self.status_clientes.setText("Preencha os dados da pessoa e use Salvar novo cliente.")

    def carregar_cliente(self):
        cliente_id = self.lista_clientes.currentData()
        if not cliente_id:
            QMessageBox.information(self, "Carregar cliente", "Selecione um cliente salvo.")
            return False
        try:
            clientes = carregar_clientes(self._arquivo_clientes)
            cliente = next((item for item in clientes if item["id"] == cliente_id), None)
            if not cliente:
                raise ValueError("O cadastro selecionado não está mais no catálogo. Atualize a lista e escolha novamente.")
            propostos = {"proprietario": cliente["nome"], "cpf": cliente["documento"],
                "telefone": cliente["telefone"], "email": cliente["email"], "endereco": cliente["endereco"]}
            escolhidos = self._revisar_preenchimento(propostos, titulo="Carregar cadastro do cliente", substituir=True)
            if escolhidos is None:
                return False
            self._aplicar_campos(escolhidos)
            self._cliente_id = cliente_id if self._dados_cliente() == {k: cliente[k] for k in self._dados_cliente()} else None
            self.salvar_cliente_btn.setText("Atualizar cliente" if self._cliente_id else "Salvar novo cliente")
            self.status_clientes.setText("Dados selecionados do cliente aplicados ao serviço atual.")
            return True
        except (OSError, ValueError, TypeError) as erro:
            QMessageBox.warning(self, "Carregar cliente", str(erro))
            return False

    def _revisar_preenchimento(self, dados, origens=None, titulo="Conferir atributos da camada", substituir=False):
        dialogo = QDialog(self)
        dialogo.setWindowTitle(titulo)
        dialogo.resize(760, 400)
        conteudo = QVBoxLayout(dialogo)
        orientacao = QLabel("Confira os valores e marque os campos que deseja aplicar.")
        orientacao.setWordWrap(True)
        conteudo.addWidget(orientacao)
        linhas = [(nome, str(valor)) for nome, valor in dados.items()
                  if nome in self._campos_servico and not self._campos_servico[nome].isReadOnly()]
        tabela = QTableWidget(len(linhas), 5, dialogo)
        tabela.setHorizontalHeaderLabels(["Usar", "Campo", "Valor atual", "Valor proposto", "Origem"])
        for i, (nome, valor) in enumerate(linhas):
            atual = self._campos_servico[nome].text().strip()
            escolha = QTableWidgetItem()
            escolha.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            escolha.setCheckState(Qt.CheckState.Checked if substituir or not atual else Qt.CheckState.Unchecked)
            tabela.setItem(i, 0, escolha)
            textos = (ROTULOS_CADASTRO.get(nome, nome), atual, valor, ", ".join((origens or {}).get(nome, [])))
            for coluna, texto in enumerate(textos, 1):
                item = QTableWidgetItem(texto)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                tabela.setItem(i, coluna, item)
        tabela.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        tabela.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        conteudo.addWidget(tabela)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        botoes.button(QDialogButtonBox.StandardButton.Ok).setText("Aplicar selecionados")
        botoes.accepted.connect(dialogo.accept)
        botoes.rejected.connect(dialogo.reject)
        conteudo.addWidget(botoes)
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return None
        return {nome: valor for i, (nome, valor) in enumerate(linhas)
                if tabela.item(i, 0).checkState() == Qt.CheckState.Checked}

    def _aplicar_campos(self, valores, origens=None):
        restaurando = self._restaurando_servico
        codigo_anterior = self.codigo_credenciado.text()
        self._restaurando_servico = True
        try:
            for nome, valor in valores.items():
                campo = self._campos_servico.get(nome)
                if campo is None or campo.isReadOnly():
                    continue
                campo.setText(str(valor))
                if origens and nome in origens:
                    self._origens_cadastro[nome] = {"atributos": list(origens[nome]), "valor": str(valor).strip()}
                else:
                    self._origens_cadastro.pop(nome, None)
        finally:
            self._restaurando_servico = restaurando
        if not restaurando:
            if self.codigo_credenciado.text() != codigo_anterior:
                self._invalidar_calculo()
            else:
                self._guardar_servico()

    def _atributos_reconhecidos(self, feicao):
        atributos = {}
        for campo in feicao.fields():
            valor = feicao[campo.name()]
            if isinstance(valor, QVariant) and (valor.isNull() or not valor.isValid()):
                valor = None
            atributos[campo.name()] = valor
        return mapear_atributos_cadastrais(atributos)

    def _preencher_atributos_vazios(self, feicao):
        resultado = self._atributos_reconhecidos(feicao)
        valores = {nome: valor for nome, valor in resultado["dados"].items()
                   if nome in self._campos_servico and not self._campos_servico[nome].isReadOnly()
                   and not self._campos_servico[nome].text().strip()}
        self._aplicar_campos(valores, resultado["origens"])
        self._informar_atributos(resultado, len(valores))

    def _informar_atributos(self, resultado, quantidade):
        texto = f"{quantidade} campo(s) preenchido(s) a partir dos atributos da feição."
        if resultado["ambiguidades"]:
            texto += " Valores conflitantes não preenchidos: " + ", ".join(
                ROTULOS_CADASTRO.get(nome, nome) for nome in resultado["ambiguidades"]) + ". Confira os atributos da camada."
        elif not resultado["dados"]:
            texto = "Nenhum atributo cadastral reconhecido nesta feição. Preencha os campos disponíveis manualmente."
        self.status_atributos.setText(texto)

    def preencher_atributos(self):
        try:
            camada = QgsProject.instance().mapLayer(self.camadas.currentData())
            feicao = escolher_feicao_poligonal(camada)
            resultado = self._atributos_reconhecidos(feicao)
            self._informar_atributos(resultado, 0)
            if not resultado["dados"]:
                return False
            valores = self._revisar_preenchimento(resultado["dados"], resultado["origens"])
            if valores is None:
                return False
            self._aplicar_campos(valores, resultado["origens"])
            self._informar_atributos(resultado, len(valores))
            return True
        except (ValueError, RuntimeError, TypeError) as erro:
            QMessageBox.warning(self, "Atributos da camada", str(erro))
            return False

    def _sugestao_utm(self):
        camada = QgsProject.instance().mapLayer(self.camadas.currentData())
        feicao = escolher_feicao_poligonal(camada)
        return detectar_utm(feicao.geometry(), camada.crs(), QgsProject.instance())

    def _atualizar_sugestao_utm(self):
        try:
            sugestao = self._sugestao_utm()
            texto = "Sugestão: " + sugestao["crs"].description() + ". Use o botão para aplicar ao cálculo."
            if sugestao.get("avisos"):
                texto += " " + " ".join(sugestao["avisos"])
            self.status_utm.setText(texto)
            self.usar_utm_btn.setEnabled(True)
        except (ValueError, RuntimeError, TypeError) as erro:
            self.status_utm.setText(str(erro))
            self.usar_utm_btn.setEnabled(False)
        except Exception as erro:
            self.status_utm.setText("Sugestão UTM indisponível. Selecione o SRC de cálculo no seletor do QGIS.")
            self.usar_utm_btn.setEnabled(False)
            QgsMessageLog.logMessage(str(erro), "VÉRTIA", Qgis.MessageLevel.Warning)

    def usar_utm_detectado(self):
        try:
            sugestao = self._sugestao_utm()
            self.src_calculo.setCrs(sugestao["crs"])
            self._atualizar_sugestao_utm()
            if sugestao.get("avisos"):
                self.iface.messageBar().pushWarning("Conferir fuso UTM", " ".join(sugestao["avisos"]))
            else:
                self.iface.messageBar().pushSuccess("Fuso UTM", sugestao["crs"].description())
            return True
        except (ValueError, RuntimeError, TypeError) as erro:
            QMessageBox.warning(self, "Detectar fuso UTM", str(erro))
            return False

    def _guardar_servico(self, *args):
        if self._restaurando_servico or self._contexto_servico is None:
            return
        projeto = QgsProject.instance()
        camada_id, fid = self._contexto_servico
        chave = chave_servico(camada_id, fid)
        estado = ler_estado(projeto)
        servico = dict(estado["servicos"].get(chave, {}))
        self._origens_cadastro = {nome: origem for nome, origem in self._origens_cadastro.items()
            if nome in self._campos_servico and isinstance(origem, dict)
            and self._campos_servico[nome].text().strip() == origem.get("valor")}
        servico.update({"camada_id": camada_id, "feicao_id": fid, "identificacao": self._identificacao(),
            "origens_cadastro": self._origens_cadastro,
            "opcoes": {"crs_wkt": self.src_calculo.crs().toWkt(), "tipo_vertice": self.tipo_vertice.currentData(),
                "sequencia_inicial": self.sequencia_inicial.text(), "formato_folha": self.formato_folha.currentData(),
                "orientacao_folha": self.orientacao_folha.currentData(),
                "camada_pontos_id": self.camadas_pontos.currentData(), "campo_ordem": self.campo_ordem.currentData()}})
        if self.dados and self.dados.get("camada_origem_id") == camada_id and self.dados.get("feicao_origem_id") == fid:
            camada = projeto.mapLayer(camada_id)
            feicao = camada.getFeature(fid) if camada and fid is not None else None
            if feicao and feicao.isValid():
                servico["perimetro"] = capturar_perimetro(self.dados, feicao, camada.crs())
        estado["servicos"][chave] = servico
        estado["ativo"] = chave
        gravar_estado(projeto, estado)

    def conferir_geometria(self):
        try:
            camada = QgsProject.instance().mapLayer(self.camadas.currentData())
            feicao = escolher_feicao_poligonal(camada)
            achados = inspecionar_geometria(feicao, camada.crs(), self.src_calculo.crs())
            if achados:
                texto = "\n".join(("ERRO: " if item["bloqueante"] else "ATENÇÃO: ") + item["descricao"] for item in achados)
                QMessageBox.warning(self, "Conferência geométrica", texto)
            else:
                QMessageBox.information(self, "Conferência geométrica", "Nenhuma inconsistência geométrica detectada para o cálculo planimétrico.")
            return achados
        except (ValueError, RuntimeError, TypeError) as erro:
            QMessageBox.warning(self, "Conferência geométrica", str(erro))
            return None

    def _desconectar_camada_observada(self):
        if self._camada_observada is None:
            return
        for sinal, callback in (
            ("selectionChanged", self._trocar_servico),
            ("geometryChanged", self._invalidar_calculo),
            ("crsChanged", self._invalidar_calculo),
            ("dataChanged", self._invalidar_calculo),
            ("featureDeleted", self._invalidar_calculo),
            ("attributeValueChanged", self._invalidar_calculo),
        ):
            try:
                getattr(self._camada_observada, sinal).disconnect(callback)
            except (TypeError, RuntimeError):
                pass
        self._camada_observada = None

    def _limpar_referencias_layout(self):
        # As plantas continuam no projeto, mas deixam de ser alvo deste serviço.
        self.layout_gerado = None
        self.layout_tematico = None
        self.layout_para_pdf = None
        self.formato_layout_pdf = None

    def _trocar_servico(self, *args):
        if self._restaurando_servico:
            return
        self._guardar_servico()
        projeto = QgsProject.instance()
        camada = projeto.mapLayer(self.camadas.currentData())
        self._desconectar_camada_observada()
        self._camada_observada = camada
        if camada:
            camada.selectionChanged.connect(self._trocar_servico)
            camada.geometryChanged.connect(self._invalidar_calculo)
            camada.crsChanged.connect(self._invalidar_calculo)
            camada.dataChanged.connect(self._invalidar_calculo)
            camada.featureDeleted.connect(self._invalidar_calculo)
            camada.attributeValueChanged.connect(self._invalidar_calculo)
        fid = None
        if camada:
            selecionadas = camada.selectedFeatures()
            if len(selecionadas) == 1:
                fid = selecionadas[0].id()
            elif not selecionadas and camada.featureCount() == 1:
                fid = next(camada.getFeatures()).id()
        novo_contexto = (camada.id() if camada else "", fid)
        if novo_contexto != self._contexto_servico:
            self._limpar_referencias_layout()
        self._contexto_servico = novo_contexto
        estado = ler_estado(projeto)
        chave = chave_servico(*self._contexto_servico)
        servico = estado["servicos"].get(chave, {})
        if not servico and fid is not None and camada and "vertia_desmembramento" in camada.fields().names():
            from .subdivision_delivery import registro_da_parcela
            servico = registro_da_parcela(camada, camada.getFeature(fid)) or {}
            if servico:
                estado["servicos"][chave] = servico
                gravar_estado(projeto, estado)
        cadastro_restaurado = bool(servico)
        if not servico and fid is not None:
            chave_rascunho = chave_servico(self._contexto_servico[0], None)
            servico = estado["servicos"].pop(chave_rascunho, {})
            if servico:
                servico = dict(servico, feicao_id=fid)
                estado["servicos"][chave] = servico
                estado["ativo"] = chave
                gravar_estado(projeto, estado)
        if not servico and self._contexto_servico[0]:
            servico = estado["servicos"].pop(chave_servico("", None), {})
            if servico:
                servico = dict(servico, camada_id=self._contexto_servico[0], feicao_id=fid)
                estado["servicos"][chave] = servico
                estado["ativo"] = chave
                gravar_estado(projeto, estado)
        self._restaurando_servico = True
        try:
            self._cliente_id = None
            self.salvar_cliente_btn.setText("Salvar novo cliente")
            self.lista_clientes.setCurrentIndex(0)
            origens = servico.get("origens_cadastro", {})
            self._origens_cadastro = dict(origens) if isinstance(origens, dict) else {}
            compartilhados = bool(camada and "vertia_desmembramento" in camada.fields().names() and fid is not None)
            self.codigo_credenciado.setReadOnly(compartilhados)
            self.sequencia_inicial.setReadOnly(compartilhados)
            self.tipo_vertice.setEnabled(not compartilhados)
            for nome, campo in self._campos_servico.items():
                campo.setText(str(servico.get("identificacao", {}).get(nome, "")))
            if not cadastro_restaurado and fid is not None and camada:
                self._preencher_atributos_vazios(camada.getFeature(fid))
            elif cadastro_restaurado:
                self.status_atributos.setText("Cadastro restaurado do serviço. Use Conferir e preencher para revisar os atributos atuais da camada.")
            else:
                self.status_atributos.setText("Selecione uma única feição para consultar seus atributos cadastrais.")
            opcoes = servico.get("opcoes", {})
            crs = QgsCoordinateReferenceSystem(opcoes.get("crs_wkt", ""))
            if crs.isValid():
                self.src_calculo.setCrs(crs)
            self.tipo_vertice.setCurrentIndex(max(0, self.tipo_vertice.findData(opcoes.get("tipo_vertice", "V"))))
            self.sequencia_inicial.setText(str(opcoes.get("sequencia_inicial", "1")))
            self.formato_folha.setCurrentIndex(max(0, self.formato_folha.findData(opcoes.get("formato_folha", "A3"))))
            orientacao = opcoes.get("orientacao_folha", "Paisagem" if servico else "Automática")
            indice_orientacao = self.orientacao_folha.findData(orientacao)
            if indice_orientacao < 0:
                indice_orientacao = self.orientacao_folha.findData("Paisagem")
            self.orientacao_folha.setCurrentIndex(indice_orientacao)
            indice_pontos = self.camadas_pontos.findData(opcoes.get("camada_pontos_id"))
            if indice_pontos >= 0:
                self.camadas_pontos.setCurrentIndex(indice_pontos)
            self.campo_ordem.setCurrentIndex(max(0, self.campo_ordem.findData(opcoes.get("campo_ordem"))))
            self.dados = None
            self.saida.clear()
            self.resumo_validacao.clear()
        finally:
            self._restaurando_servico = False
        self._atualizar_sugestao_utm()
        self._guardar_servico()

    def done(self, resultado):
        self._guardar_servico()
        try:
            QgsProject.instance().aboutToBeCleared.disconnect(self._fechar_por_troca_de_projeto)
        except (TypeError, RuntimeError):
            pass
        self._desconectar_camada_observada()
        super().done(resultado)

    def _fechar_por_troca_de_projeto(self):
        self._guardar_servico()
        self._restaurando_servico = True
        self.close()

    def salvar_servico(self):
        self._guardar_servico()
        caminho, _ = QFileDialog.getSaveFileName(self, "Salvar serviço VÉRTIA", QgsProject.instance().fileName() or "servico_vertia.qgz", "Projeto QGIS (*.qgz *.qgs)")
        if not caminho:
            return False
        self._restaurando_servico = True
        try:
            resultado = salvar_projeto_servico(QgsProject.instance(), caminho)
            if self._contexto_servico:
                camada_id, fid = self._contexto_servico
                mapa = resultado["mapas_fids"].get(camada_id, {})
                if fid in mapa:
                    self._contexto_servico = (camada_id, mapa[fid])
                    if self.dados:
                        self.dados["feicao_origem_id"] = mapa[fid]
            self.iface.messageBar().pushSuccess("VÉRTIA", f"Serviço salvo em {resultado['projeto']} ({resultado['camadas_persistidas']} camadas preservadas).")
            return True
        except Exception as erro:
            QMessageBox.critical(self, "Não foi possível salvar o serviço", str(erro))
            return False
        finally:
            self._restaurando_servico = False
            # Mesmo se o disco do projeto falhar, os vetores já preservados
            # podem ter novos FIDs; manter o formulário ligado à feição atual.
            estado = ler_estado(QgsProject.instance())
            ativo = estado["servicos"].get(estado.get("ativo"), {})
            if self._contexto_servico and ativo.get("camada_id") == self._contexto_servico[0]:
                self._contexto_servico = (ativo["camada_id"], ativo.get("feicao_id"))
                if self.dados and ativo.get("feicao_id") is not None:
                    self.dados["feicao_origem_id"] = ativo["feicao_id"]

    def _invalidar_calculo(self, *args):
        if self._restaurando_servico:
            return
        self._guardar_servico()
        self.dados = None
        self._origem_calculada = None
        self.saida.clear()
        self.resumo_validacao.clear()
        self._atualizar_sugestao_utm()

    def _assinatura_origem(self, camada, feicao):
        """Confere também alterações diretas do provider, sem sinais da camada."""
        campos = camada.fields().names()
        rastreabilidade = tuple(
            (nome, str(feicao[nome]))
            for nome in ("agrimensura_caderneta", "vertia_desmembramento")
            if nome in campos
        )
        return (
            camada.id(), feicao.id(),
            sha256(bytes(feicao.geometry().asWkb())).hexdigest(),
            camada.crs().toWkt(), self.src_calculo.crs().toWkt(),
            rastreabilidade,
        )

    def _garantir_dados_atuais(self):
        try:
            camada = QgsProject.instance().mapLayer(self.camadas.currentData())
            feicao = escolher_feicao_poligonal(camada)
            if self.dados and self._origem_calculada == self._assinatura_origem(camada, feicao):
                return True
        except (ValueError, RuntimeError):
            pass  # calcular() apresenta a falha e descarta qualquer resultado antigo.
        return self.calcular()

    def _assinatura_cadastro_layout(self):
        identificacao = self._identificacao()
        campos = ("imovel", "proprietario", "matricula", "municipio", "responsavel", "crea",
                  "art_rrt", "codigo_credenciado", "fontes", "data_referencia")
        snapshot = {campo: identificacao.get(campo, "") for campo in campos}
        return sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")).hexdigest()

    def _assinatura_documental_layout(self):
        campos_vertices = ("id", "tipo", "norte", "leste", "latitude", "longitude")
        campos_segmentos = ("distancia_m", "azimute_graus", "azimute_dms", "rumo_dms",
                            "angulo_interno_graus", "angulo_interno_dms", "tipo_limite", "confrontante")
        snapshot = {
            "cadastro": self._assinatura_cadastro_layout(),
            "medidas": {campo: self.dados.get(campo) for campo in ("area_m2", "area_ha", "perimetro_m")},
            "vertices": [{campo: v.get(campo) for campo in campos_vertices} for v in self.dados["vertices"]],
            "segmentos": [{**{campo: s.get(campo) for campo in campos_segmentos},
                "inicio": s["inicio"]["id"], "fim": s["fim"]["id"]} for s in self.dados["segmentos"]],
            "fechamento": self.dados.get("fechamento_caderneta"),
        }
        bruto = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, allow_nan=False)
        return sha256(bruto.encode("utf-8")).hexdigest()

    def _validar_cadastro_layout(self, layout):
        if layout.customProperty("agrimensura/assinatura_cadastro", "") != self._assinatura_cadastro_layout():
            raise ValueError(
                "O cadastro da planta mudou ou o layout é de uma versão sem vínculo cadastral. "
                "Crie novamente a planta para atualizar título, carimbo e eventuais folhas complementares. "
                "A planta anterior foi preservada para conferência."
            )

    def _registrar_calculo_layout(self, layout):
        layout.setCustomProperty("agrimensura/fingerprint_geometria", self.dados["fingerprint_geometria"])
        layout.setCustomProperty("agrimensura/crs_calculo_wkt", self.dados["crs_wkt"])
        layout.setCustomProperty("agrimensura/assinatura_cadastro", self._assinatura_cadastro_layout())
        layout.setCustomProperty("agrimensura/assinatura_documental", self._assinatura_documental_layout())

    def _calculo_layout_atual(self, layout):
        return (
            layout.customProperty("agrimensura/fingerprint_geometria", "") == self.dados["fingerprint_geometria"]
            and layout.customProperty("agrimensura/crs_calculo_wkt", "") == self.dados["crs_wkt"]
            and layout.customProperty("agrimensura/assinatura_documental", "") == self._assinatura_documental_layout()
        )

    def conferir_relatorio_tecnico(self):
        if not self._garantir_dados_atuais():
            return
        relatorio = montar_relatorio_tecnico(self.dados, self._identificacao())
        dialogo = QDialog(self)
        dialogo.setWindowTitle("Relatório técnico de conferência")
        dialogo.resize(720, 500)
        conteudo = QVBoxLayout(dialogo)
        texto = QTextEdit(dialogo)
        texto.setReadOnly(True)
        texto.setPlainText(formatar_relatorio_tecnico(relatorio))
        conteudo.addWidget(texto)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        salvar = botoes.addButton("Exportar JSON completo", QDialogButtonBox.ButtonRole.ActionRole)
        salvar_html = botoes.addButton("Exportar relatório HTML", QDialogButtonBox.ButtonRole.ActionRole)
        botoes.rejected.connect(dialogo.reject)
        conteudo.addWidget(botoes)

        def salvar_relatorio():
            caminho, _ = QFileDialog.getSaveFileName(dialogo, "Salvar relatório técnico", "relatorio_agrimensura.json", "Relatório JSON (*.json)")
            if not caminho:
                return
            if not caminho.lower().endswith(".json"):
                caminho += ".json"
            try:
                exportar_relatorio_json(relatorio, caminho)
                self.iface.messageBar().pushSuccess("Agrimensura", f"Relatório técnico salvo em {caminho}")
            except (OSError, ValueError, TypeError) as erro:
                QMessageBox.critical(dialogo, "Erro ao exportar relatório", str(erro))

        salvar.clicked.connect(salvar_relatorio)

        def salvar_relatorio_html():
            caminho, _ = QFileDialog.getSaveFileName(dialogo, "Salvar relatório de validação", "validacao_calculos.html", "Relatório HTML (*.html)")
            if not caminho:
                return
            if not caminho.lower().endswith((".html", ".htm")):
                caminho += ".html"
            try:
                exportar_relatorio_html(relatorio, caminho)
                self.iface.messageBar().pushSuccess("VÉRTIA", f"Relatório salvo em {caminho}")
            except (OSError, ValueError, TypeError) as erro:
                QMessageBox.critical(dialogo, "Erro ao exportar relatório", str(erro))

        salvar_html.clicked.connect(salvar_relatorio_html)
        dialogo.exec()

    def gerar_curvas_nivel(self):
        """Abre a ferramenta independente de geração de curvas a partir de um raster."""
        try:
            from .contours import ContourDialog
            ContourDialog(self.iface, self).exec()
        except Exception as erro:
            QMessageBox.critical(self, "Erro ao gerar curvas de nível", str(erro))

    def desmembrar_imovel(self):
        from .subdivision_dialog import SubdivisionDialog, numero_area
        from .subdivision_workflow import preparar_parcelas
        from .subdivision_delivery import registrar_parcelas
        if not self.calcular():
            return False
        projeto = QgsProject.instance()
        origem_id, origem_fid = self.dados["camada_origem_id"], self.dados["feicao_origem_id"]
        origem = projeto.mapLayer(origem_id)
        if origem.isEditable() and origem.isModified():
            QMessageBox.warning(self, "Concluir edições", "Conclua ou descarte as edições pendentes da matriz antes de desmembrar.")
            return False
        fingerprint = bytes(origem.getFeature(origem_fid).geometry().asWkb())
        src_origem = origem.crs().toWkt()
        dados_origem, identificacao = self.dados, self._identificacao()
        dialogo = SubdivisionDialog(dados_origem, identificacao, self)
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return False
        try:
            camada_atual = projeto.mapLayer(origem_id)
            if not camada_atual or camada_atual.crs().toWkt() != src_origem or bytes(camada_atual.getFeature(origem_fid).geometry().asWkb()) != fingerprint:
                raise ValueError("A matriz mudou desde a prévia. Recalcule e confira os cortes novamente.")
            configuracao = dialogo.resultado_final
            preparadas = preparar_parcelas(dados_origem, identificacao, configuracao["resultado"],
                configuracao["nomes"], configuracao["indice_remanescente"])
            preparadas["operacao"].update(origem_camada_id=origem_id, origem_feicao_id=origem_fid)
            camada = registrar_parcelas(preparadas, projeto, self.formato_folha.currentData(),
                orientacao_folha=self.orientacao_folha.currentData())
            self.camadas.addItem(camada.name(), camada.id())
            self.camadas.setCurrentIndex(self.camadas.count() - 1)
            self.iface.setActiveLayer(camada)
            self.calcular()
            linhas = ["DESMEMBRAMENTO CRIADO", "", f"Matriz: {identificacao.get('imovel') or 'Imóvel'}",
                f"Área da matriz: {numero_area(dados_origem['area_m2'], 4)} m²", ""]
            for r in preparadas["parcelas"]:
                linhas.append(f"{r['nome']} ({r['papel']}): {numero_area(r['dados']['area_m2'], 4)} m²")
            linhas.extend(["", "A matriz foi preservada. As parcelas estão em uma nova camada.",
                "Selecione cada parte para conferir identificação, limites e confrontantes.",
                "Use Exportar peças de todas as parcelas para gerar Word, CSV, JSON e PDF, mais o balanço e o GeoPackage.",
                "Use Salvar serviço e projeto para conservar o trabalho no QGIS."])
            self.resumo_desmembramento.setPlainText("\n".join(linhas))
            self.abas.setCurrentWidget(self.aba_desmembramento)
            self.iface.messageBar().pushSuccess("VÉRTIA", f"{len(preparadas['parcelas'])} partes criadas e conferidas; a matriz foi preservada.")
            return True
        except Exception as erro:
            QMessageBox.critical(self, "Não foi possível criar o desmembramento", str(erro))
            return False

    def exportar_pecas_desmembramento(self):
        from .subdivision_delivery import exportar_pecas_parcelas, ExportacaoCancelada
        self._guardar_servico()
        camada = QgsProject.instance().mapLayer(self.camadas.currentData())
        if not camada or not camada.customProperty("vertia/desmembramento", False):
            QMessageBox.warning(self, "Selecionar parcelas", "Selecione a camada de parcelas criada pelo desmembramento em Dados do levantamento.")
            return False
        pasta = QFileDialog.getExistingDirectory(self, "Escolher pasta para a entrega do desmembramento")
        if not pasta:
            return False
        self.pecas_parcelas_btn.setEnabled(False)
        progresso = QProgressDialog("Preparando as peças das parcelas…", "Cancelar", 0, 100, self)
        progresso.setWindowModality(Qt.WindowModality.WindowModal)
        progresso.setMinimumDuration(0)
        self._restaurando_servico = True
        def informar_progresso(atual, total, nome):
            progresso.setRange(0, total)
            progresso.setLabelText(f"Gerando as peças: {nome}")
            progresso.setValue(atual)
            QApplication.processEvents()
            return not progresso.wasCanceled()
        try:
            entrega = exportar_pecas_parcelas(camada, pasta, self.formato_folha.currentData(),
                progresso=informar_progresso, orientacao_folha=self.orientacao_folha.currentData())
            self.resumo_desmembramento.setPlainText(f"ENTREGA DO DESMEMBRAMENTO\n\n{entrega['parcelas']} parcelas conferidas.\n\nPasta: {entrega['pasta']}\n\n"
                + "\n".join(entrega["arquivos"]) + "\n\nAs plantas também estão no Gerenciador de Layouts. Salve o serviço e o projeto para mantê-las.")
            self.iface.messageBar().pushSuccess("VÉRTIA", f"Peças de {entrega['parcelas']} partes salvas em {entrega['pasta']}")
            return True
        except ExportacaoCancelada as erro:
            self.iface.messageBar().pushWarning("VÉRTIA", str(erro))
            return False
        except Exception as erro:
            QMessageBox.critical(self, "Não foi possível exportar as peças", str(erro))
            return False
        finally:
            self._restaurando_servico = False
            progresso.close()
            self.pecas_parcelas_btn.setEnabled(True)

    def mostrar_checklist_tecnico(self):
        """Mostra checklist técnico e abre a referência normativa do plugin."""
        checklist = (
            "CHECKLIST TÉCNICO - PLANTA/MEMORIAL\n\n"
            "1) Referência e cálculo\n"
            "- SRC projetado em metros, adequado ao local (UTM/SIRGAS quando aplicável).\n"
            "- Azimute: 0° no Norte, sentido horário. Rumo por quadrante (NE/SE/SW/NW).\n"
            "- Fechamento angular: Σα_teórica = (n-2)*180°. Erro angular = Σα_obs - Σα_teórica.\n"
            "- Fechamento linear: e = sqrt(eE² + eN²). Precisão relativa = P/e.\n"
            "- Bowditch: cEi = -eE*(Di/P), cNi = -eN*(Di/P), quando aplicável.\n\n"
            "2) Planta planialtimétrica/cadastral\n"
            "- Título, imóvel, proprietário, matrícula/cadastro, município/UF.\n"
            "- Responsável técnico, formação, CREA/CAU, ART/RRT, datas.\n"
            "- Escala gráfica e numérica, formato de folha, norte, legenda, moldura/carimbo.\n"
            "- Grade/coordenadas, SRC/datum/fuso, fonte e data dos dados.\n"
            "- Limite destacado, vértices, azimutes/rumos/distâncias ou roteiro.\n"
            "- Confrontantes/tipo de limite; benfeitorias/acessos/hidrografia conforme escopo.\n"
            "- Planialtimétrico: curvas de nível, equidistância, curvas mestras, pontos cotados, datum vertical/fonte MDE.\n\n"
            "3) Memorial descritivo\n"
            "- Identificação completa, SRC/datum, área/perímetro, descrição vértice a vértice.\n"
            "- Azimute, rumo, distância, confrontante, tipo de limite, coordenadas.\n"
            "- Fechamento/ajuste, precisão/limitações, local/data/assinatura.\n\n"
            "4) Anuência/desmembramento (verificar órgão local)\n"
            "- Consulta prévia municipal; lote/testada/área mínima; matrícula atualizada.\n"
            "- Planta/memorial das áreas resultantes e remanescente; ART/RRT.\n"
            "- Anuência de confrontantes e órgãos quando exigida; protocolo no cartório após aprovação.\n\n"
            "Normas de referência: ABNT NBR 13133, NBR 14166, Lei 6.015/73, Lei 10.267/2001, Decreto 4.449/2002, NTGIR/INCRA. "
            "Confirmar versão vigente e exigência do órgão receptor."
        )
        caixa = QMessageBox(self)
        caixa.setWindowTitle("Checklist técnico")
        caixa.setIcon(QMessageBox.Icon.Information)
        caixa.setText("Checklist técnico para planta, memorial, anuência e desmembramento.")
        caixa.setDetailedText(checklist)
        abrir = caixa.addButton("Abrir referência completa", QMessageBox.ButtonRole.ActionRole)
        caixa.addButton(QMessageBox.StandardButton.Close)
        caixa.exec()
        if caixa.clickedButton() == abrir:
            referencia = os.path.join(os.path.dirname(__file__), "docs", "REFERENCIAS_TECNICAS.md")
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(referencia))):
                QMessageBox.warning(self, "Referência", f"Não foi possível abrir {referencia} no aplicativo padrão do sistema.")

    def _identificacao(self):
        return {
            "imovel": self.imovel.text().strip(),
            "proprietario": self.proprietario.text().strip(),
            "responsavel": self.responsavel.text().strip(),
            "matricula": self.matricula.text().strip(),
            "municipio": self.municipio.text().strip(),
            "art_rrt": self.art_rrt.text().strip(),
            "cpf": self.cpf.text().strip(),
            "cartorio": self.cartorio.text().strip(),
            "codigo_sncr": self.codigo_sncr.text().strip(),
            "crea": self.crea.text().strip(),
            "formacao": self.formacao.text().strip(),
            "codigo_credenciado": self.codigo_credenciado.text().upper().strip(),
            "fontes": self.fontes_dados.text().strip(),
            "data_referencia": self.data_referencia.text().strip(),
            "telefone": self.telefone.text().strip(),
            "email": self.email_cliente.text().strip(),
            "endereco": self.endereco_cliente.text().strip(),
        }

    def atualizar_campos_ordem(self):
        """Mostra somente atributos existentes na camada de pontos escolhida."""
        self.campo_ordem.clear()
        self.campo_ordem.addItem("Detectar automaticamente", None)
        camada = QgsProject.instance().mapLayer(self.camadas_pontos.currentData())
        if camada:
            for campo in camada.fields():
                self.campo_ordem.addItem(campo.name(), campo.name())

    def gerar_poligono_dos_pontos(self):
        """Cria uma camada temporária de polígono a partir dos pontos levantados."""
        try:
            camada = QgsProject.instance().mapLayer(self.camadas_pontos.currentData())
            if not camada:
                raise ValueError("Selecione uma camada de pontos.")
            if not camada.crs().isValid():
                raise ValueError("Defina o SRC da camada de pontos antes de criar a poligonal.")
            feicoes = camada.selectedFeatures() or list(camada.getFeatures())
            campo = self.campo_ordem.currentData()
            if campo is None:
                campo = campo_ordem_automatico(camada)
            pontos, campo_usado = ordenar_pontos_para_poligono(feicoes, campo)
            if campo_usado:
                nota_previa = f"Ordem inicial pelo campo '{campo_usado}'. Confira e ajuste se necessário."
            else:
                nota_previa = (
                    "Ordem inicial estimada pela posição dos pontos. Essa estimativa pode falhar "
                    "em contornos côncavos; confira a sequência com o levantamento."
                )
            previa = PolygonOrderPreviewDialog(pontos, nota_previa, self)
            if previa.exec() != QDialog.DialogCode.Accepted:
                return False
            pontos = previa.pontos_ordenados()
            anel = pontos + [pontos[0]]
            geometria = QgsGeometry.fromPolygonXY([anel])
            if geometria.isNull() or geometria.isEmpty() or not geometria.isGeosValid() or geometria.area() <= 0:
                raise ValueError(
                    "Os pontos não formam uma poligonal válida. Confira a ordem dos vértices "
                    "e informe um campo de sequência quando o contorno não for convexo."
                )
            nome = f"Poligonal de {camada.name()}"
            poligonal = QgsVectorLayer("Polygon", nome, "memory")
            poligonal.setCrs(camada.crs())
            if not poligonal.isValid():
                raise RuntimeError("Não foi possível criar a camada temporária da poligonal.")
            feicao = QgsFeature(poligonal.fields())
            feicao.setGeometry(geometria)
            resultado = poligonal.dataProvider().addFeatures([feicao])
            sucesso = resultado[0] if isinstance(resultado, tuple) else resultado
            if not sucesso:
                raise RuntimeError("Não foi possível gravar a poligonal gerada.")
            poligonal.updateExtents()
            camada_saida = poligonal
            salvamento = self._oferecer_salvamento_geopackage(poligonal, nome)
            caminho_salvo = None
            if salvamento:
                caminho_salvo, nome_camada_salva = salvamento
                camada_persistente = QgsVectorLayer(
                    f"{caminho_salvo}|layername={nome_camada_salva}", nome, "ogr"
                )
                if camada_persistente.isValid():
                    camada_saida = camada_persistente
                else:
                    caminho_salvo = None
            QgsProject.instance().addMapLayer(camada_saida)
            self.camadas.addItem(camada_saida.name(), camada_saida.id())
            self.camadas.setCurrentIndex(self.camadas.count() - 1)
            self.iface.setActiveLayer(camada_saida)
            origem_ordem = f"ordem inicial pelo campo '{campo_usado}'" if campo_usado else "estimativa espacial"
            mensagem = (
                f"Poligonal criada com {len(pontos)} pontos, conferidos na prévia "
                f"({origem_ordem})."
            )
            if self.calcular():
                mensagem += " Distâncias, azimutes, área e perímetro foram calculados."
            if caminho_salvo:
                mensagem += f" Camada salva em {caminho_salvo}."
            self.iface.messageBar().pushSuccess("Agrimensura", mensagem)
            return True
        except Exception as erro:
            QMessageBox.critical(self, "Não foi possível criar a poligonal", str(erro))
            return False

    def planta_automatica_dos_pontos(self):
        """Gera poligonal a partir dos pontos e cria a planta automática no layout."""
        if not self.gerar_poligono_dos_pontos():
            return False
        if not self.dados:
            QMessageBox.warning(self, "Planta automática", "A poligonal foi criada, mas o cálculo não foi concluído.")
            return False
        self.prancha_automatica()
        return True

    def importar_caderneta(self):
        """Importa uma caderneta fechada, verifica resíduos e aplica Bowditch."""
        caminho, _ = QFileDialog.getOpenFileName(
            self, "Abrir caderneta de campo", "", "Caderneta CSV (*.csv);;Todos os arquivos (*)",
        )
        if not caminho:
            return
        try:
            observacoes = ler_caderneta_csv(caminho)
            crs = self.src_calculo.crs()
            if not src_projetado_metrico(crs):
                raise ValueError("Selecione primeiro um SRC projetado adequado, com coordenadas em metros.")

            dialogo = QDialog(self)
            dialogo.setWindowTitle("Parâmetros da poligonal")
            dialogo.resize(480, 260)
            conteudo = QVBoxLayout(dialogo)
            aviso = QLabel(
                f"{len(observacoes)} vértices carregados. Coordenadas e distâncias devem estar em metros "
                f"no SRC {crs.authid()}. O azimute inicial define V1 → V2.", dialogo,
            )
            aviso.setWordWrap(True)
            conteudo.addWidget(aviso)
            form = QFormLayout()
            leste = QLineEdit(dialogo)
            leste.setPlaceholderText("Ex.: 500000,000")
            norte = QLineEdit(dialogo)
            norte.setPlaceholderText("Ex.: 7000000,000")
            azimute = QLineEdit(dialogo)
            azimute.setPlaceholderText("Graus decimais ou DMS, ex.: 45°30'00\"")
            sentido = QComboBox(dialogo)
            sentido.addItem("Horário", "horario")
            sentido.addItem("Anti-horário", "anti-horario")
            form.addRow("Leste inicial (E):", leste)
            form.addRow("Norte inicial (N):", norte)
            form.addRow("Azimute inicial V1 → V2:", azimute)
            form.addRow("Sentido do caminhamento:", sentido)
            tolerancia_angular = QLineEdit(dialogo)
            tolerancia_angular.setPlaceholderText("Opcional: limite total em segundos de arco")
            tolerancia_relativa = QLineEdit(dialogo)
            tolerancia_relativa.setPlaceholderText("Opcional: denominador de 1:N")
            referencia_tolerancia = QLineEdit(dialogo)
            referencia_tolerancia.setPlaceholderText("Norma, especificação do serviço ou critério adotado")
            form.addRow('Tolerância angular total (″):', tolerancia_angular)
            form.addRow("Precisão relativa mínima (1:N):", tolerancia_relativa)
            form.addRow("Referência das tolerâncias:", referencia_tolerancia)
            conteudo.addLayout(form)
            botoes = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
                parent=dialogo,
            )
            botoes.accepted.connect(dialogo.accept)
            botoes.rejected.connect(dialogo.reject)
            conteudo.addWidget(botoes)
            if dialogo.exec() != QDialog.DialogCode.Accepted:
                return

            def numero_pt(texto, rotulo):
                try:
                    valor = float(texto.strip().replace(" ", "").replace(",", "."))
                except ValueError as erro:
                    raise ValueError(f"Informe um valor numérico válido para {rotulo}.") from erro
                if not math.isfinite(valor):
                    raise ValueError(f"Informe um valor finito para {rotulo}.")
                return valor

            limite_angular = numero_pt(tolerancia_angular.text(), "tolerância angular") if tolerancia_angular.text().strip() else None
            limite_relativo = numero_pt(tolerancia_relativa.text(), "precisão relativa mínima") if tolerancia_relativa.text().strip() else None
            if (limite_angular is not None or limite_relativo is not None) and not referencia_tolerancia.text().strip():
                raise ValueError("Informe a referência técnica que fundamenta as tolerâncias escolhidas.")
            calculo = calcular_caderneta(
                observacoes,
                numero_pt(leste.text(), "Leste inicial"),
                numero_pt(norte.text(), "Norte inicial"),
                parse_angulo(azimute.text()),
                sentido.currentData(),
                tolerancia_angular_segundos=limite_angular,
                tolerancia_relativa_denominador=limite_relativo,
            )
            fechamento = calculo["resumo"]
            fechamento["referencia_tolerancia"] = referencia_tolerancia.text().strip()
            erro_relativo = fechamento["precisao_relativa"]
            precisao = (
                "sem resíduo linear significativo"
                if erro_relativo is None
                else f"1:{erro_relativo:,.0f}".replace(",", ".")
            )
            erro_angular = fechamento["erro_angular_segundos"]
            correção_angular = fechamento["correcao_angular_por_vertice_segundos"]
            avaliacao = fechamento.get("avaliacao_tolerancia", {})
            obs_tolerancia = "\n".join(f"- {item}" for item in avaliacao.get("observacoes", []))
            bloco_tolerancia = f"\n\nAvaliação técnica:\n{obs_tolerancia}" if obs_tolerancia else ""
            if avaliacao.get("aprovado") is False:
                QMessageBox.warning(
                    self, "Fechamento fora da tolerância informada",
                    f"Erro angular: {erro_angular:+.2f}″; erro linear: {fechamento['erro_linear_m']:.4f} m; precisão: {precisao}.\n"
                    f"{obs_tolerancia}\n\nRevise as observações ou o critério técnico antes de criar a poligonal ajustada.",
                )
                return
            resumo = (
                f"Soma angular observada: {fechamento['soma_angular_observada_graus']:.8f}°\n"
                f"Soma angular teórica: {fechamento['soma_angular_teorica_graus']:.8f}°\n"
                f"Erro angular antes do ajuste: {erro_angular:+.2f}\" "
                f"(correção uniforme: {correção_angular:+.2f}\" por vértice)\n"
                f"Erro linear antes do ajuste: {fechamento['erro_linear_m']:.4f} m "
                f"(E {fechamento['erro_leste_m']:+.4f} m; N {fechamento['erro_norte_m']:+.4f} m)\n"
                f"Perímetro: {fechamento['perimetro_m']:.3f} m; precisão relativa: {precisao}\n\n"
                "O ajuste linear será distribuído proporcionalmente às distâncias (Bowditch). "
                "Compare os resíduos com a tolerância aplicável ao equipamento e ao levantamento; "
                "o plugin não presume um limite universal."
                f"{bloco_tolerancia}\n\n"
                "Aplicar o ajuste e criar a poligonal?"
            )
            resposta = QMessageBox.question(
                self, "Conferir fechamento da poligonal", resumo,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if resposta != QMessageBox.StandardButton.Yes:
                return

            pontos = [QgsPointXY(item["leste"], item["norte"]) for item in calculo["vertices"]]
            geometria = QgsGeometry.fromPolygonXY([pontos + [pontos[0]]])
            if geometria.isNull() or geometria.isEmpty() or not geometria.isGeosValid() or geometria.area() <= 0:
                raise ValueError(
                    "As coordenadas compensadas não formaram um polígono simples válido. "
                    "Confira a ordem, o sentido, os ângulos e o azimute inicial."
                )
            nome = "Poligonal ajustada — caderneta"
            camada = QgsVectorLayer("Polygon", nome, "memory")
            camada.setCrs(crs)
            if not camada.isValid():
                raise RuntimeError("Não foi possível criar a camada da poligonal ajustada.")
            calculo["fingerprint_geometria"] = sha256(bytes(geometria.asWkb())).hexdigest()
            calculo["crs_wkt"] = crs.toWkt()
            calculo["arquivo_origem"] = os.path.basename(caminho)
            metadados_calculo = json.dumps(calculo, ensure_ascii=False, allow_nan=False)
            camada.dataProvider().addAttributes([QgsField("agrimensura_caderneta", QVariant.String)])
            camada.updateFields()
            feicao = QgsFeature(camada.fields())
            feicao.setGeometry(geometria)
            feicao.setAttribute("agrimensura_caderneta", metadados_calculo)
            resultado = camada.dataProvider().addFeatures([feicao])
            sucesso = resultado[0] if isinstance(resultado, tuple) else resultado
            if not sucesso:
                raise RuntimeError("Não foi possível gravar a geometria compensada.")
            camada.updateExtents()
            metadados_fechamento = json.dumps(fechamento, ensure_ascii=False)
            camada.setCustomProperty("agrimensura/fechamento_caderneta", metadados_fechamento)
            camada.setCustomProperty("agrimensura/calculo_caderneta", metadados_calculo)
            camada_saida = camada
            salvamento = self._oferecer_salvamento_geopackage(camada, nome)
            caminho_salvo = None
            if salvamento:
                caminho_salvo, nome_camada = salvamento
                persistente = QgsVectorLayer(f"{caminho_salvo}|layername={nome_camada}", nome, "ogr")
                if persistente.isValid():
                    camada_saida = persistente
                    camada_saida.setCustomProperty(
                        "agrimensura/fechamento_caderneta", metadados_fechamento,
                    )
                    camada_saida.setCustomProperty("agrimensura/calculo_caderneta", metadados_calculo)
            QgsProject.instance().addMapLayer(camada_saida)
            self.camadas.addItem(camada_saida.name(), camada_saida.id())
            self.camadas.setCurrentIndex(self.camadas.count() - 1)
            self.iface.setActiveLayer(camada_saida)
            if not self.calcular():
                return
            self.iface.messageBar().pushSuccess(
                "Agrimensura",
                f"Poligonal ajustada criada. Erro angular: {erro_angular:+.2f}\"; "
                f"erro linear: {fechamento['erro_linear_m']:.4f} m; precisão: {precisao}." +
                (f" Salva em {caminho_salvo}." if caminho_salvo else ""),
            )
        except Exception as erro:
            QMessageBox.critical(self, "Não foi possível processar a caderneta", str(erro))

    def _oferecer_salvamento_geopackage(self, camada, nome):
        """Salva uma cópia durável da poligonal se o usuário escolher."""
        resposta = QMessageBox.question(
            self,
            "Salvar poligonal",
            "A camada gerada fica temporária enquanto estiver em memória. "
            "Deseja salvar uma cópia em GeoPackage?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if resposta != QMessageBox.StandardButton.Yes:
            return None

        caminho, _ = QFileDialog.getSaveFileName(
            self, "Salvar poligonal em GeoPackage", "poligonal_agrimensura.gpkg",
            "GeoPackage (*.gpkg)",
        )
        if not caminho:
            return None
        if not caminho.lower().endswith(".gpkg"):
            caminho += ".gpkg"

        try:
            nome_camada = "poligonal_agrimensura"
            if os.path.exists(caminho):
                sufixo = 2
                while QgsVectorFileWriter.targetLayerExists(caminho, nome_camada):
                    nome_camada = f"poligonal_agrimensura_{sufixo}"
                    sufixo += 1

            opcoes = QgsVectorFileWriter.SaveVectorOptions()
            opcoes.driverName = "GPKG"
            opcoes.layerName = nome_camada
            if os.path.exists(caminho) and hasattr(opcoes, "actionOnExistingFile"):
                acao = getattr(QgsVectorFileWriter, "CreateOrOverwriteLayer", None)
                if acao is not None:
                    opcoes.actionOnExistingFile = acao
            resultado = QgsVectorFileWriter.writeAsVectorFormatV2(
                camada, caminho, QgsProject.instance().transformContext(), opcoes
            )
            if resultado[0] != QgsVectorFileWriter.WriterError.NoError:
                detalhe = resultado[1] if len(resultado) > 1 else "Erro desconhecido do provedor OGR."
                raise RuntimeError(detalhe)
            uri = f"{caminho}|layername={nome_camada}"
            teste_camada = QgsVectorLayer(uri, nome, "ogr")
            if not teste_camada.isValid():
                raise RuntimeError("O GeoPackage foi escrito, mas o QGIS não conseguiu abrir a camada salva.")
        except Exception as erro:
            QMessageBox.warning(
                self, "Falha ao salvar GeoPackage",
                f"A poligonal será mantida temporariamente no projeto.\n\n{erro}",
            )
            return None
        return caminho, nome_camada

    def calcular(self):
        try:
            self._guardar_servico()
            self.dados = None
            self._origem_calculada = None
            camada = QgsProject.instance().mapLayer(self.camadas.currentData())
            feicao = escolher_feicao_poligonal(camada)
            if self._contexto_servico != (camada.id(), feicao.id()):
                # O provider pode substituir a única feição sem emitir seleção.
                # Preserve o formulário preenchido e desligue somente as plantas.
                self._limpar_referencias_layout()
            destino = self.src_calculo.crs()
            # isGeographic() está disponível em toda a série QGIS 3; isProjected()
            # não está exposto em todas as versões das bindings Python.
            if not src_projetado_metrico(destino):
                raise ValueError("Informe um SRC projetado válido (por exemplo, EPSG:31983), com unidade em metros.")
            diagnostico = inspecionar_geometria(feicao, camada.crs(), destino)
            bloqueantes = [item["descricao"] for item in diagnostico if item["bloqueante"]]
            if bloqueantes:
                raise ValueError("\n".join(bloqueantes))
            codigo = self.codigo_credenciado.text().upper().strip()
            if codigo and not re.fullmatch(r"[A-Z0-9]{4}", codigo):
                raise ValueError("Informe o código INCRA de quatro caracteres do profissional credenciado.")
            sequencia = 1
            if codigo:
                try:
                    sequencia = int(self.sequencia_inicial.text().strip())
                except ValueError as erro:
                    raise ValueError("A sequência inicial deve ser um número inteiro.") from erro
            self.dados = processar_poligonal(
                feicao, camada.crs(), destino, codigo_credenciado=codigo,
                tipo_vertice=self.tipo_vertice.currentData(), sequencia_inicial=sequencia,
            )
            # Guarda a origem para que o layout possa acompanhar edições feitas
            # diretamente na camada do mapa.
            self.dados["camada_origem_id"] = camada.id()
            self.dados["feicao_origem_id"] = feicao.id()
            self.dados["diagnostico_geometrico"] = diagnostico
            for item in diagnostico:
                if item["descricao"] not in self.dados["avisos_tecnicos"]:
                    self.dados["avisos_tecnicos"].append(item["descricao"])
            anexar_caderneta_aos_dados(self.dados, camada, feicao)
            anexar_desmembramento_aos_dados(self.dados, camada, feicao)
            estado = ler_estado(QgsProject.instance())
            registro = estado["servicos"].get(chave_servico(camada.id(), feicao.id()),
                estado["servicos"].get(chave_servico(camada.id(), None), {}))
            aplicar_perimetro(self.dados, registro.get("perimetro"), feicao, camada.crs())
            self._contexto_servico = (camada.id(), feicao.id())
            self._origem_calculada = self._assinatura_origem(camada, feicao)
            self._guardar_servico()
            memorial = construir_memorial(self.dados, self._identificacao())
            self.saida.setPlainText(memorial)
            validacao = validar_calculos(self.dados)
            resumo = validacao["resumo"]
            self.resumo_validacao.setText(
                f"Validação dos cálculos: {resumo['pass']} conferências consistentes; "
                f"{resumo['fail']} divergências; {resumo['nao_avaliavel']} controles sem dados. "
                "Consulte o relatório técnico para os critérios e os resultados."
            )
            if resumo["fail"]:
                self.dados["avisos_tecnicos"].append("Há divergências na conferência numérica. Consulte o relatório de validação antes de emitir peças.")
            self.abas.setCurrentWidget(self.aba_resultados)
            if self.dados["avisos_tecnicos"]:
                self.iface.messageBar().pushWarning("Conferência cartográfica", " ".join(self.dados["avisos_tecnicos"]))
            return True
        except Exception as erro:
            self.dados = None
            self._origem_calculada = None
            self.saida.clear()
            self.resumo_validacao.setText(str(erro))
            QMessageBox.critical(self, "Não foi possível processar", str(erro))
            return False

    def atualizar_planta(self):
        """Relê a feição atual e sincroniza os dados e itens ligados à geometria."""
        if not self.calcular():
            return False
        try:
            if self.layout_gerado:
                self._validar_cadastro_layout(self.layout_gerado)
                from .layout_generator import atualizar_layout
                atualizar_layout(self.layout_gerado, self.dados)
                self._registrar_calculo_layout(self.layout_gerado)
            self.iface.messageBar().pushSuccess("Agrimensura", "Dados da poligonal e elementos vinculados atualizados.")
            return True
        except Exception as erro:
            QMessageBox.warning(self, "Não foi possível atualizar a planta", str(erro))
            return False

    def editar_limites_confrontantes(self):
        """Registra, por alinhamento, os dados exigidos para a pré-submissão."""
        if not self._garantir_dados_atuais():
            return
        dialogo = QDialog(self)
        dialogo.setWindowTitle("Limites e confrontantes por alinhamento")
        dialogo.resize(820, 320)
        layout = QVBoxLayout(dialogo)
        tabela = QTableWidget(len(self.dados["segmentos"]), 5, dialogo)
        tabela.setHorizontalHeaderLabels([
            "Vértice inicial", "Vértice final", "Tipo do vértice", "Tipo de limite", "Confrontante",
        ])
        tabela.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for linha, segmento in enumerate(self.dados["segmentos"]):
            for coluna, valor in ((0, segmento["inicio"]["id"]), (1, segmento["fim"]["id"]),
                                  (3, segmento.get("tipo_limite", "")), (4, segmento.get("confrontante", ""))):
                item = QTableWidgetItem(valor)
                if coluna < 2:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                tabela.setItem(linha, coluna, item)
            tipo = QComboBox(tabela)
            for codigo, descricao in (("M", "M - Marco"), ("P", "P - Ponto"), ("V", "V - Virtual")):
                tipo.addItem(descricao, codigo)
            tipo.setCurrentIndex(max(0, tipo.findData(segmento["inicio"].get("tipo") or "V")))
            if self.dados.get("identificadores_compartilhados"):
                tipo.setEnabled(False)
                tipo.setToolTip("O tipo e o código deste vértice são compartilhados pelas parcelas da operação.")
            tabela.setCellWidget(linha, 2, tipo)
        layout.addWidget(tabela)
        aviso = QTextEdit("Defina o tipo de cada vértice e informe o tipo de limite (por exemplo: cerca, estrada, linha ideal, curso d'água) e o imóvel confrontante.")
        aviso.setReadOnly(True)
        aviso.setMaximumHeight(44)
        layout.addWidget(aviso)
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        botoes.accepted.connect(dialogo.accept)
        botoes.rejected.connect(dialogo.reject)
        layout.addWidget(botoes)
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return
        codigo = self.dados["codigo_credenciado"]
        sequencia = self.dados["sequencia_inicial"]
        for linha, segmento in enumerate(self.dados["segmentos"]):
            vertice = segmento["inicio"]
            tipo = (vertice.get("tipo", "") if self.dados.get("identificadores_compartilhados")
                    else tabela.cellWidget(linha, 2).currentData())
            vertice["tipo"] = tipo
            if codigo and not self.dados.get("identificadores_compartilhados"):
                vertice["id"] = f"{codigo}-{tipo}-{sequencia + linha}"
            segmento["tipo_limite"] = tabela.item(linha, 3).text().strip()
            segmento["confrontante"] = tabela.item(linha, 4).text().strip()
        self._guardar_servico()
        self.saida.setPlainText(construir_memorial(self.dados, self._identificacao()))

    def exportar_memorial(self):
        if not self._garantir_dados_atuais():
            return
        caminho, _ = QFileDialog.getSaveFileName(
            self, "Salvar memorial", "memorial_descritivo.docx", "Documento Word (*.docx)"
        )
        if caminho:
            if not caminho.lower().endswith(".docx"):
                caminho += ".docx"
            try:
                exportar_docx(construir_memorial(self.dados, self._identificacao()), caminho)
                self.iface.messageBar().pushSuccess("Agrimensura", f"Memorial salvo em {caminho}")
            except Exception as erro:
                QMessageBox.critical(
                    self,
                    "Erro ao exportar memorial",
                    f"Não foi possível salvar o documento. Feche o arquivo se ele estiver aberto "
                    f"e confira a permissão da pasta.\n\n{erro}",
                )

    def exportar_roteiro(self):
        """Salva uma tabela de conferência para planilhas e sistemas técnicos."""
        if not self._garantir_dados_atuais():
            return
        caminho, _ = QFileDialog.getSaveFileName(
            self, "Salvar roteiro perimétrico", "roteiro_perimetrico.csv", "CSV (*.csv)"
        )
        if caminho:
            if not caminho.lower().endswith(".csv"):
                caminho += ".csv"
            try:
                exportar_roteiro_csv(self.dados, caminho)
                self.iface.messageBar().pushSuccess("Agrimensura", f"Roteiro CSV salvo em {caminho}")
            except Exception as erro:
                QMessageBox.critical(
                    self,
                    "Erro ao exportar roteiro",
                    f"Não foi possível salvar o CSV. Feche o arquivo se ele estiver aberto "
                    f"e confira a permissão da pasta.\n\n{erro}",
                )

    def prancha_automatica(self):
        """Um clique: folha automática + encaixe do mapa + planta no designer."""
        indice = self.formato_folha.findData("Automática")
        if indice >= 0:
            self.formato_folha.setCurrentIndex(indice)
        self.criar_layout()

    def criar_layout(self):
        if self._garantir_dados_atuais():
            try:
                # Importação tardia: incompatibilidades no Composer não impedem o
                # carregamento do plugin nem a geração do memorial.
                from .layout_generator import gerar_layout
                nome_layout = "Planta_Agrimensura"
                sufixo = 2
                gerenciador = QgsProject.instance().layoutManager()
                while gerenciador.layoutByName(nome_layout) not in (None, self.layout_gerado):
                    nome_layout = f"Planta_Agrimensura_{sufixo}"
                    sufixo += 1
                self.layout_gerado = gerar_layout(
                    self.dados,
                    self._identificacao(),
                    nome=nome_layout,
                    formato_folha=self.formato_folha.currentData(),
                    orientacao_folha=self.orientacao_folha.currentData(),
                )
                self.layout_para_pdf = self.layout_gerado
                self._registrar_calculo_layout(self.layout_gerado)
                # A folha automática é resolvida dentro de gerar_layout; o valor
                # efetivo fica guardado no layout para as mensagens de exportação.
                self.formato_layout_pdf = (
                    self.layout_gerado.customProperty("agrimensura/formato_folha", "")
                    or self.formato_folha.currentData()
                )
                self.iface.openLayoutDesigner(self.layout_gerado)
            except Exception as erro:
                detalhes = traceback.format_exc()
                QgsMessageLog.logMessage(detalhes, "Agrimensura", Qgis.MessageLevel.Critical)
                QMessageBox.critical(
                    self,
                    "Erro ao criar a planta",
                    f"{erro}\n\nDetalhe técnico (envie esta mensagem):\n{detalhes}",
                )

    def criar_layout_tematico(self):
        projeto = QgsProject.instance()
        temas = list(projeto.mapThemeCollection().mapThemes())
        if not temas:
            QMessageBox.information(
                self,
                "Nenhum tema salvo",
                "No QGIS, prepare a visibilidade e a simbologia das camadas, salve um Tema do Mapa "
                "incluindo o limite do imóvel e tente novamente.",
            )
            return

        dialogo = QDialog(self)
        dialogo.setWindowTitle("Configurar mapa temático")
        dialogo.resize(520, 250)
        conteudo = QVBoxLayout(dialogo)
        instrucao = QLabel(
            "O tema controla as camadas, a ordem e a simbologia da prancha. Inclua nele o limite "
            "do imóvel e as camadas do assunto (por exemplo, uso do solo, APP, hidrografia, "
            "declividade ou acesso). Se a camada de limite tiver várias propriedades, filtre-a para "
            "a feição deste imóvel antes de salvar o tema. Mantenha o limite acima das camadas "
            "temáticas e confira a legenda antes de exportar.",
            dialogo,
        )
        instrucao.setWordWrap(True)
        conteudo.addWidget(instrucao)
        form = QFormLayout()
        tema_combo = QComboBox(dialogo)
        for tema in temas:
            tema_combo.addItem(tema, tema)
        titulo = QLineEdit(temas[0], dialogo)
        fontes = QLineEdit(self.fontes_dados.text(), dialogo)
        fontes.setPlaceholderText("Informe origem, órgão/base, escala ou resolução")
        data = QLineEdit(self.data_referencia.text(), dialogo)
        data.setPlaceholderText("Ex.: 15/09/2026")
        form.addRow("Tema do QGIS:", tema_combo)
        form.addRow("Título do mapa:", titulo)
        form.addRow("Fontes / resolução:", fontes)
        form.addRow("Data de referência:", data)
        conteudo.addLayout(form)
        tema_combo.currentTextChanged.connect(lambda valor: titulo.setText(valor))
        botoes = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, parent=dialogo)
        botoes.accepted.connect(dialogo.accept)
        botoes.rejected.connect(dialogo.reject)
        conteudo.addWidget(botoes)
        if dialogo.exec() != QDialog.DialogCode.Accepted:
            return

        if not self._garantir_dados_atuais():
            return
        try:
            from .layout_generator import gerar_layout_tematico
            layout_tematico = gerar_layout_tematico(
                self.dados,
                self._identificacao(),
                tema=tema_combo.currentData(),
                titulo=titulo.text().strip() or tema_combo.currentText(),
                fontes=fontes.text().strip(),
                data_referencia=data.text().strip(),
                formato_folha=self.formato_folha.currentData(),
                orientacao_folha=self.orientacao_folha.currentData(),
            )
            self.layout_tematico = layout_tematico
            self.layout_para_pdf = layout_tematico
            self._registrar_calculo_layout(layout_tematico)
            self.formato_layout_pdf = (
                layout_tematico.customProperty("agrimensura/formato_folha", "")
                or self.formato_folha.currentData()
            )
            self.iface.openLayoutDesigner(layout_tematico)
        except Exception as erro:
            detalhes = traceback.format_exc()
            QgsMessageLog.logMessage(detalhes, "Agrimensura", Qgis.MessageLevel.Critical)
            QMessageBox.critical(
                self,
                "Erro ao criar o mapa temático",
                f"{erro}\n\nDetalhe técnico (envie esta mensagem):\n{detalhes}",
            )

    def exportar_pdf(self):
        if not self._garantir_dados_atuais():
            return
        if not self.layout_para_pdf:
            self.criar_layout()
        if not self.layout_para_pdf:
            return
        if self.layout_para_pdf is self.layout_gerado:
            try:
                self._validar_cadastro_layout(self.layout_gerado)
                from .layout_generator import validar_atualizacao_layout
                validar_atualizacao_layout(self.layout_gerado, self.dados)
            except Exception as erro:
                QMessageBox.warning(self, "Não foi possível atualizar a planta", str(erro))
                return
        elif not self._calculo_layout_atual(self.layout_para_pdf):
            QMessageBox.warning(self, "Atualizar mapa temático", "Os dados do imóvel, o cadastro ou o SRC mudaram. Crie novamente o mapa temático antes de exportar o PDF.")
            return
        nome_padrao = "mapa_tematico.pdf" if self.layout_para_pdf is self.layout_tematico else "planta_agrimensura.pdf"
        caminho, _ = QFileDialog.getSaveFileName(
            self, "Exportar layout em PDF", nome_padrao, "PDF (*.pdf)"
        )
        if not caminho:
            return
        try:
            # Só modifica as auxiliares após confirmar a saída. O roteiro
            # depende também de confrontantes, tipos e códigos, além do WKB.
            if self.layout_para_pdf is self.layout_gerado and not self.atualizar_planta():
                return
            from .layout_generator import exportar_pdf_alta_resolucao
            exportar_pdf_alta_resolucao(self.layout_para_pdf, caminho)
            formato = self.formato_layout_pdf or self.formato_folha.currentData()
            self.iface.messageBar().pushSuccess(
                "Agrimensura", f"PDF do layout {formato} exportado em 300 dpi."
            )
        except Exception as erro:
            QMessageBox.critical(self, "Erro ao exportar PDF", str(erro))
