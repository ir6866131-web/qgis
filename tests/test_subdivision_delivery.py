"""Integração do cadastro das parcelas, entrega em lote e prévia Qt."""
import copy
import importlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tests import test_layout_outputs as outputs
from tests import test_workflows as workflows
from tests.test_geometry_logic import QGIS_APP, RAIZ_PLUGIN, modulo_dialogo
from qgis.core import QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt


delivery = importlib.import_module(f"{RAIZ_PLUGIN.name}.subdivision_delivery")
workflow = importlib.import_module(f"{RAIZ_PLUGIN.name}.subdivision_workflow")
engine = importlib.import_module(f"{RAIZ_PLUGIN.name}.subdivision")
store = importlib.import_module(f"{RAIZ_PLUGIN.name}.service_store")
layouts = outputs.modulo_layout
ui = importlib.import_module(f"{RAIZ_PLUGIN.name}.subdivision_dialog")


def assinatura_perimetro(dados):
    vertices = {(round(v["leste"], 7), round(v["norte"], 7)): (v["id"], v["tipo"])
                for v in dados["vertices"]}
    segmentos = {}
    for s in dados["segmentos"]:
        extremos = tuple(sorted((
            (round(s["inicio"]["leste"], 7), round(s["inicio"]["norte"], 7)),
            (round(s["fim"]["leste"], 7), round(s["fim"]["norte"], 7)),
        )))
        segmentos[extremos] = s["tipo_limite"], s["confrontante"]
    return vertices, segmentos


class SubdivisionDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = outputs.LayoutOutputsTests()

    def tearDown(self):
        self.project.clear()

    def criar_conjunto(self):
        inicial = self.fixture._dados()
        origem = self.project.mapLayer(inicial["camada_origem_id"])
        feicao = origem.getFeature(inicial["feicao_origem_id"])
        dados = modulo_dialogo.processar_poligonal(feicao, origem.crs(), origem.crs(),
            codigo_credenciado="AB12", tipo_vertice="M", sequencia_inicial=100)
        dados.update(camada_origem_id=origem.id(), feicao_origem_id=feicao.id())
        for i, segmento in enumerate(dados["segmentos"], 1):
            segmento.update(tipo_limite="Cerca", confrontante=f"Confrontante externo {i}")
        identificacao = {"imovel": "Matriz de exemplo", "proprietario": "Maria de Exemplo",
            "responsavel": "João de Exemplo", "matricula": "12345", "municipio": "Município / UF",
            "art_rrt": "DEMONSTRAÇÃO", "codigo_credenciado": "AB12", "crea": "000000/D",
            "fontes": "Levantamento fictício", "data_referencia": "30/11/2026"}
        estado = store.ler_estado(self.project)
        estado["servicos"][store.chave_servico(origem.id(), feicao.id())] = {
            "camada_id": origem.id(), "feicao_id": feicao.id(), "identificacao": identificacao.copy(),
            "opcoes": {"crs_wkt": origem.crs().toWkt(), "tipo_vertice": "M", "sequencia_inicial": "100"},
            "perimetro": store.capturar_perimetro(dados, feicao, origem.crs()),
        }
        store.gravar_estado(self.project, estado)
        motor = engine.dividir_por_areas(dados["geometria"], [2500], 0, "menor", origem.crs())
        preparadas = workflow.preparar_parcelas(dados, identificacao, motor,
            ["Parcela A", "Remanescente"], indice_remanescente=1)
        return origem, dados, identificacao, preparadas

    def registrar(self):
        origem, dados, identificacao, preparadas = self.criar_conjunto()
        camada = delivery.registrar_parcelas(preparadas, self.project, formato_folha="A4")
        return origem, dados, identificacao, preparadas, camada

    def test_registrar_cria_servicos_e_preserva_matriz_e_cadastro_original(self):
        origem, dados, _, preparadas = self.criar_conjunto()
        wkb = bytes(next(origem.getFeatures()).geometry().asWkb())
        chave_original = store.chave_servico(origem.id(), dados["feicao_origem_id"])
        registro_original = copy.deepcopy(store.ler_estado(self.project)["servicos"][chave_original])
        camada = delivery.registrar_parcelas(preparadas, self.project, formato_folha="A4")
        self.assertEqual(origem.featureCount(), 1)
        self.assertEqual(bytes(next(origem.getFeatures()).geometry().asWkb()), wkb)
        self.assertEqual(camada.featureCount(), 2)
        self.assertEqual({f["parcela"] for f in camada.getFeatures()}, {"Parcela A", "Remanescente"})
        self.assertEqual({f["papel"] for f in camada.getFeatures()}, {"parcela", "remanescente"})
        estado = store.ler_estado(self.project)
        self.assertEqual(estado["servicos"][chave_original], registro_original)
        novos = [s for s in estado["servicos"].values() if s["camada_id"] == camada.id()]
        self.assertEqual(len(novos), 2)
        self.assertTrue(all(s["opcoes"]["formato_folha"] == "A4" for s in novos))
        conjunto = delivery.carregar_pecas_parcelas(camada, self.project)
        self.assertEqual([r["nome"] for r in conjunto["parcelas"]], ["Parcela A", "Remanescente"])
        self.assertEqual([r["dados"]["area_m2"] for r in conjunto["parcelas"]], [2500, 7500])
        self.assertAlmostEqual(conjunto["balanco"]["soma_areas_m2"], 10000)
        for esperado, atual in zip(preparadas["parcelas"], conjunto["parcelas"]):
            self.assertEqual(assinatura_perimetro(esperado["dados"]), assinatura_perimetro(atual["dados"]))

    def test_filtro_da_camada_nao_esconde_parcelas_da_entrega(self):
        _, _, _, _, camada = self.registrar()
        filtro = '"parcela" = \'Parcela A\''
        self.assertTrue(camada.setSubsetString(filtro))
        self.assertEqual(camada.featureCount(), 1)
        conjunto = delivery.carregar_pecas_parcelas(camada, self.project)
        self.assertEqual(len(conjunto["parcelas"]), 2)
        self.assertEqual(camada.subsetString(), filtro)
        self.assertEqual(camada.featureCount(), 1)
        camada.selectByIds([next(camada.getFeatures()).id()])
        selecao = camada.selectedFeatureIds()
        estado = store.ler_estado(self.project)
        sinais = []
        camada.subsetStringChanged.connect(lambda: sinais.append("filtro"))
        camada.selectionChanged.connect(lambda *args: sinais.append("selecao"))

        def progresso(*args):
            QGIS_APP.processEvents()
            self.assertEqual(camada.featureCount(), 2)
            self.assertEqual(store.ler_estado(self.project), estado)
            return True

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            entrega = delivery.exportar_pecas_parcelas(camada, pasta, formato_folha="A4",
                projeto=self.project, progresso=progresso)
            gpkg = Path(entrega["pasta"]) / "parcelas.gpkg"
            parcelas = QgsVectorLayer(f"{gpkg}|layername=parcelas", "Entrega", "ogr")
            self.assertTrue(parcelas.isValid())
            self.assertEqual(parcelas.featureCount(), 2)
            self.assertEqual({f["parcela"] for f in parcelas.getFeatures()}, {"Parcela A", "Remanescente"})
            self.assertTrue(all(f.hasGeometry() and f.geometry().area() > 0 for f in parcelas.getFeatures()))
            self.assertEqual(len(list(Path(entrega["pasta"]).glob("*.pdf"))), 2)
        self.assertEqual(camada.subsetString(), filtro)
        self.assertEqual(camada.featureCount(), 1)
        self.assertEqual(camada.selectedFeatureIds(), selecao)
        self.assertFalse(camada.signalsBlocked())
        self.assertEqual(sinais, [])
        self.assertEqual(store.ler_estado(self.project), estado)

    def test_entrega_gera_pecas_e_geopackage_conferiveis_sem_sobrescrever(self):
        _, _, _, preparadas, camada = self.registrar()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            raiz = Path(pasta)
            protegido = raiz / "arquivo_anterior.txt"
            protegido.write_text("manter", encoding="utf-8")
            resultado = delivery.exportar_pecas_parcelas(camada, raiz, formato_folha="A4", projeto=self.project)
            destino = Path(resultado["pasta"])
            self.assertEqual(destino.parent, raiz)
            self.assertEqual(resultado["parcelas"], 2)
            self.assertEqual(len(resultado["arquivos"]), 11)
            self.assertTrue(all((destino / nome).is_file() for nome in resultado["arquivos"]))
            self.assertEqual(protegido.read_text(encoding="utf-8"), "manter")
            for i, nome in enumerate(("Parcela A", "Remanescente"), 1):
                prefixo = f"{i:02d}_{nome}"
                pdf = destino / (prefixo + ".pdf")
                self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))
                self.assertGreater(pdf.stat().st_size, 1000)
                with ZipFile(destino / (prefixo + ".docx")) as word:
                    xml = word.read("word/document.xml").decode("utf-8")
                    self.assertIn(nome, xml)
                    self.assertIn("AB12", xml)
                csv_texto = (destino / (prefixo + ".csv")).read_text(encoding="utf-8-sig")
                self.assertIn("AB12", csv_texto)
                relatorio = json.loads((destino / (prefixo + ".json")).read_text(encoding="utf-8"))
                self.assertIn(nome, relatorio["identificacao"]["imovel"])
                self.assertAlmostEqual(relatorio["medidas"]["area_m2"], preparadas["parcelas"][i - 1]["dados"]["area_m2"])
            resumo = json.loads((destino / "relatorio_desmembramento.json").read_text(encoding="utf-8"))
            self.assertEqual(resumo["schema"], "vertia/entrega_desmembramento/1")
            self.assertAlmostEqual(resumo["balanco_atual"]["soma_areas_m2"], 10000)
            self.assertIn("SOMA DAS PARCELAS", (destino / "balanco_areas.csv").read_text(encoding="utf-8-sig"))
            parcelas = QgsVectorLayer(f"{destino / 'parcelas.gpkg'}|layername=parcelas", "parcelas", "ogr")
            matriz = QgsVectorLayer(f"{destino / 'parcelas.gpkg'}|layername=matriz", "matriz", "ogr")
            self.assertTrue(parcelas.isValid())
            self.assertTrue(matriz.isValid())
            self.assertEqual(parcelas.featureCount(), 2)
            self.assertEqual(matriz.featureCount(), 1)
            self.assertAlmostEqual(next(matriz.getFeatures()).geometry().area(), 10000)
            # A numeração e os confrontantes precisam sobreviver mesmo sem QGZ.
            por_nome = {r["nome"]: r for r in preparadas["parcelas"]}
            for f in parcelas.getFeatures():
                dados = modulo_dialogo.processar_poligonal(f, parcelas.crs(), parcelas.crs())
                workflow.anexar_desmembramento_aos_dados(dados, parcelas, f)
                self.assertEqual(assinatura_perimetro(dados), assinatura_perimetro(por_nome[f["parcela"]]["dados"]))
            conteudos = {f.name: f.read_bytes() for f in destino.iterdir() if f.is_file()}
            # Forçar o mesmo identificador da entrega não pode alterar arquivos
            # nem destruir os layouts já publicados com esse identificador.
            identificador = destino.name.rsplit("_", 1)[-1]
            nomes_layouts = {l.name() for l in self.project.layoutManager().printLayouts()}
            with patch.object(delivery.uuid, "uuid4", return_value=SimpleNamespace(hex=identificador + "0" * 24)):
                with self.assertRaises((FileExistsError, RuntimeError, ValueError, OSError)):
                    delivery.exportar_pecas_parcelas(camada, raiz, formato_folha="A4", projeto=self.project)
            self.assertEqual({f.name: f.read_bytes() for f in destino.iterdir() if f.is_file()}, conteudos)
            self.assertEqual({l.name() for l in self.project.layoutManager().printLayouts()}, nomes_layouts)

    def test_falha_no_pdf_nao_publica_pasta_nem_remove_layout_anterior(self):
        _, dados, identificacao, _, camada = self.registrar()
        anterior = layouts.gerar_layout(dados, identificacao, nome="Planta anterior", formato_folha="A4")
        ids_camadas = set(self.project.mapLayers())
        filtro = '"parcela" = \'Parcela A\''
        self.assertTrue(camada.setSubsetString(filtro))
        camada.selectByIds([next(camada.getFeatures()).id()])
        selecao = camada.selectedFeatureIds()
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            protegido = raiz / "anterior.pdf"
            protegido.write_bytes(b"arquivo anterior")
            with patch.object(layouts, "exportar_pdf_alta_resolucao", side_effect=RuntimeError("falha PDF simulada")):
                with self.assertRaisesRegex(RuntimeError, "falha PDF simulada"):
                    delivery.exportar_pecas_parcelas(camada, raiz, formato_folha="A4", projeto=self.project)
            self.assertEqual([f.name for f in raiz.iterdir()], ["anterior.pdf"])
            self.assertEqual(protegido.read_bytes(), b"arquivo anterior")
            self.assertIs(self.project.layoutManager().layoutByName("Planta anterior"), anterior)
            self.assertEqual(len(self.project.layoutManager().printLayouts()), 1)
            self.assertEqual(set(self.project.mapLayers()), ids_camadas)
        self.assertEqual(camada.subsetString(), filtro)
        self.assertEqual(camada.selectedFeatureIds(), selecao)
        self.assertFalse(camada.signalsBlocked())

    def test_entrega_atualiza_cadastro_e_limites_no_geopackage_autossuficiente(self):
        _, _, _, _, camada = self.registrar()
        feicao = next(f for f in camada.getFeatures() if f["parcela"] == "Parcela A")
        estado = store.ler_estado(self.project)
        registro = estado["servicos"][store.chave_servico(camada.id(), feicao.id())]
        registro["identificacao"]["proprietario"] = "Proprietária revisada"
        externo = next(s for s in registro["perimetro"]["segmentos"]
                       if s["confrontante"].startswith("Confrontante externo"))
        externo.update(tipo_limite="Muro revisado", confrontante="Confrontante revisado")
        store.gravar_estado(self.project, estado)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            entrega = delivery.exportar_pecas_parcelas(camada, pasta, formato_folha="A4", projeto=self.project)
            geopackage = Path(entrega["pasta"]) / "parcelas.gpkg"
            novo_projeto = QgsProject()
            try:
                nova_camada = QgsVectorLayer(f"{geopackage}|layername=parcelas", "Parcelas importadas", "ogr")
                self.assertTrue(nova_camada.isValid())
                self.assertFalse(nova_camada.customProperty(delivery.CHAVE_OPERACAO, ""))
                novo_projeto.addMapLayer(nova_camada)
                self.assertEqual(store.ler_estado(novo_projeto)["servicos"], {})
                conjunto = delivery.carregar_pecas_parcelas(nova_camada, novo_projeto)
                self.assertTrue(nova_camada.customProperty(delivery.CHAVE_OPERACAO, ""))
                self.assertEqual(conjunto["operacao"]["operacao_id"], json.loads(camada.customProperty(delivery.CHAVE_OPERACAO))["operacao_id"])
                atual = next(r for r in conjunto["parcelas"] if r["nome"] == "Parcela A")
                self.assertEqual(atual["identificacao"]["proprietario"], "Proprietária revisada")
                self.assertTrue(any(s["confrontante"] == "Confrontante revisado" and s["tipo_limite"] == "Muro revisado"
                                    for s in atual["dados"]["segmentos"]))
                self.assertEqual(atual["dados"]["codigo_credenciado"], "AB12")
            finally:
                novo_projeto.clear()

    def test_catalogo_adulterado_e_recusado_mesmo_com_balanco_geom_aprovado(self):
        _, dados_origem, _, _, camada = self.registrar()
        estado = store.ler_estado(self.project)
        servicos = [estado["servicos"][store.chave_servico(camada.id(), f.id())] for f in camada.getFeatures()]
        primeiro, segundo = [s["perimetro"]["vertices"] for s in servicos]
        xy_primeiro = {tuple(v["origem_xy"]) for v in primeiro}
        xy_segundo = {tuple(v["origem_xy"]) for v in segundo}
        alvo = next(v for v in primeiro if tuple(v["origem_xy"]) not in xy_segundo)
        outro = next(v for v in segundo if tuple(v["origem_xy"]) not in xy_primeiro)
        alvo["id"], alvo["tipo"] = outro["id"], outro["tipo"]
        store.gravar_estado(self.project, estado)
        # As geometrias continuam cobrindo exatamente a matriz. O erro está
        # somente no cadastro: um mesmo código foi associado a duas posições.
        balanco = engine.conferir_particao(dados_origem["geometria"], [f.geometry() for f in camada.getFeatures()])
        self.assertAlmostEqual(balanco["soma_areas_m2"], 10000)
        with self.assertRaisesRegex(ValueError, "código|códigos|vértice"):
            delivery.carregar_pecas_parcelas(camada, self.project)

    def test_falha_depois_de_registrar_layout_limpa_tambem_a_planta_parcial(self):
        _, dados, identificacao, _, camada = self.registrar()
        anterior = layouts.gerar_layout(dados, identificacao, nome="Planta anterior", formato_folha="A4")
        camadas_antes = set(self.project.mapLayers())
        gerar_original = layouts.gerar_layout

        def registrar_e_falhar(dados_parcela, identificacao_parcela, nome, formato_folha,
                              orientacao_folha="Automática"):
            gerar_original(dados_parcela, identificacao_parcela, nome=nome,
                formato_folha=formato_folha, orientacao_folha=orientacao_folha)
            raise RuntimeError("falha após registrar a planta")

        with tempfile.TemporaryDirectory() as pasta:
            with patch.object(layouts, "gerar_layout", side_effect=registrar_e_falhar) as gerador:
                with self.assertRaisesRegex(RuntimeError, "falha após registrar a planta"):
                    delivery.exportar_pecas_parcelas(camada, pasta, formato_folha="A4", projeto=self.project)
                gerador.assert_called_once()
            self.assertEqual(list(Path(pasta).iterdir()), [])
        self.assertIs(self.project.layoutManager().layoutByName("Planta anterior"), anterior)
        self.assertEqual(len(self.project.layoutManager().printLayouts()), 1)
        self.assertEqual(set(self.project.mapLayers()), camadas_antes)

    def test_cancelar_na_segunda_parcela_remove_entrega_parcial_e_preserva_anterior(self):
        _, dados, identificacao, _, camada = self.registrar()
        anterior = layouts.gerar_layout(dados, identificacao, nome="Planta anterior", formato_folha="A4")
        camadas_antes = set(self.project.mapLayers())
        filtro = '"parcela" = \'Parcela A\''
        self.assertTrue(camada.setSubsetString(filtro))
        camada.selectByIds([next(camada.getFeatures()).id()])
        selecao = camada.selectedFeatureIds()
        chamadas = []
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            protegido = raiz / "entrega_anterior.txt"
            protegido.write_text("preservar", encoding="utf-8")

            def progresso(concluidas, total, nome):
                QGIS_APP.processEvents()
                self.assertEqual(camada.featureCount(), 2)
                chamadas.append((concluidas, total, nome))
                if concluidas == 1:
                    pdfs = list(raiz.glob(".vertia_entrega_*/conteudo/01_*.pdf"))
                    self.assertEqual(len(pdfs), 1)
                    self.assertTrue(pdfs[0].read_bytes().startswith(b"%PDF"))
                    return False
                return True

            with self.assertRaises(delivery.ExportacaoCancelada):
                delivery.exportar_pecas_parcelas(camada, raiz, formato_folha="A4",
                    projeto=self.project, progresso=progresso)
            self.assertEqual(chamadas, [(0, 2, "Parcela A"), (1, 2, "Remanescente")])
            self.assertEqual([f.name for f in raiz.iterdir()], ["entrega_anterior.txt"])
            self.assertEqual(protegido.read_text(encoding="utf-8"), "preservar")
        self.assertIs(self.project.layoutManager().layoutByName("Planta anterior"), anterior)
        self.assertEqual(len(self.project.layoutManager().printLayouts()), 1)
        self.assertEqual(set(self.project.mapLayers()), camadas_antes)
        self.assertEqual(camada.subsetString(), filtro)
        self.assertEqual(camada.selectedFeatureIds(), selecao)
        self.assertFalse(camada.signalsBlocked())

    def test_acao_principal_cria_parcelas_e_carrega_primeira_com_ids_bloqueados(self):
        origem, dados, _, _ = self.criar_conjunto()
        wkb = bytes(next(origem.getFeatures()).geometry().asWkb())
        motor = engine.dividir_por_areas(dados["geometria"], [2500], 0, "menor", origem.crs())
        configuracao = {"resultado": motor, "nomes": ["Parcela A", "Remanescente"], "indice_remanescente": 1}
        resposta_previa = SimpleNamespace(resultado_final=configuracao,
            exec=lambda: modulo_dialogo.QDialog.DialogCode.Accepted)
        iface = workflows.IfaceStub()
        dialogo = modulo_dialogo.AgrimensuraDialog(iface)
        try:
            dialogo.camadas.setCurrentIndex(dialogo.camadas.findData(origem.id()))
            with patch.object(ui, "SubdivisionDialog", return_value=resposta_previa), \
                    patch.object(modulo_dialogo.QMessageBox, "critical") as erro, \
                    patch.object(modulo_dialogo.QMessageBox, "warning") as aviso:
                self.assertTrue(dialogo.desmembrar_imovel())
                erro.assert_not_called()
                aviso.assert_not_called()
            criada = self.project.mapLayer(dialogo.camadas.currentData())
            self.assertNotEqual(criada.id(), origem.id())
            self.assertTrue(criada.customProperty("vertia/desmembramento", False))
            self.assertEqual(criada.featureCount(), 2)
            self.assertEqual(criada.selectedFeatureCount(), 1)
            self.assertEqual(criada.selectedFeatures()[0]["parcela"], "Parcela A")
            self.assertIn("Parcela A", dialogo.imovel.text())
            self.assertEqual(dialogo.proprietario.text(), "Maria de Exemplo")
            self.assertEqual(dialogo.codigo_credenciado.text(), "AB12")
            self.assertTrue(dialogo.codigo_credenciado.isReadOnly())
            self.assertTrue(dialogo.sequencia_inicial.isReadOnly())
            self.assertAlmostEqual(dialogo.dados["area_m2"], 2500, places=5)
            self.assertEqual(bytes(next(origem.getFeatures()).geometry().asWkb()), wkb)
            self.assertIn("DESMEMBRAMENTO CRIADO", dialogo.resumo_desmembramento.toPlainText())
        finally:
            dialogo.close()
            iface.window.close()

    def test_parcela_removida_editada_ou_com_edicao_pendente_bloqueia_entrega(self):
        for alteracao in ("removida", "geometria", "pendente"):
            with self.subTest(alteracao=alteracao):
                self.project.clear()
                _, _, _, _, camada = self.registrar()
                f = next(camada.getFeatures())
                if alteracao == "removida":
                    self.assertTrue(camada.dataProvider().deleteFeatures([f.id()]))
                else:
                    geometria = QgsGeometry(f.geometry())
                    p = geometria.asPolygon()[0][0]
                    self.assertTrue(geometria.moveVertex(p.x() + .25, p.y() + .25, 0))
                    if alteracao == "geometria":
                        self.assertTrue(camada.dataProvider().changeGeometryValues({f.id(): geometria}))
                    else:
                        self.assertTrue(camada.startEditing())
                        self.assertTrue(camada.changeGeometry(f.id(), geometria))
                with tempfile.TemporaryDirectory() as pasta, patch.object(layouts, "gerar_layout") as gerar:
                    with self.assertRaises(ValueError):
                        delivery.exportar_pecas_parcelas(camada, pasta, projeto=self.project)
                    gerar.assert_not_called()
                    self.assertEqual(list(Path(pasta).iterdir()), [])
                if alteracao == "pendente":
                    camada.rollBack()

    def test_projeto_e_parcelas_reabrem_em_processo_novo(self):
        with tempfile.TemporaryDirectory() as pasta:
            codigo = "from tests.test_subdivision_delivery import criar_e_verificar_projeto; import sys; criar_e_verificar_projeto(sys.argv[1])"
            resultado = subprocess.run([sys.executable, "-c", codigo, pasta], cwd=str(RAIZ_PLUGIN),
                capture_output=True, text=True, timeout=75)
            self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)


class SubdivisionDialogTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        fixture = outputs.LayoutOutputsTests()
        self.dados = fixture._dados()
        self.identificacao = {"imovel": "Matriz fictícia"}
        self.dialogo = ui.SubdivisionDialog(self.dados, self.identificacao)
        self.addCleanup(self.dialogo.close)

    def tearDown(self):
        self.dialogo.close()
        self.project.clear()

    def test_previa_padrao_e_partes_iguais_conferem_balanco(self):
        self.assertFalse(self.dialogo.criar_btn.isEnabled())
        self.assertTrue(self.dialogo.calcular_previa())
        self.assertTrue(self.dialogo.criar_btn.isEnabled())
        self.assertEqual(self.dialogo.parcelas.rowCount(), 2)
        self.assertEqual(self.dialogo.resultado["areas_m2"], [5000, 5000])
        self.dialogo.quantidade_iguais.setValue(3)
        self.dialogo.preencher_iguais()
        self.assertFalse(self.dialogo.criar_btn.isEnabled())
        self.assertTrue(self.dialogo.calcular_previa())
        self.assertEqual(self.dialogo.parcelas.rowCount(), 3)
        self.assertIsNone(self.dialogo.resultado["indice_remanescente"])
        self.assertAlmostEqual(sum(self.dialogo.resultado["areas_m2"]), 10000, places=5)
        for area in self.dialogo.resultado["areas_m2"]:
            self.assertAlmostEqual(area, 10000 / 3, places=4)

    def test_alterar_parametros_exige_nova_previa(self):
        self.assertTrue(self.dialogo.calcular_previa())
        self.dialogo.azimute.setValue(90)
        self.assertFalse(self.dialogo.criar_btn.isEnabled())
        self.assertIsNone(self.dialogo.resultado)
        self.assertIsNone(self.dialogo.resultado_final)
        self.assertEqual(self.dialogo.parcelas.rowCount(), 0)
        self.assertIn("Parâmetros alterados", self.dialogo.status.text())

    def test_nomes_duplicados_na_previa_nao_sao_confirmados(self):
        self.assertTrue(self.dialogo.calcular_previa())
        self.dialogo.parcelas.item(1, 0).setText(self.dialogo.parcelas.item(0, 0).text())
        with patch.object(ui.QMessageBox, "warning") as aviso:
            self.dialogo.confirmar()
            aviso.assert_called_once()
        self.assertIsNone(self.dialogo.resultado_final)

    def test_corte_desenhado_na_previa_divide_sem_editar_a_matriz(self):
        wkb = bytes(self.dados["geometria"].asWkb())
        caixa = self.dados["geometria"].boundingBox()
        x = (caixa.xMinimum() + caixa.xMaximum()) / 2
        self.dialogo.iniciar_desenho()
        self.dialogo._capturar_corte(QgsPointXY(x, caixa.yMinimum() - 10), Qt.MouseButton.LeftButton)
        self.dialogo._capturar_corte(QgsPointXY(x, caixa.yMaximum() + 10), Qt.MouseButton.LeftButton)
        self.assertEqual(len(self.dialogo.linhas_desenhadas), 1)
        self.assertTrue(self.dialogo.calcular_previa())
        self.assertEqual(self.dialogo.parcelas.rowCount(), 2)
        self.assertEqual(bytes(self.dados["geometria"].asWkb()), wkb)
        self.dialogo.parcelas.cellWidget(1, 1).setCurrentIndex(1)
        self.dialogo.confirmar()
        self.assertIsNotNone(self.dialogo.resultado_final)
        self.assertEqual(self.dialogo.resultado_final["indice_remanescente"], 1)


