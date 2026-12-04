"""Renderiza casos fictícios da planta VÉRTIA para conferência visual.

Uso: python tests/visual/render_samples.py --output output/vertia_1_13/retrato --orientation Retrato
Pode limitar os casos com --only a4_6v --only a4_longo_fechamento.
O bootstrap usa o ambiente oficial da instalação QGIS detectada pelo runner.
"""
import argparse
import importlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
_DLL_HANDLES = []
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))


def preparar_ambiente():
    if importlib.util.find_spec("qgis") is not None:
        return
    from run_tests import ambiente_osgeo4w, localizar_qgis
    raiz, prefixo = localizar_qgis()
    if raiz is None:
        raise RuntimeError("QGIS não localizado; configure QGIS_ROOT ou execute no shell PyQGIS.")
    ambiente = ambiente_osgeo4w(raiz)
    if not ambiente:
        raise RuntimeError("O launcher OSGeo4W não está disponível nesta instalação.")
    python_qgis = Path(ambiente["PYTHONHOME"]) / "python.exe"
    ambiente.update({
        "QGIS_ROOT": str(raiz), "QGIS_PREFIX_PATH": str(prefixo),
        "PYTHONPATH": os.pathsep.join((str(prefixo / "python"), str(prefixo / "python" / "plugins"))),
        "QT_QPA_PLATFORM": "offscreen", "PYTHONUTF8": "1",
    })
    raise SystemExit(subprocess.call([str(python_qgis), str(Path(__file__).resolve()), *sys.argv[1:]], env=ambiente))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "output" / "vertia_1_13")
    parser.add_argument("--dpi", type=int, default=180)
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--orientation", choices=("Automática", "Retrato", "Paisagem"), default="Paisagem")
    parser.add_argument("--thematic", action="store_true", help="Renderiza os mesmos imóveis como mapas temáticos.")
    args = parser.parse_args()
    preparar_ambiente()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if os.name == "nt" and hasattr(os, "add_dll_directory"):
        raiz_qgis = Path(os.environ.get("QGIS_ROOT", str(Path(sys.prefix).parent.parent)))
        for pasta in (raiz_qgis / "bin", raiz_qgis / "apps" / "qt5" / "bin",
                      Path(os.environ.get("QGIS_PREFIX_PATH", str(raiz_qgis / "apps" / "qgis-ltr"))) / "bin"):
            if pasta.is_dir():
                _DLL_HANDLES.append(os.add_dll_directory(str(pasta)))
    from qgis.core import (
        QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,
        QgsLayoutExporter, QgsPointXY, QgsProject, QgsVectorLayer,
    )
    from qgis.PyQt.QtGui import QFont, QFontDatabase

    prefixo = os.environ.get("QGIS_PREFIX_PATH")
    if prefixo:
        QgsApplication.setPrefixPath(prefixo, True)
    app = QgsApplication([], False)
    app.initQgis()
    try:
        for nome in ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"):
            fonte = Path("C:/Windows/Fonts") / nome
            if fonte.is_file():
                QFontDatabase.addApplicationFont(str(fonte))
        app.setFont(QFont("Arial", 9))
        dialogo = importlib.import_module(ROOT.name + ".main_dialog")
        layouts = importlib.import_module(ROOT.name + ".layout_generator")
        from fieldbook import calcular_caderneta

        crs = QgsCoordinateReferenceSystem("EPSG:31983")
        projeto = QgsProject.instance()
        identificacao = {
            "imovel": "Sítio Boa Esperança",
            "proprietario": "Marina de Oliveira",
            "matricula": "12.345 — cadastro fictício",
            "municipio": "Município Exemplo / MG",
            "responsavel": "Alexandre Pereira",
            "crea": "0000000000",
            "art_rrt": "ART demonstrativa 000000",
            "fontes": "Levantamento sintético para conferência visual",
            "data_referencia": "02/12/2026",
        }
        longa = dict(identificacao,
            imovel="Fazenda Boa Esperança — Gleba Norte, Setor de Recuperação e Área de Produção Agroflorestal",
            proprietario="Cooperativa de Agricultores Familiares e Produtores Agroflorestais da Região do Vale do Rio Claro",
            matricula="Matrícula demonstrativa 12.345 / Livro 2 — Registro de Imóveis da Comarca Exemplo",
            municipio="Município de Santa Esperança do Vale do Rio Claro / Minas Gerais",
            responsavel="Alexandre Pereira de Albuquerque — Engenheiro Agrimensor e Cartógrafo",
            art_rrt="ART demonstrativa 000000000000 / revisão técnica 02",
            fontes="Observações fictícias de poligonal fechada; ajuste angular uniforme e compensação Bowditch; "
                   "base cartográfica de demonstração. Dados sem validade para qualquer imóvel real.",
        )
        hexagono = [(0, 0), (0, 160), (70, 200), (180, 180), (220, 60), (140, -20)]
        denso = [(1000 * math.sin(2 * math.pi * i / 120),
                  1000 * math.cos(2 * math.pi * i / 120)) for i in range(120)]
        casos = [
            ("a3_6v", "A3", hexagono, identificacao, False),
            ("a4_6v", "A4", hexagono, identificacao, False),
            ("a4_longo_fechamento", "A4", None, longa, True),
            ("a4_denso_120v", "A4", denso, identificacao, False),
            ("a3_faixa_vertical", "A3", [(0, 0), (0, 300), (35, 300), (35, 0)], identificacao, False),
            ("a3_faixa_horizontal", "A3", [(0, 0), (0, 60), (850, 60), (850, 0)], identificacao, False),
            ("a4_cadastro_extenso", "A4", hexagono,
             dict(longa, imovel=longa["imovel"] * 3, fontes=(longa["fontes"] + " ") * 12), False),
        ]
        manifest = []
        destino = args.output.resolve()
        destino.mkdir(parents=True, exist_ok=True)
        for slug, formato, pontos_locais, cadastro, fechamento in casos:
            if args.only and slug not in args.only:
                continue
            projeto.clear()
            calculo = None
            if fechamento:
                angulos = [120 + segundos / 3600 for segundos in (2, -1, 1, 0, 1, -1)]
                distancias = [100.002, 99.998, 100.001, 100.003, 99.999, 100.000]
                observacoes = [dict(vertice=f"P-{i + 1:02d}", angulo_graus=a, distancia_m=d)
                               for i, (a, d) in enumerate(zip(angulos, distancias))]
                calculo = calcular_caderneta(observacoes, 500000, 7000000, 0,
                                            tolerancia_angular_segundos=10,
                                            tolerancia_relativa_denominador=1000)
                calculo["resumo"]["referencia_tolerancia"] = "Critério fictício de demonstração"
                pontos = [QgsPointXY(v["leste"], v["norte"]) for v in calculo["vertices"]]
            else:
                pontos = [QgsPointXY(500000 + e, 7000000 + n) for e, n in pontos_locais]
            camada = QgsVectorLayer("Polygon?crs=EPSG:31983", "Imóvel fictício — " + slug, "memory")
            feicao = QgsFeature(camada.fields())
            feicao.setGeometry(QgsGeometry.fromPolygonXY([pontos + [pontos[0]]]))
            if not camada.dataProvider().addFeatures([feicao])[0]:
                raise RuntimeError("Falha ao criar a geometria de demonstração: " + slug)
            camada.updateExtents()
            projeto.addMapLayer(camada)
            feicao = next(camada.getFeatures())
            dados = dialogo.processar_poligonal(feicao, crs, crs)
            dados.update(camada_origem_id=camada.id(), feicao_origem_id=feicao.id())
            if calculo:
                dados["fechamento_caderneta"] = calculo["resumo"]
                dados["calculo_caderneta"] = calculo
            for i, segmento in enumerate(dados["segmentos"]):
                segmento["tipo_limite"] = ("Cerca", "Divisa seca", "Estrada municipal")[i % 3]
                segmento["confrontante"] = ("Sítio vizinho — proprietário fictício", "Gleba de demonstração", "Município Exemplo")[i % 3]
            if args.thematic:
                from qgis.core import QgsLayerTreeModel, QgsMapThemeCollection
                tema = "Levantamento de demonstração"
                registro_tema = QgsMapThemeCollection.createThemeFromCurrentState(
                    projeto.layerTreeRoot(), QgsLayerTreeModel(projeto.layerTreeRoot()))
                projeto.mapThemeCollection().insert(tema, registro_tema)
                layout = layouts.gerar_layout_tematico(dados, cadastro, tema, "Mapa de uso e ocupação",
                    formato_folha=formato, orientacao_folha=args.orientation)
            else:
                layout = layouts.gerar_layout(dados, cadastro, nome="VÉRTIA QA — " + slug,
                    formato_folha=formato, orientacao_folha=args.orientation)
            app.processEvents()
            pasta = destino / slug
            pasta.mkdir(parents=True, exist_ok=True)
            # Somente prévias produzidas por este script; evita folhas antigas
            # sobrando quando uma revisão altera a quantidade de páginas.
            for antigo in pasta.glob("planta*.png"):
                if re.fullmatch(r"planta(?:_\d+)?\.png", antigo.name):
                    antigo.unlink()
            png = pasta / "planta.png"
            pdf = pasta / "planta.pdf"
            image_settings = QgsLayoutExporter.ImageExportSettings()
            image_settings.dpi = args.dpi
            resultado = QgsLayoutExporter(layout).exportToImage(str(png), image_settings)
            if resultado != QgsLayoutExporter.Success:
                raise RuntimeError(f"Falha PNG em {slug}: {resultado}")
            layouts.exportar_pdf_alta_resolucao(layout, str(pdf))
            mapa = layout.itemById("agrimensura_mapa_tematico" if args.thematic else "agrimensura_mapa_principal")
            registro = {
                "caso": slug, "formato": formato, "vertices": len(dados["vertices"]),
                "orientacao_solicitada": args.orientation,
                "orientacao_resolvida": layout.customProperty("agrimensura/orientacao_folha"),
                "tematico": args.thematic,
                "paginas": layout.pageCollection().pageCount(),
                "area_m2": dados["area_m2"], "perimetro_m": dados["perimetro_m"],
                "escala_mapa": mapa.scale(), "pdf": str(pdf),
                "pngs": [str(p) for p in sorted(pasta.glob("planta*.png"))],
                "dados": "Fictícios — uso exclusivo na conferência visual do plugin",
            }
            manifest.append(registro)
            print(json.dumps(registro, ensure_ascii=False), flush=True)
        (destino / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        projeto.clear()
    finally:
        app.exitQgis()


if __name__ == "__main__":
    main()
