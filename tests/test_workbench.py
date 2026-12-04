"""Exercise the drawing window with QGIS's real canvas, Processing tasks and layers."""
import time
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import numpy as np
from osgeo import gdal, osr
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QScrollArea
from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsRasterLayer, QgsRectangle
from qgis.gui import QgsMapCanvas


def terrain(path, bounds, width, height, epsg):
    ds = gdal.GetDriverByName("GTiff").Create(str(path), width, height, 1, gdal.GDT_Float32)
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(epsg)
    ds.SetProjection(crs.ExportToWkt())
    left, bottom, right, top = bounds
    ds.SetGeoTransform((left, (right-left)/width, 0., top, 0., (bottom-top)/height))
    y, x = np.indices((height, width))
    ds.GetRasterBand(1).WriteArray(250 + .8*x + 2*y + 10*np.sin(x/3))
    ds = None


def verify(plugin, screenshot=None):
    from hachure_relief.pen_sample import LOCATIONS, preview_terrain
    project = QgsProject.instance()
    canvas = QgsMapCanvas(plugin.iface.mainWindow())
    canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:32611"))
    plugin.iface.mapCanvas.return_value = canvas
    plugin.iface.activeLayer.return_value = None

    def finish(window):
        deadline = time.monotonic() + 35
        while window.task is not None and time.monotonic() < deadline:
            QTest.qWait(20)
        assert window.task is None, window.status.text()

    with TemporaryDirectory() as tmp:
        plugin.draw_action.trigger()
        window = plugin.window
        QTest.qWait(40)
        assert window.isVisible() and window.more.isCollapsed()
        assert not window.draw.isEnabled() and "area" in window.status.text()
        assert window.source.count() == 3
        assert window.area_label.text() == "&Download area"
        assert [window.area.itemData(i) for i in range(window.area.count())] == ["view", "custom"]
        scroll = window.findChild(QScrollArea)
        assert scroll.horizontalScrollBar().maximum() == 0

        path = str(Path(tmp) / "Elevation.tif")
        bounds = (315000., 3829000., 315500., 3829500.)
        terrain(path, bounds, 50, 50, 32611)
        legacy_path = Path(tmp) / "hachure_relief" / "example" / "little_caliente.tif"
        legacy_path.parent.mkdir(parents=True)
        copyfile(path, legacy_path)
        old_layers = [QgsRasterLayer(path, "Little Caliente · USGS elevation", "gdal"),
                      QgsRasterLayer(path, "Little Caliente", "gdal"),
                      QgsRasterLayer(str(legacy_path), "Renamed example", "gdal")]
        project.addMapLayers(old_layers)
        plugin.iface.activeLayer.return_value = old_layers[0]
        previous = window.sample.location
        window.close()
        plugin.draw_action.trigger()
        assert window.sample.location in LOCATIONS and window.sample.location != previous
        assert all(project.mapLayer(layer.id()) and window.source.findData(layer.id()) == -1 for layer in old_layers)
        assert window.source.count() == 3 and window.source.currentData() == 0
        with patch("qgis.PyQt.QtWidgets.QFileDialog.getOpenFileNames", return_value=([str(legacy_path)], "")):
            assert plugin.open_local() == []
        plugin.iface.activeLayer.return_value = None
        with patch("qgis.PyQt.QtWidgets.QFileDialog.getOpenFileNames", return_value=([path], "")):
            window.browse()
        dem = project.mapLayer(window.source.currentData())
        assert isinstance(dem, QgsRasterLayer) and window.area.currentData() == "layer"
        assert window.area_label.text() == "&Draw area" and "50 × 50" in window.status.text()
        canvas.setLayers([dem])
        canvas.setExtent(dem.extent())
        window.area.setCurrentIndex(0)
        assert window.draw.isEnabled()

        QTest.qWait(40)
        assert scroll.horizontalScrollBar().maximum() == 0
        assert window.more.geometry().bottom() <= scroll.viewport().height()
        def preview():
            deadline = time.monotonic() + 15
            while window.sample.displayed != window.sample.settings and time.monotonic() < deadline:
                QTest.qWait(20)
            assert window.sample.displayed == window.sample.settings and not window.sample.error, window.sample.error
            return window.sample.grab().toImage()

        # Exercise every embedded raster and the same button used to pick a new site.
        for location in LOCATIONS:
            with patch("hachure_relief.pen_sample.secrets.choice", return_value=location):
                window.shuffle.click()
            preview()
            surface, valid, grid = preview_terrain(location)
            assert valid.all() and surface.max() - surface.min() > 20
            assert grid[1] in (20, 30) and window.sample.drawing[1].elementCount() > 0
            assert window.source.currentData() == dem.id() and window.task is None
            assert LOCATIONS[location] in window.sample.accessibleName()
        with patch("hachure_relief.pen_sample.secrets.choice", return_value="little_caliente"):
            window.shuffle.click()
        original = preview()
        if screenshot:
            window.grab().save(str(screenshot))
        assert window.hillshade.isChecked()
        drawing, settings = window.sample.drawing, window.sample.settings.copy()
        window.hillshade.click()
        ink_only = preview()
        assert ink_only != original and window.sample.drawing is drawing
        assert window.sample.settings == settings and window.sample.job is None and not window.sample.timer.isActive()
        colors = {ink_only.pixelColor(x, y).name()
                  for x in range(ink_only.width() // 2, ink_only.width() * 3 // 4)
                  for y in range(ink_only.height() // 4, ink_only.height() * 3 // 4)}
        assert "#f6f1e6" in colors and any(int(c[1:3], 16) < 150 for c in colors)
        if screenshot:
            window.grab().save(str(screenshot.with_name("ink-only.png")))
        window.hillshade.click()
        assert preview() == original
        assert window.preset.currentText() == "Little Caliente"
        base = window.pen_values()
        styles = [window.preset.itemText(i) for i in range(window.preset.count()-1)]
        assert styles == ["Little Caliente", "Fine engraving", "Light basemap", "Bold woodcut", "Regional atlas"]
        images = [original]
        for name in styles[1:]:
            window.preset.setCurrentText(name)
            rendered = preview()
            assert window.sample.location == "little_caliente"
            assert all(image != rendered for image in images), name
            images.append(rendered)
            assert window.task is None and window.source.currentData() == dem.id()
            assert window.numbers["TIP"].isEnabled() == (window.shape.currentIndex() != 2)
            # Draw through the same button that follows a manual pen edit.
            window.draw.click()
            for key in ("WIDTH", "LENGTH", "SPACING", "INTERVAL", "SHAPE", "TIP", "GENTLE"):
                assert window.params[key] == window.sample.settings[key], (name, key)
            finish(window)
            result = project.mapLayersByName("Hachures · Elevation")
            assert len(result) == 1 and result[0].featureCount() > 0, name
            project.removeMapLayer(result[0])

        window.numbers["Z_FACTOR"].setValue(.3048)
        window.numbers["LIGHT"].setValue(90)
        window.numbers["BANK"].setValue(7)
        window.preset.setCurrentText("Little Caliente")
        assert window.pen_values() == base
        assert window.numbers["Z_FACTOR"].value() == .3048 and window.numbers["LIGHT"].value() == 90
        assert window.numbers["BANK"].value() == 7 and window.area.currentIndex() == 0
        window.numbers["WIDTH"].setValue(4.5)
        assert window.preset.currentText() == "Custom"
        window.numbers["WIDTH"].setValue(base["WIDTH"])
        assert window.preset.currentText() == "Little Caliente"
        window.numbers["Z_FACTOR"].setValue(1)
        window.numbers["LIGHT"].setValue(315)
        window.numbers["BANK"].setValue(12)
        assert preview() == original
        # Check every style control separately, without running a terrain task.
        for key, value in (("WIDTH", 6), ("LENGTH", 85), ("SPACING", 32), ("TIP", 65),
                           ("LIGHT", 135), ("INTERVAL", 21), ("GENTLE", 0), ("SLOPE", 40), ("BANK", 0), ("AREA", .05)):
            field = window.numbers[key]
            default = field.value()
            field.setValue(value)
            assert original != preview(), key
            field.setValue(default)
            assert original == preview(), key
        for shape in (1, 2):
            window.shape.setCurrentIndex(shape)
            assert original != preview()
        assert window.task is None
        window.numbers["WIDTH"].setValue(5)
        window.more.setCollapsed(False)
        assert not window.numbers["TIP"].isEnabled()
        window.shape.setCurrentIndex(1)
        assert window.numbers["TIP"].isEnabled()
        window.numbers["TIP"].setValue(50)
        window.numbers["GENTLE"].setValue(25)
        window.more.setCollapsed(True)
        window.draw.click()
        assert window.task is not None and not window.form.isEnabled()
        assert window.params["TIP"] == .5 and window.params["GENTLE"] == .25
        finish(window)
        assert project.mapLayersByName("Hachures · Elevation")[0].featureCount() > 0, window.status.text()

        window.area.setCurrentIndex(window.area.findData("custom"))
        window.custom.setOutputExtentFromUser(dem.extent(), dem.crs())
        assert window.draw.isEnabled() and window.extent().crs() == dem.crs()
        for model in (2, 1, 0):
            window.source.setCurrentIndex(window.source.findData(model))
            assert window.area.currentData() == "custom" and window.extent() == dem.extent()
            assert window.area.findData("layer") == -1
            window.source.setCurrentIndex(window.source.findData(dem.id()))
            assert window.area.currentData() == "custom" and window.extent() == dem.extent()
        window.area.setCurrentIndex(window.area.findData("layer"))
        window.source.setCurrentIndex(window.source.findData(0))
        assert window.area.currentData() == "view"
        canvas.setExtent(QgsRectangle(280000, 3800000, 380000, 3900000))
        assert not window.draw.isEnabled()
        canvas.setExtent(dem.extent())
        assert window.draw.isEnabled() and "Download" in window.draw.text()

        def serve(url, dest, feedback, allow_missing):
            query = parse_qs(urlsplit(url).query)
            box = tuple(map(float, query["bbox"][0].split(",")))
            w, h = map(int, query["size"][0].split(","))
            terrain(dest, box, w, h, int(query["imageSR"][0]))
            return True

        with patch("hachure_relief.download.fetch_geotiff", side_effect=serve) as fetch:
            window.draw.click()
            finish(window)
            assert fetch.call_count == 1
            result = project.mapLayersByName("Hachures · USGS 3DEP · 10 m")
            assert result and result[0].featureCount() > 0, window.status.text()
            assert isinstance(project.mapLayer(window.source.currentData()), QgsRasterLayer)
            window.area.setCurrentIndex(window.area.findData("layer"))
            canvas.setExtent(QgsRectangle(400000, 3900000, 400100, 3900100))
            assert window.extent() is None and window.draw.isEnabled()
            window.draw.click()
            finish(window)
            repeated = project.mapLayersByName(result[0].name())
            assert fetch.call_count == 1 and len(repeated) == 2
            assert all(layer.featureCount() == result[0].featureCount() for layer in repeated)
            window.area.setCurrentIndex(window.area.findData("view"))
            assert not window.draw.isEnabled()
            canvas.setExtent(dem.extent())
        count = len(project.mapLayers())
        window.draw.click()
        window.stop.click()
        finish(window)
        assert len(project.mapLayers()) == count and "canceled" in window.status.text()
        window.close()
        plugin.draw_action.trigger()
        assert window is plugin.window and window.isVisible()
        canvas.setLayers([])
        project.removeAllMapLayers()
