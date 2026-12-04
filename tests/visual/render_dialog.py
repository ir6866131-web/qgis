"""Prévias reproduzíveis do diálogo, com clientes e imóveis fictícios."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
_DLL_HANDLES = []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "output/vertia_1_14/interface")
    args = parser.parse_args()
    if not os.environ.get("VERTIA_DIALOG_RENDER_CHILD"):
        from run_tests import ambiente_osgeo4w, localizar_qgis
        raiz, prefixo = localizar_qgis()
        if raiz is None:
            raise RuntimeError("Configure uma instalação QGIS para renderizar o diálogo.")
        env = ambiente_osgeo4w(raiz)
        env.update(VERTIA_DIALOG_RENDER_CHILD="1", QGIS_ROOT=str(raiz), QGIS_PREFIX_PATH=str(prefixo),
            PYTHONPATH=os.pathsep.join((str(prefixo / "python"), str(prefixo / "python/plugins"))),
            PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen")
        raise SystemExit(subprocess.call([str(Path(env["PYTHONHOME"]) / "python.exe"), "-B",
                                         str(Path(__file__).resolve()), *sys.argv[1:]], env=env))
    if os.name == "nt" and hasattr(os, "add_dll_directory"):
        raiz = Path(os.environ["QGIS_ROOT"])
        for pasta in (raiz / "bin", Path(os.environ["QGIS_PREFIX_PATH"]) / "bin", raiz / "apps/qt5/bin",
                      raiz / "apps/gdal/bin", Path(sys.prefix)):
            if pasta.is_dir():
                _DLL_HANDLES.append(os.add_dll_directory(str(pasta)))
    from tests.test_cadastral_workflow import CadastralWorkflowTests
    from tests.test_geometry_logic import QGIS_APP, modulo_dialogo

    destino = args.output.resolve()
    destino.mkdir(parents=True, exist_ok=True)
    caso = CadastralWorkflowTests()
    caso.setUp()
    try:
        janela, _, _, _ = caso.criar([{"nome_area": "Fazenda Modelo — dados fictícios", "registro_m": "12345 — exemplo",
            "codigo_imo": "1234567890123", "rt": "AB12", "municipio": "Município Exemplo / MG"}])
        janela.proprietario.setText("Cliente fictício — demonstração")
        janela.cpf.setText("000.000.000-00")
        janela.telefone.setText("(00) 00000-0000")
        janela.email_cliente.setText("cliente@example.invalid")
        janela.endereco_cliente.setText("Endereço fictício para conferência da interface")
        janela.responsavel.setText("Profissional fictício")
        janela.crea.setText("Registro demonstrativo")
        janela.art_rrt.setText("ART demonstrativa")
        janela.fontes_dados.setText("Geometria sintética para conferência")
        janela.data_referencia.setText("04/12/2026")
        assert janela.salvar_cliente()
        janela.resize(820, 700)
        janela.show()
        for indice, nome in ((0, "cadastro"), (1, "levantamento")):
            janela.abas.setCurrentIndex(indice)
            QGIS_APP.processEvents()
            assert janela.grab().save(str(destino / (nome + ".png")))
        assert janela.calcular()
        QGIS_APP.processEvents()
        assert janela.grab().save(str(destino / "resultados.png"))
        relatorio = modulo_dialogo.montar_relatorio_tecnico(janela.dados, janela._identificacao())
        modulo_dialogo.exportar_relatorio_json(relatorio, destino / "validacao_exemplo.json")
        modulo_dialogo.exportar_relatorio_html(relatorio, destino / "validacao_exemplo.html")
        print("Três abas renderizadas; catálogo isolado temporário; relatório fictício JSON/HTML exportado.")
    finally:
        caso.tearDown()
        caso.doCleanups()


if __name__ == "__main__":
    main()
