"""Verifica integridade e exclusão de arquivos privados no ZIP instalável."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from build_plugin import RUNTIME_MODULES, REQUIRED_RESOURCES, build_plugin, validate_plugin


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for filename in RUNTIME_MODULES:
            (self.root / filename).write_text("# módulo sintético\n", encoding="utf-8")
        (self.root / "__init__.py").write_text("def classFactory(iface):\n    return iface\n", encoding="utf-8")
        for filename in REQUIRED_RESOURCES:
            if filename.endswith(".svg"):
                contents = '<svg xmlns="http://www.w3.org/2000/svg"/>'
            else:
                contents = "recurso de teste\n"
            (self.root / filename).write_text(contents, encoding="utf-8")
        (self.root / "metadata.txt").write_text(
            "[general]\nname=Teste\nversion=1.8.0\nqgisMinimumVersion=3.16\n"
            "description=Teste\nauthor=Equipe\nemail=teste@example.com\nicon=icon.svg\n",
            encoding="utf-8",
        )

    def test_zip_tem_raiz_instalavel_hash_e_conteudo_deterministico(self):
        for directory in ("tests", "tmp", ".git", "__pycache__", "render_check", "docs"):
            (self.root / directory).mkdir()
            (self.root / directory / "segredo.txt").write_text("não distribuir", encoding="utf-8")
        (self.root / "docs" / "GUIA.md").write_text("# Guia\n", encoding="utf-8")
        (self.root / "build_plugin.py").write_text("# ferramenta local\n", encoding="utf-8")
        (self.root / "run_tests.py").write_text("# ferramenta local\n", encoding="utf-8")
        first, checksum, digest, count = build_plugin(self.root)
        second, _, digest_second, _ = build_plugin(self.root, self.root / "dist" / "copia.zip")
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(digest, digest_second)
        self.assertEqual(digest, hashlib.sha256(first.read_bytes()).hexdigest())
        self.assertEqual(checksum.read_text(encoding="ascii"), digest + "  " + first.name + "\n")
        with ZipFile(first) as archive:
            entries = archive.namelist()
            self.assertEqual(len(entries), count)
            self.assertIn("pyqgis_agrimensura/docs/GUIA.md", entries)
            self.assertIn("pyqgis_agrimensura/__init__.py", entries)
            self.assertTrue(all(name.startswith("pyqgis_agrimensura/") for name in entries))
            self.assertFalse(any("segredo" in name or name.endswith("build_plugin.py") or name.endswith("run_tests.py") for name in entries))
            self.assertIsNone(archive.testzip())

    def test_rejeita_modulo_ausente_e_sintaxe_invalida_antes_de_gravar(self):
        (self.root / "fieldbook.py").unlink()
        with self.assertRaisesRegex(ValueError, "ausente"):
            build_plugin(self.root)
        self.assertFalse((self.root / "dist").exists())
        (self.root / "fieldbook.py").write_text("def quebrado(:\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Fonte Python inválida"):
            build_plugin(self.root)

    def test_rejeita_entrada_qgis_e_dependencia_local_incompletas(self):
        (self.root / "__init__.py").write_text("def outra():\n    pass\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "classFactory"):
            validate_plugin(self.root)
        (self.root / "__init__.py").write_text("def classFactory(iface):\n    from .ausente import Plugin\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Dependência local ausente"):
            validate_plugin(self.root)

    def test_rejeita_metadata_insegura_e_svg_invalido(self):
        metadata = self.root / "metadata.txt"
        original = metadata.read_text(encoding="utf-8")
        metadata.write_text(original.replace("1.8.0", "../fora"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "versão inválida"):
            validate_plugin(self.root)
        metadata.write_text(original, encoding="utf-8")
        (self.root / "icon.svg").write_text("<png/>", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "não é SVG"):
            validate_plugin(self.root)


if __name__ == "__main__":
    unittest.main()
