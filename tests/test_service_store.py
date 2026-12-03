"""Regressões de perda de preenchimento e reabertura do serviço em disco."""
import importlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.test_geometry_logic import QGIS_APP, RAIZ_PLUGIN, modulo_dialogo
from tests import test_workflows as workflows
from qgis.core import (
    QgsFeature, QgsField, QgsGeometry, QgsLayoutExporter, QgsLayoutItemAttributeTable,
    QgsLayoutItemMap, QgsPointXY, QgsPrintLayout, QgsProject, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QVariant

store = importlib.import_module(f"{RAIZ_PLUGIN.name}.service_store")
layouts = importlib.import_module(f"{RAIZ_PLUGIN.name}.layout_generator")


class ServiceStoreTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = workflows.WorkflowTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def tearDown(self):
        self.fixture.doCleanups()
        self.project.clear()

    def dialogo(self):
        camada, _ = self.fixture.camada_caderneta()
        dialogo, iface = self.fixture.dialogo(camada)
        return dialogo, camada, iface

    def preencher(self, dialogo):
        dialogo.imovel.setText("Sítio Persistente")
        dialogo.proprietario.setText("Proprietária de exemplo")
        dialogo.matricula.setText("12345")
        dialogo.responsavel.setText("Profissional de exemplo")
        dialogo.fontes_dados.setText("Caderneta de demonstração")
        self.assertTrue(dialogo.calcular())
        dialogo.dados["vertices"][0]["tipo"] = "M"
        for i, s in enumerate(dialogo.dados["segmentos"]):
            s["tipo_limite"] = "Cerca"
            s["confrontante"] = f"Vizinho {i + 1}"
        dialogo._guardar_servico()

    def test_recalcular_e_reabrir_dialogo_preservam_identificacao_e_perimetro(self):
        dialogo, camada, iface = self.dialogo()
        self.preencher(dialogo)
        esperado = [s["confrontante"] for s in dialogo.dados["segmentos"]]
        self.assertTrue(dialogo.calcular())
        self.assertEqual([s["confrontante"] for s in dialogo.dados["segmentos"]], esperado)
        self.assertEqual(dialogo.dados["vertices"][0]["tipo"], "M")
        dialogo.close()
        novo = modulo_dialogo.AgrimensuraDialog(iface)
        self.addCleanup(novo.close)
        self.assertEqual(novo.imovel.text(), "Sítio Persistente")
        self.assertEqual(novo.proprietario.text(), "Proprietária de exemplo")
        self.assertTrue(novo.calcular())
        self.assertEqual([s["confrontante"] for s in novo.dados["segmentos"]], esperado)
        self.assertEqual(novo.dados["vertices"][0]["tipo"], "M")

    def test_servicos_da_mesma_camada_nao_misturam_preenchimento(self):
        dialogo, camada, _ = self.dialogo()
        original = next(camada.getFeatures())
        copia = QgsFeature(original)
        self.assertTrue(camada.dataProvider().addFeatures([copia])[0])
        ids = [f.id() for f in camada.getFeatures()]
        camada.selectByIds([ids[0]])
        self.preencher(dialogo)
        camada.selectByIds([ids[1]])
        self.assertEqual(dialogo.imovel.text(), "")
        self.assertTrue(dialogo.calcular())
        self.assertTrue(all(not s["confrontante"] for s in dialogo.dados["segmentos"]))
        dialogo.imovel.setText("Segundo imóvel")
        dialogo.dados["segmentos"][0]["confrontante"] = "Outro confrontante"
        camada.selectByIds([ids[0]])
        self.assertEqual(dialogo.imovel.text(), "Sítio Persistente")
        self.assertTrue(dialogo.calcular())
        self.assertEqual(dialogo.dados["segmentos"][0]["confrontante"], "Vizinho 1")
        camada.selectByIds([ids[1]])
        self.assertEqual(dialogo.imovel.text(), "Segundo imóvel")
        self.assertTrue(dialogo.calcular())
        self.assertEqual(dialogo.dados["segmentos"][0]["confrontante"], "Outro confrontante")

    def test_inserir_vertice_preserva_so_as_divisas_que_continuam_existindo(self):
        dialogo, camada, _ = self.dialogo()
        self.preencher(dialogo)
        f = next(camada.getFeatures())
        geometria = QgsGeometry(f.geometry())
        self.assertTrue(geometria.insertVertex(500000, 7400005, 1))
        self.assertTrue(camada.dataProvider().changeGeometryValues({f.id(): geometria}))
        self.assertTrue(dialogo.calcular())
        self.assertEqual(len(dialogo.dados["vertices"]), 5)
        codigos = [v["id"] for v in dialogo.dados["vertices"]]
        self.assertEqual(len(codigos), len(set(codigos)))
        preenchidos = [s["confrontante"] for s in dialogo.dados["segmentos"] if s["confrontante"]]
        self.assertEqual(set(preenchidos), {"Vizinho 2", "Vizinho 3", "Vizinho 4"})
        self.assertTrue(any("geometria mudou" in a for a in dialogo.dados["avisos_tecnicos"]))

    def test_mudar_codigo_credenciado_preserva_tipos_e_confrontantes(self):
        dialogo, _, _ = self.dialogo()
        dialogo.codigo_credenciado.setText("AB12")
        self.preencher(dialogo)
        dialogo.codigo_credenciado.setText("CD34")
        self.assertTrue(dialogo.calcular())
        self.assertTrue(all(v["id"].startswith("CD34-") for v in dialogo.dados["vertices"]))
        self.assertEqual(dialogo.dados["vertices"][0]["tipo"], "M")
        self.assertEqual(dialogo.dados["segmentos"][0]["confrontante"], "Vizinho 1")

    def test_rascunho_antes_de_escolher_imovel_nao_e_copiado_para_todos(self):
        camada, _ = self.fixture.camada_caderneta()
        copia = QgsFeature(next(camada.getFeatures()))
        self.assertTrue(camada.dataProvider().addFeatures([copia])[0])
        dialogo, _ = self.fixture.dialogo(camada)
        dialogo.imovel.setText("Rascunho do primeiro")
        ids = [f.id() for f in camada.getFeatures()]
        camada.selectByIds([ids[0]])
        self.assertEqual(dialogo.imovel.text(), "Rascunho do primeiro")
        camada.selectByIds([ids[1]])
        self.assertEqual(dialogo.imovel.text(), "")

    def test_trocar_projeto_nao_copia_dados_do_servico_anterior(self):
        dialogo, _, _ = self.dialogo()
        self.preencher(dialogo)
        self.project.clear()
        self.assertTrue(dialogo._restaurando_servico)
        dialogo.imovel.setText("Evento atrasado")
        dialogo.close()
        self.assertEqual(store.ler_estado(self.project)["servicos"], {})

    def test_botao_salvar_remapeia_feicao_e_preserva_dados_apos_falha_do_projeto(self):
        dialogo, camada, _ = self.dialogo()
        f = next(camada.getFeatures())
        self.assertTrue(camada.dataProvider().addFeatures([QgsFeature(f)])[0])
        self.assertTrue(camada.dataProvider().deleteFeatures([f.id()]))
        self.preencher(dialogo)
        antigo_id = dialogo.dados["feicao_origem_id"]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = str(Path(pasta) / "servico.qgz")
            with patch.object(modulo_dialogo.QFileDialog, "getSaveFileName", return_value=(caminho, "")), \
                    patch.object(QgsProject, "write", return_value=False), \
                    patch.object(modulo_dialogo.QMessageBox, "critical") as erro:
                self.assertFalse(dialogo.salvar_servico())
                erro.assert_called_once()
            self.assertEqual(camada.providerType(), "ogr")
            novo_id = next(camada.getFeatures()).id()
            self.assertNotEqual(antigo_id, novo_id)
            self.assertEqual(dialogo.dados["feicao_origem_id"], novo_id)
            self.assertEqual(dialogo._contexto_servico, (camada.id(), novo_id))
            self.assertTrue(dialogo.calcular())
            self.assertEqual(dialogo.dados["segmentos"][0]["confrontante"], "Vizinho 1")
            with patch.object(modulo_dialogo.QFileDialog, "getSaveFileName", return_value=(caminho, "")):
                self.assertTrue(dialogo.salvar_servico())
            self.assertTrue(Path(caminho).is_file())

    def test_estado_corrompido_tem_backup_e_nao_quebra_a_janela(self):
        self.project.writeEntry(store.ESCOPO, store.CHAVE, '{"schema":')
        dialogo, _, _ = self.dialogo()
        self.assertTrue(dialogo.calcular())
        backup, _ = self.project.readEntry(store.ESCOPO, "backup_estado_invalido", "")
        self.assertEqual(backup, '{"schema":')

    def test_falha_na_copia_nao_troca_provedores_nem_sobrescreve_projeto(self):
        dialogo, camada, _ = self.dialogo()
        self.preencher(dialogo)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            destino = Path(pasta) / "servico.qgz"
            destino.write_bytes(b"projeto anterior")
            with patch.object(store.QgsVectorFileWriter, "writeAsVectorFormatV2", return_value=(1, "falha simulada")):
                with self.assertRaisesRegex(RuntimeError, "falha simulada"):
                    store.salvar_projeto_servico(self.project, destino)
            self.assertEqual(destino.read_bytes(), b"projeto anterior")
            self.assertEqual(camada.providerType(), "memory")

    def test_edicao_pendente_em_base_permanente_nao_e_tratada_como_gravada(self):
        dialogo, camada, _ = self.dialogo()
        self.preencher(dialogo)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            caminho = Path(pasta) / "servico.qgz"
            store.salvar_projeto_servico(self.project, caminho)
            self.assertTrue(camada.startEditing())
            f = next(camada.getFeatures())
            geometria = QgsGeometry(f.geometry())
            self.assertTrue(geometria.moveVertex(500001, 7400010, 1))
            self.assertTrue(camada.changeGeometry(f.id(), geometria))
            with patch.object(QgsProject, "write") as gravacao:
                with self.assertRaisesRegex(ValueError, "edições pendentes"):
                    store.salvar_projeto_servico(self.project, caminho)
                gravacao.assert_not_called()
            self.assertTrue(camada.rollBack())

    def test_salvar_camada_filtrada_preserva_tambem_as_feicoes_ocultas(self):
        dialogo, camada, _ = self.dialogo()
        camada.dataProvider().addAttributes([QgsField("lote", QVariant.Int)])
        camada.updateFields()
        f = next(camada.getFeatures())
        indice = camada.fields().indexFromName("lote")
        self.assertTrue(camada.dataProvider().changeAttributeValues({f.id(): {indice: 1}}))
        copia = QgsFeature(next(camada.getFeatures()))
        copia.setAttribute("lote", 2)
        self.assertTrue(camada.dataProvider().addFeatures([copia])[0])
        self.assertTrue(camada.setSubsetString('"lote" = 2'))
        self.preencher(dialogo)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            resultado = store.salvar_projeto_servico(self.project, Path(pasta) / "filtrado.qgz")
            self.assertEqual(camada.featureCount(), 1)
            self.assertEqual(camada.subsetString(), '"lote" = 2')
            integral = QgsVectorLayer(f"{resultado['geopackage']}|layername=camada_001", "integral", "ogr")
            self.assertTrue(integral.isValid())
            self.assertEqual(integral.featureCount(), 2)
            self.assertEqual({int(f["lote"]) for f in integral.getFeatures()}, {1, 2})

    def test_filtro_incompativel_nao_troca_a_fonte_original(self):
        dialogo, camada, _ = self.dialogo()
        self.preencher(dialogo)
        self.assertTrue(camada.setSubsetString("1 = 1"))
        aplicar_filtro = QgsVectorLayer.setSubsetString

        def filtro_simulado(alvo, expressao):
            if alvo.providerType() == "ogr" and expressao:
                return False
            return aplicar_filtro(alvo, expressao)

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            destino = Path(pasta) / "servico.qgz"
            with patch.object(QgsVectorLayer, "setSubsetString", filtro_simulado):
                with self.assertRaisesRegex(ValueError, "não é compatível"):
                    store.salvar_projeto_servico(self.project, destino)
            self.assertFalse(destino.exists())
            self.assertEqual(camada.providerType(), "memory")
            self.assertEqual(camada.subsetString(), "1 = 1")

    def test_remapear_ids_nao_troca_o_servico_ativo_por_outro_imovel(self):
        dialogo, camada, _ = self.dialogo()
        original = next(camada.getFeatures())
        self.assertTrue(camada.dataProvider().addFeatures([QgsFeature(original) for _ in range(11)])[0])
        self.assertTrue(camada.dataProvider().deleteFeatures([original.id()]))
        dialogo.close()
        registros = {}
        for f in camada.getFeatures():
            registros[store.chave_servico(camada.id(), f.id())] = {
                "camada_id": camada.id(), "feicao_id": f.id(),
                "identificacao": {"imovel": f"Imóvel {f.id()}"}, "opcoes": {},
            }
        ativo = store.chave_servico(camada.id(), 10)
        store.gravar_estado(self.project, {"schema": store.SCHEMA, "ativo": ativo, "servicos": registros})
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            resultado = store.salvar_projeto_servico(self.project, Path(pasta) / "servico.qgz")
            estado = store.ler_estado(self.project)
            fid_novo = resultado["mapas_fids"][camada.id()][10]
            self.assertEqual(estado["ativo"], store.chave_servico(camada.id(), fid_novo))
            self.assertEqual(estado["servicos"][estado["ativo"]]["identificacao"]["imovel"], "Imóvel 10")

    def test_camada_temporaria_dos_pontos_do_servico_tambem_e_preservada(self):
        dialogo, _, _ = self.dialogo()
        self.preencher(dialogo)
        pontos = QgsVectorLayer("Point?crs=EPSG:31983", "Levantamento", "memory")
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500000, 7400000)))
        self.assertTrue(pontos.dataProvider().addFeatures([f])[0])
        self.project.addMapLayer(pontos)
        estado = store.ler_estado(self.project)
        estado["servicos"][estado["ativo"]]["opcoes"]["camada_pontos_id"] = pontos.id()
        store.gravar_estado(self.project, estado)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            store.salvar_projeto_servico(self.project, Path(pasta) / "servico.qgz")
            self.assertEqual(pontos.providerType(), "ogr")
            self.assertEqual(pontos.featureCount(), 1)
            self.assertTrue(Path(pontos.source().split("|", 1)[0]).is_file())

    def test_remapeia_origem_dos_layouts_sem_reutilizar_fid_de_imovel_removido(self):
        dialogo, camada, _ = self.dialogo()
        self.preencher(dialogo)
        original = next(camada.getFeatures())
        removida = layouts.gerar_layout(dialogo.dados, dialogo._identificacao(),
            nome="Imóvel removido", formato_folha="A4")
        self.assertTrue(camada.dataProvider().addFeatures([QgsFeature(original)])[0])
        self.assertTrue(camada.dataProvider().deleteFeatures([original.id()]))
        self.assertTrue(dialogo.calcular())
        fid_anterior = dialogo.dados["feicao_origem_id"]
        atual = layouts.gerar_layout(dialogo.dados, dialogo._identificacao(),
            nome="Imóvel atual", formato_folha="A4")
        legado = QgsPrintLayout(self.project)
        legado.initializeDefaults()
        legado.setName("Layout sem origem explícita")
        self.project.layoutManager().addLayout(legado)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as pasta:
            resultado = store.salvar_projeto_servico(self.project, Path(pasta) / "servico.qgz")
            fid_novo = resultado["mapas_fids"][camada.id()][fid_anterior]
            self.assertNotEqual(fid_anterior, fid_novo)
            self.assertEqual(fid_novo, original.id())  # Colisão que não pode religar a planta antiga.
            self.assertEqual(atual.customProperty("agrimensura/feicao_origem_id"), fid_novo)
            self.assertEqual(removida.customProperty("agrimensura/feicao_origem_id"), f"removida:{original.id()}")
            self.assertIsNone(legado.customProperty("agrimensura/feicao_origem_id", None))
            feicao = camada.getFeature(fid_novo)
            dados = modulo_dialogo.processar_poligonal(feicao, camada.crs(), dialogo.src_calculo.crs())
            dados.update(camada_origem_id=camada.id(), feicao_origem_id=fid_novo)
            modulo_dialogo.anexar_caderneta_aos_dados(dados, camada, feicao)
            layouts.atualizar_layout(atual, dados)
            with self.assertRaisesRegex(ValueError, "outro imóvel"):
                layouts.atualizar_layout(removida, dados)

    def test_projeto_geopackage_layout_e_curvas_reabrem_em_outro_processo(self):
        with tempfile.TemporaryDirectory() as pasta:
            codigo = "from tests.test_service_store import criar_e_verificar_servico; import sys; criar_e_verificar_servico(sys.argv[1])"
            resultado = subprocess.run([sys.executable, "-c", codigo, pasta],
                cwd=str(RAIZ_PLUGIN), capture_output=True, text=True, timeout=60)
            self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)


