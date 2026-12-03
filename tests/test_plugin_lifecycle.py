"""Carregamento, ação Qt e desconexão do controlador do plugin."""
import importlib
import unittest
from unittest.mock import MagicMock, patch

from tests.test_geometry_logic import QGIS_APP, RAIZ_PLUGIN
from qgis.core import QgsProject
from qgis.PyQt.QtWidgets import QWidget
from qgis.PyQt.QtXml import QDomDocument


package = importlib.import_module(RAIZ_PLUGIN.name)
controller = importlib.import_module(f"{RAIZ_PLUGIN.name}.agrimensura_automatica")


class PluginLifecycleTests(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()
        self.window = QWidget()
        self.addCleanup(self.window.close)
        self.iface = MagicMock()
        self.iface.mainWindow.return_value = self.window
        self.plugin = package.classFactory(self.iface)
        self.addCleanup(self.plugin.unload)

    def tearDown(self):
        QgsProject.instance().clear()

    def test_pacote_carrega_acao_com_icone_e_remove_menu_e_toolbar(self):
        self.plugin.initGui()
        self.assertIsInstance(self.plugin, controller.AgrimensuraAutomaticaPlugin)
        self.assertFalse(self.plugin.action.icon().isNull())
        self.iface.addPluginToMenu.assert_called_once_with("&VÉRTIA", self.plugin.action)
        self.iface.addToolBarIcon.assert_called_once_with(self.plugin.action)
        self.plugin.unload()
        self.iface.removePluginMenu.assert_called_once_with("&VÉRTIA", self.plugin.action)
        self.iface.removeToolBarIcon.assert_called_once_with(self.plugin.action)

    def test_acao_do_menu_abre_uma_janela_e_executa_o_dialogo(self):
        self.plugin.initGui()
        with patch.object(controller, "AgrimensuraDialog") as dialogo:
            self.plugin.action.trigger()
            dialogo.assert_called_once_with(self.iface)
            dialogo.return_value.exec.assert_called_once_with()

    def test_descarregar_desconecta_restauracao_na_abertura_de_projeto(self):
        chamadas = []
        self.plugin._restaurar_orientacao = lambda *args: chamadas.append("restaurou")
        self.plugin.initGui()
        self.assertEqual(len(chamadas), 1)
        QgsProject.instance().readProject.emit(QDomDocument())
        self.assertEqual(len(chamadas), 2)
        self.plugin.unload()
        QgsProject.instance().readProject.emit(QDomDocument())
        self.assertEqual(len(chamadas), 2)


if __name__ == "__main__":
    unittest.main()
