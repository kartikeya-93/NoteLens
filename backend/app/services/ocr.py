"""Run local OCR engines for the app and evaluator."""

from collections import Counter
import csv
from io import StringIO
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from threading import Lock
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from numpy.typing import NDArray

from backend.app.pipeline.images import load_photo


ENGINE_LABELS = {"vision": "Apple Vision (accurate, en-US)", "tesseract": "Tesseract (eng, PSM 3)"}


def orient_text_fragments(fragments: list[dict]) -> list[dict]:
    """Express line boxes in the dominant reading orientation when the votes agree."""
    votes: Counter[int] = Counter()
    for fragment in fragments:
        rotation = fragment.get("readingRotation")
        if rotation is not None:
            votes[rotation] += min(30, sum(character.isalnum() for character in fragment["text"]))
    if not votes:
        return fragments
    rotation, weight = votes.most_common(1)[0]
    if rotation == 0 or weight < 12 or weight < 0.75 * votes.total():
        return fragments

    upright = []
    for fragment in fragments:
        height, width = fragment["height"], fragment["width"]
        center_x, center_y = fragment["x"] + width / 2, fragment["y"]
        if rotation == 180:
            x, y = 1 - center_x, 1 - center_y
        elif rotation == 90:
            x, y = center_y, 1 - center_x
            height, width = width, height
        else:
            x, y = 1 - center_y, center_x
            height, width = width, height
        upright.append({**fragment, "x": x - width / 2, "y": y, "height": height, "width": width})
    return upright


def reading_order(fragments: list[dict]) -> str:
    lines = []
    for fragment in sorted(fragments, key=lambda item: -item["y"]):
        for line in reversed(lines[-2:]):
            center = median(item["y"] for item in line)
            height = median(item["height"] for item in line)
            if abs(fragment["y"] - center) > 0.65 * max(height, fragment["height"]):
                continue
            # Words in separate rows can share a horizontal span, even when their boxes touch vertically.
            if any(
                horizontal_overlap(fragment, item) > 0.2 * min(fragment["width"], item["width"])
                for item in line
            ):
                continue
            line.append(fragment)
            break
        else:
            lines.append([fragment])

    return "\n".join(
        " ".join(item["text"] for item in sorted(line, key=lambda item: item["x"]))
        for line in lines
    )


def horizontal_overlap(first: dict, second: dict) -> float:
    return min(first["x"] + first["width"], second["x"] + second["width"]) - max(first["x"], second["x"])


def column_band(fragments: list[dict], page_width: float) -> tuple[float, float] | None:
    """Find the vertical extent of a block with several aligned text lines."""
    body = [
        item for item in fragments if item["width"] >= 0.12 * page_width
        and sum(character.isalnum() for character in item["text"]) >= 7
    ]
    if len(body) < 5:
        return None
    starts = sorted(item["x"] for item in body)
    if not any(starts[i + 2] - starts[i] <= 0.05 * page_width for i in range(len(starts) - 2)):
        return None
    centers = [item["y"] for item in body]
    return min(centers), max(centers)


def layout_reading_order(fragments: list[dict]) -> str:
    """Read two aligned, overlapping columns separately when a gutter is clear."""
    if len(fragments) < 10:
        return reading_order(fragments)
    left_edge = min(item["x"] for item in fragments)
    page_width = max(item["x"] + item["width"] for item in fragments) - left_edge
    # Wide titles and footers may span the gutter. Check their positions before accepting it.
    intervals = sorted(
        (item["x"], item["x"] + item["width"]) for item in fragments
        if item["width"] < 0.65 * page_width
    )
    if not intervals:
        return reading_order(fragments)
    gaps = []
    right_edge = intervals[0][1]
    for start, end in intervals[1:]:
        gap = start - right_edge
        midpoint = right_edge + gap / 2
        if (
            gap >= 0.018 * page_width
            and left_edge + 0.32 * page_width <= midpoint <= left_edge + 0.68 * page_width
        ):
            gaps.append((gap, midpoint))
        right_edge = max(right_edge, end)

    for _, midpoint in sorted(gaps, reverse=True):
        left = [item for item in fragments if item["x"] + item["width"] <= midpoint]
        right = [item for item in fragments if item["x"] >= midpoint]
        left_band, right_band = column_band(left, page_width), column_band(right, page_width)
        if left_band is None or right_band is None:
            continue
        left_low, left_high = left_band
        right_low, right_high = right_band
        overlap = min(left_high, right_high) - max(left_low, right_low)
        shorter_band = min(left_high - left_low, right_high - right_low)
        if overlap < max(0.18, 0.55 * shorter_band):
            continue

        spanning = [item for item in fragments if item["x"] < midpoint < item["x"] + item["width"]]
        top = max(item["y"] for item in left + right)
        bottom = min(item["y"] for item in left + right)
        if any(bottom <= item["y"] <= top for item in spanning):
            continue
        heading = [item for item in spanning if item["y"] > top]
        footer = [item for item in spanning if item["y"] < bottom]
        return "\n".join(reading_order(group) for group in (heading, left, right, footer) if group)

    return reading_order(fragments)


def text_support(fragments: list[dict]) -> float:
    return sum(
        fragment["confidence"] ** 2 * sum(character.isalnum() for character in fragment["text"])
        for fragment in fragments
    )


