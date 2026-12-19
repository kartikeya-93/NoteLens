"""The OpenCV baseline for scanning a single notebook page."""

from dataclasses import dataclass

import cv2
import numpy as np
from numpy.typing import ArrayLike, NDArray


@dataclass(frozen=True)
class ScanResult:
    clean: NDArray[np.uint8]
    corners: NDArray[np.float32] | None


def scan_page(photo: NDArray[np.uint8], *, corners: ArrayLike | None = None) -> ScanResult:
    """Clean a BGR photo using supplied corners or automatic page detection."""
    if photo.dtype != np.uint8 or photo.ndim != 3 or photo.shape[2] != 3:
        raise ValueError("Expected an 8-bit BGR photo.")
    if min(photo.shape[:2]) < 32:
        raise ValueError("The photo must be at least 32 pixels wide and tall.")

    gray = cv2.cvtColor(photo, cv2.COLOR_BGR2GRAY)
    page_corners = detect_page(gray) if corners is None else validate_corners(corners, gray.shape)
    page = gray if page_corners is None else straighten(gray, page_corners)
    return ScanResult(clean=clean_page(page), corners=page_corners)


def validate_corners(corners: ArrayLike, shape: tuple[int, int]) -> NDArray[np.float32]:
    height, width = shape
    points = np.asarray(corners, dtype=np.float64)
    if points.shape != (4, 2) or not np.isfinite(points).all():
        raise ValueError("Supply four finite (x, y) corner coordinates.")
    if np.any(points < 0) or np.any(points > [width - 1, height - 1]):
        raise ValueError(f"All corners must be inside the {width} by {height} photo.")

    page = points.astype(np.float32)
    if not cv2.isContourConvex(page) or cv2.contourArea(page, oriented=True) <= 0:
        raise ValueError(
            "Corners must form a convex page in top-left, top-right, bottom-right, bottom-left order."
        )
    sides = np.roll(page, -1, axis=0) - page
    if np.min(np.linalg.norm(sides, axis=1)) < 1:
        raise ValueError("Each page edge must span at least one pixel.")
    return page


def detect_page(gray: NDArray[np.uint8]) -> NDArray[np.float32] | None:
    """Find the largest plausible four-sided page in original photo coordinates."""
    height, width = gray.shape
    scale = min(1.0, 1200 / max(gray.shape))
    preview = cv2.resize(
        gray, (max(1, round(width * scale)), max(1, round(height * scale))),
        interpolation=cv2.INTER_AREA,
    )
    preview_height, preview_width = preview.shape
    blurred = cv2.GaussianBlur(preview, (5, 5), 0)
    edges = cv2.Canny(blurred, 40, 120)
    edges = cv2.morphologyEx(
        edges, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    )
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    frame_area = preview_height * preview_width
    frame_size = np.array([preview_width, preview_height], dtype=np.float32)
    best_area = frame_area * 0.20
    best = None

    for contour in contours:
        if cv2.contourArea(contour) < frame_area * 0.15:
            continue
        perimeter = cv2.arcLength(contour, True)
        polygon = cv2.approxPolyDP(contour, 0.02 * perimeter, True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue

        area = cv2.contourArea(polygon, oriented=True)
        if abs(area) <= best_area:
            continue
        points = polygon.reshape(4, 2).astype(np.float32)
        # A contour against the image border may belong to a cropped page.
        if np.any(points < 2) or np.any(points >= frame_size - 2):
            continue
        sides = np.roll(points, -1, axis=0) - points
        if np.min(np.linalg.norm(sides, axis=1)) < min(preview.shape) * 0.12:
            continue

        if area < 0:
            points = points[::-1]
        # Keep the contour winding and start from the corner nearest the top left.
        best = np.roll(points, -int(np.argmin(points.sum(axis=1))), axis=0)
        best_area = abs(area)

    if best is None:
        return None
    return best * (np.array([width, height], dtype=np.float32) / frame_size)


def straighten(gray: NDArray[np.uint8], corners: NDArray[np.float32]) -> NDArray[np.uint8]:
    top_left, top_right, bottom_right, bottom_left = corners
    width = 1 + round(max(
        np.linalg.norm(top_right - top_left), np.linalg.norm(bottom_right - bottom_left)
    ))
    height = 1 + round(max(
        np.linalg.norm(bottom_left - top_left), np.linalg.norm(bottom_right - top_right)
    ))
    target = np.array(
        [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
        dtype=np.float32,
    )
    transform = cv2.getPerspectiveTransform(corners, target)
    return cv2.warpPerspective(
        gray, transform, (width, height), borderMode=cv2.BORDER_REPLICATE
    )


def clean_page(gray: NDArray[np.uint8]) -> NDArray[np.uint8]:
    # Closing fills narrow ink strokes so the background can be estimated separately.
    height, width = gray.shape
    scale = min(1.0, 800 / max(gray.shape))
    preview = cv2.resize(
        gray, (max(1, round(width * scale)), max(1, round(height * scale))),
        interpolation=cv2.INTER_AREA,
    )
    size = max(3, round(min(preview.shape) * 0.04) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    background = cv2.morphologyEx(preview, cv2.MORPH_CLOSE, kernel)
    background = cv2.GaussianBlur(background, (size, size), 0)
    background = cv2.resize(background, (width, height), interpolation=cv2.INTER_LINEAR)
    normalized = cv2.divide(gray, np.maximum(background, 1), scale=255)

    # Put near-white paper and faint ruling at white, then sharpen the remaining ink.
    contrast = np.clip((normalized.astype(np.float32) - 24) * (255 / 214), 0, 255)
    ink = contrast.astype(np.uint8)
    softened = cv2.GaussianBlur(ink, (3, 3), 0)
    return cv2.addWeighted(ink, 1.25, softened, -0.25, 0)
