import os
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction
from .main_dialog import AgrimensuraDialog
from qgis.core import QgsProject


class AgrimensuraAutomaticaPlugin:
    """Controlador mínimo do plugin carregado pelo QGIS."""

    def __init__(self, iface):
        self.iface = iface
        self.action = None

    def initGui(self):
        icon_path = os.path.join(os.path.dirname(__file__), "icon.svg")
        self.action = QAction(QIcon(icon_path), "VÉRTIA: memorial e planta", self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.iface.addPluginToMenu("&VÉRTIA", self.action)
        self.iface.addToolBarIcon(self.action)
        QgsProject.instance().readProject.connect(self._restaurar_orientacao)
        self._restaurar_orientacao()

    def _restaurar_orientacao(self, *args):
        projeto = QgsProject.instance()
        if not any(layout.customProperty("agrimensura/orientacao_mapa_id", "")
                   for layout in projeto.layoutManager().printLayouts()):
            return
        from .layout_generator import restaurar_vinculos_orientacao
        restaurar_vinculos_orientacao(projeto)

    def unload(self):
        try:
            QgsProject.instance().readProject.disconnect(self._restaurar_orientacao)
        except (TypeError, RuntimeError):
            pass
        if self.action:
            self.iface.removePluginMenu("&VÉRTIA", self.action)
            self.iface.removeToolBarIcon(self.action)

    def run(self):
        dialog = AgrimensuraDialog(self.iface)
        dialog.exec()
