"""Gera peças fictícias conferidas para auditoria de memorial e planta."""
import argparse
import csv
from fractions import Fraction
import importlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
_DLL_HANDLES = []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "output/auditoria_1_14_1")
    args = parser.parse_args()
    if not os.environ.get("VERTIA_DOCUMENT_AUDIT_CHILD"):
        from run_tests import ambiente_osgeo4w, localizar_qgis
        raiz, prefixo = localizar_qgis()
        env = ambiente_osgeo4w(raiz)
        env.update(VERTIA_DOCUMENT_AUDIT_CHILD="1", QGIS_ROOT=str(raiz), QGIS_PREFIX_PATH=str(prefixo),
            PYTHONPATH=os.pathsep.join((str(prefixo / "python"), str(prefixo / "python/plugins"))),
            PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen")
        raise SystemExit(subprocess.call([str(Path(env["PYTHONHOME"]) / "python.exe"), "-B",
                                         str(Path(__file__).resolve()), *sys.argv[1:]], env=env))
    if os.name == "nt" and hasattr(os, "add_dll_directory"):
        raiz = Path(os.environ["QGIS_ROOT"])
        for p in (raiz / "bin", Path(os.environ["QGIS_PREFIX_PATH"]) / "bin", raiz / "apps/qt5/bin",
                  raiz / "apps/gdal/bin", Path(sys.prefix)):
            if p.is_dir():
                _DLL_HANDLES.append(os.add_dll_directory(str(p)))
    from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature,
        QgsGeometry, QgsLayoutExporter, QgsPointXY, QgsProject)
    from qgis.PyQt.QtGui import QFont, QFontDatabase
    from tests.test_calculation_audit import CASOS, observacoes
    from tests.test_geometry_logic import QGIS_APP
    from fieldbook import calcular_caderneta

    app = QGIS_APP
    try:
        for nome in ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"):
            QFontDatabase.addApplicationFont(str(Path("C:/Windows/Fonts") / nome))
        app.setFont(QFont("Arial", 9))
        dialog = importlib.import_module(ROOT.name + ".main_dialog")
        layouts = importlib.import_module(ROOT.name + ".layout_generator")
        memorial = importlib.import_module(ROOT.name + ".memorial_builder")
        destino = args.output.resolve()
        destino.mkdir(parents=True, exist_ok=True)
        crs = QgsCoordinateReferenceSystem("EPSG:31983")
        projeto = QgsProject.instance()
        casos = (("retangulo_retrato", "retangulo", "A4", "Retrato"),
                 ("retangulo_paisagem", "retangulo", "A3", "Paisagem"),
                 ("concavo", "l_concavo", "A4", "Paisagem"),
                 ("caderneta_bowditch", "retangulo", "A3", "Retrato"))
        manifesto = []
        for slug, nome, formato, orientacao in casos:
            projeto.clear()
            pasta = destino / slug
            pasta.mkdir(exist_ok=True)
            calculo = None
            esperado = CASOS[nome]
            area, perimetro = esperado["area"], esperado["perimetro"]
            pontos = [QgsPointXY(500000 + e, 7400000 + n) for e, n in esperado["pontos"]]
            if slug == "caderneta_bowditch":
                entradas = observacoes(CASOS["retangulo"])
                for item, distancia in zip(entradas, (30.012, 40.009, 30, 40)):
                    item["distancia_m"] = distancia
                calculo = calcular_caderneta(entradas, 500000, 7400000, 0)
                pontos = [QgsPointXY(v["leste"], v["norte"]) for v in calculo["vertices"]]
                area, perimetro = float(Fraction(600277527, 500075)), 140.02099881088784
            from qgis.core import QgsVectorLayer
            camada = QgsVectorLayer("Polygon?crs=EPSG:31983", "Referência fictícia — " + slug, "memory")
            f = QgsFeature()
            f.setGeometry(QgsGeometry.fromPolygonXY([pontos + pontos[:1]]))
            assert camada.dataProvider().addFeatures([f])[0]
            camada.updateExtents()
            projeto.addMapLayer(camada)
            f = next(camada.getFeatures())
            dados = dialog.processar_poligonal(f, crs, crs, codigo_credenciado="AB12", tipo_vertice="M", sequencia_inicial=101)
            dados.update(camada_origem_id=camada.id(), feicao_origem_id=f.id())
            assert math.isclose(dados["area_m2"], area, rel_tol=0, abs_tol=1e-6)
            assert math.isclose(dados["perimetro_m"], perimetro, rel_tol=0, abs_tol=1e-8)
            if calculo:
                dados.update(fechamento_caderneta=calculo["resumo"], calculo_caderneta=calculo)
            for i, segmento in enumerate(dados["segmentos"]):
                segmento.update(tipo_limite="Linha ideal", confrontante=f"Confrontante fictício {i + 1:02d}")
            identificacao = dict(imovel="Auditoria — " + slug, proprietario="Pessoa fictícia",
                matricula="Registro demonstrativo", municipio="Município de exemplo", responsavel="Responsável fictício",
                crea="Registro de teste", art_rrt="ART de demonstração", codigo_credenciado="AB12",
                fontes="Geometria de referência sintética", data_referencia="04/12/2026")
            texto = memorial.construir_memorial(dados, identificacao)
            memorial.exportar_txt(texto, pasta / "memorial.txt")
            memorial.exportar_docx(texto, pasta / "memorial.docx")
            memorial.exportar_roteiro_csv(dados, pasta / "roteiro.csv")
            relatorio = dialog.montar_relatorio_tecnico(dados, identificacao)
            assert relatorio["validacao_calculos"]["status"] == "pass"
            dialog.exportar_relatorio_json(relatorio, pasta / "validacao.json")
            dialog.exportar_relatorio_html(relatorio, pasta / "validacao.html")
            layout = layouts.gerar_layout(dados, identificacao, nome=slug, formato_folha=formato, orientacao_folha=orientacao)
            layouts.exportar_pdf_alta_resolucao(layout, str(pasta / "planta.pdf"))
            svg = QgsLayoutExporter.SvgExportSettings()
            svg.textRenderFormat = Qgis.TextRenderFormat.AlwaysText
            assert QgsLayoutExporter(layout).exportToSvg(str(pasta / "planta.svg"), svg) == QgsLayoutExporter.ExportResult.Success
            png = QgsLayoutExporter.ImageExportSettings()
            png.dpi = 120
            assert QgsLayoutExporter(layout).exportToImage(str(pasta / "planta.png"), png) == QgsLayoutExporter.ExportResult.Success
            with ZipFile(pasta / "memorial.docx") as z:
                xml = ElementTree.fromstring(z.read("word/document.xml"))
                docx = "\n".join(n.text or "" for n in xml.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
            assert identificacao["imovel"] in docx
            area_texto = layout.itemById("agrimensura_area_perimetro").text()
            perimetro_texto = layout.itemById("agrimensura_perimetro_valor").text()
            assert area_texto in texto and area_texto in docx
            assert perimetro_texto in texto and perimetro_texto in docx
            with (pasta / "roteiro.csv").open(encoding="utf-8-sig", newline="") as arquivo:
                linhas = list(csv.DictReader(arquivo, delimiter=";"))
            assert len(linhas) == len(dados["segmentos"])
            registro = dict(caso=slug, formato=formato, orientacao=orientacao, vertices=len(dados["vertices"]),
                folhas=layout.pageCollection().pageCount(), area_esperada_m2=area, area_calculada_m2=dados["area_m2"],
                perimetro_esperado_m=perimetro, perimetro_calculado_m=dados["perimetro_m"],
                conferencias=relatorio["validacao_calculos"]["resumo"], consistencia="aprovada",
                pecas=[p.name for p in sorted(pasta.iterdir())], dados="Fictícios — referências de auditoria")
            manifesto.append(registro)
            print(json.dumps(registro, ensure_ascii=False), flush=True)
        (destino / "manifest.json").write_text(json.dumps(manifesto, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        projeto.clear()
    finally:
        # A aplicação compartilhada registra o encerramento uma única vez.
        QgsProject.instance().clear()


if __name__ == "__main__":
    main()
