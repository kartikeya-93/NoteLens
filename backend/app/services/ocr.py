"""Run local OCR engines for the app and evaluator."""

from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock
from tempfile import TemporaryDirectory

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
        if lines:
            anchor = lines[-1][0]
            tolerance = 0.75 * max(anchor["height"], fragment["height"])
            if abs(fragment["y"] - anchor["y"]) <= tolerance:
                lines[-1].append(fragment)
                continue
        lines.append([fragment])

    return "\n".join(
        " ".join(item["text"] for item in sorted(line, key=lambda item: item["x"]))
        for line in lines
    )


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


class VisionOCR:
    def __init__(self, work: Path):
        self.binary = work / "vision_ocr"
        self.compile_lock = Lock()

    def recognize(self, *images: Path) -> list[str]:
        return [layout_reading_order(orient_text_fragments(fragments)) for fragments in self.recognize_fragments(*images)]

    def recognize_fragments(self, *images: Path) -> list[list[dict]]:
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
            [self.binary, *images], capture_output=True, text=True, check=True,
            timeout=60 * len(images),
        )
        return json.loads(result.stdout)


class TesseractOCR:
    def recognize(self, *images: Path) -> list[str]:
        binary = os.environ.get("NOTELENS_TESSERACT_CMD", "tesseract")
        output = []
        with TemporaryDirectory(prefix="notelens-tesseract-") as directory:
            oriented = Path(directory) / "page.png"
            for image in images:
                load_photo(image).save(oriented)
                result = subprocess.run([
                    binary, oriented, "stdout", "-l", "eng", "--psm", "3",
                ], capture_output=True, text=True, check=True, timeout=60)
                output.append(result.stdout.strip())
        return output


def create_ocr(name: str, work: Path) -> VisionOCR | TesseractOCR:
    if name == "vision":
        return VisionOCR(work)
    if name == "tesseract":
        return TesseractOCR()
    raise ValueError(f"Unknown OCR engine: {name}")
