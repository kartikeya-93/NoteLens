"""The OpenCV baseline for scanning a single notebook page."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np
from numpy.typing import ArrayLike, NDArray

from backend.app.pipeline.border_lines import find_gapped_outline
from backend.app.pipeline.page_model import overlap, predict_page, refine_page_border

LARGE_PAGE_FRACTION = 0.20
PageEstimator = Callable[[NDArray[np.uint8]], list[NDArray[np.float32]]]
ScanAppearance = Literal["clean", "color", "original"]


@dataclass(frozen=True)
class ScanResult:
    clean: NDArray[np.uint8]
    corners: NDArray[np.float32] | None
    suggested_corners: NDArray[np.float32] | None = None


def scan_page(
    photo: NDArray[np.uint8], *, corners: ArrayLike | None = None, estimate_page: PageEstimator | None = None,
    appearance: ScanAppearance = "clean",
) -> ScanResult:
    """Clean a BGR photo using supplied corners or automatic page detection."""
    if photo.dtype != np.uint8 or photo.ndim != 3 or photo.shape[2] != 3:
        raise ValueError("Expected an 8-bit BGR photo.")
    if min(photo.shape[:2]) < 32:
        raise ValueError("The photo must be at least 32 pixels wide and tall.")

    gray = cv2.cvtColor(photo, cv2.COLOR_BGR2GRAY)
    suggested_corners = None
    if corners is None:
        page_corners, suggested_corners = choose_page_crop(gray, bgr=photo, estimate_page=estimate_page)
    else:
        page_corners = validate_corners(corners, gray.shape)
    page = photo if page_corners is None else straighten(photo, page_corners)
    if appearance == "clean":
        page_gray = gray if page_corners is None else straighten(gray, page_corners)
        processed = clean_page(page_gray, color=page)
    elif appearance == "color":
        color = cv2.cvtColor(page, cv2.COLOR_BGR2YCrCb)
        luminance = color[:, :, 0]
        color[:, :, 0] = cv2.addWeighted(clean_page(luminance), 0.75, luminance, 0.25, 0)
        processed = cv2.cvtColor(color, cv2.COLOR_YCrCb2BGR)
    else:
        processed = page
    return ScanResult(clean=processed, corners=page_corners, suggested_corners=suggested_corners)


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


def detect_page(
    gray: NDArray[np.uint8], *, bgr: NDArray[np.uint8] | None = None
) -> NDArray[np.float32] | None:
    """Find the largest plausible four-sided page in original photo coordinates."""
    corners, _ = choose_page_crop(gray, bgr=bgr)
    return corners


def choose_page_crop(
    gray: NDArray[np.uint8], *, bgr: NDArray[np.uint8] | None = None, estimate_page: PageEstimator | None = None,
) -> tuple[NDArray[np.float32] | None, NDArray[np.float32] | None]:
    """Return an accepted crop or a candidate to review, in original photo coordinates."""
    height, width = gray.shape
    scale = min(1.0, 1200 / max(gray.shape))
    preview = cv2.resize(
        gray, (max(1, round(width * scale)), max(1, round(height * scale))),
        interpolation=cv2.INTER_AREA,
    )
    crop, suggestion = choose_classical_crop(preview, bgr, estimate_page)
    if bgr is not None:
        crop, suggestion = refine_automatic_crop(preview, bgr, crop, suggestion)
    original_scale = np.float32([width, height]) / np.float32(preview.shape[::-1])
    return (
        None if crop is None else crop * original_scale,
        None if suggestion is None else suggestion * original_scale,
    )


def choose_classical_crop(
    preview: NDArray[np.uint8], bgr: NDArray[np.uint8] | None, estimate_page: PageEstimator | None,
) -> tuple[NDArray[np.float32] | None, NDArray[np.float32] | None]:
    best = find_page_outline(preview)
    if best is None or cv2.contourArea(best) <= LARGE_PAGE_FRACTION * preview.size:
        # A faint outline around a larger page should take precedence over small details.
        best = next(
            (
                region for region in paper_regions(preview)
                if has_light_paper_edges(preview, region, required_edges=3)
            ),
            best,
        )
    if best is None:
        best = find_page_outline(preview, coarse=True)
    if best is None and bgr is not None:
        color_preview = cv2.resize(bgr, preview.shape[::-1], interpolation=cv2.INTER_AREA)
        best = detect_colored_paper(color_preview)
    if best is None:
        best = find_faint_outline(preview)
    if best is None:
        best = find_spiral_page(preview)
    safe_outline = best is not None and not crop_excludes_ink(preview, best)
    if safe_outline and has_light_paper_edges(preview, best):
        return (None, None) if paper_reaches_frame(preview, best) else (best, None)

    bound_page = find_page_by_binding(preview)
    if bound_page is not None and (not safe_outline or completes_outline(best, bound_page)):
        best = bound_page
        safe_outline = not crop_excludes_ink(preview, best)
    if not safe_outline and estimate_page is not None and bgr is not None:
        color = cv2.resize(bgr, preview.shape[::-1], interpolation=cv2.INTER_AREA)
        estimated, confirmed = choose_estimated_page(preview, estimate_page(color))
        if estimated is not None:
            best = estimated
            safe_outline = confirmed and not crop_excludes_ink(preview, best)
    if not safe_outline:
        recovered, confirmed = find_gapped_outline(preview)
        if recovered is not None:
            recovered = order_corners(recovered)
            excludes_ink = crop_excludes_ink(preview, recovered)
            safe_outline = confirmed and not excludes_ink
            if safe_outline or (best is None and not excludes_ink):
                best = recovered
    if best is None:
        return None, None
    if paper_reaches_frame(preview, best):
        return None, None
    return (best, None) if safe_outline else (None, best)


def refine_automatic_crop(
    preview: NDArray[np.uint8], bgr: NDArray[np.uint8],
    crop: NDArray[np.float32] | None, suggestion: NDArray[np.float32] | None,
) -> tuple[NDArray[np.float32] | None, NDArray[np.float32] | None]:
    """Use learned corners when they agree with the photographed page edges."""
    learned, matches = predict_page(bgr)
    if learned is None:
        return crop, suggestion

    scale = min(1.0, 1000 / max(preview.shape))
    shape = tuple(round(size * scale) for size in preview.shape[::-1])
    reduced = cv2.resize(preview, shape, interpolation=cv2.INTER_AREA)
    from_preview = np.float32(shape) / np.float32(preview.shape[::-1])
    candidate = order_corners(learned * (np.float32(shape) / np.float32(bgr.shape[1::-1])))
    candidate, strengths = refine_page_border(reduced, candidate)
    supported = sum(strength >= 6 for strength in strengths)
    strong = sum(strength >= 12 for strength in strengths)

    expands = False
    if crop is not None:
        previous = crop * from_preview
        shared, _ = cv2.intersectConvexConvex(previous, candidate)
        previous_area = cv2.contourArea(previous)
        adds_paper = shared >= 0.94 * previous_area and cv2.contourArea(candidate) >= 1.07 * previous_area
        if adds_paper:
            bound_page = find_page_by_binding(reduced)
            if bound_page is not None and overlap(previous, bound_page) >= 0.85:
                return crop, suggestion
        # A shadow or printed box can produce a convincing contour inside the actual page.
        expands = (
            adds_paper and matches >= 3 and strong >= 2 and cv2.contourArea(candidate) >= 1.28 * previous_area
        )
        if not expands:
            if not 0.73 <= overlap(previous, candidate) <= 0.975 or supported < 3 or strong < 2:
                return crop, suggestion
            _, previous_strengths = refine_page_border(reduced, previous)
            if sum(strengths) < 0.82 * sum(previous_strengths):
                return crop, suggestion

    if paper_reaches_frame(reduced, candidate):
        return crop, suggestion
    # Retain a narrow margin for writing close to a worn or curved paper edge.
    center = candidate.mean(axis=0)
    padded = np.clip(center + 1.023 * (candidate - center), 0, np.float32(shape) - 1)
    edge_margin = np.minimum(candidate, np.float32(shape) - 1 - candidate).min()
    if (
        matches >= 3 and edge_margin >= 0.024 * min(reduced.shape) and supported >= 3 and strong >= 2
        and min(strengths) >= 4 and not crop_excludes_ink(reduced, padded)
    ):
        return padded / from_preview, None
    if (crop is None or expands) and supports_roomier_crop(reduced, candidate, strengths, matches, edge_margin):
        # Weak sides can leave the detected outline a little inside the paper.
        roomy_crop = np.clip(center + 1.062 * (candidate - center), 0, np.float32(shape) - 1)
        if not crop_excludes_ink(reduced, roomy_crop):
            return roomy_crop / from_preview, None
    if expands or (crop is None and suggestion is None and (matches >= 3 or supported >= 2)):
        return None, padded / from_preview
    return crop, suggestion


def supports_roomier_crop(
    preview: NDArray[np.uint8], points: NDArray[np.float32], strengths: list[float],
    matches: int, edge_margin: float,
) -> bool:
    """Accept a complete page with strong borders or unanimous corners and a faint edge."""
    short_edge = min(preview.shape)
    sides = np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=1)
    spans = (sides[:2] + sides[2:]) / 2
    if edge_margin < 0.04 * short_edge or spans.min() < 0.48 * spans.max():
        # A skinny rectangle or a corner near the frame can be just part of the page.
        return False
    near = paper_edge_contrasts(preview, points, max(3, round(0.008 * short_edge)))
    far = paper_edge_contrasts(preview, points, max(6, round(0.020 * short_edge)))
    if len(near) != 4 or len(far) != 4:
        return False
    transitions = [min(a, b) for a, b in zip(near, far, strict=True)]
    if min(transitions) >= 12 and min(strengths) >= 14:
        # All four sides have a sustained light-to-dark step into the background.
        return True
    page_fraction = cv2.contourArea(points) / preview.size
    reliable_sides = sum(
        strength >= 12 and transition >= 10
        for strength, transition in zip(strengths, transitions, strict=True)
    )
    return (
        matches == 4 and edge_margin >= 0.065 * short_edge and 0.23 <= page_fraction <= 0.80
        and reliable_sides >= 2
    )


def choose_estimated_page(
    preview: NDArray[np.uint8], estimates: list[NDArray[np.float32]],
) -> tuple[NDArray[np.float32] | None, bool]:
    """Confirm the same page in two views and check that its edges exist in the photo."""
    frame = np.float32(preview.shape[::-1])
    short_edge = min(preview.shape)
    candidates = []
    for raw in estimates:
        if raw.shape != (4, 2) or not np.isfinite(raw).all() or np.any(raw < 2) or np.any(raw >= frame - 2):
            continue
        points = order_corners(raw)
        area = cv2.contourArea(points)
        if not cv2.isContourConvex(points) or area < 0.16 * preview.size:
            continue
        contrasts = paper_edge_contrasts(preview, points, max(6, round(short_edge * 0.02)))
        edges = sum(contrast >= 12 for contrast in contrasts)
        if edges:
            candidates.append((points, area, edges))
    if not candidates:
        return None, False

    ranked = []
    for points, area, edges in candidates:
        matching = 0
        supported = 0
        for other, other_area, other_edges in candidates:
            shared, _ = cv2.intersectConvexConvex(points, other)
            if shared >= 0.88 * (area + other_area - shared):
                matching += 1
                supported += other_edges >= 3
        ranked.append((matching, edges, area, supported, points))
    matches, _, _, supported, points = max(ranked, key=lambda entry: entry[:3])
    # Competing page rectangles in a spread should be reviewed by the reader.
    return points, matches == len(candidates) and supported >= 2


def completes_outline(outline: NDArray[np.float32], bound_page: NDArray[np.float32]) -> bool:
    """A binding can confirm the missing portion of an otherwise plausible outline."""
    area = cv2.contourArea(outline)
    shared, _ = cv2.intersectConvexConvex(outline, bound_page)
    return shared >= 0.85 * area and cv2.contourArea(bound_page) >= 1.12 * area


def crop_excludes_ink(preview: NDArray[np.uint8], points: NDArray[np.float32]) -> bool:
    """Reject a crop that would remove a substantial amount of writing on light paper."""
    short_edge = min(preview.shape)
    inside = np.zeros_like(preview)
    cv2.fillConvexPoly(inside, np.rint(points).astype(np.int32), 255)
    kernel_size = max(3, round(short_edge * 0.026) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
    background = cv2.morphologyEx(preview, cv2.MORPH_CLOSE, kernel)
    typical_paper = np.percentile(background[inside != 0], 60)
    ink = (cv2.subtract(background, preview) >= 28) & (background >= max(95, 0.62 * typical_paper))
    # Ignore the actual crop line. A shadow or binding along it can resemble ink.
    outside = cv2.dilate(inside, kernel) == 0
    padded_inside = cv2.erode(inside, kernel) != 0
    _, _, stats, centers = cv2.connectedComponentsWithStats(ink.astype(np.uint8))
    _, _, widths, heights, areas = stats[1:].T
    textlike = (
        (areas >= max(4, short_edge * short_edge * 0.000008))
        & (np.minimum(widths, heights) >= 2)
        & (np.maximum(widths, heights) <= short_edge * 0.06)
        & (np.maximum(widths, heights) <= 5 * np.minimum(widths, heights))
    )
    x, y = centers[1:][textlike].astype(int).T
    kept = padded_inside[y, x]
    removed = outside[y, x]
    minimum_strokes = max(20, 0.32 * np.count_nonzero(kept))
    if np.count_nonzero(removed) < minimum_strokes:
        return False

    # Compare stroke sizes and favor smooth paper over textures such as wood or cloth.
    stroke_areas = areas[textlike]
    minimum_area = max(8, 0.55 * np.median(stroke_areas[kept])) if np.any(kept) else 8
    backdrop = background.astype(np.float32)
    window = max(5, round(short_edge * 0.035) | 1)
    average = cv2.blur(backdrop, (window, window))
    variance = cv2.blur(backdrop ** 2, (window, window)) - average ** 2
    removed &= (stroke_areas >= minimum_area) & (variance[y, x] < 8 ** 2)
    return np.count_nonzero(removed) >= minimum_strokes and has_ink_rows(x[removed], y[removed], short_edge)


def has_ink_rows(x: NDArray[np.int_], y: NDArray[np.int_], short_edge: int) -> bool:
    """Look for several separated lines of ink, allowing a sideways photo."""
    row_tolerance = max(2, round(short_edge * 0.009))
    for line_axis, row_axis in ((x, y), (y, x)):
        candidates = []
        for center in np.unique(row_axis):
            row = np.abs(row_axis - center) <= row_tolerance
            count = np.count_nonzero(row)
            if count >= 5 and np.ptp(line_axis[row]) >= 0.15 * short_edge:
                candidates.append((count, center))
        accepted = []
        for _, center in sorted(candidates, reverse=True):
            if all(abs(center - other) > 2 * row_tolerance for other in accepted):
                accepted.append(center)
                if len(accepted) == 3:
                    return True
    return False


def find_page_outline(
    preview: NDArray[np.uint8], *, coarse: bool = False
) -> NDArray[np.float32] | None:
    """Find a closed outline, optionally smoothing notebook ruling and binding gaps."""
    preview_height, preview_width = preview.shape
    short_edge = min(preview.shape)
    if coarse:
        blur_size = max(5, round(short_edge * 0.016) | 1)
        close_size = max(5, round(short_edge * 0.022) | 1)
        low_threshold, high_threshold = 15, 45
        approximation = 0.035
    else:
        blur_size = close_size = 5
        low_threshold, high_threshold = 40, 120
        approximation = 0.02
    blurred = cv2.GaussianBlur(preview, (blur_size, blur_size), 0)
    edges = cv2.Canny(blurred, low_threshold, high_threshold)
    edges = cv2.morphologyEx(
        edges, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (close_size, close_size))
    )
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    frame_size = np.array([preview_width, preview_height], dtype=np.float32)
    small_page_limit = preview.size * LARGE_PAGE_FRACTION
    minimum_area = small_page_limit if coarse else preview.size * 0.08
    best_area = minimum_area
    best = None

    for contour in contours:
        contour_area = cv2.contourArea(contour)
        if contour_area < minimum_area:
            continue
        perimeter = cv2.arcLength(contour, True)
        polygon = cv2.approxPolyDP(contour, approximation * perimeter, True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue

        area = cv2.contourArea(polygon)
        if area <= best_area:
            continue
        points = polygon.reshape(4, 2).astype(np.float32)
        # A contour against the image border may belong to a cropped page.
        if np.any(points < 2) or np.any(points >= frame_size - 2):
            continue
        sides = np.roll(points, -1, axis=0) - points
        if np.min(np.linalg.norm(sides, axis=1)) < short_edge * 0.12:
            continue

        points = order_corners(points)
        if coarse:
            if not 0.9 <= contour_area / area <= 1.1:
                continue
            if np.any(contour < 2) or np.any(contour >= frame_size - 2):
                continue

        # Printed boxes can be large and rectangular. A paper outline should also
        # separate a light interior from the background along most of its sides.
        required_edges = 4 if area <= small_page_limit else 3
        if not has_light_paper_edges(preview, points, required_edges=required_edges):
            continue
        best = points
        best_area = area
    return best


def has_light_paper_edges(
    preview: NDArray[np.uint8], points: NDArray[np.float32], *, required_edges: int = 4
) -> bool:
    # Look beyond printed rules for the background while staying near the paper margin inside.
    outside_distance = max(6, round(min(preview.shape) * 0.02))
    contrasts = paper_edge_contrasts(preview, points, outside_distance)
    return sum(contrast >= 12 for contrast in contrasts) >= required_edges


def paper_reaches_frame(preview: NDArray[np.uint8], points: NDArray[np.float32]) -> bool:
    """Reject a printed border when the same paper continues to the image edge."""
    if cv2.contourArea(points) < 0.45 * preview.size:
        return False
    width, height = preview.shape[::-1]
    short_edge = min(width, height)
    limit = 0.065 * short_edge
    for start, end in zip(points, np.roll(points, -1, axis=0), strict=True):
        side = end - start
        axis = int(np.argmin(np.abs(side)))
        frame_edge = (width, height)[axis] - 1
        samples = start + np.linspace(0.20, 0.80, 9)[:, None] * side
        edge = 0 if samples[:, axis].mean() < frame_edge / 2 else frame_edge
        if np.max(np.abs(samples[:, axis] - edge)) > limit:
            continue
        normal = np.array([-side[1], side[0]]) / np.linalg.norm(side)
        distance = max(4, round(0.005 * short_edge))
        near_inside = np.clip(np.rint(samples + normal * distance).astype(int), [0, 0], [width - 1, height - 1])
        near_outside = np.clip(np.rint(samples - normal * distance).astype(int), [0, 0], [width - 1, height - 1])
        near_paper = preview[near_inside[:, 1], near_inside[:, 0]].astype(np.int16)
        near_background = preview[near_outside[:, 1], near_outside[:, 0]].astype(np.int16)
        inside = np.rint(samples + normal * (0.014 * short_edge)).astype(int)
        inside = np.clip(inside, [0, 0], [width - 1, height - 1])
        outside = np.clip(np.rint(samples).astype(int), [0, 0], [width - 1, height - 1])
        outside[:, axis] = 2 if edge == 0 else edge - 2
        exterior = preview[outside[:, 1], outside[:, 0]].astype(np.int16)
        interior = preview[inside[:, 1], inside[:, 0]].astype(np.int16)
        # A real paper edge can have a small local step into the background.
        # A narrow printed mark differs from both the paper and the frame edge.
        actual_edge = (np.abs(near_paper - near_background) > 13) & (np.abs(near_background - exterior) <= 18)
        if np.count_nonzero(actual_edge) >= 5:
            continue
        if np.count_nonzero((interior >= 125) & (np.abs(exterior - interior) <= 23)) >= 7:
            return True
    return False


def find_spiral_page(preview: NDArray[np.uint8]) -> NDArray[np.float32] | None:
    """Find a complete page separated from its facing page by a near-straight binding."""
    short_edge = min(preview.shape)
    outside_distance = max(6, round(short_edge * 0.02))
    for slope in (0, -0.125, 0.125):
        for gap_fraction in (0.028, 0.039, 0.024):
            length = max(5, round(short_edge * gap_fraction) | 1)
            half_drift = round(slope * (length - 1) / 2)
            midpoint = abs(half_drift)
            kernel = np.zeros((length, 2 * midpoint + 1), dtype=np.uint8)
            cv2.line(kernel, (midpoint - half_drift, 0), (midpoint + half_drift, length - 1), 1)
            candidates = []
            for across_axis, direction in enumerate((kernel, kernel.T)):
                # Connect the dark loops so the outline closes along the binding.
                joined = cv2.morphologyEx(preview, cv2.MORPH_OPEN, direction)
                points = spiral_page_candidate(preview, joined, across_axis, outside_distance)
                if points is not None:
                    candidates.append(points)

            if candidates:
                # Multiple possible bindings make a single-page crop ambiguous.
                return candidates[0] if len(candidates) == 1 else None
    return None


def spiral_page_candidate(
    preview: NDArray[np.uint8], joined: NDArray[np.uint8], across_axis: int, outside_distance: int
) -> NDArray[np.float32] | None:
    points = find_page_outline(joined)
    if points is None or cv2.contourArea(points) <= LARGE_PAGE_FRACTION * preview.size:
        return None

    contrasts = np.array(paper_edge_contrasts(preview, points, outside_distance))
    joined_contrasts = np.array(paper_edge_contrasts(joined, points, outside_distance))
    if contrasts.size != 4 or joined_contrasts.size != 4:
        return None
    gains = joined_contrasts - contrasts
    bindings = np.flatnonzero((gains >= 35) & (joined_contrasts >= 12))
    if bindings.size != 1:
        return None

    edge = int(bindings[0])
    start, end = points[edge], points[(edge + 1) % 4]
    delta = np.abs(end - start)
    if delta[across_axis] > 0.2 * delta[1 - across_axis] or np.any(np.delete(contrasts, edge) < 12):
        return None

    # The facing paper should be visible beyond the dark binding.
    distant = paper_edge_contrast(preview, start, end, 4 * outside_distance)
    return points if distant is not None and abs(distant) <= 30 else None


def find_page_by_binding(preview: NDArray[np.uint8]) -> NDArray[np.float32] | None:
    """Trace a complete sheet on either side of a confirmed spiral."""
    candidates = []
    for transpose in (False, True):
        frame = np.ascontiguousarray(preview.T) if transpose else preview
        for binding in spiral_bindings(frame):
            pages = []
            for direction in (-1, 1):
                across = direction * (np.arange(frame.shape[1]) - binding[:, None])
                points = trace_bound_sheet(frame, across)
                if points is not None:
                    pages.append(points)
            if len(pages) == 1:
                points = pages[0]
                candidates.append(order_corners(points[:, ::-1]) if transpose else points)
    return candidates[0] if len(candidates) == 1 else None


def spiral_bindings(preview: NDArray[np.uint8]) -> Iterator[NDArray[np.float64]]:
    height, width = preview.shape
    short_edge = min(preview.shape)
    probe = max(6, round(0.065 * short_edge))
    smooth = cv2.GaussianBlur(preview, (7, 7), 0)
    facing = np.zeros_like(preview)
    facing[:, probe:-probe] = np.minimum(smooth[:, 2 * probe:], smooth[:, :-2 * probe])
    dark = (facing > 116) & (preview < np.minimum(90, 0.58 * facing))
    kernel_size = (max(3, round(0.011 * short_edge) | 1), max(5, round(0.033 * short_edge) | 1))
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, kernel_size)
    joined = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_CLOSE, kernel)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(joined)
    for index, (_, top, band_width, length, area) in enumerate(stats[1:], 1):
        if length < 0.38 * height or band_width > 0.40 * length or area < 0.014 * short_edge * length:
            continue
        y, x = np.nonzero(labels == index)
        vx, vy, center_x, center_y = cv2.fitLine(np.column_stack((x, y)), cv2.DIST_HUBER, 0, 0.01, 0.01).ravel()
        if abs(vx) > 0.34 * abs(vy):
            continue
        axis = center_x + (vx / vy) * (np.arange(height) - center_y)
        if np.percentile(np.abs(x - axis[y]), 90) > 0.036 * short_edge:
            continue
        if has_spiral_loops(dark, axis, int(top), int(top + length)):
            yield axis


def has_spiral_loops(
    dark: NDArray[np.bool_], axis: NDArray[np.float64], top: int, bottom: int,
) -> bool:
    """Check for repeated dark loops along the binding rather than a solid stripe."""
    short_edge = min(dark.shape)
    radius = max(2, round(0.03 * short_edge))
    across = np.arange(-radius, radius + 1)
    slope = (axis[-1] - axis[0]) / (len(axis) - 1)
    columns = np.rint(axis[top:bottom, None] + across).astype(int)
    rows = np.rint(np.arange(top, bottom)[:, None] - slope * across).astype(int)
    np.clip(columns, 0, dark.shape[1] - 1, out=columns)
    np.clip(rows, 0, dark.shape[0] - 1, out=rows)
    profile = dark[rows, columns].sum(axis=1).astype(np.float32)
    window = max(9, round(0.07 * short_edge) | 1)
    profile -= cv2.GaussianBlur(profile[:, None], (1, window), 0).ravel()
    energy = float(np.dot(profile, profile))
    if energy < 2 * profile.size:
        return False
    first = max(3, round(0.008 * short_edge))
    last = max(first + 1, round(0.035 * short_edge))
    correlation = np.correlate(profile, profile, mode="full")[len(profile) - 1:]
    return bool(np.max(correlation[first:last]) > 0.34 * energy)


def trace_bound_sheet(
    preview: NDArray[np.uint8], across: NDArray[np.float64],
) -> NDArray[np.float32] | None:
    """Separate the sides of the spiral and verify the three real outer edges."""
    short_edge = min(preview.shape)
    inset = max(3, round(0.018 * short_edge))
    outside_distance = max(6, round(0.02 * short_edge))
    for offset in (0, inset, -inset):
        separated = np.where(across >= offset, preview, 0)
        outlines = list(paper_regions(separated))
        for coarse in (False, True):
            points = find_page_outline(separated, coarse=coarse)
            if points is not None:
                outlines.append(points)
        for points in outlines:
            x, y = np.rint(points).astype(int).T
            near_binding = np.abs(across[y, x]) <= 0.055 * short_edge
            binding_edges = near_binding & np.roll(near_binding, -1)
            if np.count_nonzero(binding_edges) != 1:
                continue
            contrasts = paper_edge_contrasts(preview, points, outside_distance)
            if len(contrasts) == 4 and np.all(np.array(contrasts)[~binding_edges] >= 12):
                return points
    return None


def paper_edge_contrasts(
    preview: NDArray[np.uint8], points: NDArray[np.float32], outside_distance: int
) -> list[float]:
    contrasts = []
    for start, end in zip(points, np.roll(points, -1, axis=0)):
        contrast = paper_edge_contrast(preview, start, end, outside_distance)
        if contrast is not None:
            contrasts.append(contrast)
    return contrasts


def paper_edge_contrast(
    preview: NDArray[np.uint8], start: NDArray[np.float32], end: NDArray[np.float32], outside_distance: int
) -> float | None:
    """Measure how much lighter the paper margin is than the neighboring background."""
    frame_size = np.array(preview.shape[::-1])
    inside_distance = max(3, round(min(preview.shape) * 0.008))
    positions = np.linspace(0.2, 0.8, 9)[:, None]
    side = end - start
    # Clockwise corners put the page on the right of each directed edge.
    inward = np.array([-side[1], side[0]]) / np.linalg.norm(side)
    samples = start + positions * side
    inside = np.rint(samples + inside_distance * inward).astype(int)
    outside = np.rint(samples - outside_distance * inward).astype(int)
    if np.any(inside < 0) or np.any(inside >= frame_size):
        return None
    if np.any(outside < 0) or np.any(outside >= frame_size):
        return None
    interior = preview[inside[:, 1], inside[:, 0]].astype(np.int16)
    exterior = preview[outside[:, 1], outside[:, 0]].astype(np.int16)
    return float(np.median(interior - exterior))


def order_corners(points: NDArray[np.float32]) -> NDArray[np.float32]:
    """Use clockwise winding and start at the corner nearest the top left."""
    if cv2.contourArea(points, oriented=True) < 0:
        points = points[::-1]
    return np.roll(points, -int(np.argmin(points.sum(axis=1))), axis=0)


def paper_regions(preview: NDArray[np.uint8]) -> Iterator[NDArray[np.float32]]:
    """Yield connected paper regions in descending size when outlines are incomplete."""
    height, width = preview.shape
    short_edge = min(preview.shape)
    frame_size = np.array([width, height], dtype=np.float32)
    blurred = cv2.GaussianBlur(preview, (9, 9), 0)
    threshold, _ = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    # Raise the cutoff to avoid joining the paper to a mid-tone surface.
    bright_tone = np.percentile(blurred, 90)
    margin = np.clip((bright_tone - threshold) / 2, 0, 18)
    _, paper = cv2.threshold(blurred, threshold + margin, 255, cv2.THRESH_BINARY)
    for operation, fraction in ((cv2.MORPH_CLOSE, 0.015), (cv2.MORPH_OPEN, 0.009)):
        size = max(3, round(short_edge * fraction) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
        paper = cv2.morphologyEx(paper, operation, kernel)
    contours, _ = cv2.findContours(paper, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)

    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        area = cv2.contourArea(contour)
        if area < LARGE_PAGE_FRACTION * preview.size:
            break

        # A long run against an image edge suggests the page extends out of frame.
        x, y = contour.reshape(-1, 2).T
        border_runs = (
            np.count_nonzero(x == 0) / height,
            np.count_nonzero(x == width - 1) / height,
            np.count_nonzero(y == 0) / width,
            np.count_nonzero(y == height - 1) / width,
        )
        if max(border_runs) > 0.20:
            continue

        polygon = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue
        if not 0.88 <= area / cv2.contourArea(polygon) <= 1.12:
            continue

        points = order_corners(polygon.reshape(4, 2).astype(np.float32))
        near_border = np.any((points < 2) | (points >= frame_size - 2), axis=1)
        sides = np.roll(points, -1, axis=0) - points
        if np.count_nonzero(near_border) > 1:
            continue
        if np.min(np.linalg.norm(sides, axis=1)) < 0.12 * short_edge:
            continue

        # Leave room for handwriting beside the rounded corners of the paper.
        center = points.mean(axis=0)
        yield np.clip(center + 1.02 * (points - center), 0, frame_size - 1)


def detect_colored_paper(preview: NDArray[np.uint8]) -> NDArray[np.float32] | None:
    """Use chromatic contrast to find a single sheet with faint grayscale edges."""
    _, green_red, blue_yellow = cv2.split(cv2.cvtColor(preview, cv2.COLOR_BGR2LAB))
    regions: list[tuple[NDArray[np.float32], float, bool]] = []
    for channel in (green_red, blue_yellow):
        if np.ptp(channel) < 12:
            continue
        for contrast in (channel, cv2.bitwise_not(channel)):
            for points in paper_regions(contrast):
                regions.append((points, cv2.contourArea(points), has_light_paper_edges(contrast, points)))

    if not regions:
        return None

    largest, largest_area, _ = max(regions, key=lambda region: region[1])
    for points, _, _ in regions:
        overlap, _ = cv2.intersectConvexConvex(largest, points)
        if overlap < 0.8 * largest_area:
            # Distinct colored sheets may both be meaningful, so keep the full photo.
            return None

    confirmed = [(points, area) for points, area, consistent_edges in regions if consistent_edges]
    return max(confirmed, key=lambda region: region[1])[0] if confirmed else None


def find_faint_outline(preview: NDArray[np.uint8]) -> NDArray[np.float32] | None:
    """Join faint edge segments for a large page photographed nearly straight on."""
    frame_size = np.array(preview.shape[::-1])
    short_edge = min(preview.shape)
    blur_size = max(5, round(short_edge * 0.016) | 1)
    blurred = cv2.GaussianBlur(preview, (blur_size, blur_size), 0)
    segments = cv2.HoughLinesP(
        cv2.Canny(blurred, 6, 20), 1, np.pi / 360,
        threshold=max(20, round(short_edge * 0.083)),
        minLineLength=round(short_edge * 0.25), maxLineGap=round(short_edge * 0.036),
    )
    if segments is None:
        return None

    # Use one long, nearly straight segment near each of the four frame edges.
    sides: dict[int, tuple[float, NDArray[np.float64]]] = {}
    for segment in segments[:, 0, :]:
        start, end = segment.reshape(2, 2)
        span = np.abs(end - start)
        normal_axis = int(np.argmin(span))
        tangent_axis = 1 - normal_axis
        if span[normal_axis] * 8 > span[tangent_axis] or span[tangent_axis] < 0.35 * frame_size[tangent_axis]:
            continue
        position = (start[normal_axis] + end[normal_axis]) / (2 * frame_size[normal_axis])
        if not (0.02 <= position <= 0.18 or 0.82 <= position <= 0.98):
            continue
        side = normal_axis if position < 0.5 else normal_axis + 2
        length = float(np.linalg.norm(span))
        if side not in sides or length > sides[side][0]:
            sides[side] = (length, np.cross(np.append(start, 1.0), np.append(end, 1.0)))
    if len(sides) != 4:
        return None

    corners = []
    for side in range(4):
        point = np.cross(sides[side][1], sides[(side + 1) % 4][1])
        if point[2] == 0:
            return None
        corners.append(point[:2] / point[2])
    points = np.array(corners, dtype=np.float32)
    if (
        not cv2.isContourConvex(points) or cv2.contourArea(points, oriented=True) < 0.54 * preview.size
        or np.any(points < 3) or np.any(points >= frame_size - 3)
    ):
        return None

    # Verify the brightness transition on every side before using extrapolated corners.
    contrasts = paper_edge_contrasts(preview, points, max(3, round(short_edge * 0.008)))
    if len(contrasts) != 4 or min(contrasts) < 5 or max(contrasts) < 16:
        return None
    return points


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


def clean_page(gray: NDArray[np.uint8], *, color: NDArray[np.uint8] | None = None) -> NDArray[np.uint8]:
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
    if color is not None:
        normalized = strengthen_colored_ink(normalized, color, preview.shape[::-1], kernel, size)

    # Put near-white paper and faint ruling at white, then sharpen the remaining ink.
    contrast = np.clip((normalized.astype(np.float32) - 24) * (255 / 214), 0, 255)
    ink = contrast.astype(np.uint8)
    softened = cv2.GaussianBlur(ink, (3, 3), 0)
    return cv2.addWeighted(ink, 1.25, softened, -0.25, 0)


def strengthen_colored_ink(
    normalized: NDArray[np.uint8], color: NDArray[np.uint8], preview_size: tuple[int, int],
    kernel: NDArray[np.uint8], size: int,
) -> NDArray[np.uint8]:
    """Retain pen strokes that are faint in luminance but dark in a color channel."""
    preview = cv2.resize(color, preview_size, interpolation=cv2.INTER_AREA)
    paper = cv2.morphologyEx(preview, cv2.MORPH_CLOSE, kernel)
    paper = cv2.GaussianBlur(paper, (size, size), 0)
    darkest = np.full_like(normalized, 255)
    for channel, estimate in zip(cv2.split(color), cv2.split(paper), strict=True):
        background = cv2.resize(estimate, normalized.shape[::-1], interpolation=cv2.INTER_LINEAR)
        ratio = cv2.divide(channel, np.maximum(background, 1), scale=255)
        cv2.min(darkest, ratio, dst=darkest)
    extra_ink = cv2.subtract(cv2.subtract(normalized, darkest), 4)
    return cv2.subtract(normalized, cv2.convertScaleAbs(extra_ink, alpha=1.25))
