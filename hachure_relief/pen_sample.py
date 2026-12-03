"""North-up pen preview on a small USGS elevation grid from Panum Crater."""
import math
from functools import lru_cache
from pathlib import Path

from qgis.PyQt.QtCore import QObject, QPointF, QRectF, QRunnable, QSize, Qt, QThreadPool, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF
from qgis.PyQt.QtWidgets import QWidget
from qgis.core import QgsProcessingFeedback


@lru_cache(maxsize=1)
def preview_terrain():
    import numpy as np
    from osgeo import gdal
    from scipy.ndimage import gaussian_filter

    dem = gdal.Open(str(Path(__file__).with_name("panum.tif")))
    if dem is None:
        raise ValueError("Could not open the Panum Crater elevation grid.")
    pixel = dem.GetGeoTransform()[1]
    surface = gaussian_filter(dem.ReadAsArray().astype(np.float32), .7)
    # Stroke geometry is local to the upper-left corner. North is positive Y.
    return surface, np.isfinite(surface), (0., pixel, 0., 0., 0., -pixel)


def terrain_ink(settings, feedback):
    import numpy as np
    from .pen import nib_outline
    from .strokes import strokes

    surface, valid, grid = preview_terrain()
    # Bound only the inset's sub-pixel density, keeping the full DEM settings intact.
    settings = dict(settings, INTERVAL=max(4., settings["INTERVAL"]), SPACING=max(10., settings["SPACING"]))
    ink = QPainterPath()
    ink.setFillRule(Qt.FillRule.WindingFill)
    for path, _, width, *_ in strokes(surface, valid, grid, settings, feedback):
        outline = nib_outline(path, width, settings["SHAPE"], settings["TIP"])
        ink.addPolygon(QPolygonF([QPointF(float(x), -float(y)) for x, y in outline]))

    # A light relief wash keeps the crater's form visible even with sparse ink.
    south, east = np.gradient(surface, grid[1])
    azimuth = math.radians(settings["LIGHT"])
    incidence = (1 + south*math.cos(azimuth) - east*math.sin(azimuth)) / np.sqrt(1 + south**2 + east**2)
    dark = np.clip((1 - incidence)*.65 + .055, 0, .62)
    paper = np.array((246., 241., 230.))
    rgb = np.ascontiguousarray(paper - dark[:, :, None]*np.array((104., 110., 119.)), dtype=np.uint8)
    rows, cols = surface.shape
    shade = QImage(rgb.tobytes(), cols, rows, 3*cols, QImage.Format.Format_RGB888).copy()
    return shade, ink, cols*grid[1], rows*grid[1]


class PreviewResult(QObject):
    ready = pyqtSignal(object, object, str)


class PreviewJob(QRunnable):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.feedback = QgsProcessingFeedback(False)
        self.result = PreviewResult()

    def run(self):
        try:
            drawing = terrain_ink(self.settings, self.feedback)
            error = ""
        except Exception as exc:
            drawing, error = None, str(exc)
        if not self.feedback.isCanceled():
            self.result.ready.emit(self.feedback, drawing, error)


class PenSample(QWidget):
    controls = ("WIDTH", "LENGTH", "SPACING", "TIP", "LIGHT", "INTERVAL", "GENTLE", "SLOPE", "BANK", "AREA")

    def __init__(self, parent):
        super().__init__(parent)
        self.show_hillshade = True
        self.settings = {}
        self.displayed = None
        self.drawing = None
        self.job = None
        self.error = ""
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self.render_settings)
        self.setMinimumHeight(184)
        self.setAccessibleName("North-up hachure preview of Panum Crater")
        self.setToolTip("Panum Crater, California. North-up USGS elevation sampled every 20 metres. "
                        "Changes to the pen redraw this fixed location.")

    def sizeHint(self):
        return QSize(390, 208)

    def stop(self):
        self.timer.stop()
        if self.job is not None:
            self.job.feedback.cancel()
            self.job = None

    def set_hillshade(self, visible):
        self.show_hillshade = visible
        self.update()

    def set_settings(self, settings):
        if self.settings != settings:
            self.stop()
            self.settings = settings
            self.error = ""
            if self.displayed != settings or self.drawing is None:
                self.timer.start()
            self.update()

    def render_settings(self):
        self.job = PreviewJob(self.settings)
        self.job.result.ready.connect(self.finished)
        QThreadPool.globalInstance().start(self.job)

    def finished(self, feedback, drawing, error):
        if self.job is None or self.job.feedback is not feedback:
            return
        self.displayed = self.job.settings
        self.drawing = drawing
        self.error = error
        self.job = None
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor("#f6f1e6"))
        ink_color = QColor("#28231d")
        painter.setPen(ink_color)
        metrics = painter.fontMetrics()
        line = metrics.height()
        painter.drawText(9, line+3, "Panum Crater")
        painter.drawText(9, 2*line+4, "Mono Lake, CA")
        if self.drawing is None:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.error or "Drawing preview…")
            return
        shade, ink, width_m, height_m = self.drawing
        # Reserve the left margin for location, orientation and ground scale.
        margin = max(metrics.horizontalAdvance("Mono Lake, CA"), metrics.horizontalAdvance("Panum Crater")) + 20
        # Leave sampling context beyond the frame so the rim and its channels
        # remain continuous at the visible edges.
        frame = QRectF(0., 140., width_m, height_m-160.)
        scale = min(max(1, self.width()-margin-6)/frame.width(), max(1, self.height()-10)/frame.height())
        left = margin + (self.width()-margin-width_m*scale)/2
        top = (self.height()-frame.height()*scale)/2 - frame.top()*scale
        painter.save()
        painter.translate(left, top)
        painter.scale(scale, scale)
        painter.setClipRect(frame)
        if self.show_hillshade:
            painter.drawImage(QRectF(0, 0, width_m, height_m), shade)
        painter.fillPath(ink, ink_color)
        painter.restore()
        painter.drawText(9, self.height()-2*line-14, "↑ N")
        bar = 200 * scale
        y = self.height()-9
        painter.drawText(9, y-6, "200 m")
        painter.setPen(QPen(ink_color, 1.2))
        painter.drawLine(QPointF(9, y), QPointF(9+bar, y))
        for x in (9, 9+bar):
            painter.drawLine(QPointF(x, y-3), QPointF(x, y+1))
