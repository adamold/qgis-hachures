"""QGIS plugin entry points."""


def classFactory(iface):
    from .plugin import HachureRelief
    return HachureRelief(iface)
