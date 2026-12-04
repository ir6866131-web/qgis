"""Valida e empacota o plugin: python build_plugin.py [--check] [--output ZIP].

Usa apenas a biblioteca padrão. O pacote inclui uma lista explícita de módulos
e recursos públicos, nunca a pasta de trabalho inteira.
"""
import argparse
import ast
import configparser
import hashlib
import os
from pathlib import Path
import re
import tempfile
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parent
PLUGIN_DIRECTORY = "pyqgis_agrimensura"
RUNTIME_MODULES = (
    "__init__.py", "agrimensura_automatica.py", "contours.py", "fieldbook.py",
    "layout_generator.py", "magnetic_model.py", "main_dialog.py",
    "memorial_builder.py", "polygon_preview.py", "quality_report.py", "service_store.py",
    "subdivision.py", "subdivision_workflow.py", "subdivision_dialog.py", "subdivision_delivery.py",
    "client_registry.py", "cadastral_import.py", "crs_detection.py", "geometry_checks.py",
)
REQUIRED_RESOURCES = (
    "metadata.txt", "README.md", "LICENSE", "LICENSE-pygeomag.txt",
    "modelo_caderneta.csv", "icon.svg", "north_arrow.svg",
)


def _read_internal(root, relative):
    path = root / relative
    try:
        path.resolve().relative_to(root)
    except ValueError as error:
        raise ValueError("Recurso fora da pasta do plugin: " + relative) from error
    if path.is_symlink() or not path.is_file():
        raise ValueError("Arquivo obrigatório ausente ou vínculo não permitido: " + relative)
    return path.read_bytes()


def validate_plugin(source=ROOT):
    """Retorna versão e snapshot validado dos arquivos, sem importar PyQGIS."""
    root = Path(source).resolve()
    if not root.is_dir():
        raise ValueError("Pasta do plugin não encontrada: " + str(root))
    filenames = set(RUNTIME_MODULES + REQUIRED_RESOURCES)
    for pattern in ("*.svg", "LICENSE*", "docs/*.md"):
        filenames.update(path.relative_to(root).as_posix() for path in root.glob(pattern) if path.is_file())
    files = {name: _read_internal(root, name) for name in sorted(filenames)}

    metadata = configparser.ConfigParser(interpolation=None)
    metadata.read_string(files["metadata.txt"].decode("utf-8-sig"))
    for field in ("name", "version", "qgisMinimumVersion", "description", "author", "email", "icon"):
        if not metadata.get("general", field, fallback="").strip():
            raise ValueError("metadata.txt: campo obrigatório ausente: " + field)
    version = metadata.get("general", "version").strip()
    if not re.fullmatch(r"[0-9][A-Za-z0-9._+-]*", version) or ".." in version:
        raise ValueError("metadata.txt: versão inválida para nomear o pacote.")
    minimum = metadata.get("general", "qgisMinimumVersion").strip()
    if not re.fullmatch(r"\d+\.\d+(?:\.\d+)?", minimum):
        raise ValueError("metadata.txt: qgisMinimumVersion inválida.")
    icon = metadata.get("general", "icon").strip()
    if icon not in files or not icon.endswith(".svg"):
        raise ValueError("metadata.txt: ícone ausente da lista de recursos SVG.")

    modules = {Path(name).stem for name in RUNTIME_MODULES}
    for filename in RUNTIME_MODULES:
        try:
            tree = ast.parse(files[filename], filename=filename)
            compile(tree, filename, "exec")
        except (SyntaxError, ValueError) as error:
            raise ValueError("Fonte Python inválida: " + filename) from error
        if filename == "__init__.py":
            factories = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "classFactory"]
            if not factories or not factories[0].args.args:
                raise ValueError("__init__.py deve definir classFactory(iface).")
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.level:
                continue
            imported = [node.module.split(".")[0]] if node.module else [alias.name for alias in node.names]
            if node.level != 1 or any(name not in modules for name in imported):
                raise ValueError("Dependência local ausente do pacote em " + filename + ": " + str(node.module))

    for filename, contents in files.items():
        if filename.endswith(".svg"):
            try:
                svg = ElementTree.fromstring(contents)
            except ElementTree.ParseError as error:
                raise ValueError("SVG inválido: " + filename) from error
            if svg.tag.split("}")[-1] != "svg":
                raise ValueError("Recurso não é SVG: " + filename)
    return version, files


def build_plugin(source=ROOT, output=None):
    """Cria ZIP determinístico e arquivo SHA256 a partir do snapshot validado."""
    root = Path(source).resolve()
    version, files = validate_plugin(root)
    destination = Path(output).resolve() if output is not None else root / "dist" / (PLUGIN_DIRECTORY + "-" + version + ".zip")
    if destination.suffix.lower() != ".zip":
        raise ValueError("O arquivo de saída deve ter extensão .zip.")
    if destination in [root / filename for filename in files]:
        raise ValueError("A saída não pode substituir um arquivo do plugin.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".zip.tmp", delete=False) as temporary:
            temporary_path = Path(temporary.name)
        with ZipFile(temporary_path, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for filename, contents in files.items():
                info = ZipInfo(PLUGIN_DIRECTORY + "/" + filename, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                info.compress_type = ZIP_DEFLATED
                archive.writestr(info, contents, compress_type=ZIP_DEFLATED, compresslevel=9)
        with ZipFile(temporary_path) as archive:
            expected = {PLUGIN_DIRECTORY + "/" + filename for filename in files}
            if set(archive.namelist()) != expected or archive.testzip() is not None:
                raise ValueError("Falha na verificação do ZIP gerado.")
        digest = hashlib.sha256(temporary_path.read_bytes()).hexdigest()
        os.replace(temporary_path, destination)
        temporary_path = None
        checksum = destination.with_suffix(destination.suffix + ".sha256")
        checksum.write_text(digest + "  " + destination.name + "\n", encoding="utf-8")
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return destination, checksum, digest, len(files)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Valida fontes e recursos sem gerar arquivos.")
    parser.add_argument("--output", type=Path, help="Caminho alternativo para o ZIP.")
    args = parser.parse_args(argv)
    try:
        if args.check:
            version, files = validate_plugin()
            print("Plugin " + version + ": " + str(len(files)) + " arquivos validados; nenhum pacote gerado.")
        else:
            archive, checksum, digest, count = build_plugin(output=args.output)
            print(str(archive))
            print(str(checksum))
            print("SHA256 " + digest + " (" + str(count) + " arquivos)")
    except (OSError, ValueError, configparser.Error) as error:
        parser.exit(1, "Falha no empacotamento: " + str(error) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
