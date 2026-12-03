"""Draw pen settings on an oblique view of an idealized mountain."""
import math

from qgis.PyQt.QtCore import QPointF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPolygonF
from qgis.PyQt.QtWidgets import QWidget


# (Foot radius in ground metres, rise / run). The shallow apron, middle
# flank and steeper summit meet at the same elevation at each boundary.
FLANKS = ((320., .09), (155., .30), (100., .62))
NORTH_SCALE = .29
HEIGHT_SCALE = 1.30
# Lift low-angle slopes in the oblique sketch so strokes on the apron
# remain visible at widget size. Terrain and pen calculations stay in metres.
RADIAL_RISE = .37


def height_at(radius):
    height = 0.
    for index, (outer, slope) in enumerate(FLANKS):
        inner = FLANKS[index+1][0] if index+1 < len(FLANKS) else 0.
        height += max(0., outer - max(radius, inner)) * slope
    return height


def radius_at(height):
    for outer, slope in reversed(FLANKS):
        base = height_at(outer)
        if height >= base:
            return max(0., outer - (height-base)/slope)
    return FLANKS[0][0]


def sketch_height(radius):
    return HEIGHT_SCALE*height_at(radius) + RADIAL_RISE*(FLANKS[0][0] - radius)


def flank_face(radius, slope):
    """Silhouette of a cone seen from the south, ending at its tangent edges."""
    base_y = -sketch_height(radius)
    rise = HEIGHT_SCALE*slope + RADIAL_RISE
    tangent = math.acos(min(1., NORTH_SCALE/rise))
    face = QPainterPath()
    for i in range(121):
        angle = tangent + (math.tau - 2*tangent)*i/120
        point = QPointF(radius*math.sin(angle), base_y - NORTH_SCALE*radius*math.cos(angle))
        if i == 0:
            face.moveTo(point)
        else:
            face.lineTo(point)
    if tangent:
        face.lineTo(0., base_y - radius*rise)
    face.closeSubpath()
    return face


def mountain(settings):
    from .pen import contour_spacing, nib_outline, stroke_limits

    # In a straight unit nib, positive x runs down the stroke. Negative x
    # belongs to the rounded head and scales with width in both directions.
    nib = nib_outline([(0., 0.), (.25, 0.), (.75, 0.), (1., 0.)],
                      1., settings["SHAPE"], settings["TIP"]).tolist()
    azimuth = math.radians(settings["LIGHT"])
    # Bound the work and density of the small preview at sub-pixel settings.
    interval = max(settings["INTERVAL"], 2.5)
    pitch = max(settings["SPACING"], 5.)
    minimum_grade = math.tan(math.radians(settings["SLOPE"]))
    limit_radius = max((outer for outer, slope in FLANKS if slope >= minimum_grade), default=0.)
    layers = []
    for band, (outer, slope) in enumerate(FLANKS):
        inner = FLANKS[band+1][0] if band+1 < len(FLANKS) else 0.
        ink = QPainterPath()
        ink.setFillRule(Qt.FillRule.WindingFill)
        layers.append((flank_face(outer, slope), ink))
        grade = math.degrees(math.atan(slope))
        if slope < minimum_grade:
            continue
        bottom, top = height_at(outer), height_at(inner)
        for row in range(math.floor(bottom/interval)+1, math.floor(top/interval)+1):
            level = row*interval
            radius = radius_at(level)
            # Shift each row's seam so adjacent contours do not form spokes.
            seam = row * 2.399963229728653  # golden angle, in radians
            distance = pitch/2
            while distance < math.tau*radius:
                angle = seam + distance/radius
                east, north = math.sin(angle), math.cos(angle)
                exposure = math.cos(angle - azimuth)
                distance += contour_spacing(pitch, exposure)
                if north * (HEIGHT_SCALE*slope + RADIAL_RISE) > NORTH_SCALE:
                    continue
                width, length, drop = stroke_limits(settings, grade, exposure)
                length = min(length, radius_at(max(0., level-drop)) - radius, limit_radius - radius)
                if length <= width:
                    continue
                width *= 1.35  # Keep engraved shoulders legible at this scale.
                points = []
                for along, across in nib:
                    radial = radius + along*(width if along < 0 else length)
                    side = across*width
                    x = radial*east + side*north
                    y = -NORTH_SCALE*(radial*north - side*east) - sketch_height(radial)
                    points.append(QPointF(x, y))
                ink.addPolygon(QPolygonF(points))
    return layers


class PenSample(QWidget):
    controls = ("WIDTH", "LENGTH", "SPACING", "TIP", "LIGHT", "INTERVAL", "GENTLE", "SLOPE")

    def __init__(self, parent):
        super().__init__(parent)
        self.settings = {}
        self.layers = None
        self.setMinimumHeight(164)
        self.setAccessibleName("Mountain cone pen preview")
        self.setToolTip("Pen settings on a fixed mountain with steep upper slopes and a gentle foot.")

    def sizeHint(self):
        return QSize(360, 180)

    def set_settings(self, settings):
        if self.settings != settings:
            self.settings = settings
            self.layers = None
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#f5f0e5"))
        if not self.settings:
            return
        if self.layers is None:
            try:
                self.layers = mountain(self.settings)
            except ImportError:
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Mountain preview requires NumPy.")
                return
        radius = FLANKS[0][0]
        top = -sketch_height(0.)
        bottom = NORTH_SCALE * radius
        scale = min((self.width()-12)/(2*radius), (self.height()-12)/(bottom-top))
        if scale <= 0:
            return
        painter.translate(self.width()/2, self.height()/2 - scale*(top+bottom)/2)
        painter.scale(scale, scale)
        azimuth = math.radians(self.settings["LIGHT"])
        dx, dy = radius*math.sin(azimuth), -radius*.55*math.cos(azimuth)
        shade = QLinearGradient(dx, dy, -dx, -dy)
        shade.setColorAt(0., QColor("#efe8d7"))
        shade.setColorAt(1., QColor("#ded3be"))
        for face, ink in self.layers:
            painter.fillPath(face, shade)
            painter.fillPath(ink, QColor("#342f27"))