def criar_e_verificar_servico(pasta):
    caso = ServiceStoreTests()
    caso.setUp()
    dialogo, camada, _ = caso.dialogo()
    # Um ID não sequencial precisa continuar ligado ao imóvel correto.
    f = next(camada.getFeatures())
    assert camada.dataProvider().addFeatures([QgsFeature(f)])[0]
    ids = [item.id() for item in camada.getFeatures()]
    assert camada.dataProvider().deleteFeatures([ids[0]])
    caso.preencher(dialogo)
    origem_id = camada.id()
    fid_origem = dialogo.dados["feicao_origem_id"]
    layout = layouts.gerar_layout(dialogo.dados, dialogo._identificacao(), formato_folha="A4")
    curva = QgsVectorLayer("LineString?crs=EPSG:31983", "Curvas persistentes", "memory")
    curva.dataProvider().addAttributes([QgsField("ELEV", QVariant.Double)])
    curva.updateFields()
    f = QgsFeature(curva.fields())
    f.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(500000, 7400000), QgsPointXY(500010, 7400000)]))
    f.setAttributes([725.0])
    assert curva.dataProvider().addFeatures([f])[0]
    curva.setCustomProperty("agrimensura/curvas/algoritmo", "gdal:contour")
    curva.setCustomProperty("agrimensura/curvas/referencia_vertical", "Cota local de teste")
    caso.project.addMapLayer(curva)
    caminho = str(Path(pasta) / "servico.qgz")
    resultado = store.salvar_projeto_servico(caso.project, caminho)
    assert resultado["camadas_persistidas"] >= 5
    assert caso.project.mapLayer(origem_id).providerType() == "ogr"
    assert all(c.providerType() != "memory" for c in caso.project.mapLayers().values() if isinstance(c, QgsVectorLayer))
    fid_novo = resultado["mapas_fids"][origem_id][fid_origem]
    assert layout.customProperty("agrimensura/camada_origem_id") == origem_id
    assert layout.customProperty("agrimensura/feicao_origem_id") == fid_novo
    copia = Path(pasta) / "pasta_transferida"
    copia.mkdir()
    caminho_copia = copia / "servico.qgz"
    shutil.copy2(caminho, caminho_copia)
    shutil.copytree(Path(pasta) / "servico_vertia", copia / "servico_vertia")
    codigo = "from tests.test_service_store import verificar_servico_reaberto; import sys; verificar_servico_reaberto(sys.argv[1])"
    verificacao = subprocess.run([sys.executable, "-c", codigo, str(caminho_copia)],
        cwd=str(RAIZ_PLUGIN), capture_output=True, text=True, timeout=35)
    assert verificacao.returncode == 0, verificacao.stdout + verificacao.stderr
    caso.tearDown()


