"""Shared pen outline for map features and the drawing window."""
import math

import numpy as np


def stroke_limits(settings, grade, exposure):
    light = (1 + exposure) / 2
    width = settings["WIDTH"] * (.50 + .50*min(1.5, grade/30)) * (1-.45*light)
    gentle = max(0., min(1., (22-grade)/12))
    extension = settings["GENTLE"] * gentle
    return width, settings["LENGTH"] * (1 + extension), settings["INTERVAL"] * (.80 + .45*extension)


def contour_spacing(spacing, exposure):
    return spacing * (1 + .52*(1+exposure)/2)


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
