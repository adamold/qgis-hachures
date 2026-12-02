"""Regression checks to run inside an initialized QGIS Python environment."""
import tempfile
from pathlib import Path

import numpy as np
import processing
from osgeo import gdal, osr
from qgis.core import QgsRasterLayer


def verify():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        sample = root / "terrain.tif"
        ds = gdal.GetDriverByName("GTiff").Create(str(sample), 120, 120, 1, gdal.GDT_Float32)
        sr = osr.SpatialReference()
        sr.ImportFromEPSG(32611)
        ds.SetProjection(sr.ExportToWkt())
        ds.SetGeoTransform((315000, 15, 0, 3830000, 0, -15))
        rows, cols = np.indices((120, 120))
        ds.GetRasterBand(1).WriteArray(850 + 65*np.sin(cols/10) + 35*np.cos(rows/12) - rows)
        ds = None
        # A geographic tile exercises projection selection and extent conversion.
        ds = gdal.Warp(str(root / "geographic.tif"), str(sample), dstSRS="EPSG:4326")
        ds = None
        source = QgsRasterLayer(str(root / "geographic.tif"), "geographic", "gdal")
        extent = source.extent()
        extent.scale(0.45)
        common = {"DEM": source, "EXTENT": extent, "LENGTH": 30, "GENTLE": 0, "SPACING": 30}

        def draw(**settings):
            return processing.run("hachurerelief:draw_hachures", dict(common, HACHURES="memory:", **settings))["HACHURES"]

        result = draw(WIDTH=6, SHAPE=2)
        assert result.crs().authid() == "EPSG:32611"
        assert result.featureCount() > 0
        assert all(f.geometry().isGeosValid() and 0 <
                   f["length_m"] <= 30.000001 for f in result.getFeatures())

        # A level surface and an internal NoData hole should produce no false relief.
        ds = gdal.Translate(str(root / "flat.tif"), str(sample), width=48, height=48)
        flat = np.full((48, 48), 100.0, dtype=np.float32)
        flat[16:26, 16:26] = -9999
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.WriteArray(flat)
        band = ds = None
        flat_layer = QgsRasterLayer(str(root / "flat.tif"), "flat", "gdal")
        assert draw(DEM=flat_layer, EXTENT=None).featureCount() == 0
        guides = processing.run("hachurerelief:terrain_guides",
                                {"DEM": flat_layer, "RIDGES": "memory:", "VALLEYS": "memory:"})
        assert all(layer.featureCount() == 0 for layer in guides.values())
        del flat_layer, source, common