def prefer_reading(cleaned: list[dict], original: list[dict], *, cropped: bool) -> list[dict]:
    """Prefer intact ink when the original covers nearly as much confident text."""
    original_support = text_support(original)
    minimum_ratio = 0.90 if cropped else 0.95
    if original_support > 0 and original_support >= minimum_ratio * text_support(cleaned):
        return original
    return cleaned


class VisionOCR:
    def __init__(self, work: Path):
        self.binary = work / "vision_ocr"
        self.compile_lock = Lock()

    def recognize(self, *images: Path) -> list[str]:
        return [layout_reading_order(orient_text_fragments(fragments)) for fragments in self.recognize_fragments(*images)]

    def recognize_handwriting(self, cleaned: Path, original: Path, *, cropped: bool) -> str:
        try:
            cleaned_fragments, original_fragments = self.recognize_fragments(cleaned, original)
        except subprocess.CalledProcessError:
            text, = self.recognize(cleaned)
            return text
        selected = prefer_reading(cleaned_fragments, original_fragments, cropped=cropped)
        return layout_reading_order(orient_text_fragments(selected))

    def recognize_fragments(self, *images: Path) -> list[list[dict]]:
        return self.run_vision(*images, timeout=60 * len(images))

    def estimate_page_corners(self, preview: NDArray[np.uint8]) -> list[NDArray[np.float32]]:
        """Find document outlines that fit inside the photo or an overlapping view."""
        height, width = preview.shape[:2]
        views = (
            (0, 0, width, height),
            (0, round(0.08 * height), width, height),
            (0, 0, round(0.90 * width), height),
            (round(0.10 * width), 0, width, height),
        )
        try:
            with TemporaryDirectory(prefix="notelens-detect-") as folder:
                photos = []
                for index, (x0, y0, x1, y1) in enumerate(views):
                    path = Path(folder) / f"view-{index}.png"
                    if not cv2.imwrite(str(path), preview[y0:y1, x0:x1]):
                        return []
                    photos.append(path)
                results = self.run_vision("--document-corners", *photos, timeout=15)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, cv2.error):
            return []

        candidates = []
        for estimate, (x0, y0, x1, y1) in zip(results, views):
            if estimate is None:
                continue
            points = np.asarray(estimate, dtype=np.float32)
            # A view may cut off a page when the opposite half of a spread is removed.
            if np.any(points <= 0.018) or np.any(points >= 0.982):
                continue
            candidates.append(points * np.float32([x1 - x0 - 1, y1 - y0 - 1]) + np.float32([x0, y0]))
        return candidates

    def run_vision(self, *arguments: str | Path, timeout: int) -> list:
        if sys.platform != "darwin":
            raise RuntimeError("Apple Vision OCR requires macOS.")

        with self.compile_lock:
            if not self.binary.is_file():
                staged = self.binary.with_suffix(".tmp")
                subprocess.run([
                    "swiftc", str(Path(__file__).with_name("vision_ocr.swift")),
                    "-o", str(staged),
                ], capture_output=True, text=True, check=True, timeout=120)
                staged.replace(self.binary)

        result = subprocess.run(
            [self.binary, *arguments], capture_output=True, text=True, check=True, timeout=timeout,
        )
        return json.loads(result.stdout)


class TesseractOCR:
    def recognize_handwriting(self, cleaned: Path, original: Path, *, cropped: bool) -> str:
        # Cleanup lowers Tesseract's error on the handwriting benchmark.
        text, = self.recognize(cleaned)
        return text

    def _read(self, image: Path, *options: str) -> tuple[str, tuple[int, int]]:
        binary = os.environ.get("NOTELENS_TESSERACT_CMD", "tesseract")
        with TemporaryDirectory(prefix="notelens-tesseract-") as directory:
            oriented = Path(directory) / "page.png"
            photo = load_photo(image)
            photo.save(oriented)
            result = subprocess.run([
                binary, oriented, "stdout", "-l", "eng", "--psm", "3", *options,
            ], capture_output=True, text=True, check=True, timeout=60)
        return result.stdout.strip(), photo.size

    def recognize(self, *images: Path) -> list[str]:
        return [self._read(image)[0] for image in images]

    def recognize_fragments(self, *images: Path) -> list[list[dict]]:
        return [tesseract_fragments(*self._read(image, "tsv")) for image in images]


def tesseract_fragments(tsv: str, size: tuple[int, int]) -> list[dict]:
    width, height = size
    lines: dict[tuple[str, str, str], list[dict]] = {}
    for row in csv.DictReader(StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] == "5" and (row["text"] or "").strip() and float(row["conf"]) >= 0:
            lines.setdefault((row["block_num"], row["par_num"], row["line_num"]), []).append(row)

    fragments = []
    for line in lines.values():
        left = min(int(word["left"]) for word in line)
        right = max(int(word["left"]) + int(word["width"]) for word in line)
        top = min(int(word["top"]) for word in line)
        bottom = max(int(word["top"]) + int(word["height"]) for word in line)
        fragments.append({
            "text": " ".join(word["text"] for word in line),
            "confidence": sum(float(word["conf"]) for word in line) / (100 * len(line)),
            "x": left / width, "y": 1 - (top + bottom) / (2 * height),
            "width": (right - left) / width, "height": (bottom - top) / height,
        })
    return fragments


def create_ocr(name: str, work: Path) -> VisionOCR | TesseractOCR:
    if name == "vision":
        return VisionOCR(work)
    if name == "tesseract":
        return TesseractOCR()
    raise ValueError(f"Unknown OCR engine: {name}")
