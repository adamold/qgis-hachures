from pathlib import Path

from qgis.core import (
    QgsApplication, QgsProcessingProvider, QgsProject, QgsProviderRegistry,
    QgsReferencedRectangle,
    QgsRasterLayer,
)

from .algorithms import Draw, Guides
from .download import DownloadDEM


def retired_example(layer):
    # Projects saved with version 0.1 may still contain the former sample.
    name = layer.name().strip().casefold()
    path = layer.source().split("|", 1)[0].replace("\\", "/").casefold()
    return (name in ("little caliente", "little caliente · usgs elevation")
            or path.split("/")[-3:] == ["hachure_relief", "example", "little_caliente.tif"])


def usable(layer):
    return (isinstance(layer, QgsRasterLayer) and layer.isValid()
            and layer.providerType() == "gdal" and layer.bandCount() == 1
            and not retired_example(layer))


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
        self.window = None
        self.draw_action = None

    def initProcessing(self):
        if self.provider is None:
            self.provider = Provider()
            QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):
        try:
            from qgis.PyQt.QtGui import QAction
        except ImportError:
            from qgis.PyQt.QtWidgets import QAction
        from qgis.PyQt.QtGui import QIcon

        self.initProcessing()
        for title, callback in (
            ("Draw hachures…", self.open_drawing),
            ("Open local DEM files…", self.open_local),
            ("Download DEM for an area…", self.download),
            ("Extract ridgelines and valleys", lambda: self.terrain_dialog("terrain_guides")),
        ):
            action = QAction(title, self.iface.mainWindow())
            action.triggered.connect(callback)
            self.iface.addPluginToMenu("Hachure Relief", action)
            self.actions.append(action)
        self.draw_action = self.actions[0]
        self.draw_action.setIcon(QIcon(str(Path(__file__).with_name("icon.png"))))
        self.draw_action.setToolTip("Draw terrain hachures")
        self.iface.addToolBarIcon(self.draw_action)

    def open_drawing(self):
        from .workbench import DrawingWindow
        if self.window is None:
            self.window = DrawingWindow(self)
        elif not self.window.isVisible() and self.window.task is None:
            self.window.sample.next_location()
            active = self.iface.activeLayer()
            if usable(active):
                self.window.source.setCurrentIndex(self.window.source.findData(active.id()))
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def open_local(self, checked=False, *, zoom=True):
        from qgis.PyQt.QtWidgets import QFileDialog
        paths, _ = QFileDialog.getOpenFileNames(
            self.iface.mainWindow(), "Open elevation rasters", "",
            QgsProviderRegistry.instance().fileRasterFilters())
        opened = []
        for path in paths:
            layer = QgsRasterLayer(path, Path(path).stem, "gdal")
            if not layer.isValid() or layer.bandCount() != 1:
                self.iface.messageBar().pushWarning(
                    "Hachure Relief", "{} is not a readable single-band DEM.".format(Path(path).name))
                continue
            if retired_example(layer):
                self.iface.messageBar().pushInfo(
                    "Hachure Relief", "The Little Caliente example has been retired. Choose another DEM.")
                continue
            QgsProject.instance().addMapLayer(layer)
            opened.append(layer)
            self.iface.setActiveLayer(layer)
            if zoom and len(paths) == 1:
                self.iface.zoomToActiveLayer()
        return opened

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
        params = {"DEM": layer} if usable(layer) else {}
        processing.execAlgorithmDialog("hachurerelief:" + algorithm, params)

    def unload(self):
        if self.window is not None:
            self.window.retire()
            self.window = None
        if self.draw_action is not None:
            self.iface.removeToolBarIcon(self.draw_action)
            self.draw_action = None
        for action in self.actions:
            self.iface.removePluginMenu("Hachure Relief", action)
            action.deleteLater()
        self.actions.clear()
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
