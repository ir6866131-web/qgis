"""Oráculos planimétricos e diagnósticos; sem reutilizar fórmulas de produção."""
import copy
import hashlib
from html.parser import HTMLParser
import importlib.util
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import quality_report
from quality_report import (
    exportar_relatorio_html, exportar_relatorio_json, formatar_relatorio_tecnico,
    montar_relatorio_tecnico, validar_calculos,
)


CARDINAIS = {
    0: ('000°00\'00"', '000°00\'00" N'),
    90: ('090°00\'00"', '090°00\'00" E'),
    180: ('180°00\'00"', '000°00\'00" S'),
    270: ('270°00\'00"', '090°00\'00" W'),
}


def dados_conhecidos(pontos, distancias, azimutes, angulos, area, perimetro):
    vertices = [dict(id=f"P-{i + 1:02d}", leste=e, norte=n, latitude=-27.0, longitude=-45.0)
                for i, (e, n) in enumerate(pontos)]
    segmentos = []
    for i, (distancia, azimute, angulo) in enumerate(zip(distancias, azimutes, angulos)):
        dms, rumo = CARDINAIS[azimute]
        segmentos.append(dict(inicio=vertices[i], fim=vertices[(i + 1) % len(vertices)],
            distancia_m=distancia, azimute_graus=azimute, azimute_dms=dms, rumo_dms=rumo,
            angulo_interno_graus=angulo, angulo_interno_dms=f'{angulo:03d}°00\'00"',
            tipo_limite="Cerca", confrontante="Imóvel vizinho"))
    wkt = "POLYGON ((" + ", ".join(f"{e} {n}" for e, n in pontos + pontos[:1]) + "))"
    return dict(vertices=vertices, segmentos=segmentos, area_m2=area, area_ha=area / 10000,
        perimetro_m=perimetro, crs_authid="EPSG:31983", geometria_wkt=wkt,
        camada_origem_id="camada-ficticia", feicao_origem_id=17,
        controle_geometrico=dict(numero_vertices=len(vertices), soma_angulos_internos_graus=sum(angulos),
            soma_teorica_angulos_graus=(len(vertices) - 2) * 180,
            residuo_angular_geometrico_segundos=0))


def retangulo(e=500000, n=7000000, anti=False):
    if anti:
        pontos = [(e, n), (e + 40, n), (e + 40, n + 30), (e, n + 30)]
        return dados_conhecidos(pontos, [40, 30, 40, 30], [90, 0, 270, 180], [90] * 4, 1200, 140)
    pontos = [(e, n), (e, n + 30), (e + 40, n + 30), (e + 40, n)]
    return dados_conhecidos(pontos, [30, 40, 30, 40], [0, 90, 180, 270], [90] * 4, 1200, 140)


def verificacao(resultado, codigo):
    return next(v for v in resultado["verificacoes"] if v["codigo"] == codigo)


