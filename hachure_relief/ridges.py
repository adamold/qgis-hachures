"""Crest and spur extraction adapted from the Springs Map Caliente trial.

Summit catchments and supported saddles follow the method of Finn Krogstad
(COFE 1998). Bilateral relief selects the cartographic spurs.
"""
from collections import defaultdict
import math

import numpy as np
from scipy.ndimage import minimum_filter

MIN_AREA_M2 = 11000
MIN_SPUR_LENGTH_M = 90
PROFILE_RADIUS_M = 85
MIN_FLANK_DROP_M = 5
NEIGHBORS = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]


def shifted(a, dy, dx, fill):
    """Array of neighbors at an offset, with no wrapping across the DEM edge."""
    sample = np.full_like(a, fill)
    h, w = a.shape
    ys = slice(max(0, -dy), min(h, h-dy))
    xs = slice(max(0, -dx), min(w, w-dx))
    sample[ys, xs] = a[ys.start+dy:ys.stop+dy, xs.start+dx:xs.stop+dx]
    return sample


def build_ascent_graph(z, valid):
    ids = np.arange(z.size, dtype=np.int32).reshape(z.shape)
    receiver = ids.copy()
    best = np.zeros_like(z)
    for dy, dx in NEIGHBORS:
        rise = (shifted(z, dy, dx, -np.inf) - z) / math.hypot(dx, dy)
        select = valid & shifted(valid, dy, dx, False) & (rise > best)
        best[select] = rise[select]
        receiver[select] = ids[select] + dy * z.shape[1] + dx
    # Every non-terminal edge goes strictly uphill. Pointer jumping labels each
    # cell by its summit. Accumulate contributing cells from low to high.
    targets = receiver.ravel()
    summits = targets.copy()
    while True:
        upstream = summits[summits]
        if np.array_equal(upstream, summits):
            break
        summits = upstream
    donors = np.flatnonzero(targets != ids.ravel())
    ascending = donors[np.argsort(z.ravel()[donors])]
    count = valid.ravel().astype(np.int32)
    for src in ascending:
        count[targets[src]] += count[src]
    return targets, summits, count


def bilateral_drop(z, pixel, targets):
    """Largest smaller-of-two flank drops along eight cross-profile bearings."""
    radius = PROFILE_RADIUS_M / pixel
    # Take a short baseline along the uphill route to estimate its tangent.
    ids = np.arange(z.size, dtype=np.int32)
    ahead = targets[targets[targets]]
    dy = ahead//z.shape[1] - ids//z.shape[1]
    dx = ahead % z.shape[1] - ids % z.shape[1]
    normal = (np.arctan2(dy, dx) + np.pi/2).reshape(z.shape)
    transverse = np.full_like(z, -np.inf)
    relief = np.full_like(z, -np.inf)
    for angle in np.arange(8) * np.pi/8:
        dy = round(radius * math.sin(angle))
        dx = round(radius * math.cos(angle))
        left = shifted(z, dy, dx, np.inf)
        right = shifted(z, -dy, -dx, np.inf)
        drop = z - np.maximum(left, right)
        relief = np.maximum(relief, drop)
        aligned = np.abs(np.cos(normal - angle)) >= math.cos(math.radians(23))
        transverse = np.where(aligned, np.maximum(transverse, drop), transverse)
    return relief.ravel(), transverse.ravel()


def saddle_edges(z, summit, interior, drop):
    """Highest common pass between adjoining summit catchments, in descending order."""
    ids = np.arange(z.size, dtype=np.int32).reshape(z.shape)
    terrain = z.ravel()
    passes = {}
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a = ids[interior & shifted(interior, dy, dx, False)].ravel()
        b = a + dy*z.shape[1] + dx
        distinct = summit[a] != summit[b]
        for i, j in zip(a[distinct], b[distinct]):
            pair = tuple(sorted((summit[i], summit[j])))
            height = min(terrain[i], terrain[j])
            prior = passes.get(pair)
            if prior is None or height > prior[0]:
                passes[pair] = (height, i, j)
    # Use a maximum spanning forest: don't add a second, lower pass around a
    # loop. Reject unsupported saddle cuts across flat ground or a valley floor.
    parent = {}

    def root(p):
        while p in parent:
            p = parent[p]
        return p
    for _, i, j in sorted(passes.values(), reverse=True):
        if min(drop[i], drop[j]) < 1.5:
            continue
        a, b = root(summit[i]), root(summit[j])
        if a != b:
            parent[a] = b
            yield i, j


def trace_network(z, valid, pixel, area_m2=MIN_AREA_M2):
    targets, summit, area = build_ascent_graph(z, valid)
    margin = int(math.ceil(PROFILE_RADIUS_M/pixel)) + 1
    interior = minimum_filter(valid, size=2*margin+1, mode="constant", cval=0)
    drop, transverse = bilateral_drop(z, pixel, targets)
    allowed = interior.ravel()
    edges = set()

    def edge(i, j):
        return (min(i, j), max(i, j))

    def uphill(start):
        i = start
        while True:
            j = targets[i]
            if j == i or not allowed[j] or edge(i, j) in edges:
                break
            edges.add(edge(i, j))
            i = j
    for i, j in saddle_edges(z, summit, interior, drop):
        uphill(i)
        uphill(j)
        edges.add(edge(i, j))
    seeds = np.flatnonzero(allowed & (transverse >= MIN_FLANK_DROP_M) &
                           (area * pixel**2 >= area_m2))
    for i in seeds:
        uphill(i)
    graph = defaultdict(set)
    for i, j in edges:
        graph[i].add(j)
        graph[j].add(i)
    return graph


def branches(graph, width, pixel):
    """Remove short terminal twigs, then traverse between real junctions."""
    def chain(start, nxt):
        path = [start, nxt]
        while len(graph[nxt]) == 2:
            other = next(x for x in graph[nxt] if x != path[-2])
            path.append(other)
            nxt = other
        return path

    def length(path):
        return pixel*sum(math.hypot(a//width-b//width, a % width-b % width)
                         for a, b in zip(path, path[1:]))
    for leaf in list(graph):
        if len(graph[leaf]) != 1:
            continue
        path = chain(leaf, next(iter(graph[leaf])))
        if length(path) < MIN_SPUR_LENGTH_M:
            for a, b in zip(path, path[1:]):
                graph[a].discard(b)
                graph[b].discard(a)
    for i in sorted(graph):
        if len(graph[i]) == 2:
            continue
        for j in sorted(graph[i]):
            path = chain(i, j)
            if path[-1] > i:
                yield path, length(path)