def criar_e_verificar_projeto(pasta):
    caso = SubdivisionDeliveryTests()
    caso.setUp()
    origem, _, _, preparadas, camada = caso.registrar()
    ids = camada.id(), origem.id()
    caminho = str(Path(pasta) / "desmembramento.qgz")
    store.salvar_projeto_servico(caso.project, caminho)
    assert camada.providerType() == "ogr"
    assert origem.providerType() == "ogr"
    esperado = {r["nome"]: {
        "vertices": [[list(xy), list(v)] for xy, v in assinatura_perimetro(r["dados"])[0].items()],
        "area": r["dados"]["area_m2"],
    } for r in preparadas["parcelas"]}
    (Path(pasta) / "esperado.json").write_text(json.dumps(esperado), encoding="utf-8")
    codigo = "from tests.test_subdivision_delivery import verificar_projeto_reaberto; import sys; verificar_projeto_reaberto(sys.argv[1],sys.argv[2],sys.argv[3])"
    resultado = subprocess.run([sys.executable, "-c", codigo, caminho, *ids], cwd=str(RAIZ_PLUGIN),
        capture_output=True, text=True, timeout=40)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    caso.tearDown()


def verificar_projeto_reaberto(caminho, parcelas_id, origem_id):
    projeto = QgsProject.instance()
    assert projeto.read(caminho)
    parcelas, origem = projeto.mapLayer(parcelas_id), projeto.mapLayer(origem_id)
    assert parcelas and parcelas.isValid() and parcelas.featureCount() == 2
    assert origem and origem.isValid() and origem.featureCount() == 1
    assert parcelas.providerType() == origem.providerType() == "ogr"
    conjunto = delivery.carregar_pecas_parcelas(parcelas, projeto)
    assert conjunto["balanco"]["area_original_m2"] == 10000
    assert conjunto["balanco"]["soma_areas_m2"] == 10000
    esperado = json.loads((Path(caminho).parent / "esperado.json").read_text(encoding="utf-8"))
    for r in conjunto["parcelas"]:
        e = esperado[r["nome"]]
        assert r["dados"]["area_m2"] == e["area"]
        vertices = {tuple(xy): tuple(v) for xy, v in e["vertices"]}
        assert assinatura_perimetro(r["dados"])[0] == vertices
        assert any(s["tipo_limite"] == "Divisa interna" for s in r["dados"]["segmentos"])
    assert len([s for s in store.ler_estado(projeto)["servicos"].values() if s["camada_id"] == parcelas.id()]) == 2
    projeto.clear()


if __name__ == "__main__":
    unittest.main()
