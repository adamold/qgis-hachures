"""Download a local area of real elevation values as a standalone GeoTIFF."""
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest
from qgis.core import (
    QgsBlockingNetworkRequest, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingParameterEnum,
    QgsProcessingParameterExtent, QgsProcessingParameterRasterDestination, QgsRectangle,
)

SOURCE_NAMES = [
    "USGS 3DEP · U.S. bare-earth elevation (10 m output grid)",
    "Copernicus GLO-30 · surface elevation (30 m)",
    "Copernicus GLO-90 · surface elevation (90 m)",
]
USGS = "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer"


def fetch_geotiff(url, path, feedback, allow_missing=False):
    from .grid import check_cancel
    check_cancel(feedback)
    request = QgsBlockingNetworkRequest()
    error = request.get(QNetworkRequest(QUrl(url)), False, feedback)
    check_cancel(feedback)
    reply = request.reply()
    status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    if allow_missing and status == 404:
        return False
    if error != QgsBlockingNetworkRequest.ErrorCode.NoError:
        raise QgsProcessingException("DEM download failed: {}".format(request.errorMessage()))
    data = bytes(reply.content())
    if data[:4] not in (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"):
        try:
            message = json.loads(data)["error"]["message"]
        except (ValueError, TypeError, KeyError, UnicodeError):
            message = "The elevation service returned an unexpected response."
        raise QgsProcessingException(str(message))
    path.write_bytes(data)
    return True


def copernicus_tiles(bounds, metres):
    # The one-degree COGs have point registration. Include the half-cell at
    # degree boundaries, including widened pixels in high-latitude tiles.
    pad_lat = metres / 30 / 3600
    max_lat = max(abs(bounds.yMinimum()), abs(bounds.yMaximum()))
    pad_lon = pad_lat * next(r for limit, r in [(50, 1), (60, 1.5), (70, 2), (80, 3), (85, 5), (91, 10)]
                             if max_lat < limit)
    bucket = "https://copernicus-dem-{}m.s3.amazonaws.com".format(metres)
    code = 10 if metres == 30 else 30
    for lat in range(max(-90, math.floor(bounds.yMinimum()-pad_lat)), min(90, math.ceil(bounds.yMaximum()+pad_lat))):
        for lon in range(math.floor(bounds.xMinimum()-pad_lon), math.ceil(bounds.xMaximum()+pad_lon)):
            west = (lon + 180) % 360 - 180
            name = "Copernicus_DSM_COG_{}_{}{:02d}_00_{}{:03d}_00_DEM".format(
                code, "N" if lat >= 0 else "S", abs(lat), "E" if west >= 0 else "W", abs(west))
            yield "{0}/{1}/{1}.tif".format(bucket, name)


def download_grid(source, region, region_crs, context):
    from .grid import MAX_CELLS, local_metric_crs

    if not region_crs.isValid() or region.isEmpty() or not region.isFinite():
        raise QgsProcessingException("Choose a map extent with a valid coordinate system.")
    geo = QgsCoordinateReferenceSystem("EPSG:4326")

    def transform(src, dst):
        return QgsCoordinateTransform(src, dst, context.transformContext())
    geographic = transform(region_crs, geo).transformBoundingBox(region)
    if geographic.width() > 180:
        raise QgsProcessingException("Choose a local extent on one side of the antimeridian.")
    if not (-90 <= geographic.yMinimum() < geographic.yMaximum() <= 90):
        raise QgsProcessingException("Choose an extent within valid geographic latitudes.")
    center = geographic.center()
    crs = local_metric_crs(center.x(), center.y())
    rect = transform(region_crs, crs).transformBoundingBox(region)
    pixel = (10, 30, 90)[source]
    cols, rows = math.ceil(rect.width()/pixel), math.ceil(rect.height()/pixel)
    if min(cols, rows) < 5:
        raise QgsProcessingException("Choose a larger area. The drawing needs at least five elevation cells on each side.")
    if cols * rows > MAX_CELLS:
        raise QgsProcessingException("Zoom in or choose a smaller area. This {:,} × {:,} cell grid exceeds four million cells.".format(cols, rows))
    if source == 0 and max(cols, rows) > 8000:
        raise QgsProcessingException("Choose a shorter area. USGS allows up to 8,000 cells on each side.")
    left, top = rect.xMinimum(), rect.yMaximum()
    bounds = (left, top-rows*pixel, left+cols*pixel, top)
    return crs, bounds, pixel, cols, rows


def download_dem(source, region, region_crs, context, output, feedback):
    import numpy as np
    from osgeo import gdal
    from .grid import check_cancel

    crs, bounds, pixel, cols, rows = download_grid(source, region, region_crs, context)
    feedback.pushInfo("Preparing {} × {} elevation cells in {}.".format(cols, rows, crs.authid()))
    if output.suffix.lower() not in (".tif", ".tiff"):
        raise QgsProcessingException("Choose a GeoTIFF output ending in .tif or .tiff.")

    with TemporaryDirectory(dir=str(output.parent), prefix=".hachure-dem-") as temp:
        work = Path(temp)
        if source == 0:
            code = crs.authid().split(":")[1]
            query = urlencode({"bbox": ",".join(map(str, bounds)), "bboxSR": code, "imageSR": code,
                               "size": "{},{}".format(cols, rows), "format": "tiff", "pixelType": "F32",
                               "renderingRule": '{"rasterFunction":"None"}', "interpolation": "RSP_BilinearInterpolation",
                               "f": "image"})
            urls = [USGS + "/exportImage?" + query]
            attribution = "USGS National Map 3D Elevation Program (3DEP)"
        else:
            to_geo = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"), context.transformContext())
            footprint = to_geo.transformBoundingBox(QgsRectangle(*bounds))
            if footprint.width() > 180:
                raise QgsProcessingException("Choose a local extent on one side of the antimeridian.")
            urls = list(copernicus_tiles(footprint, pixel))
            product = "Copernicus WorldDEM-30" if pixel == 30 else "Copernicus WorldDEM™-90"
            attribution = ("produced using {} © DLR e.V. 2010-2014 and "
                           "© Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS "
                           "by the European Union and ESA; all rights reserved").format(product)

        inputs = []
        for i, url in enumerate(urls):
            feedback.setProgressText("Downloading elevation ({}/{})".format(i+1, len(urls)))
            tile = work / "source-{}.tif".format(i)
            if fetch_geotiff(url, tile, feedback, allow_missing=source != 0):
                inputs.append(str(tile))
            feedback.setProgress(78*(i+1)/len(urls))
        if not inputs:
            raise QgsProcessingException("The selected model has no elevation tiles in this area.")
        check_cancel(feedback)
        feedback.setProgressText("Clipping and projecting the elevation grid")
        tmp = work / "elevation.tif"
        # USGS can return a TIFF with an incomplete CRS label. The ImageServer
        # request explicitly specifies the CRS for both the grid and the bounds.
        src_crs = crs.authid() if source == 0 else "EPSG:4326"
        ds = gdal.Warp(str(tmp), inputs, format="GTiff", srcSRS=src_crs, dstSRS=crs.authid(),
                       outputBounds=bounds, width=cols, height=rows, outputType=gdal.GDT_Float32,
                       dstNodata=-9999., resampleAlg="bilinear",
                       creationOptions=["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3"],
                       callback=lambda pct, msg, arg: _warp_progress(pct, feedback))
        check_cancel(feedback)
        if ds is None:
            raise QgsProcessingException("Could not read the downloaded elevation grid. " + gdal.GetLastErrorMsg())
        band = ds.GetRasterBand(1)
        heights = band.ReadAsArray()
        valid = np.isfinite(heights) & (heights != band.GetNoDataValue())
        if not valid.any():
            band = ds = None
            raise QgsProcessingException(
                "The selected model returned only NoData. Choose a different area or model.")
        band.SetUnitType("m")
        ds.SetMetadataItem("ELEVATION_SOURCE", SOURCE_NAMES[source])
        ds.SetMetadataItem("ATTRIBUTION", attribution)
        if source != 0:
            ds.SetMetadataItem("LICENSE_NOTICE", "The organisations in charge of the Copernicus programme "
                               "by law or by delegation do not incur any liability for any use of the {}.".format(product))
            ds.SetMetadataItem("LICENSE_URL", "https://dataspace.copernicus.eu/sites/default/files/media/files/"
                               "2025-06/copernicus_contributing_mission_data_access_v2_cop_dem_licenses.pdf")
        ds.SetMetadataItem("SOURCE_URL", USGS if source == 0 else "https://registry.opendata.aws/copernicus-dem/")
        ds.FlushCache()
        band = ds = None
        check_cancel(feedback)
        os.replace(tmp, output)
    feedback.pushInfo(attribution)
    feedback.setProgress(100)


def _warp_progress(pct, feedback):
    feedback.setProgress(78 + 20*pct)
    return int(not feedback.isCanceled())


class DownloadDEM(QgsProcessingAlgorithm):
    def createInstance(self):
        return DownloadDEM()

    def name(self):
        return "download_dem"

    def displayName(self):
        return "Download DEM for an area"

    def group(self):
        return "Elevation data"

    def groupId(self):
        return "elevation"

    def shortHelpString(self):
        return ("Select a source and use the current canvas extent, draw a rectangle, or take an extent from "
                "a layer. USGS provides bare-earth elevation where 3DEP has coverage; its native resolution "
                "varies. The Copernicus models include vegetation and buildings. Downloads require internet "
                "access. Save the GeoTIFF to keep an offline copy. Heights and cell sizes are in metres.")

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterEnum("SOURCE", "Elevation model", SOURCE_NAMES, defaultValue=0))
        self.addParameter(QgsProcessingParameterExtent("EXTENT", "Area to download"))
        self.addParameter(QgsProcessingParameterRasterDestination("OUTPUT", "Elevation GeoTIFF"))

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsEnum(parameters, "SOURCE", context)
        output = self.parameterAsOutputLayer(parameters, "OUTPUT", context)
        crs = self.parameterAsExtentCrs(parameters, "EXTENT", context)
        region = self.parameterAsExtent(parameters, "EXTENT", context, crs)
        try:
            download_dem(source, region, crs, context, Path(output), feedback)
        except (OSError, RuntimeError, ImportError) as exc:
            raise QgsProcessingException(str(exc)) from exc
        if context.willLoadLayerOnCompletion(output):
            context.layerToLoadOnCompletionDetails(output).name = SOURCE_NAMES[source]
        return {"OUTPUT": output}
