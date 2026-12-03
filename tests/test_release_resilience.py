"""Uma falha no build não pode destruir a versão já entregue ao cliente."""
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tests import test_packaging as fixtures
import build_plugin as packaging


class ReleaseResilienceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.PackagingTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        self.destino = self.root / "release" / "plugin.zip"

    def test_fonte_invalida_nao_sobrescreve_zip_e_hash_anteriores(self):
        destino, checksum, _, _ = packaging.build_plugin(self.root, self.destino)
        anterior, hash_anterior = destino.read_bytes(), checksum.read_bytes()
        (self.root / "main_dialog.py").write_text("def incompleto(:\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Fonte Python inválida"):
            packaging.build_plugin(self.root, destino)
        self.assertEqual(destino.read_bytes(), anterior)
        self.assertEqual(checksum.read_bytes(), hash_anterior)
        self.assertEqual(set(destino.parent.iterdir()), {destino, checksum})

    def test_falha_ao_publicar_zip_preserva_release_e_limpa_temporario(self):
        destino, checksum, _, _ = packaging.build_plugin(self.root, self.destino)
        anterior, hash_anterior = destino.read_bytes(), checksum.read_bytes()
        (self.root / "main_dialog.py").write_text("# revisão válida\n", encoding="utf-8")
        with patch.object(packaging.os, "replace", side_effect=PermissionError("ZIP aberto")):
            with self.assertRaises(PermissionError):
                packaging.build_plugin(self.root, destino)
        self.assertEqual(destino.read_bytes(), anterior)
        self.assertEqual(checksum.read_bytes(), hash_anterior)
        self.assertEqual(set(destino.parent.iterdir()), {destino, checksum})

    def test_destino_com_extensao_invalida_nao_cria_pasta_nem_arquivo(self):
        caminho = self.root / "nao_criar" / "plugin.exe"
        with self.assertRaisesRegex(ValueError, "extensão"):
            packaging.build_plugin(self.root, caminho)
        self.assertFalse(caminho.parent.exists())

    def test_build_nao_pode_substituir_arquivo_do_plugin(self):
        # LICENSE* entra no snapshot; .zip evita a recusa anterior por extensão.
        caminho = self.root / "LICENSE-extra.zip"
        original = b"Recurso do plugin que deve ser preservado."
        caminho.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "não pode substituir"):
            packaging.build_plugin(self.root, caminho)
        self.assertEqual(caminho.read_bytes(), original)

    def test_importacao_acima_da_raiz_do_plugin_e_recusada_antes_do_build(self):
        (self.root / "main_dialog.py").write_text("from ..externo import recurso\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Dependência local ausente"):
            packaging.build_plugin(self.root, self.destino)
        self.assertFalse(self.destino.parent.exists())

    def test_recursos_do_zip_correspondem_ao_snapshot_validado(self):
        (self.root / "docs").mkdir()
        (self.root / "docs" / "GUIA.md").write_text("# Instalação\nTexto com acentuação.\n", encoding="utf-8")
        _, esperado = packaging.validate_plugin(self.root)
        caminho, _, _, quantidade = packaging.build_plugin(self.root, self.destino)
        with ZipFile(caminho) as pacote:
            self.assertEqual(quantidade, len(esperado))
            for nome, conteudo in esperado.items():
                with self.subTest(arquivo=nome):
                    entrada = pacote.getinfo("pyqgis_agrimensura/" + nome)
                    self.assertEqual(pacote.read(entrada), conteudo)
                    self.assertEqual(entrada.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertFalse(Path(entrada.filename).is_absolute())
                    self.assertNotIn("..", Path(entrada.filename).parts)


if __name__ == "__main__":
    unittest.main()
