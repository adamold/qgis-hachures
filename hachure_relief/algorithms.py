"""Processing tools for terrain guides and engraved relief."""
from qgis.PyQt.QtCore import QMetaType
from qgis.core import (
    Qgis, QgsFeature, QgsField, QgsFields, QgsFillSymbol, QgsGeometry,
    QgsLineSymbol, QgsPointXY, QgsProcessingAlgorithm, QgsProcessingException,
    QgsProcessingUtils, QgsProcessingParameterEnum,
    QgsProcessingParameterExtent, QgsProcessingParameterFeatureSink,
    QgsProcessingParameterNumber, QgsProcessingParameterRasterLayer,
    QgsSingleSymbolRenderer,
)


def style_layer(kind, layer):
    if kind == "HACHURES":
        symbol = QgsFillSymbol.createSimple({"color": "22,21,19,255", "outline_style": "no"})
    else:
        color = "#ab4b37" if kind == "RIDGES" else "#397390"
        symbol = QgsLineSymbol.createSimple({"line_color": color, "line_width": "0.23"})
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    layer.triggerRepaint()


class TerrainTool(QgsProcessingAlgorithm):
    def __init__(self):
        super().__init__()
        self.outputs_to_style = {}

    def group(self):
        return "Terrain engraving"

    def groupId(self):
        return "terrain"

    def createInstance(self):
        return type(self)()

    def number(self, key, title, default, lower, upper=None):
        kwargs = {} if upper is None else {"maxValue": upper}
        self.addParameter(QgsProcessingParameterNumber(
            key, title, Qgis.ProcessingNumberParameterType.Double, default,
            minValue=lower, **kwargs))

    def inputs(self):
        self.addParameter(QgsProcessingParameterRasterLayer("DEM", "Elevation raster (DEM)"))
        self.addParameter(QgsProcessingParameterExtent("EXTENT", "Processing extent", optional=True))
        self.number("Z_FACTOR", "Elevation units to metres (metres = 1, feet = 0.3048)", 1, 0.000001)
        self.number("AREA", "Minimum contributing area for guide heads (hectares)", 1.1, 0.001)

    def grid(self, parameters, context, feedback):
        try:
            from .grid import read_grid
        except ImportError as exc:
            raise QgsProcessingException(
                "The QGIS Python environment needs GDAL, NumPy and SciPy. Missing dependency: {}".format(exc)) from exc
        dem = self.parameterAsRasterLayer(parameters, "DEM", context)
        if dem is None:
            raise QgsProcessingException("Choose an elevation raster.")
        extent = None
        if parameters.get("EXTENT"):
            extent = self.parameterAsExtent(parameters, "EXTENT", context, dem.crs())
        return read_grid(dem, extent, self.parameterAsDouble(parameters, "Z_FACTOR", context), context, feedback)

    def destination(self, parameters, context, key, fields, geom_type, crs):
        sink, dest = self.parameterAsSink(parameters, key, context, fields, geom_type, crs)
        if sink is None:
            raise QgsProcessingException("Could not open output for {}.".format(key.lower()))
        if context.willLoadLayerOnCompletion(dest):
            self.outputs_to_style[key] = dest
        return sink, dest

    def postProcessAlgorithm(self, context, feedback):
        for key, dest in self.outputs_to_style.items():
            layer = QgsProcessingUtils.mapLayerFromString(dest, context)
            if layer is not None:
                style_layer(key, layer)
        self.outputs_to_style.clear()
        return {}

    @staticmethod
    def write(sink, fields, geom, attributes):
        feature = QgsFeature(fields)
        feature.setGeometry(geom)
        feature.setAttributes(attributes)
        if not sink.addFeature(feature):
            raise QgsProcessingException("Could not write feature: {}".format(sink.lastError()))


def numeric_fields(names):
    result = QgsFields()
    for name in names:
        result.append(QgsField(name, QMetaType.Type.Double))
    return result


