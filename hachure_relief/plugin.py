from pathlib import Path

from qgis.core import (
    QgsApplication, QgsHillshadeRenderer, QgsProcessingProvider, QgsProject,
    QgsRasterLayer,
)

from .algorithms import Draw, Guides


class Provider(QgsProcessingProvider):
    def id(self):
        return "hachurerelief"

    def name(self):
        return "Hachure Relief"

    def loadAlgorithms(self):
        self.addAlgorithm(Guides())
        self.addAlgorithm(Draw())


class HachureRelief:
    def __init__(self, iface):
        self.iface = iface
        self.provider = None
        self.actions = []

    def initProcessing(self):
        if self.provider is None:
            self.provider = Provider()
            QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):
        try:
            from qgis.PyQt.QtGui import QAction
        except ImportError:
            from qgis.PyQt.QtWidgets import QAction
        import processing
        self.initProcessing()
        for title, callback in (
            ("Load Little Caliente example", self.example),
            ("Extract ridgelines and valleys", lambda: processing.execAlgorithmDialog("hachurerelief:terrain_guides")),
            ("Draw engraved hachures", lambda: processing.execAlgorithmDialog("hachurerelief:draw_hachures")),
        ):
            action = QAction(title, self.iface.mainWindow())
            action.triggered.connect(callback)
            self.iface.addPluginToMenu("Hachure Relief", action)
            self.actions.append(action)

    def example(self):
        path = Path(__file__).parent / "example" / "little_caliente.tif"
        layer = QgsRasterLayer(str(path), "Little Caliente · USGS elevation", "gdal")
        if not layer.isValid():
            self.iface.messageBar().pushWarning("Hachure Relief", "Could not load the bundled DEM.")
            return
        renderer = QgsHillshadeRenderer(layer.dataProvider(), 1, 315, 45)
        renderer.setOpacity(.24)
        layer.setRenderer(renderer)
        QgsProject.instance().addMapLayer(layer)
        self.iface.setActiveLayer(layer)
        self.iface.zoomToActiveLayer()

    def unload(self):
        for action in self.actions:
            self.iface.removePluginMenu("Hachure Relief", action)
            action.deleteLater()
        self.actions.clear()
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
