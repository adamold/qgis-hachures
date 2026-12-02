"""Regression checks to run inside an initialized QGIS Python environment."""
import tempfile
from pathlib import Path

import numpy as np
import processing
from osgeo import gdal
from qgis.core import QgsRasterLayer

import hachure_relief


def verify():
    sample = Path(hachure_relief.__file__).parent / "example" / "little_caliente.tif"
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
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