def verificar_servico_reaberto(caminho):
    projeto = QgsProject.instance()
    assert projeto.read(caminho)
    iface = workflows.IfaceStub()
    dialogo = modulo_dialogo.AgrimensuraDialog(iface)
    assert dialogo.imovel.text() == "Sítio Persistente"
    assert dialogo.calcular()
    assert dialogo.dados["vertices"][0]["tipo"] == "M"
    assert dialogo.dados["segmentos"][0]["confrontante"] == "Vizinho 1"
    plantas = projeto.layoutManager().printLayouts()
    assert len(plantas) == 1
    assert plantas[0].customProperty("agrimensura/camada_origem_id") == dialogo.dados["camada_origem_id"]
    assert plantas[0].customProperty("agrimensura/feicao_origem_id") == dialogo.dados["feicao_origem_id"]
    layouts.atualizar_layout(plantas[0], dialogo.dados)
    for camada in projeto.mapLayers().values():
        if isinstance(camada, QgsVectorLayer):
            assert Path(camada.source().split("|", 1)[0]).resolve().is_relative_to(Path(caminho).parent.resolve())
    assert plantas[0].itemById("agrimensura_mapa_principal")
    for item in plantas[0].items():
        if isinstance(item, QgsLayoutItemMap):
            assert all(c.isValid() and c.featureCount() > 0 for c in item.layers() if isinstance(c, QgsVectorLayer))
    for tabela in plantas[0].multiFrames():
        if isinstance(tabela, QgsLayoutItemAttributeTable):
            assert tabela.vectorLayer().featureCount() == 4
    curvas = [c for c in projeto.mapLayers().values() if c.customProperty("agrimensura/curvas/algoritmo", "")]
    assert len(curvas) == 1 and curvas[0].featureCount() == 1
    assert next(curvas[0].getFeatures())["ELEV"] == 725.0
    assert curvas[0].customProperty("agrimensura/curvas/referencia_vertical") == "Cota local de teste"
    pdf = str(Path(caminho).with_suffix(".pdf"))
    assert layouts.exportar_pdf_alta_resolucao(plantas[0], pdf) == pdf
    assert Path(pdf).stat().st_size > 1000
    # Um segundo salvamento não gera cópias de camadas já persistentes.
    segundo = store.salvar_projeto_servico(projeto, caminho)
    assert segundo["camadas_persistidas"] == 0
    dialogo.close()
    iface.window.close()
    projeto.clear()
