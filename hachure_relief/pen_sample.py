"""North-up pen preview on locally packaged elevation samples."""
import math
import secrets
from functools import lru_cache
from pathlib import Path

from qgis.PyQt.QtCore import QObject, QPointF, QRectF, QRunnable, QSize, Qt, QThreadPool, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF
from qgis.PyQt.QtWidgets import QWidget
from qgis.core import QgsProcessingFeedback


LOCATIONS = {
    "little_caliente": "Little Caliente, CA",
    "red_rock": "Red Rock Canyon State Park, CA",
    "hoover": "Hoover Dam, NV–AZ",
    "gerlach": "Granite Point · Gerlach, NV",
    "mowgood": "Mowgood Mountain · Thermal, CA",
    "tres_hermanas": "Tres Hermanas Mountains, NM",
    "bergoo": "Bergoo, WV",
    "gibraltar": "Rock of Gibraltar",
    "val_perlana": "Val Perlana · Lenno, Italy",
}


@lru_cache(maxsize=len(LOCATIONS))
def preview_terrain(location):
    import numpy as np
    from osgeo import gdal
    from scipy.ndimage import gaussian_filter

    dem = gdal.Open(str(Path(__file__).with_name("preview_dems") / (location + ".tif")))
    if dem is None:
        raise ValueError("Could not open the elevation grid for " + LOCATIONS[location] + ".")
    pixel = dem.GetGeoTransform()[1]
    surface = gaussian_filter(dem.ReadAsArray().astype(np.float32), .7)
    # Stroke geometry is local to the upper-left corner. North is positive Y.
    return surface, np.isfinite(surface), (0., pixel, 0., 0., 0., -pixel)


def terrain_ink(location, settings, feedback):
    import numpy as np
    from .pen import nib_outline
    from .strokes import strokes

    surface, valid, grid = preview_terrain(location)
    # Bound only the inset's sub-pixel density, keeping the full DEM settings intact.
    settings = dict(settings, INTERVAL=max(4., settings["INTERVAL"]), SPACING=max(10., settings["SPACING"]))
    ink = QPainterPath()
    ink.setFillRule(Qt.FillRule.WindingFill)
    for path, _, width, *_ in strokes(surface, valid, grid, settings, feedback):
        outline = nib_outline(path, width, settings["SHAPE"], settings["TIP"])
        ink.addPolygon(QPolygonF([QPointF(float(x), -float(y)) for x, y in outline]))

    # A light relief wash keeps the terrain visible even with sparse ink.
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
    def __init__(self, location, settings):
        super().__init__()
        self.location = location
        self.settings = settings
        self.feedback = QgsProcessingFeedback(False)
        self.result = PreviewResult()

    def run(self):
        try:
            drawing = terrain_ink(self.location, self.settings, self.feedback)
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
        self.location = None
        self.next_location()

    def next_location(self):
        self.stop()
        self.location = secrets.choice([key for key in LOCATIONS if key != self.location])
        label = LOCATIONS[self.location]
        self.setAccessibleName("North-up hachure preview of " + label)
        self.setToolTip(label + " · Grid north up. The scale bar shows ground distance.")
        self.drawing = self.displayed = None
        self.error = ""
        if self.settings:
            self.timer.start()
        self.update()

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
        self.job = PreviewJob(self.location, self.settings)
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
        if self.drawing is None:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.error or "Drawing preview…")
            return
        shade, ink, width_m, height_m = self.drawing
        # Fill the widget uniformly and keep two grid cells outside the frame.
        margin = 2 * width_m / shade.width()
        scale = max(self.width() / (width_m - 2*margin), self.height() / (height_m - 2*margin))
        painter.save()
        painter.translate((self.width()-width_m*scale)/2, (self.height()-height_m*scale)/2)
        painter.scale(scale, scale)
        if self.show_hillshade:
            painter.drawImage(QRectF(0, 0, width_m, height_m), shade)
        painter.fillPath(ink, ink_color)
        painter.restore()

        font = painter.font()
        font.setPixelSize(max(9, round(painter.fontMetrics().height() * .64)))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        paper = QColor(246, 241, 230, 220)
        label = metrics.elidedText(LOCATIONS[self.location] + "  ↑ N", Qt.TextElideMode.ElideRight,
                                   max(1, self.width()-18))
        label_box = QRectF(5, 5, metrics.horizontalAdvance(label)+8, metrics.height()+2)
        painter.fillRect(label_box, paper)
        painter.drawText(label_box, Qt.AlignmentFlag.AlignCenter, label)

        # Choose the longest round distance that fits a compact on-map bar.
        target_m = 38 / scale
        unit = 10 ** math.floor(math.log10(target_m))
        distance = max(step * unit for step in (1, 2, 5) if step * unit <= target_m)
        bar = distance * scale
        caption = f"{distance:g} m"
        width = max(bar, metrics.horizontalAdvance(caption))
        right, base = self.width()-9, self.height()-9
        box = QRectF(right-width-4, base-metrics.height()-5, width+8, metrics.height()+9)
        painter.fillRect(box, paper)
        painter.drawText(QRectF(right-width, box.top(), width, metrics.height()),
                         Qt.AlignmentFlag.AlignCenter, caption)
        painter.setPen(QPen(ink_color, 1))
        left = right - (width+bar)/2
        painter.drawLine(QPointF(left, base), QPointF(left+bar, base))
        for x in (left, left+bar):
            painter.drawLine(QPointF(x, base-3), QPointF(x, base))
