"""Read one elevation band into a north-up, square, metric analysis grid."""
import math

import numpy as np
from osgeo import gdal, osr
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProcessingException,
)
from scipy.ndimage import gaussian_filter


MAX_CELLS = 4_000_000


def local_metric_crs(lon, lat):
    zone = max(1, min(60, math.floor((lon + 180) / 6) + 1))
    code = (32600 if lat >= 0 else 32700) + zone
    if lat >= 84 or lat < -80:
        code = 32661 if lat >= 84 else 32761
    return QgsCoordinateReferenceSystem("EPSG:{}".format(code))


def check_cancel(feedback):
    if feedback.isCanceled():
        raise QgsProcessingException("Processing canceled.")


def read_grid(layer, extent, z_factor, context, feedback):
    if layer is None or not layer.isValid() or layer.providerType() != "gdal":
        raise QgsProcessingException("Choose a GDAL-readable elevation raster, such as a DEM GeoTIFF.")
    crs = layer.crs()
    if not crs.isValid():
        raise QgsProcessingException("Assign the DEM its correct horizontal CRS in QGIS first.")
    src = gdal.Open(layer.source(), gdal.GA_ReadOnly)
    if src is None or src.RasterCount != 1:
        raise QgsProcessingException("Choose a single-band elevation raster. RGB basemaps contain colors.")
    band = src.GetRasterBand(1)
    if band.DataType == gdal.GDT_Byte:
        feedback.pushWarning(
            "This 8-bit band may be rendered hillshade. Continue only if its values are elevations.")
    source_ref = osr.SpatialReference()
    source_ref.ImportFromWkt(crs.toWkt())
    region = layer.extent() if extent is None else extent.intersect(layer.extent())
    if region.isEmpty():
        raise QgsProcessingException("The chosen area misses the DEM.")
    target = crs
    if not (source_ref.IsProjected() and math.isclose(source_ref.GetLinearUnits(), 1.0)):
        geographic = QgsCoordinateReferenceSystem("EPSG:4326")
        point = QgsCoordinateTransform(crs, geographic, context.transformContext()).transform(region.center())
        lat, lon = point.y(), point.x()
        target = local_metric_crs(lon, lat)
        feedback.pushInfo("Using local metric projection {}.".format(target.authid()))

    transform = QgsCoordinateTransform(crs, target, context.transformContext())
    bounds = transform.transformBoundingBox(region)
    # Estimate resolution near the selected area, including on a large geographic mosaic.
    gt = src.GetGeoTransform()
    center = region.center()
    x, y = center.x(), center.y()
    origin = transform.transform(x, y)
    a = transform.transform(x + gt[1], y + gt[4])
    b = transform.transform(x + gt[2], y + gt[5])
    pixel = math.sqrt(abs((a.x()-origin.x())*(b.y()-origin.y()) -
                          (a.y()-origin.y())*(b.x()-origin.x())))
    if not math.isfinite(pixel) or pixel <= 0:
        raise QgsProcessingException("Cannot determine the ground size of a DEM cell.")
    # Snap near-integer native pixel sizes to avoid a spurious row from roundoff.
    cols = max(1, round(bounds.width() / pixel))
    rows = max(1, round(bounds.height() / pixel))
    if min(cols, rows) < 5:
        raise QgsProcessingException("Select an area at least five DEM cells wide and high.")
    if cols * rows > MAX_CELLS:
        raise QgsProcessingException(
            "This area exceeds 4 million analysis cells. Choose a smaller processing extent or resample the DEM to coarser resolution.")
    feedback.pushInfo("Reading {} × {} cells at {:.2f} m.".format(cols, rows, pixel))
    left, top = bounds.xMinimum(), bounds.yMaximum()
    ds = gdal.Warp("", src, format="MEM", srcSRS=crs.toWkt(), dstSRS=target.toWkt(),
                   outputBounds=(left, top-rows*pixel, left+cols*pixel, top),
                   width=cols, height=rows, resampleAlg="bilinear",
                   outputType=gdal.GDT_Float32, dstNodata=float("nan"))
    if ds is None:
        raise QgsProcessingException("GDAL could not read and project the selected DEM area.")
    z = ds.GetRasterBand(1).ReadAsArray()
    z = (z * (band.GetScale() if band.GetScale() is not None else 1.0) +
         (band.GetOffset() or 0.0)) * z_factor
    valid = np.isfinite(z)
    if not valid.any():
        raise QgsProcessingException("The selected area contains only NoData.")
    weights = gaussian_filter(valid.astype(np.float32), 0.7)
    filtered = gaussian_filter(np.where(valid, z, 0.0), 0.7)
    surface = np.divide(filtered, weights, out=np.zeros_like(filtered), where=weights > 0)
    check_cancel(feedback)
    return surface, valid, ds.GetGeoTransform(), target