class Guides(TerrainTool):
    def name(self):
        return "terrain_guides"

    def displayName(self):
        return "Extract ridgelines and valleys"

    def shortHelpString(self):
        return ("Creates separate red ridge and blue valley line layers. Valleys follow downhill "
                "drainage through confluences. Ridges follow uphill routes and supported high passes. "
                "Use a single-band elevation grid or a DEM displayed as hillshade. A rendered hillshade "
                "contains brightness values. For large DEMs choose a local extent with a margin around the map.")

    def initAlgorithm(self, config=None):
        self.inputs()
        for key, label in (("RIDGES", "Ridgelines"), ("VALLEYS", "Valleys")):
            self.addParameter(QgsProcessingParameterFeatureSink(
                key, label, Qgis.ProcessingSourceType.VectorLine))

    def processAlgorithm(self, parameters, context, feedback):
        z, valid, gt, crs = self.grid(parameters, context, feedback)
        from . import ridges, valleys
        from .grid import check_cancel
        area = self.parameterAsDouble(parameters, "AREA", context)*10000
        pixel = gt[1]
        width = z.shape[1]
        outputs = {}
        for key, label in (("RIDGES", "ridge branches"), ("VALLEYS", "valley reaches")):
            check_cancel(feedback)
            feedback.pushInfo("Tracing {}.".format(label))
            fields = numeric_fields(["length_m"] if key == "RIDGES" else ["length_m", "drain_ha"])
            if key == "RIDGES":
                graph = ridges.trace_network(z, valid, pixel, area)
                paths = ridges.branches(graph, width, pixel)
            else:
                to, area_grid, network = valleys.route_valleys(
                    z, valid, pixel, area, lambda: check_cancel(feedback))
                paths = valleys.reaches(to, area_grid, network, width, pixel)
            sink, outputs[key] = self.destination(
                parameters, context, key, fields, Qgis.WkbType.LineString, crs)
            count = 0
            for path, *values in paths:
                check_cancel(feedback)
                coords = [QgsPointXY(gt[0]+(i % width+.5)*pixel, gt[3]-(i//width+.5)*pixel) for i in path]
                self.write(sink, fields, QgsGeometry.fromPolylineXY(coords), [float(v) for v in values])
                count += 1
            del sink
            feedback.pushInfo("Created {} {}.".format(count, label))
            feedback.setProgress(50 if key == "RIDGES" else 100)
        return outputs


class Draw(TerrainTool):
    def name(self):
        return "draw_hachures"

    def displayName(self):
        return "Draw engraved hachures"

    def shortHelpString(self):
        return ("Spaces starts along elevation contours, traces downhill and draws editable pen-shaped polygons. "
                "The Caliente defaults keep valley banks open and allow a longer foot on gentle slopes. "
                "Stroke width and length are ground metres. The maximum base length and the available vertical "
                "drop both limit a stroke. A gentle-slope extension of 1 can double the base length on shallow ground. "
                "Set the bank clearance to zero to disable the valley mask. Use Processing extent for a local cutout.")

    def initAlgorithm(self, config=None):
        self.inputs()
        self.number("WIDTH", "Reference stroke thickness (m)", 3, 0.01)
        self.number("LENGTH", "Maximum base stroke length (m)", 65, 0.1)
        self.number("SPACING", "Spacing along contours on shaded slopes (m)", 19.2, 0.1)
        self.number("INTERVAL", "Vertical interval between contour rows (m)", 14, 0.1)
        self.addParameter(QgsProcessingParameterEnum("SHAPE", "Pen shape",
                                                     ["Engraved shoulder and rounded head", "Linear taper", "Uniform width"], defaultValue=0))
        self.number("TIP", "Tip width as a fraction of the head (0 = point)", 0, 0, 1)
        self.number("GENTLE", "Extra length on gentle slopes (0 = off, 1 = full)", 1, 0, 1)
        self.number("BANK", "Open-bank clearance from valley axes (m)", 12, 0)
        self.number("LIGHT", "Illumination azimuth (degrees clockwise from north)", 315, 0, 360)
        self.number("SLOPE", "Minimum slope (degrees)", 3, 0, 89)
        self.addParameter(QgsProcessingParameterFeatureSink("HACHURES", "Engraved hachures",
                          Qgis.ProcessingSourceType.VectorPolygon))

    def processAlgorithm(self, parameters, context, feedback):
        z, valid, gt, crs = self.grid(parameters, context, feedback)
        from .strokes import strokes
        from .pen import nib_outline
        settings = {k: self.parameterAsDouble(parameters, k, context) for k in
                    ("WIDTH", "LENGTH", "SPACING", "INTERVAL", "TIP", "GENTLE", "BANK", "LIGHT", "SLOPE", "AREA")}
        shape = self.parameterAsEnum(parameters, "SHAPE", context)
        fields = numeric_fields(["length_m", "width_m", "slope_deg", "contour_m", "exposure"])
        sink, dest = self.destination(parameters, context, "HACHURES", fields, Qgis.WkbType.Polygon, crs)
        feedback.pushInfo("Preparing the terrain and contour rows.")
        count = 0
        for path, length, width, grade, level, exposure in strokes(z, valid, gt, settings, feedback):
            ring = [QgsPointXY(float(x), float(y))
                    for x, y in nib_outline(path, width, shape, settings["TIP"])]
            outline = QgsGeometry.fromPolygonXY([ring])
            # A broad pen can fold over its inside edge on a tight turn.
            # Dissolve that overlap into the visible footprint of the stroke.
            if not outline.isGeosValid():
                outline = outline.buffer(0, 4)
                if outline.isEmpty():
                    continue
                if outline.isMultipart():
                    outline = max(outline.asGeometryCollection(), key=lambda part: part.area())
            self.write(sink, fields, outline,
                       [float(v) for v in (length, width, grade, level, exposure)])
            count += 1
        del sink
        feedback.pushInfo("Created {} hachures.".format(count))
        feedback.setProgress(100)
        return {"HACHURES": dest}
