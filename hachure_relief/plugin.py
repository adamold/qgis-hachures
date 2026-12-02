from pathlib import Path

from qgis.core import (
    QgsApplication, QgsProcessingProvider, QgsProject, QgsProviderRegistry,
    QgsReferencedRectangle,
    QgsRasterLayer,
)

from .algorithms import Draw, Guides
from .download import DownloadDEM


class Provider(QgsProcessingProvider):
    def id(self):
        return "hachurerelief"

    def name(self):
        return "Hachure Relief"

    def supportedOutputRasterLayerExtensions(self):
        return ["tif", "tiff"]

    def loadAlgorithms(self):
        self.addAlgorithm(DownloadDEM())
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
        self.initProcessing()
        for title, callback in (
            ("Open local DEM files…", self.open_local),
            ("Download DEM for an area…", self.download),
            ("Extract ridgelines and valleys", lambda: self.terrain_dialog("terrain_guides")),
            ("Draw engraved hachures", lambda: self.terrain_dialog("draw_hachures")),
        ):
            action = QAction(title, self.iface.mainWindow())
            action.triggered.connect(callback)
            self.iface.addPluginToMenu("Hachure Relief", action)
            self.actions.append(action)

    def open_local(self):
        from qgis.PyQt.QtWidgets import QFileDialog
        paths, _ = QFileDialog.getOpenFileNames(
            self.iface.mainWindow(), "Open elevation rasters", "",
            QgsProviderRegistry.instance().fileRasterFilters())
        for path in paths:
            layer = QgsRasterLayer(path, Path(path).stem, "gdal")
            if not layer.isValid() or layer.bandCount() != 1:
                self.iface.messageBar().pushWarning(
                    "Hachure Relief", "{} is not a readable single-band DEM.".format(Path(path).name))
                continue
            QgsProject.instance().addMapLayer(layer)
            self.iface.setActiveLayer(layer)
            if len(paths) == 1:
                self.iface.zoomToActiveLayer()

    def download(self):
        import processing
        canvas = self.iface.mapCanvas()
        params = {}
        if canvas.layers() and not canvas.extent().isEmpty():
            params["EXTENT"] = QgsReferencedRectangle(canvas.extent(), canvas.mapSettings().destinationCrs())
        processing.execAlgorithmDialog("hachurerelief:download_dem", params)

    def terrain_dialog(self, algorithm):
        import processing
        layer = self.iface.activeLayer()
        params = {"DEM": layer} if isinstance(layer, QgsRasterLayer) and layer.bandCount() == 1 else {}
        processing.execAlgorithmDialog("hachurerelief:" + algorithm, params)

    def unload(self):
        for action in self.actions:
            self.iface.removePluginMenu("Hachure Relief", action)
            action.deleteLater()
        self.actions.clear()
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
