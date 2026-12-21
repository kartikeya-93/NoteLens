"""Recover page corners from broken stretches of straight paper edges."""

from itertools import combinations
from typing import NamedTuple

import cv2
import numpy as np
from numpy.typing import NDArray


class Edge(NamedTuple):
    tangent: NDArray[np.float64]
    normal: NDArray[np.float64]
    midpoint: NDArray[np.float64]
    offset: float
    length: float


class Outline(NamedTuple):
    points: NDArray[np.float32]
    score: float
    confirmed: bool
    reviewable: bool


def long_edges(gray: NDArray[np.uint8]) -> list[Edge]:
    detected, *_ = cv2.createLineSegmentDetector(cv2.LSD_REFINE_STD).detect(gray)
    if detected is None:
        return []

    short = min(gray.shape)
    segments = detected.reshape(-1, 2, 2).astype(np.float64)
    lengths = np.linalg.norm(segments[:, 1] - segments[:, 0], axis=1)
    edges: list[Edge] = []
    for index in np.argsort(-lengths):
        length = float(lengths[index])
        if length < 0.135 * short:
            break
        start, end = segments[index]
        tangent = (end - start) / length
        normal = np.array([-tangent[1], tangent[0]])
        midpoint = (start + end) / 2
        if any(
            abs(np.dot(edge.tangent, tangent)) > 0.998
            and abs(np.dot(edge.normal, midpoint) - edge.offset) < 0.012 * short
            for edge in edges
        ):
            continue
        edges.append(Edge(tangent, normal, midpoint, float(np.dot(normal, midpoint)), length))
        if len(edges) == 54:
            break
    return edges


def score_outline(
    points: NDArray[np.float32], gray: NDArray[np.uint8], edge_distance: NDArray[np.float32],
) -> Outline | None:
    frame = np.array(gray.shape[::-1])
    short = min(gray.shape)
    if not np.isfinite(points).all() or np.any(points <= 2) or np.any(points >= frame - 3):
        return None
    signed_area = cv2.contourArea(points, oriented=True)
    if not 0.20 <= abs(signed_area) / gray.size <= 0.93 or not cv2.isContourConvex(points):
        return None
    if signed_area < 0:
        points = points[::-1]
    sides = np.roll(points, -1, axis=0) - points
    spans = np.linalg.norm(sides, axis=1)
    if spans.min() < 0.24 * short or spans.max() / spans.min() > 3.2:
        return None

    # Test support across the inferred side and compare paper with its surroundings.
    normals = np.stack((-sides[:, 1], sides[:, 0]), axis=1) / spans[:, None]
    samples = points[:, None, :] + sides[:, None, :] * np.linspace(0.12, 0.88, 17)[None, :, None]
    inner = samples + normals[:, None, :] * max(3, 0.015 * short)
    outer = samples - normals[:, None, :] * max(5, 0.024 * short)
    sx, sy = np.rint(samples).astype(int).transpose(2, 0, 1)
    ix, iy = np.clip(np.rint(inner).astype(int), 0, frame - 1).transpose(2, 0, 1)
    ox, oy = np.clip(np.rint(outer).astype(int), 0, frame - 1).transpose(2, 0, 1)
    interior = gray[iy, ix]
    contrast = interior.astype(np.int16) - gray[oy, ox]
    positive = (contrast >= 6).mean(axis=1)
    coverage = (edge_distance[sy, sx] <= max(2.8, short * 0.012)).mean(axis=1)
    if np.min(np.median(interior, axis=1)) < 105 or np.count_nonzero(coverage >= 0.52) < 3 or coverage.min() < 0.22:
        return None
    median_contrast = np.median(contrast, axis=1)
    strong = np.count_nonzero((positive >= 0.57) & (median_contrast >= 5))
    if strong < 2 or median_contrast.min() < -34:
        return None

    score = float(coverage.mean() + positive.mean() + 0.45 * strong + 1.4 * abs(signed_area) / gray.size)
    confirmed = bool(
        np.all(outer >= 0) and np.all(outer < frame)
        and coverage.min() >= 0.70 and positive.min() >= 0.64 and median_contrast.min() >= 10
    )
    reviewable = bool(coverage.min() >= 0.44 and np.count_nonzero(
        (positive >= 0.57) & (median_contrast >= 8),
    ) >= 3)
    return Outline(points, score, confirmed, reviewable)


def find_gapped_outline(preview: NDArray[np.uint8]) -> tuple[NDArray[np.float32] | None, bool]:
    """Join separate border segments. Leave weak or competing outlines for review."""
    height, width = preview.shape
    scale = min(1.0, 745 / max(preview.shape))
    size = (round(scale * width), round(scale * height))
    if min(size) < 32:
        return None, False
    reduced = cv2.resize(preview, size, interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(reduced, (5, 5), 0)
    short = min(gray.shape)
    edges = long_edges(gray)
    pairs = []
    intersections = np.full((len(edges), len(edges), 2), np.nan, dtype=np.float32)
    for first, second in combinations(range(len(edges)), 2):
        a, b = edges[first], edges[second]
        alignment = abs(np.dot(a.tangent, b.tangent))
        if alignment >= 0.86 and abs(np.dot(a.normal, b.midpoint) - a.offset) >= 0.19 * short:
            pairs.append((min(a.length, b.length), first, second))
        elif alignment <= 0.70:
            intersections[first, second] = intersections[second, first] = np.linalg.solve(
                (a.normal, b.normal), (a.offset, b.offset),
            )
    if len(pairs) < 2:
        return None, False

    edge_distance = cv2.distanceTransform(255 - cv2.Canny(gray, 12, 36), cv2.DIST_L2, cv2.DIST_MASK_3)
    outlines = []
    for (_, a, b), (_, c, d) in combinations(sorted(pairs, reverse=True)[:80], 2):
        points = np.array([intersections[a, c], intersections[b, c], intersections[b, d], intersections[a, d]])
        outline = score_outline(points, gray, edge_distance)
        if outline:
            outlines.append(outline)
    if not outlines:
        return None, False

    best = max(outlines, key=lambda item: item.score)
    confirmed = best.confirmed
    if confirmed:
        area = cv2.contourArea(best.points)
        for other in outlines:
            if other is best or other.score < best.score - 0.24:
                continue
            shared, _ = cv2.intersectConvexConvex(best.points, other.points)
            if shared < 0.82 * (area + cv2.contourArea(other.points) - shared):
                confirmed = False
                break
    if not confirmed and not best.reviewable:
        return None, False
    return best.points * (np.float32([width, height]) / np.float32(gray.shape[::-1])), confirmed
