"""Exercise each DEM source and the file-picker workflow inside initialized QGIS."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import numpy as np
import processing
from osgeo import gdal, osr
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsProcessingException, QgsProject, QgsRasterLayer,
    QgsRectangle, QgsReferencedRectangle, QgsProcessingFeedback,
)

from hachure_relief.download import copernicus_tiles, fetch_geotiff
from hachure_relief.plugin import HachureRelief


def tile(path, code, bounds, width, height, altitude):
    left, bottom, right, top = bounds
    ds = gdal.GetDriverByName("GTiff").Create(str(path), width, height, 1, gdal.GDT_Float32)
    ref = osr.SpatialReference()
    ref.ImportFromEPSG(code)
    ds.SetProjection(ref.ExportToWkt())
    ds.SetGeoTransform((left, (right-left)/width, 0, top, 0, (bottom-top)/height))
    ds.GetRasterBand(1).Fill(altitude)
    ds = None


def verify():
    area = QgsReferencedRectangle(QgsRectangle(-119.010, 34.192, -118.990, 34.204),
                                  QgsCoordinateReferenceSystem("EPSG:4326"))
    assert len(list(copernicus_tiles(area, 30))) == 2

    def serve(url, dest, feedback, allow_missing):
        if "exportImage" in url:
            q = parse_qs(urlsplit(url).query)
            assert q["renderingRule"] == ['{"rasterFunction":"None"}'] and q["pixelType"] == ["F32"]
            bbox = list(map(float, q["bbox"][0].split(",")))
            w, h = map(int, q["size"][0].split(","))
            tile(dest, int(q["imageSR"][0]), bbox, w, h, 540)
        else:
            assert allow_missing and "_N34_00_W" in url
            west = -120 if "W120_00" in url else -119
            tile(dest, 4326, (west, 34, west+1, 35), 300, 300, 300 if west == -120 else 400)
        return True

    with TemporaryDirectory() as tmp:
        root = Path(tmp)

        def download(source):
            out = root / ("model-{}.tif".format(source))
            result = processing.run("hachurerelief:download_dem", {
                                    "SOURCE": source, "EXTENT": area, "OUTPUT": str(out)})
            assert result["OUTPUT"] == str(out)
            return out

        with patch("hachure_relief.download.fetch_geotiff", side_effect=serve):
            outputs = [download(i) for i in range(3)]
        streamed = root / "read-back.tif"
        assert fetch_geotiff(outputs[0].as_uri(), streamed, QgsProcessingFeedback())
        assert streamed.read_bytes() == outputs[0].read_bytes()
        for i, path in enumerate(outputs):
            ds = gdal.Open(str(path))
            z = ds.ReadAsArray()
            good = z[z != ds.GetRasterBand(1).GetNoDataValue()]
            assert good.size == z.size
            assert ds.GetGeoTransform()[1] == (10, 30, 90)[i]
            assert ds.GetSpatialRef().GetAuthorityCode(None) == "32611"
            assert ds.GetRasterBand(1).GetUnitType() == "m" and ds.GetMetadataItem("ATTRIBUTION")
            if i:
                product = "WorldDEM-30" if i == 1 else "WorldDEM™-90"
                assert product in ds.GetMetadataItem("ATTRIBUTION")
                assert product in ds.GetMetadataItem("LICENSE_NOTICE")
                assert ds.GetMetadataItem("LICENSE_URL").endswith(".pdf")
            assert (np.allclose(good, 540) if i == 0 else (good.min() == 300 and good.max() == 400))
            ds = None

        # A failed retry must preserve the valid GeoTIFF at the destination.
        before = outputs[1].read_bytes()
        with patch("hachure_relief.download.fetch_geotiff", return_value=False):
            try:
                download(1)
            except QgsProcessingException as exc:
                assert "no elevation tiles" in str(exc)
            else:
                raise AssertionError("Missing coverage should be reported")
        assert before == outputs[1].read_bytes()

        iface = Mock()
        iface.mainWindow.return_value = None
        plugin = HachureRelief(iface)
        project = QgsProject.instance()
        previous = set(project.mapLayers())
        with patch("qgis.PyQt.QtWidgets.QFileDialog.getOpenFileNames", return_value=([str(p) for p in outputs], "")):
            plugin.open_local()
        added = set(project.mapLayers()) - previous
        assert len(added) == 3 and iface.setActiveLayer.call_count == 3
        iface.activeLayer.return_value = project.mapLayer(next(iter(added)))
        with patch("processing.execAlgorithmDialog") as dialog:
            plugin.terrain_dialog("draw_hachures")
            assert isinstance(dialog.call_args[0][1]["DEM"], QgsRasterLayer)
        project.removeMapLayers(list(added))
