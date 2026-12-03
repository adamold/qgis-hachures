"""A small pen swatch, using the same outline as the map renderer."""
import math

from qgis.PyQt.QtCore import QPointF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPolygonF
from qgis.PyQt.QtWidgets import QWidget


class PenSample(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.values = None
        self.setMinimumHeight(68)
        self.setAccessibleName("Pen sample")
        self.setToolTip("A sample row showing the shape, width, length and spacing of the pen.")

    def sizeHint(self):
        return QSize(320, 72)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#f4efdf"))
        if self.values is None:
            return
        width, length, spacing, shape, tip = self.values
        # Use a fixed scale for typical settings. Clip oversized marks to the
        # sample box, just as a row would be clipped at a map frame.
        length = min(length * .82, 3*self.height())
        width = min(width * .82, self.height())
        pitch = max(3., spacing * .82)
        height = self.height()
        start = height/2 - .45*length
        path = [(0., start), (.09*length, start+.30*length),
                (.24*length, start+.61*length), (.43*length, start+.89*length)]
        try:
            from .pen import nib_outline
        except ImportError:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Pen sample requires NumPy.")
            return
        outline = QPolygonF([QPointF(x, y) for x, y in nib_outline(path, width, shape, tip)])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#342f27"))
        middle = self.width()/2
        first = -math.ceil((middle + length + width)/pitch)
        last = math.ceil((middle + width)/pitch)
        for i in range(first, last+1):
            painter.drawPolygon(outline.translated(middle+i*pitch, 0))
