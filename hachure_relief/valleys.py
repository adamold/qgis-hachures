"""Priority-flood drainage and valley reaches from the Caliente trial."""
import heapq
import math

import numpy as np
from scipy.ndimage import binary_erosion, minimum_filter

from .ridges import PROFILE_RADIUS_M, bilateral_drop, shifted

MIN_HEAD_AREA_M2 = 11000
MIN_BANK_RISE_M = 5
MIN_HEAD_LENGTH_M = 90
OFFSETS = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]


def drain_surface(surface, valid, check):
    """Priority flood from open boundaries, recording a flat's path to its spill."""
    boundary = valid & ~binary_erosion(valid, structure=np.ones((3, 3), bool))
    # Pad with visited cells so every offset is safe, including perimeter cells.
    padded = np.pad(surface, 1).astype(np.float64)
    visited = bytearray(np.pad(~valid | boundary, 1, constant_values=True).tobytes())
    height = memoryview(padded.ravel())
    stride = padded.shape[1]
    offsets = [dy * stride + dx for dy, dx in OFFSETS]
    heap = [(height[i], int(i)) for i in np.flatnonzero(np.pad(boundary, 1))]
    heapq.heapify(heap)
    processed = 0
    while heap:
        if processed % 8192 == 0:
            check()
        processed += 1
        h, i = heapq.heappop(heap)
        for off in offsets:
            j = i + off
            if visited[j]:
                continue
            visited[j] = 1
            value = height[j]
            if value <= h:
                # Only break elevation ties on the routing copy.
                value = math.nextafter(h, math.inf)
                height[j] = value
            heapq.heappush(heap, (value, j))
    return padded[1:-1, 1:-1].copy(), boundary


def route_valleys(surface, valid, pixel, area_m2, check):
    routed, boundary = drain_surface(surface, valid, check)
    nrows, ncols = surface.shape
    ids = np.arange(surface.size, dtype=np.int32).reshape(surface.shape)
    receivers = ids.copy()
    best = np.zeros_like(routed)
    interior = valid & ~boundary
    for dy, dx in OFFSETS:
        fall = (routed - shifted(routed, dy, dx, np.inf)) / math.hypot(dx, dy)
        choose = interior & shifted(valid, dy, dx, False) & (fall > best)
        receivers[choose] = ids[choose] + dy*ncols + dx
        best[choose] = fall[choose]
    if np.any(interior & (receivers == ids)):
        raise RuntimeError("An interior cell lacks a downhill outlet")

    to = receivers.ravel()
    donors = np.flatnonzero(interior)
    order = donors[np.argsort(routed.ravel()[donors])[::-1]]
    area = valid.ravel().astype(np.int32)
    for k, i in enumerate(order):
        if k % 8192 == 0:
            check()
        area[to[i]] += area[i]

    # Use original flank elevations before filling depressions. Negation turns
    # the ridge extractor's cross-profile drops into valley-side rises.
    _, banks = bilateral_drop(-surface, pixel, to)
    margin = math.ceil(PROFILE_RADIUS_M / pixel) + 1
    eligible = minimum_filter(valid, size=2*margin+1, mode="constant", cval=0)
    network = eligible.ravel() & (area*pixel**2 >= area_m2) & (banks >= MIN_BANK_RISE_M)
    for i in order:
        if network[i]:
            network[to[i]] = True
    return to, area, network


def reaches(to, area, network, width, pixel):
    def memberships():
        donors = np.flatnonzero(network & (to != np.arange(len(to))))
        return donors, np.bincount(to[donors], minlength=len(to))

    def trace(i, incoming):
        path = [i]
        distance = 0.0
        while to[i] != i:
            j = to[i]
            distance += pixel * math.hypot(i//width-j//width, i % width-j % width)
            path.append(j)
            i = j
            if incoming[i] != 1:
                break
        return path, distance

    donors, incoming = memberships()
    for head in donors[incoming[donors] == 0]:
        path, length = trace(head, incoming)
        if length < MIN_HEAD_LENGTH_M:
            network[path[:-1]] = False
    donors, incoming = memberships()
    for start in donors[incoming[donors] != 1]:
        path, length = trace(start, incoming)
        yield path, length, area[path[-1]] * pixel**2 / 10000