class CalculationValidationTests(unittest.TestCase):
    def test_retangulo_40_por_30_confere_com_area_1200_e_perimetro_140(self):
        resultado = validar_calculos(retangulo())
        self.assertEqual(resultado["status"], "pass")
        self.assertEqual(resultado["resumo"]["fail"], 0)
        self.assertEqual(verificacao(resultado, "area_m2")["esperado"], 1200)
        self.assertEqual(verificacao(resultado, "perimetro_m")["esperado"], 140)
        self.assertEqual(verificacao(resultado, "soma_angulos_geometricos")["esperado"], 360)
        self.assertIn("não são critérios de campo", resultado["tolerancias_computacionais"]["criterio"])

    def test_concavidade_em_l_preserva_angulo_reflexo_e_area_20(self):
        dados = dados_conhecidos([(0, 0), (0, 6), (2, 6), (2, 2), (6, 2), (6, 0)],
            [6, 2, 4, 4, 2, 6], [0, 90, 180, 90, 180, 270], [90, 90, 90, 270, 90, 90], 20, 24)
        resultado = validar_calculos(dados)
        self.assertEqual(resultado["status"], "pass")
        self.assertAlmostEqual(verificacao(resultado, "segmento_4_angulo")["esperado"], 270)
        self.assertEqual(verificacao(resultado, "soma_angulos_geometricos")["observado"], 720)

    def test_triangulo_3_4_5_confere_azimutes_e_rumos_nos_quatro_quadrantes(self):
        # Catetos 3/4, hipotenusa 5 e área 6. Reflexões preservam os ângulos.
        casos = ((1, 1, 126.86989764584402, '126°52\'12"', "SE"),
                 (-1, 1, 233.13010235415598, '233°07\'48"', "SW"),
                 (1, -1, 53.13010235415598, '053°07\'48"', "NE"),
                 (-1, -1, 306.869897645844, '306°52\'12"', "NW"))
        for sx, sy, azimute, texto, quadrante in casos:
            with self.subTest(quadrante=quadrante):
                dados = dados_conhecidos([(0, 0), (0, sy * 3), (sx * 4, 0)],
                    [3, 5, 4], [0 if sy > 0 else 180, 90, 270 if sx > 0 else 90], [90, 53, 37], 6, 12)
                dados["segmentos"][1].update(azimute_graus=azimute, azimute_dms=texto,
                    rumo_dms='053°07\'48" ' + quadrante,
                    angulo_interno_graus=53.13010235415598, angulo_interno_dms='053°07\'48"')
                dados["segmentos"][2].update(angulo_interno_graus=36.86989764584402,
                    angulo_interno_dms='036°52\'12"')
                resultado = validar_calculos(dados)
                self.assertEqual(resultado["status"], "pass")
                self.assertEqual(verificacao(resultado, "segmento_2_rumo_dms")["status"], "pass")

    def test_resultados_analiticos_independem_de_origem_e_sentido_documental(self):
        for e, n, anti in ((0, 0, False), (-1000, -5000, True), (1e12, 1e12, False)):
            with self.subTest(e=e, n=n, anti=anti):
                resultado = validar_calculos(retangulo(e, n, anti))
                self.assertEqual(resultado["status"], "pass")
                self.assertEqual(verificacao(resultado, "area_m2")["esperado"], 1200)

    def test_wkt_aceita_rotacao_do_inicio_e_inversao_do_anel(self):
        dados = retangulo()
        pontos = [(v["leste"], v["norte"]) for v in dados["vertices"]]
        for anel in (pontos[2:] + pontos[:2], list(reversed(pontos))):
            dados["geometria_wkt"] = "POLYGON ((" + ", ".join(f"{e} {n}" for e, n in anel + anel[:1]) + "))"
            self.assertEqual(verificacao(validar_calculos(dados), "coerencia_geometria_vertices")["status"], "pass")

    def test_valores_corrompidos_sao_identificados_pelo_controle_correspondente(self):
        casos = (
            ("area_m2", None, "area_m2", 1201), ("area_ha", None, "area_ha", 12),
            ("perimetro_m", None, "perimetro_m", 141),
            ("segmento_1_distancia", "segmentos", "distancia_m", 31),
            ("segmento_1_azimute", "segmentos", "azimute_graus", 45),
            ("segmento_1_azimute_dms", "segmentos", "azimute_dms", '090°00\'00"'),
            ("segmento_1_rumo_dms", "segmentos", "rumo_dms", '045°00\'00" SW'),
            ("segmento_1_angulo", "segmentos", "angulo_interno_graus", 80),
            ("segmento_1_angulo_interno_dms", "segmentos", "angulo_interno_dms", '080°00\'00"'),
        )
        for codigo, grupo, campo, valor in casos:
            with self.subTest(codigo=codigo):
                dados = retangulo()
                (dados[grupo][0] if grupo else dados)[campo] = valor
                resultado = validar_calculos(dados)
                self.assertEqual(resultado["status"], "fail")
                self.assertEqual(verificacao(resultado, codigo)["status"], "fail")

    def test_extremos_desconectados_e_coordenadas_inconsistentes_nao_passam(self):
        dados = retangulo()
        dados["segmentos"][0]["fim"] = dict(dados["vertices"][1], id="OUTRO", leste=500001)
        resultado = validar_calculos(dados)
        self.assertEqual(verificacao(resultado, "segmento_1_sequencia")["status"], "fail")
        self.assertEqual(verificacao(resultado, "segmento_1_coordenadas")["status"], "fail")
        self.assertEqual(verificacao(resultado, "fechamento_geometrico")["status"], "fail")

    def test_translacao_canonica_sem_mudar_geometria_registrada_e_detectada(self):
        dados = retangulo()
        for v in dados["vertices"]:
            v["leste"] += 100
        resultado = validar_calculos(dados)
        self.assertEqual(verificacao(resultado, "area_m2")["status"], "pass")
        self.assertEqual(verificacao(resultado, "perimetro_m")["status"], "pass")
        self.assertEqual(verificacao(resultado, "coerencia_geometria_vertices")["status"], "fail")

    def test_campos_ausentes_ficam_nao_avaliaveis_sem_resultado_inventado(self):
        dados = retangulo()
        del dados["segmentos"][1]["distancia_m"]
        del dados["area_ha"]
        resultado = validar_calculos(dados)
        self.assertEqual(resultado["status"], "nao_avaliavel")
        self.assertEqual(verificacao(resultado, "segmento_2_distancia")["status"], "nao_avaliavel")
        self.assertEqual(verificacao(resultado, "area_ha")["status"], "nao_avaliavel")

    def test_nao_finitos_geram_falha_e_diagnostico_json_estrito(self):
        for invalido in (math.nan, math.inf, -math.inf):
            with self.subTest(invalido=invalido):
                dados = retangulo()
                dados["vertices"][0]["leste"] = invalido
                resultado = validar_calculos(dados)
                self.assertEqual(resultado["status"], "fail")
                self.assertEqual(verificacao(resultado, "coordenadas_finitas")["status"], "fail")
                json.dumps(resultado, allow_nan=False)

    def test_coordenada_nao_finita_apenas_no_alinhamento_tambem_falha(self):
        dados = retangulo()
        dados["segmentos"][0]["fim"] = dict(dados["vertices"][1], norte=math.inf)
        self.assertEqual(verificacao(validar_calculos(dados), "segmento_1_coordenadas")["status"], "fail")

    def test_angulos_fora_do_dominio_nao_sao_aceitos_pela_periodicidade(self):
        for campo, valor, codigo in (("azimute_graus", 360, "segmento_1_azimute"),
                ("angulo_interno_graus", 450, "segmento_1_angulo")):
            dados = retangulo()
            dados["segmentos"][0][campo] = valor
            self.assertEqual(verificacao(validar_calculos(dados), codigo)["status"], "fail")

    def test_arredondamento_dms_e_distinto_da_tolerancia_de_campo(self):
        for segundos, status in (("00.5", "pass"), ("00.6", "fail")):
            dados = retangulo()
            dados["segmentos"][0]["azimute_dms"] = f'000°00\'{segundos}"'
            self.assertEqual(verificacao(validar_calculos(dados), "segmento_1_azimute_dms")["status"], status)

    def test_quantidades_e_identificadores_corrompidos_sao_explicitados(self):
        dados = retangulo()
        dados["vertices"][1]["id"] = dados["vertices"][0]["id"]
        dados["segmentos"].pop()
        resultado = validar_calculos(dados)
        self.assertEqual(verificacao(resultado, "identificadores_vertices")["status"], "fail")
        self.assertEqual(verificacao(resultado, "quantidade_segmentos")["status"], "fail")

    def test_area_nula_e_overflow_nao_derrubam_diagnostico(self):
        colinear = dados_conhecidos([(0, 0), (1, 0), (2, 0)], [1, 1, 2], [90, 90, 270], [90, 90, 90], 0, 4)
        self.assertEqual(verificacao(validar_calculos(colinear), "area_positiva")["status"], "fail")
        dados = retangulo()
        extremos = [(1e308, 1e308), (-1e308, 1e308), (-1e308, -1e308), (1e308, -1e308)]
        for v, (e, n) in zip(dados["vertices"], extremos):
            v.update(leste=e, norte=n)
        resultado = validar_calculos(dados)
        self.assertEqual(resultado["status"], "fail")
        json.dumps(resultado, allow_nan=False)

    def test_origem_geografica_e_wkt_invalidos_nao_recebem_aprovacao(self):
        dados = retangulo()
        dados.update(camada_origem_id="", feicao_origem_id="17", geometria_wkt="POLYGON MALFORMADO")
        dados["vertices"][0]["latitude"] = 100
        resultado = validar_calculos(dados)
        for codigo in ("identificacao_origem", "coerencia_geometria_vertices", "coordenadas_geograficas"):
            self.assertEqual(verificacao(resultado, codigo)["status"], "fail")

    def test_hash_e_conferido_sobre_wkb_sem_alterar_objeto(self):
        class GeometriaFicticia:
            def asWkb(self):
                return b"wkb-ficticio-somente-para-conferir-hash"
        dados = retangulo()
        geometria = GeometriaFicticia()
        dados.update(geometria=geometria, fingerprint_geometria=hashlib.sha256(geometria.asWkb()).hexdigest())
        self.assertEqual(verificacao(validar_calculos(dados), "identificacao_geometria")["status"], "pass")
        dados["fingerprint_geometria"] = "0" * 64
        self.assertEqual(verificacao(validar_calculos(dados), "identificacao_geometria")["status"], "fail")
        self.assertIs(dados["geometria"], geometria)

    def test_validacao_nao_muta_entrada_nem_inventa_qualidade_de_campo(self):
        dados = retangulo()
        antes = copy.deepcopy(dados)
        resultado = validar_calculos(dados)
        self.assertEqual(dados, antes)
        self.assertNotIn("precisao_relativa", resultado)
        self.assertIn("Não avalia precisão posicional", resultado["limites"])


