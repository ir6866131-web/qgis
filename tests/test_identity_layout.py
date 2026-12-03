"""Integridade dos dados e das caixas de texto da identidade da planta."""
from datetime import date
from pathlib import Path
import unittest

from tests import test_layout_outputs as fixtures
from tests.test_geometry_logic import QGIS_APP, modulo_dialogo
from qgis.core import (
    QgsGeometry, QgsLayoutItemAttributeTable, QgsLayoutItemLabel,
    QgsLayoutUtils, QgsPointXY, QgsProject,
)
from qgis.PyQt.QtGui import QFont, QFontDatabase


layout_module = fixtures.modulo_layout


def normalizar(texto):
    return "".join(str(texto).split())


class IdentityLayoutTests(unittest.TestCase):
    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.fixture = fixtures.LayoutOutputsTests()
        fonte = Path("C:/Windows/Fonts/arial.ttf")
        if fonte.is_file():
            QFontDatabase.addApplicationFont(str(fonte))
            QGIS_APP.setFont(QFont("Arial", 9))

    def tearDown(self):
        self.project.clear()

    def identificacao(self):
        return {
            "imovel": "Fazenda Cedro", "proprietario": "Maria Aparecida dos Santos",
            "matricula": "12345-R6", "municipio": "Município de Exemplo / SP",
            "responsavel": "João Antonio de Oliveira", "codigo_credenciado": "AB12",
            "art_rrt": "ART-2026-12345678", "fontes": "GNSS RTK e base municipal de 2026",
            "data_referencia": "02/12/2026", "crea": "123456/D-SP",
        }

    def rotulos(self, layout, somente_complemento=False):
        itens = [item for item in layout.items() if isinstance(item, QgsLayoutItemLabel)
                 and item.isVisible() and item.text().strip()
                 and (not somente_complemento or item.customProperty("agrimensura/identificacao_completa", False))]
        return sorted(itens, key=lambda item: (item.page(), item.pagePositionWithUnits().y(),
                                              item.pagePositionWithUnits().x()))

    def texto_visivel(self, layout, somente_complemento=False):
        return normalizar("\n".join(item.text() for item in self.rotulos(layout, somente_complemento)))

    def conferir_caixas_de_texto(self, layout):
        """Mede título/carimbo/suplemento em mm, após aplicar a escala da folha."""
        problemas = []
        ids = {"agrimensura_titulo_imovel", "agrimensura_local_imovel", "agrimensura_tipo_documento",
               "agrimensura_folha", "agrimensura_identificacao_complementar_aviso"}
        itens = [item for item in self.rotulos(layout) if item.id() in ids
                 or item.customProperty("agrimensura/cadastro_texto", False)
                 or item.customProperty("agrimensura/identificacao_completa", False)]
        self.assertGreaterEqual(len(itens), 6)
        for item in itens:
            fonte = item.font()
            largura = item.sizeWithUnits().width() - 2 * item.marginX()
            altura = item.sizeWithUnits().height() - 2 * item.marginY()
            linhas, maior_largura = 0, 0
            for paragrafo in item.text().split("\n"):
                if not paragrafo:
                    linhas += 1
                    continue
                atual = ""
                for palavra in paragrafo.split():
                    candidato = (atual + " " + palavra).strip()
                    if atual and QgsLayoutUtils.textWidthMM(fonte, candidato) > largura:
                        linhas += 1
                        maior_largura = max(maior_largura, QgsLayoutUtils.textWidthMM(fonte, atual))
                        atual = palavra
                    else:
                        atual = candidato
                linhas += 1
                maior_largura = max(maior_largura, QgsLayoutUtils.textWidthMM(fonte, atual))
            altura_minima = linhas * QgsLayoutUtils.fontHeightMM(fonte)
            if maior_largura > largura + 0.15 or altura_minima > altura + 0.15:
                problemas.append(
                    f"folha {item.page() + 1}, {item.id() or item.text()[:45]!r}: "
                    f"texto exige ≥{maior_largura:.2f}×{altura_minima:.2f} mm; "
                    f"caixa útil {largura:.2f}×{altura:.2f} mm"
                )
        self.assertEqual(problemas, [], "\n".join(problemas))

    def conferir_campos_preservados(self, layout, identificacao, somente_complemento=False):
        texto = self.texto_visivel(layout, somente_complemento)
        campos = set(identificacao) - ({"crea"} if somente_complemento else set())
        for campo in sorted(campos):
            self.assertIn(normalizar(identificacao[campo]), texto, f"O campo {campo} perdeu parte do conteúdo.")

    def test_a4_comum_preserva_metadados_e_nao_excede_caixas_de_texto(self):
        dados = self.fixture._dados()
        identificacao = self.identificacao()
        layout = layout_module.gerar_layout(dados, identificacao, nome="Cadastro A4", formato_folha="A4")
        self.assertEqual(layout.customProperty("agrimensura/revisao_visual"), "3")
        self.assertEqual(layout.itemById("agrimensura_titulo_imovel").text(), identificacao["imovel"])
        self.assertEqual(layout.name(), "Cadastro A4")
        self.conferir_campos_preservados(layout, identificacao)
        self.assertIn(date.today().strftime("%d/%m/%Y"), self.texto_visivel(layout))
        self.conferir_caixas_de_texto(layout)

    def test_a4_preserva_titulo_local_e_token_extensos_na_folha_complementar(self):
        dados = self.fixture._dados()
        identificacao = self.identificacao()
        identificacao.update(
            imovel="IMOVEL_" + "SANTAHELENA" * 35,
            municipio="MUNICIPIO_" + "DOSVALES" * 30 + "/SP",
            matricula="REGISTRO_" + "1234567890ABCDEF" * 24,
            fontes="Levantamento realizado em campo, registros e bases oficiais. " * 24,
        )
        layout = layout_module.gerar_layout(dados, identificacao, nome="Cadastro extenso A4", formato_folha="A4")
        self.assertGreater(layout.pageCollection().pageCount(), 1)
        complementos = self.rotulos(layout, somente_complemento=True)
        self.assertTrue(complementos)
        self.assertTrue(all(item.page() > 0 for item in complementos))
        self.assertTrue(layout.customProperty("agrimensura/titulo_extenso", False))
        self.assertNotEqual(layout.itemById("agrimensura_titulo_imovel").text(), identificacao["imovel"])
        self.conferir_campos_preservados(layout, identificacao, somente_complemento=True)
        self.conferir_caixas_de_texto(layout)

    def test_tira_horizontal_com_cadastro_extenso_conserva_dados_e_legibilidade(self):
        dados = self.fixture._dados()
        camada = self.project.mapLayer(dados["camada_origem_id"])
        fid = dados["feicao_origem_id"]
        anel = [QgsPointXY(500000, 7000000), QgsPointXY(502000, 7000000),
                QgsPointXY(502000, 7000080), QgsPointXY(500000, 7000080), QgsPointXY(500000, 7000000)]
        self.assertTrue(camada.dataProvider().changeGeometryValues({fid: QgsGeometry.fromPolygonXY([anel])}))
        dados = modulo_dialogo.processar_poligonal(camada.getFeature(fid), camada.crs(), camada.crs())
        dados.update(camada_origem_id=camada.id(), feicao_origem_id=fid)
        identificacao = self.identificacao()
        identificacao["proprietario"] = "Associação dos Proprietários da Comunidade de Exemplo " * 14
        identificacao["fontes"] = "Caderneta de campo e levantamento GNSS do imóvel " * 24
        layout = layout_module.gerar_layout(dados, identificacao, nome="Cadastro faixa A3", formato_folha="A3")
        self.assertIsNotNone(layout.itemById("agrimensura_identificacao_complementar_aviso"))
        self.conferir_campos_preservados(layout, identificacao, somente_complemento=True)
        self.conferir_caixas_de_texto(layout)

    def test_complemento_nao_ocupa_paginas_de_continuacao_do_roteiro(self):
        dados = self.fixture._dados(80)
        identificacao = self.identificacao()
        identificacao["fontes"] = "Fontes técnicas, levantamento GNSS e conferência cadastral. " * 70
        layout = layout_module.gerar_layout(dados, identificacao, nome="Roteiro com cadastro complementar", formato_folha="A4")
        complementos = self.rotulos(layout, somente_complemento=True)
        self.assertTrue(complementos)
        tabelas = [item for item in layout.multiFrames() if isinstance(item, QgsLayoutItemAttributeTable)]
        self.assertEqual(len(tabelas), 1)
        tabela = tabelas[0]
        paginas_tabela = {tabela.frame(i).page() for i in range(tabela.frameCount())}
        self.assertGreater(len(paginas_tabela), 1)
        self.assertTrue(paginas_tabela.isdisjoint({item.page() for item in complementos}))
        self.assertGreater(min(item.page() for item in complementos), max(paginas_tabela))
        contexto = QgsLayoutUtils.createRenderContextForLayout(layout, None)
        faixas = [tabela.rowRange(contexto, i) for i in range(tabela.frameCount())]
        self.assertEqual(faixas[0][0], 0)
        self.assertEqual(faixas[-1][1], len(dados["segmentos"]))
        for anterior, posterior in zip(faixas, faixas[1:]):
            self.assertEqual(anterior[1], posterior[0])
        self.conferir_campos_preservados(layout, identificacao, somente_complemento=True)
        self.conferir_caixas_de_texto(layout)


if __name__ == "__main__":
    unittest.main()
