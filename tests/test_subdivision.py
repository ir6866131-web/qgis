"""Casos independentes de desmembramento, balanço e integridade da matriz."""
import importlib
import json
import math
import unittest

from tests.test_geometry_logic import QGIS_APP, RAIZ_PLUGIN, modulo_dialogo
from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY, QgsWkbTypes


subdivision = importlib.import_module(f"{RAIZ_PLUGIN.name}.subdivision")


class SubdivisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crs = QgsCoordinateReferenceSystem("EPSG:31983")

    def poligono(self, pontos):
        anel = [QgsPointXY(500000 + e, 7400000 + n) for e, n in pontos]
        return QgsGeometry.fromPolygonXY([anel + [anel[0]]])

    def retangulo(self, oeste=0, sul=0, leste=100, norte=100):
        return self.poligono([(oeste, sul), (leste, sul), (leste, norte), (oeste, norte)])

    def linha(self, pontos):
        return QgsGeometry.fromPolylineXY([QgsPointXY(500000 + e, 7400000 + n) for e, n in pontos])

    def assertParticao(self, original, resultado, esperadas):
        parcelas = resultado["parcelas"]
        self.assertEqual(len(parcelas), len(esperadas))
        self.assertAlmostEqual(resultado["area_original_m2"], original.area(), places=6)
        tolerancia = resultado["tolerancia_m2"]
        self.assertTrue(math.isfinite(tolerancia))
        self.assertGreater(tolerancia, 0)
        self.assertLessEqual(abs(resultado["diferenca_m2"]), tolerancia)
        for parcela, area, area_resultado, perimetro in zip(
            parcelas, esperadas, resultado["areas_m2"], resultado["perimetros_m"]
        ):
            self.assertTrue(parcela.isGeosValid())
            self.assertFalse(parcela.isMultipart())
            self.assertFalse(QgsWkbTypes.isCurvedType(parcela.wkbType()))
            self.assertEqual(len(parcela.asPolygon()), 1)
            self.assertGreater(parcela.area(), 0)
            self.assertLessEqual(abs(parcela.area() - area), max(tolerancia, 1e-5))
            self.assertAlmostEqual(area_resultado, parcela.area(), places=6)
            self.assertAlmostEqual(perimetro, parcela.length(), places=6)
        uniao = QgsGeometry.unaryUnion(parcelas)
        self.assertLessEqual(original.symDifference(uniao).area(), tolerancia)
        for i, a in enumerate(parcelas):
            for b in parcelas[i + 1:]:
                self.assertLessEqual(a.intersection(b).area(), tolerancia)
        self.assertLessEqual(abs(sum(p.area() for p in parcelas) - original.area()), tolerancia)
        self.assertIsInstance(resultado["metodo"], str)
        self.assertTrue(resultado["metodo"])
        # Parâmetros exportáveis não podem depender de objetos QGIS nem NaN.
        json.dumps(resultado["parametros"], allow_nan=False)

    def test_corte_por_linha_preserva_matriz_e_divide_retangulo_conhecido(self):
        original = self.retangulo()
        corte = self.linha([(25, -10), (25, 110)])
        wkb_original, wkb_corte = bytes(original.asWkb()), bytes(corte.asWkb())
        resultado = subdivision.dividir_por_linhas(original, [corte], self.crs)
        areas = sorted(resultado["areas_m2"])
        self.assertEqual(len(areas), 2)
        self.assertAlmostEqual(areas[0], 2500)
        self.assertAlmostEqual(areas[1], 7500)
        self.assertParticao(original, resultado, resultado["areas_m2"])
        self.assertEqual(bytes(original.asWkb()), wkb_original)
        self.assertEqual(bytes(corte.asWkb()), wkb_corte)

    def test_duas_linhas_criam_tres_parcelas_sem_falhas_na_cobertura(self):
        original = self.retangulo()
        cortes = [self.linha([(x, -10), (x, 110)]) for x in (25, 60)]
        resultado = subdivision.dividir_por_linhas(original, cortes, self.crs)
        self.assertEqual(sorted(round(a, 5) for a in resultado["areas_m2"]), [2500, 3500, 4000])
        self.assertParticao(original, resultado, resultado["areas_m2"])

    def test_linha_externa_tangente_ou_que_nao_atravessa_nao_desmembra(self):
        original = self.retangulo()
        wkb = bytes(original.asWkb())
        for pontos in (
            [(-10, -10), (-10, 110)],
            [(0, -10), (0, 110)],
            [(50, 20), (50, 80)],
        ):
            with self.subTest(pontos=pontos), self.assertRaises(ValueError):
                subdivision.dividir_por_linhas(original, [self.linha(pontos)], self.crs)
            self.assertEqual(bytes(original.asWkb()), wkb)

    def test_linha_repetida_nao_cria_parcelas_duplicadas(self):
        corte = self.linha([(50, -10), (50, 110)])
        with self.assertRaises(ValueError):
            subdivision.dividir_por_linhas(self.retangulo(), [corte, corte], self.crs)

    def test_area_alvo_e_remanescente_respeitam_lado_escolhido(self):
        original = self.retangulo()
        wkb = bytes(original.asWkb())
        for lado, oeste_esperado, leste_esperado in (("menor", 0, 25), ("maior", 75, 100)):
            with self.subTest(lado=lado):
                resultado = subdivision.dividir_por_areas(original, [2500], 0, lado, self.crs)
                self.assertParticao(original, resultado, [2500, 7500])
                caixa = resultado["parcelas"][0].boundingBox()
                self.assertAlmostEqual(caixa.xMinimum(), 500000 + oeste_esperado, places=5)
                self.assertAlmostEqual(caixa.xMaximum(), 500000 + leste_esperado, places=5)
        self.assertEqual(bytes(original.asWkb()), wkb)

    def test_areas_sucessivas_sao_destacadas_na_ordem_e_mantem_o_resto(self):
        original = self.retangulo()
        resultado = subdivision.dividir_por_areas(original, [2500, 2500], 0, "menor", self.crs)
        self.assertParticao(original, resultado, [2500, 2500, 5000])
        centros = [parcela.centroid().asPoint().x() for parcela in resultado["parcelas"]]
        self.assertLess(centros[0], centros[1])
        self.assertLess(centros[1], centros[2])

    def test_areas_que_totalizam_a_matriz_nao_criam_remanescente_artificial(self):
        original = self.retangulo()
        resultado = subdivision.dividir_por_areas(original, [2500, 7500], 0, "menor", self.crs)
        self.assertParticao(original, resultado, [2500, 7500])

    def test_azimute_da_divisa_90_destaca_faixa_norte(self):
        original = self.retangulo()
        resultado = subdivision.dividir_por_areas(original, [2500], 90, "menor", self.crs)
        self.assertParticao(original, resultado, [2500, 7500])
        caixa = resultado["parcelas"][0].boundingBox()
        self.assertAlmostEqual(caixa.yMinimum(), 7400075, places=5)
        self.assertAlmostEqual(caixa.yMaximum(), 7400100, places=5)
        self.assertAlmostEqual(caixa.width(), 100, places=5)

    def test_azimute_dirigido_270_inverte_o_lado_em_relacao_a_90(self):
        original = self.retangulo()
        resultado = subdivision.dividir_por_areas(original, [2500], 270, "menor", self.crs)
        self.assertParticao(original, resultado, [2500, 7500])
        caixa = resultado["parcelas"][0].boundingBox()
        self.assertAlmostEqual(caixa.yMinimum(), 7400000, places=5)
        self.assertAlmostEqual(caixa.yMaximum(), 7400025, places=5)
        self.assertAlmostEqual(caixa.width(), 100, places=5)

    def test_divisa_obliqua_conserva_area_e_topologia_em_coordenadas_utm(self):
        original = self.retangulo()
        resultado = subdivision.dividir_por_areas(original, [3000], 45, "menor", self.crs)
        self.assertParticao(original, resultado, [3000, 7000])
        self.assertGreaterEqual(len(resultado["parcelas"][0].asPolygon()[0]), 4)

    def test_imovel_irregular_de_seis_vertices_divide_sem_microespigas(self):
        pontos = [QgsPointXY(x, y) for x, y in (
            (600000, 7800000), (600040, 7800320), (600360, 7800410),
            (600560, 7800270), (600510, 7800050), (600260, 7799940),
        )]
        original = QgsGeometry.fromPolygonXY([pontos + [pontos[0]]])
        wkb = bytes(original.asWkb())
        self.assertAlmostEqual(original.area(), 192250)
        for azimute in (0, 15, 45, 90, 125, 180, 270):
            for lado in ("menor", "maior"):
                with self.subTest(azimute=azimute, lado=lado):
                    resultado = subdivision.dividir_por_areas(original, [50000, 60000], azimute, lado, self.crs)
                    self.assertParticao(original, resultado, [50000, 60000, 82250])
                    self.assertEqual(resultado["indice_remanescente"], 2)
                    self.assertEqual(bytes(original.asWkb()), wkb)

    def test_areas_vazias_nao_positivas_nao_finitas_ou_excessivas_sao_recusadas(self):
        original = self.retangulo()
        wkb = bytes(original.asWkb())
        for areas in ([], [0], [-1], [True], [float("nan")], [float("inf")], [5000, 6000], [10000]):
            with self.subTest(areas=areas), self.assertRaises(ValueError):
                subdivision.dividir_por_areas(original, areas, 0, "menor", self.crs)
            self.assertEqual(bytes(original.asWkb()), wkb)

    def test_direcao_nao_finita_ou_lado_desconhecido_sao_recusados(self):
        for angulo, lado in ((float("nan"), "menor"), (float("inf"), "menor"), (0, "desconhecido")):
            with self.subTest(angulo=angulo, lado=lado), self.assertRaises(ValueError):
                subdivision.dividir_por_areas(self.retangulo(), [2500], angulo, lado, self.crs)

    def test_area_alvo_que_produz_fragmentos_desconectados_pede_outra_divisa(self):
        # U aberto ao norte: uma faixa superior contém dois braços separados.
        original = self.poligono([(0, 0), (100, 0), (100, 100), (70, 100),
                                  (70, 30), (30, 30), (30, 100), (0, 100)])
        self.assertTrue(original.isGeosValid())
        with self.assertRaises(ValueError):
            subdivision.dividir_por_areas(original, [1000], 90, "menor", self.crs)

    def test_buracos_multipart_curvas_e_auto_intersecao_sao_recusados(self):
        externo = self.retangulo().asPolygon()[0]
        furo = self.retangulo(20, 20, 30, 30).asPolygon()[0]
        segundo = self.retangulo(120, 0, 140, 20).asPolygon()[0]
        curvo = QgsGeometry.fromWkt(
            "CURVEPOLYGON (CIRCULARSTRING (500000 7400000, 500010 7400010, "
            "500020 7400000, 500010 7399990, 500000 7400000))"
        )
        geometrias = (
            QgsGeometry(), QgsGeometry.fromPolygonXY([externo, furo]),
            QgsGeometry.fromMultiPolygonXY([[externo], [segundo]]), curvo,
            self.poligono([(0, 0), (100, 100), (100, 0), (0, 100)]),
        )
        for geometria in geometrias:
            with self.subTest(wkt=geometria.asWkt()):
                with self.assertRaises(ValueError):
                    subdivision.dividir_por_areas(geometria, [25], 0, "menor", self.crs)
                with self.assertRaises(ValueError):
                    subdivision.dividir_por_linhas(geometria, [self.linha([(50, -10), (50, 110)])], self.crs)

    def test_src_geografico_pes_geocentrico_ou_invalido_sao_recusados(self):
        for crs in (QgsCoordinateReferenceSystem("EPSG:4326"), QgsCoordinateReferenceSystem("EPSG:2227"),
                    QgsCoordinateReferenceSystem("EPSG:4978"), QgsCoordinateReferenceSystem()):
            with self.subTest(crs=crs.authid()):
                with self.assertRaises(ValueError):
                    subdivision.dividir_por_areas(self.retangulo(), [2500], 0, "menor", crs)
                with self.assertRaises(ValueError):
                    subdivision.dividir_por_linhas(self.retangulo(), [self.linha([(50, -10), (50, 110)])], crs)

    def test_src_projetado_personalizado_em_metros_e_aceito(self):
        crs = QgsCoordinateReferenceSystem.fromProj(
            "+proj=tmerc +lat_0=-20 +lon_0=-44.1234 +k=1 +x_0=500000 "
            "+y_0=10000000 +ellps=GRS80 +units=m +no_defs"
        )
        self.assertTrue(crs.isValid())
        self.assertFalse(crs.authid())
        original = self.retangulo()
        resultado = subdivision.dividir_por_areas(original, [2500], 0, "menor", crs)
        self.assertParticao(original, resultado, [2500, 7500])

    def test_limite_de_quantidade_impede_operacao_desproporcional(self):
        with self.assertRaises(ValueError):
            subdivision.dividir_por_areas(self.retangulo(), [1] * 101, 0, "menor", self.crs)

    def test_cortes_vazios_curvos_ou_nao_lineares_sao_recusados(self):
        cortes = (
            [], [QgsGeometry()], [self.retangulo()],
            [QgsGeometry.fromWkt("CIRCULARSTRING (500050 7399990, 500060 7400050, 500050 7400110)")],
        )
        for linhas in cortes:
            with self.subTest(linhas=[linha.asWkt() for linha in linhas]), self.assertRaises(ValueError):
                subdivision.dividir_por_linhas(self.retangulo(), linhas, self.crs)

    def test_balanco_rejeita_lacuna_e_sobreposicao_mesmo_com_soma_igual(self):
        original = self.retangulo()
        parcelas = [self.retangulo(0, 0, 60, 100), self.retangulo(40, 0, 80, 100)]
        self.assertEqual(sum(parcela.area() for parcela in parcelas), original.area())
        with self.assertRaises(ValueError):
            subdivision.conferir_particao(original, parcelas)


class SubdivisionWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crs = QgsCoordinateReferenceSystem("EPSG:31983")
        cls.workflow = importlib.import_module(f"{RAIZ_PLUGIN.name}.subdivision_workflow")

    def origem(self):
        pontos = [QgsPointXY(500000, 7400000), QgsPointXY(500100, 7400000),
                  QgsPointXY(500100, 7400100), QgsPointXY(500000, 7400100)]
        feicao = QgsFeature()
        feicao.setGeometry(QgsGeometry.fromPolygonXY([pontos + [pontos[0]]]))
        dados = modulo_dialogo.processar_poligonal(feicao, self.crs, self.crs,
            codigo_credenciado="AB12", tipo_vertice="M", sequencia_inicial=100)
        dados.update(camada_origem_id="matriz-teste", feicao_origem_id=42)
        for i, segmento in enumerate(dados["segmentos"], 1):
            segmento.update(tipo_limite="Cerca", confrontante=f"Vizinho externo {i}")
        identificacao = {"imovel": "Matriz de exemplo", "proprietario": "Maria de Exemplo",
            "responsavel": "João de Exemplo", "matricula": "12345", "municipio": "Município / UF",
            "art_rrt": "DEMONSTRAÇÃO", "codigo_credenciado": "AB12"}
        return dados, identificacao

    def linha(self, pares):
        return QgsGeometry.fromPolylineXY([QgsPointXY(500000 + x, 7400000 + y) for x, y in pares])

    @staticmethod
    def xy(vertice):
        return round(vertice["leste"], 7), round(vertice["norte"], 7)

    @staticmethod
    def contem_segmento(lado_original, lado_novo):
        a, b = lado_original["inicio"], lado_original["fim"]
        dx, dy = b["leste"] - a["leste"], b["norte"] - a["norte"]
        comprimento2 = dx * dx + dy * dy
        for ponto in (lado_novo["inicio"], lado_novo["fim"]):
            px, py = ponto["leste"] - a["leste"], ponto["norte"] - a["norte"]
            if abs(dx * py - dy * px) > 1e-6 * math.sqrt(comprimento2):
                return False
            projecao = px * dx + py * dy
            if projecao < -1e-6 or projecao > comprimento2 + 1e-6:
                return False
        return True

    def test_parcelas_compartilham_ids_e_herdam_so_os_limites_correspondentes(self):
        dados, identificacao = self.origem()
        # Observações de fechamento da matriz não são observações das parcelas.
        dados["calculo_caderneta"] = {"origem": "observações da matriz"}
        dados["fechamento_caderneta"] = {"erro_linear_m": 0.05}
        ids_originais = {self.xy(v): (v["id"], v["tipo"]) for v in dados["vertices"]}
        limites_originais = [(s["tipo_limite"], s["confrontante"]) for s in dados["segmentos"]]
        wkb = bytes(dados["geometria"].asWkb())
        motor = subdivision.dividir_por_linhas(dados["geometria"],
            [self.linha([(50, -10), (50, 110)])], self.crs)
        nomes = ["Parcela A", "Remanescente"]
        resultado = self.workflow.preparar_parcelas(dados, identificacao, motor, nomes, indice_remanescente=1)
        registros = resultado["parcelas"]
        self.assertEqual([r["nome"] for r in registros], nomes)
        self.assertEqual([r["papel"] for r in registros], ["parcela", "remanescente"])
        por_xy, por_id = {}, {}
        novos = set()
        for indice, registro in enumerate(registros):
            parcela = registro["dados"]
            self.assertAlmostEqual(parcela["area_m2"], 5000)
            self.assertNotIn("calculo_caderneta", parcela)
            self.assertNotIn("fechamento_caderneta", parcela)
            self.assertIn(nomes[indice], registro["identificacao"]["imovel"])
            self.assertIn("Matriz de exemplo", registro["identificacao"]["imovel"])
            self.assertIn("12345", registro["identificacao"]["matricula"])
            json.dumps(registro["metadados"], allow_nan=False)
            for v in parcela["vertices"]:
                xy, codigo = self.xy(v), v["id"]
                por_xy.setdefault(xy, set()).add(codigo)
                por_id.setdefault(codigo, set()).add(xy)
                if xy in ids_originais:
                    self.assertEqual((codigo, v["tipo"]), ids_originais[xy])
                else:
                    novos.add(codigo)
                    self.assertEqual(v["tipo"], "V")
                    self.assertTrue(codigo.startswith("AB12-V-"))
                    self.assertGreater(int(codigo.rsplit("-", 1)[1]), 103)
            for segmento in parcela["segmentos"]:
                externos = [s for s in dados["segmentos"] if self.contem_segmento(s, segmento)]
                if externos:
                    self.assertEqual(segmento["tipo_limite"], externos[0]["tipo_limite"])
                    self.assertEqual(segmento["confrontante"], externos[0]["confrontante"])
                else:
                    self.assertEqual(segmento["tipo_limite"], "Divisa interna")
                    self.assertEqual(segmento["confrontante"], nomes[1 - indice])
        self.assertEqual(len(por_xy), 6)
        self.assertEqual(len(novos), 2)
        self.assertTrue(all(len(codigos) == 1 for codigos in por_xy.values()))
        self.assertTrue(all(len(pontos) == 1 for pontos in por_id.values()))
        json.dumps(resultado["operacao"], allow_nan=False)
        self.assertEqual(bytes(dados["geometria"].asWkb()), wkb)
        self.assertEqual([(s["tipo_limite"], s["confrontante"]) for s in dados["segmentos"]], limites_originais)
        self.assertEqual(dados["calculo_caderneta"]["origem"], "observações da matriz")
        self.assertEqual(identificacao["imovel"], "Matriz de exemplo")

    def test_encontro_em_t_inclui_vertice_e_confrontantes_em_ambos_os_lados(self):
        dados, identificacao = self.origem()
        cortes = [self.linha([(50, -10), (50, 110)]), self.linha([(-10, 50), (50, 50)])]
        motor = subdivision.dividir_por_linhas(dados["geometria"], cortes, self.crs)
        nomes = ["Parcela A", "Parcela B", "Parcela C"]
        resultado = self.workflow.preparar_parcelas(dados, identificacao, motor, nomes)
        registros = resultado["parcelas"]
        self.assertEqual(len(registros), 3)
        direita = next(r for r in registros if r["dados"]["geometria"].boundingBox().xMinimum() >= 500050 - 1e-6)
        self.assertEqual(len(direita["dados"]["vertices"]), 5)
        lados_oeste = [s for s in direita["dados"]["segmentos"]
            if abs(s["inicio"]["leste"] - 500050) < 1e-6 and abs(s["fim"]["leste"] - 500050) < 1e-6]
        self.assertEqual(len(lados_oeste), 2)
        nomes_esquerda = {r["nome"] for r in registros if r is not direita}
        self.assertEqual({s["confrontante"] for s in lados_oeste}, nomes_esquerda)
        self.assertTrue(all(s["tipo_limite"] == "Divisa interna" for s in lados_oeste))
        ids_t = [v["id"] for r in registros for v in r["dados"]["vertices"]
                 if self.xy(v) == (500050, 7400050)]
        self.assertEqual(len(ids_t), 3)
        self.assertEqual(len(set(ids_t)), 1)

    def test_nomes_vazios_ou_duplicados_nao_geram_pecas_ambiguas(self):
        dados, identificacao = self.origem()
        motor = subdivision.dividir_por_areas(dados["geometria"], [2500], 0, "menor", self.crs)
        for nomes in (["", "Remanescente"], ["Parcela A", "Parcela A"]):
            with self.subTest(nomes=nomes), self.assertRaises(ValueError):
                self.workflow.preparar_parcelas(dados, identificacao, motor, nomes)

    def test_resultado_alterado_com_parcelas_duplicadas_e_recusado(self):
        dados, identificacao = self.origem()
        motor = subdivision.dividir_por_areas(dados["geometria"], [5000], 0, "menor", self.crs)
        adulterado = dict(motor, parcelas=[QgsGeometry(motor["parcelas"][0]), QgsGeometry(motor["parcelas"][0])])
        with self.assertRaises(ValueError):
            self.workflow.preparar_parcelas(dados, identificacao, adulterado, ["A", "B"])


if __name__ == "__main__":
    unittest.main()