class ValidationReportTests(unittest.TestCase):
    def test_relatorio_schema1_preserva_snapshot_e_explicita_divergencias(self):
        dados = retangulo()
        dados["area_m2"] = 999
        dados["diagnostico_geometrico"] = [dict(codigo="bico", nivel="atencao", descricao="Conferir vértice", detalhes=[3])]
        relatorio = montar_relatorio_tecnico(dados, {"imovel": "Fictício"})
        self.assertEqual(relatorio["schema"], "pyqgis_agrimensura/relatorio_tecnico/1")
        self.assertEqual(relatorio["validacao_calculos"]["status"], "fail")
        self.assertIn("divergencias_calculos", {p["codigo"] for p in relatorio["pendencias"]})
        dados["diagnostico_geometrico"][0]["detalhes"].append(9)
        self.assertEqual(relatorio["diagnostico_geometrico"][0]["detalhes"], [3])
        texto = formatar_relatorio_tecnico(relatorio)
        for fragmento in ("Observado:", "esperado:", "tolerância computacional", "DIVERGENTE", "Gauss", "Conferir vértice"):
            self.assertIn(fragmento, texto)
        with tempfile.TemporaryDirectory() as pasta:
            destino = Path(pasta) / "relatorio.json"
            exportar_relatorio_json(relatorio, destino)
            self.assertEqual(json.loads(destino.read_text(encoding="utf-8")), relatorio)

    def test_html_local_escapa_todos_os_campos_e_nao_injeta_elementos(self):
        class Tags(HTMLParser):
            def __init__(self):
                super().__init__()
                self.tags = []
            def handle_starttag(self, tag, attrs):
                self.tags.append((tag, attrs))
        ataque = '<img src="https://externo.invalid/a" onerror="alert(1)"><script>ataque()</script>&'
        dados = retangulo()
        dados["diagnostico_geometrico"] = [dict(descricao=ataque, nivel="atencao")]
        relatorio = montar_relatorio_tecnico(dados, {"imovel": ataque})
        with tempfile.TemporaryDirectory() as pasta:
            destino = Path(pasta) / "conferencia.html"
            self.assertEqual(exportar_relatorio_html(relatorio, destino), str(destino))
            conteudo = destino.read_text(encoding="utf-8")
        parser = Tags()
        parser.feed(conteudo)
        self.assertFalse(any(tag in ("script", "img", "iframe", "link") for tag, _ in parser.tags))
        self.assertIn("&lt;img", conteudo)
        self.assertIn("&lt;script&gt;", conteudo)
        self.assertIn("Tolerâncias computacionais", conteudo)
        self.assertIn("Observado", conteudo)

    def test_falha_na_publicacao_html_preserva_relatorio_anterior(self):
        with tempfile.TemporaryDirectory() as pasta:
            destino = Path(pasta) / "conferencia.html"
            destino.write_text("anterior", encoding="utf-8")
            with patch.object(quality_report.os, "replace", side_effect=PermissionError("em uso")):
                with self.assertRaises(PermissionError):
                    exportar_relatorio_html(montar_relatorio_tecnico(retangulo(), {}), destino)
            self.assertEqual(destino.read_text(encoding="utf-8"), "anterior")
            self.assertEqual(list(Path(pasta).iterdir()), [destino])


