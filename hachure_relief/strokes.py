"""Space pen starts on elevation contours and trace local fall lines."""
import math

import numpy as np
from osgeo import gdal, ogr
from scipy.ndimage import binary_erosion, distance_transform_edt

from .grid import check_cancel
from .valleys import route_valleys, reaches


def contour_rows(surface, valid, gt, interval, feedback):
    driver = gdal.GetDriverByName("MEM")
    dem = driver.Create("", surface.shape[1], surface.shape[0], 1, gdal.GDT_Float32)
    dem.SetGeoTransform(gt)
    band = dem.GetRasterBand(1)
    missing = float(np.finfo(np.float32).min)
    band.SetNoDataValue(missing)
    band.WriteArray(np.where(valid, surface, missing))
    vector_driver = "MEM" if int(gdal.VersionInfo("VERSION_NUM")) >= 3110000 else "Memory"
    vectors = ogr.GetDriverByName(vector_driver).CreateDataSource("")
    layer = vectors.CreateLayer("rows", geom_type=ogr.wkbLineString)
    layer.CreateField(ogr.FieldDefn("level", ogr.OFTReal))
    err = gdal.ContourGenerate(band, interval, 0.0, [], 1, missing, layer, -1, 0,
                               callback=lambda *args: int(not feedback.isCanceled()))
    check_cancel(feedback)
    if err:
        raise RuntimeError("GDAL could not trace the elevation contours.")
    total = max(1, layer.GetFeatureCount())
    for index, row in enumerate(layer):
        check_cancel(feedback)
        feedback.setProgress(25 + 74 * index / total)
        points = np.asarray(row.geometry().GetPoints())[:, :2]
        yield row.GetField("level"), points


def interpolate(array, r, c):
    i, j = int(r), int(c)
    v, u = r-i, c-j
    return ((1-v)*((1-u)*array[i, j] + u*array[i, j+1]) +
            v*((1-u)*array[i+1, j] + u*array[i+1, j+1]))


def bank_distances(surface, valid, pixel, area, feedback):
    to, count, network = route_valleys(surface, valid, pixel, area, lambda: check_cancel(feedback))
    cells = np.zeros(surface.size, dtype=bool)
    for path, _, _ in reaches(to, count, network, surface.shape[1], pixel):
        cells[path] = True
    if cells.any():
        return distance_transform_edt(~cells.reshape(surface.shape)) * pixel
    return None


def hollow_axes(surface, valid, pixel):
    """Sub-cell trough estimate for tributaries below the guide-head threshold.

    As in the Springs Map open-banks renderer, the larger principal curvature
    identifies a cross-valley direction. Project the slope onto this normal
    and estimate the distance to the bottom via a local quadratic profile.
    """
    gr, gc = np.gradient(np.where(valid, surface, np.nan).astype(np.float64))
    rr, rc = np.gradient(gr)
    cr, cc = np.gradient(gc)
    mixed = (rc+cr)/2
    spread = np.hypot(rr-cc, 2*mixed)
    across = (rr+cc+spread)/2
    along = (rr+cc-spread)/2
    angle = .5*np.arctan2(2*mixed, rr-cc)
    nr, nc = np.cos(angle), np.sin(angle)
    resolved = (across > .045*pixel) & (across > 1.25*np.abs(along))
    cross_gradient = np.abs(nr*gr+nc*gc)
    longitudinal = np.abs(nr*gc-nc*gr)
    # Leave open only convergent hollows, preserving convex flanks and flats.
    resolved &= longitudinal < 8*across
    distances = np.full(surface.shape, 3*pixel, dtype=np.float32)
    distances[resolved] = np.minimum(3*pixel, pixel*cross_gradient[resolved]/across[resolved])
    return distances


