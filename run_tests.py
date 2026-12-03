"""Testes: python run_tests.py; sem GIS: --no-qgis --pattern test_fieldbook.py.

Defina QGIS_ROOT para escolher uma instalação específica no Windows.
"""
import argparse
import os
import subprocess
import sys
import unittest
from pathlib import Path


RAIZ = Path(__file__).resolve().parent
_DLL_HANDLES = []


def localizar_qgis():
    candidatos = []
    for variavel in ("QGIS_ROOT", "OSGEO4W_ROOT"):
        if os.environ.get(variavel):
            candidatos.append(Path(os.environ[variavel]))
    if os.environ.get("QGIS_PREFIX_PATH"):
        candidatos.append(Path(os.environ["QGIS_PREFIX_PATH"]).parent.parent)
    candidatos.extend(Path(sys.prefix).parents)
    if os.name == "nt":
        programas = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        candidatos.extend(sorted(programas.glob("QGIS *"), reverse=True))
        candidatos.extend((Path("C:/OSGeo4W"), Path("C:/OSGeo4W64")))
    for raiz in candidatos:
        for nome in ("qgis-ltr", "qgis"):
            prefixo = raiz / "apps" / nome
            if (prefixo / "python" / "qgis").is_dir():
                return raiz, prefixo
    return None, None


def ambiente_osgeo4w(raiz):
    """Carrega o mesmo ambiente do launcher oficial, sem executar testes via shell.

    O launcher limpa PATH e aplica todos os arquivos etc/ini/*.bat. Preservar
    o PATH de outro Python pode carregar DLLs homônimas incompatíveis.
    """
    script = raiz / "bin" / "o4w_env.bat"
    if not script.is_file():
        return None
    ambiente = dict(os.environ, AGRIMENSURA_QGIS_ENV_BATCH=str(script))
    comando = 'call "%AGRIMENSURA_QGIS_ENV_BATCH%" >nul && set'
    # cmd.exe exige suas próprias aspas; list2cmdline as escaparia com barras.
    shell = os.environ.get("COMSPEC", "cmd.exe")
    resultado = subprocess.run(
        f'"{shell}" /d /u /c {comando}',
        env=ambiente, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-16-le", errors="replace", check=False,
    )
    if resultado.returncode:
        raise RuntimeError("Não foi possível preparar o ambiente pelo o4w_env.bat do QGIS.")
    configurado = {}
    for linha in resultado.stdout.splitlines():
        chave, separador, valor = linha.partition("=")
        if separador and chave:
            configurado[chave.upper()] = valor
    configurado.pop("AGRIMENSURA_QGIS_ENV_BATCH", None)
    if not configurado.get("PYTHONHOME"):
        raise RuntimeError("O ambiente OSGeo4W não informou PYTHONHOME.")
    return configurado


def configurar_qgis():
    raiz, prefixo = localizar_qgis()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("PYTHONUTF8", "1")
    if raiz is None:
        return  # Linux/macOS e shells OSGeo4W podem já fornecer PYTHONPATH.
    python_dirs = sorted((raiz / "apps").glob("Python3*"), reverse=True)
    if os.name == "nt" and os.environ.get("AGRIMENSURA_TEST_CHILD") and os.environ.get("PYTHONHOME"):
        python_dirs = [Path(os.environ["PYTHONHOME"])]
    if os.name == "nt" and not os.environ.get("AGRIMENSURA_TEST_CHILD"):
        ambiente = ambiente_osgeo4w(raiz)
        if ambiente:
            python_home = Path(ambiente["PYTHONHOME"])
            python_qgis = python_home / "python.exe"
            if not python_qgis.is_file():
                python_qgis = raiz / "bin" / "python.exe"
            ambiente.update({
                "AGRIMENSURA_TEST_CHILD": "1",
                "QGIS_ROOT": str(raiz),
                "QGIS_PREFIX_PATH": str(prefixo),
                "PYTHONPATH": os.pathsep.join((str(prefixo / "python"), str(prefixo / "python" / "plugins"))),
                "QT_QPA_PLATFORM": os.environ.get("QT_QPA_PLATFORM", "offscreen"),
                "PYTHONUTF8": "1",
            })
            raise SystemExit(subprocess.call(
                [str(python_qgis), str(Path(__file__).resolve()), *sys.argv[1:]],
                env=ambiente,
            ))
    dll_dirs = [raiz / "bin", prefixo / "bin", raiz / "apps" / "qt5" / "bin"]
    dll_dirs += [raiz / "apps" / "gdal" / "bin", *python_dirs]
    caminho_existente = os.environ.get("PATH", "")
    if os.name == "nt" and not os.environ.get("AGRIMENSURA_TEST_CHILD"):
        # Instalações sem o launcher ainda precisam isolar DLLs de outros Pythons.
        windows = Path(os.environ.get("WINDIR", "C:/Windows"))
        caminho_existente = os.pathsep.join(str(p) for p in (windows / "System32", windows, windows / "System32" / "Wbem"))
    os.environ["PATH"] = os.pathsep.join(str(p) for p in dll_dirs if p.is_dir()) + os.pathsep + caminho_existente
    os.environ["QGIS_PREFIX_PATH"] = str(prefixo)
    os.environ["QT_PLUGIN_PATH"] = os.pathsep.join(
        str(p) for p in (prefixo / "qtplugins", raiz / "apps" / "qt5" / "plugins") if p.is_dir()
    )
    os.environ.setdefault("GDAL_DATA", str(raiz / "apps" / "gdal" / "share" / "gdal"))
    os.environ.setdefault("PROJ_DATA", str(raiz / "share" / "proj"))
    caminhos_python = [prefixo / "python", prefixo / "python" / "plugins"]
    caminhos_python += [p / "Lib" / "site-packages" for p in python_dirs]
    os.environ["PYTHONPATH"] = os.pathsep.join(str(p) for p in caminhos_python if p.is_dir()) + os.pathsep + os.environ.get("PYTHONPATH", "")
    if os.name == "nt":
        python_qgis = next((p / "python.exe" for p in python_dirs if (p / "python.exe").is_file()), raiz / "bin" / "python.exe")
        if python_qgis.is_file() and not os.environ.get("AGRIMENSURA_TEST_CHILD"):
            ambiente = dict(os.environ, AGRIMENSURA_TEST_CHILD="1")
            if python_dirs:
                ambiente["PYTHONHOME"] = str(python_dirs[0])
            raise SystemExit(subprocess.call([str(python_qgis), str(Path(__file__).resolve()), *sys.argv[1:]], env=ambiente))
        if hasattr(os, "add_dll_directory"):
            for diretorio in dll_dirs:
                if diretorio.is_dir():
                    _DLL_HANDLES.append(os.add_dll_directory(str(diretorio)))
    for caminho in reversed(caminhos_python):
        if caminho.is_dir():
            sys.path.insert(0, str(caminho))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-qgis", action="store_true", help="Não configura nem troca o interpretador Python.")
    parser.add_argument("--pattern", default="test_*.py", help="Padrão de arquivos de teste.")
    args = parser.parse_args()
    if not args.no_qgis:
        configurar_qgis()
    sys.path.insert(0, str(RAIZ))
    suite = unittest.TestLoader().discover(str(RAIZ / "tests"), pattern=args.pattern, top_level_dir=str(RAIZ))
    resultado = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if resultado.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