QGIS_DISPONIVEL = importlib.util.find_spec("qgis") is not None
if QGIS_DISPONIVEL:
    from tests.test_geometry_logic import QGIS_APP, modulo_dialogo
    from qgis.core import QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY
    from geometry_checks import inspecionar_geometria


@unittest.skipUnless(QGIS_DISPONIVEL, "Diagnósticos geométricos requerem PyQGIS.")
class GeometryDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.crs = QgsCoordinateReferenceSystem("EPSG:31983")

    def feicao(self, wkt):
        feicao = QgsFeature()
        feicao.setGeometry(QgsGeometry.fromWkt(wkt))
        return feicao

    def test_geometria_valida_e_transformacao_preservam_original(self):
        feicao = self.feicao("POLYGON ((500000 7000000,500000 7000030,500040 7000030,500040 7000000,500000 7000000))")
        antes = bytes(feicao.geometry().asWkb())
        self.assertEqual(inspecionar_geometria(feicao, self.crs, self.crs), [])
        self.assertEqual(inspecionar_geometria(feicao, self.crs, QgsCoordinateReferenceSystem("EPSG:31982")), [])
        self.assertEqual(bytes(feicao.geometry().asWkb()), antes)
        resultado = validar_calculos(modulo_dialogo.processar_poligonal(feicao, self.crs, self.crs))
        self.assertEqual(resultado["status"], "pass")

    def test_furos_multipartes_e_curvas_tem_mensagens_bloqueantes(self):
        casos = (
            ("aneis_internos", "POLYGON ((0 0,0 10,10 10,10 0,0 0),(2 2,4 2,4 4,2 4,2 2))"),
            ("geometria_multiparte", "MULTIPOLYGON (((0 0,0 1,1 0,0 0)),((2 0,2 1,3 0,2 0)))"),
            ("limites_curvos", "CURVEPOLYGON (CIRCULARSTRING (0 0,1 1,2 0,1 -1,0 0))"),
        )
        for codigo, wkt in casos:
            with self.subTest(codigo=codigo):
                achados = inspecionar_geometria(self.feicao(wkt), self.crs, self.crs)
                item = next(a for a in achados if a["codigo"] == codigo)
                self.assertTrue(item["bloqueante"])
                self.assertTrue(item["descricao"])

    def test_cruzamentos_repeticoes_e_lados_nulos_sao_discriminados(self):
        cruzamento = self.feicao("POLYGON ((0 0,2 2,0 2,2 0,0 0))")
        self.assertIn("topologia_invalida", {a["codigo"] for a in inspecionar_geometria(cruzamento, self.crs, self.crs)})
        repetida = self.feicao("POLYGON ((0 0,0 1,0 1,1 0,0 0))")
        codigos = {a["codigo"] for a in inspecionar_geometria(repetida, self.crs, self.crs)}
        self.assertTrue({"vertices_coincidentes", "segmentos_nulos"}.issubset(codigos))

    def test_bico_fino_e_indicio_geometrico_sem_reprovacao_normativa(self):
        feicao = self.feicao("POLYGON ((0 0,1000 0,0.000001 0.00001,0 0))")
        achados = inspecionar_geometria(feicao, self.crs, self.crs)
        bico = next(a for a in achados if a["codigo"] == "bicos_estreitos")
        self.assertFalse(bico["bloqueante"])
        self.assertEqual(bico["nivel"], "atencao")
        self.assertIn("sem aprovação ou reprovação normativa", bico["criterio"])

    def test_ausencia_tipo_nao_finito_e_src_invalido_sao_diagnosticados(self):
        self.assertEqual(inspecionar_geometria(None, self.crs, self.crs)[0]["codigo"], "geometria_ausente")
        ponto = self.feicao("POINT (0 0)")
        self.assertEqual(inspecionar_geometria(ponto, self.crs, self.crs)[0]["codigo"], "tipo_nao_poligonal")
        feicao = self.feicao("POLYGON ((0 0,0 1,1 0,0 0))")
        codigos = {a["codigo"] for a in inspecionar_geometria(feicao, QgsCoordinateReferenceSystem(), QgsCoordinateReferenceSystem("EPSG:4326"))}
        self.assertTrue({"src_origem_invalido", "src_calculo_inadequado"}.issubset(codigos))
        feicao.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(0, 0), QgsPointXY(math.nan, 1), QgsPointXY(1, 0), QgsPointXY(0, 0)]]))
        self.assertIn("coordenadas_nao_finitas", {a["codigo"] for a in inspecionar_geometria(feicao, self.crs, self.crs)})


if __name__ == "__main__":
    unittest.main()