def strokes(surface, valid, gt, settings, feedback):
    pixel = gt[1]
    bank_gap = settings["BANK"]
    banks = bank_distances(surface, valid, pixel, settings["AREA"]*10000, feedback) if bank_gap else None
    hollows = hollow_axes(surface, valid, pixel) if bank_gap else None
    dr, dc = np.gradient(np.where(valid, surface, np.nan).astype(np.float64))
    # Every bilinear sample needs a complete cell neighborhood.
    interior = binary_erosion(valid, structure=np.ones((3, 3), bool))
    h, w = surface.shape
    angle = math.radians(settings["LIGHT"])
    light_north, light_east = math.cos(angle), math.sin(angle)
    minimum = math.tan(math.radians(settings["SLOPE"]))
    spacing, interval = settings["SPACING"], settings["INTERVAL"]

    def terrain(r, c):
        if not (1 <= r < h-2 and 1 <= c < w-2):
            return None
        i, j = int(r), int(c)
        if not (interior[i, j] and interior[i+1, j] and interior[i, j+1] and interior[i+1, j+1]):
            return None
        if banks is not None and interpolate(banks, r, c) <= bank_gap:
            return None
        if hollows is not None and interpolate(hollows, r, c) <= min(bank_gap, pixel):
            return None
        gr, gc = interpolate(dr, r, c), interpolate(dc, r, c)
        magnitude = math.hypot(gr, gc)
        slope = magnitude/pixel
        if magnitude < 1e-8 or slope < minimum:
            return None
        return -gr/magnitude, -gc/magnitude, slope

    def trace(r, c, start):
        rr, cc, slope = start
        grade = math.degrees(math.atan(slope))
        exposure = max(-1., min(1., -rr*light_north + cc*light_east))
        light = (1+exposure)/2
        width = settings["WIDTH"] * (.50 + .50*min(1.5, grade/30)) * (1-.45*light)
        gentle = max(0., min(1., (22-grade)/12))
        extension = settings["GENTLE"] * gentle
        length_limit = settings["LENGTH"] * (1 + extension)
        drop_limit = interval * (.80 + .45*extension)
        start_z = interpolate(surface, r, c)
        z, length = start_z, 0.
        path = [(gt[0]+(c+.5)*pixel, gt[3]-(r+.5)*pixel)]
        while length < length_limit-1e-6:
            step = min(.35*pixel, length_limit-length)
            mid = terrain(r+.5*rr*step/pixel, c+.5*cc*step/pixel)
            if mid is None or mid[0]*rr + mid[1]*cc < .52:
                break
            rn, cn = r+mid[0]*step/pixel, c+mid[1]*step/pixel
            end = terrain(rn, cn)
            if end is None or end[0]*mid[0]+end[1]*mid[1] < .52:
                break
            zn = interpolate(surface, rn, cn)
            if zn >= z:
                break
            if start_z-zn >= drop_limit:
                fraction = (drop_limit - (start_z-z))/(z-zn)
                rn, cn = r+(rn-r)*fraction, c+(cn-c)*fraction
                step *= fraction
            path.append((gt[0]+(cn+.5)*pixel, gt[3]-(rn+.5)*pixel))
            length += step
            if start_z-zn >= drop_limit:
                break
            r, c, z = rn, cn, zn
            rr, cc, _ = end
        return path, length, width, grade, exposure

    for level, points in contour_rows(surface, valid, gt, interval, feedback):
        along = np.r_[0., np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
        station = spacing/2
        while station < along[-1]:
            check_cancel(feedback)
            x, y = (np.interp(station, along, axis) for axis in points.T)
            r, c = (gt[3]-y)/pixel-.5, (x-gt[0])/pixel-.5
            start = terrain(r, c)
            advance = spacing
            if start is not None:
                path, length, width, grade, exposure = trace(r, c, start)
                advance *= 1 + .52*(1+exposure)/2
                if length > max(.12*pixel, width):
                    yield path, length, width, grade, level, exposure
            station += advance


def nib_outline(path, width, shape, tip):
    """Ground-width pen polygon with the Caliente shoulder at 43% of the fall line."""
    p = np.asarray(path)
    distance = np.r_[0., np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    total = distance[-1]
    stations = np.unique(np.r_[distance, .43*total])
    forward = np.diff(p, axis=0)
    forward /= np.linalg.norm(forward, axis=1)[:, None]
    direction = np.vstack((forward[0], forward[:-1]+forward[1:], forward[-1]))
    direction /= np.linalg.norm(direction, axis=1)[:, None]
    # Interpolate tangents through the shoulder. A newly inserted vertex
    # can otherwise double back when it falls very close to a bend.
    direction = np.column_stack([np.interp(stations, distance, a) for a in direction.T])
    direction /= np.linalg.norm(direction, axis=1)[:, None]
    p = np.column_stack([np.interp(stations, distance, a) for a in p.T])
    normal = np.column_stack((-direction[:, 1], direction[:, 0]))
    fraction = stations / total
    if shape == 0:
        profile = np.interp(fraction, [0, .43, 1], [1, .90, tip])
    elif shape == 1:
        profile = 1 - fraction*(1-tip)
    else:
        profile = np.ones_like(stations)
    offset = normal * (.5*width*profile)[:, None]
    left, right = p+offset, p-offset
    # The engraved nib has a rounded uphill head and a single pointed toe.
    return_path = right[::-1] if profile[-1] else right[-2::-1]
    cap = []
    if shape == 0:
        for theta in np.linspace(0, math.pi, 9)[1:-1]:
            cap.append(p[0] - .5*width*(math.cos(theta)*normal[0] + math.sin(theta)*direction[0]))
    return np.vstack([left, return_path, *cap, left[0]])
