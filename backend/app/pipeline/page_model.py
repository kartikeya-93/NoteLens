"""Recover difficult page boundaries with a small, bundled corner detector."""

from functools import lru_cache
from pathlib import Path
from threading import Lock

import cv2
import numpy as np
from numpy.typing import NDArray

MODEL_PATH = Path(__file__).resolve().parents[1] / "assets/crop/doccornernet_lean.onnx"
RGB_MEAN = np.float32([0.485, 0.456, 0.406])
RGB_STD = np.float32([0.229, 0.224, 0.225])
MODEL_LOCK = Lock()


@lru_cache(maxsize=1)
def load_detector() -> cv2.dnn.Net:
    return cv2.dnn.readNetFromONNX(str(MODEL_PATH))


def overlap(first: NDArray[np.float32], second: NDArray[np.float32]) -> float:
    area, _ = cv2.intersectConvexConvex(first, second)
    return area / (cv2.contourArea(first) + cv2.contourArea(second) - area)


def predict_page(photo: NDArray[np.uint8]) -> tuple[NDArray[np.float32] | None, int]:
    """Find a page supported by predictions in multiple quarter-turn views."""
    height, width = photo.shape[:2]
    frame = np.float32([width, height])
    short_edge = min(height, width)
    small = cv2.resize(photo, (224, 224), interpolation=cv2.INTER_AREA)
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB).astype(np.float32) / 255
    model_input = (rgb - RGB_MEAN) / RGB_STD
    candidates = []
    try:
        for turns in range(4):
            tensor = np.ascontiguousarray(np.rot90(model_input, turns))[None]
            view_size = frame[::-1] if turns % 2 else frame
            # OpenCV mutates the network's input and output buffers during inference.
            with MODEL_LOCK:
                net = load_detector()
                net.setInput(tensor)
                coordinates, logit = net.forward(("coords", "score_logit"))
                points = coordinates.reshape(4, 2) * view_size
                presence = logit.item()
            if not np.isfinite(presence) or presence < 2.2 or not np.isfinite(points).all():
                continue
            x, y = points.T
            points = (
                points, np.float32([width - 1 - y, x]).T, np.float32([width - 1 - x, height - 1 - y]).T,
                np.float32([y, height - 1 - x]).T,
            )[turns]
            sides = np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=1)
            if (
                cv2.isContourConvex(points) and 0.13 <= cv2.contourArea(points, oriented=True) / (height * width) <= 0.93
                and np.all(points >= 0.008 * short_edge) and np.all(points < frame - 0.008 * short_edge)
                and sides.min() >= 0.13 * short_edge and sides.max() <= 4.5 * sides.min()
            ):
                candidates.append(points)
    except cv2.error:
        return None, 0

    if not candidates:
        return None, 0
    groups = [[other for other in candidates if overlap(points, other) >= 0.83] for points in candidates]
    group = max(groups, key=len)
    if len(group) < 2:
        return None, 0
    reference = group[0]
    aligned = [
        min((np.roll(points, shift, axis=0) for shift in range(4)), key=lambda p: np.square(p - reference).sum())
        for points in group
    ]
    return np.median(aligned, axis=0).astype(np.float32), len(group)


def refine_page_border(
    gray: NDArray[np.uint8], points: NDArray[np.float32],
) -> tuple[NDArray[np.float32], list[float]]:
    """Snap predicted sides to coherent brightness transitions in the photo."""
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    short_edge = min(gray.shape)
    outward = max(7, round(0.064 * short_edge))
    inward = max(5, round(0.027 * short_edge))
    narrow = max(2, round(0.0035 * short_edge))
    wide = max(5, round(0.013 * short_edge))
    offsets = np.arange(-outward, inward + 1)
    slope_limit = max(3, round(0.022 * short_edge))
    slopes = np.arange(-slope_limit, slope_limit + 1, 2)
    positions = np.linspace(-0.8, 0.8, 25, dtype=np.float32)
    extent = outward + slope_limit + wide
    strip = np.arange(-extent, extent + 1, dtype=np.float32)
    indices = (
        offsets[None, :, None] + np.rint(slopes[:, None, None] * positions).astype(int) + extent
    )
    lines = []
    strengths = []
    for start, end in zip(points, np.roll(points, -1, axis=0), strict=True):
        side = end - start
        normal = np.float32([-side[1], side[0]]) / np.linalg.norm(side)
        centers = (start + end) / 2 + positions[:, None] * side / 2
        sample_points = centers[:, None, :] + strip[None, :, None] * normal
        values = cv2.remap(
            gray, sample_points[:, :, 0].copy(), sample_points[:, :, 1].copy(), cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        ).astype(np.float32)
        rows = np.arange(len(positions))
        close_step = values[rows, indices + narrow] - values[rows, indices - narrow]
        wide_step = values[rows, indices + wide] - values[rows, indices - wide]
        polarity = np.sign(np.median(wide_step, axis=2, keepdims=True))
        # Printed rules and notebook ruling change back to the paper tone a short distance away.
        # A true boundary still separates the two surfaces at both sampling distances.
        transition = np.maximum(0, np.minimum(close_step * polarity, wide_step * polarity))
        support = np.median(transition, axis=2) * (transition >= 3).mean(axis=2)
        rank = support - 0.07 * abs(offsets)[None, :] - 0.055 * abs(slopes)[:, None]
        slope_index, offset_index = np.unravel_index(rank.argmax(), rank.shape)
        strength = float(support[slope_index, offset_index])
        strengths.append(strength)
        if strength >= 5.5:
            offset, slope = offsets[offset_index], slopes[slope_index]
            start = start + normal * (offset - slope)
            end = end + normal * (offset + slope)
        lines.append(np.cross([*start, 1], [*end, 1]))

    intersections = np.float32([np.cross(a, b) for a, b in zip(np.roll(lines, 1, axis=0), lines, strict=True)])
    if np.any(abs(intersections[:, 2]) < 1):
        return points, [0.0] * 4
    refined = intersections[:, :2] / intersections[:, 2, None]
    if (
        np.any(refined < 2) or np.any(refined >= np.float32(gray.shape[::-1]) - 2)
        or not cv2.isContourConvex(refined) or overlap(points, refined) < 0.78
        or np.linalg.norm(points - refined, axis=1).max() > 0.090 * short_edge
    ):
        return points, [0.0] * 4
    return refined, strengths
