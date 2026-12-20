"""Measure crop geometry against manually labeled notebook photos."""

import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

from backend.app.pipeline.images import load_photo
from backend.app.pipeline.scan import detect_page, validate_corners
from ml.create_dataset_manifest import MANIFEST_PATH, ROOT


def polygon_overlap(expected: NDArray[np.float32], detected: NDArray[np.float32]) -> float:
    intersection, _ = cv2.intersectConvexConvex(expected, detected)
    union = cv2.contourArea(expected) + cv2.contourArea(detected) - intersection
    return min(1.0, max(0.0, intersection / union))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotations", type=Path, default=ROOT / "data/page_corners.json")
    parser.add_argument("--split", choices=("train", "holdout", "uncoded"))
    args = parser.parse_args()
    try:
        labels = json.loads(args.annotations.read_text(encoding="utf-8"))
        if not isinstance(labels, dict):
            raise ValueError("Annotations must map sample IDs to corner lists or null.")
        with MANIFEST_PATH.open(newline="", encoding="utf-8") as manifest:
            samples = [
                row for row in csv.DictReader(manifest)
                if args.split is None or row["split"] == args.split
            ]

        pages = []
        for sample in samples:
            sample_id = sample["sample_id"]
            if sample_id not in labels:
                continue
            try:
                bgr = cv2.cvtColor(np.asarray(load_photo(ROOT / sample["image_path"])), cv2.COLOR_RGB2BGR)
                gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                expected = labels[sample_id]
                if expected is not None:
                    expected = validate_corners(expected, gray.shape)
                detected = detect_page(gray, bgr=bgr)
                if expected is None:
                    overlap = None
                    correct = detected is None
                else:
                    overlap = 0.0 if detected is None else polygon_overlap(expected, detected)
                    correct = overlap >= 0.85
            except (OSError, TypeError, ValueError, cv2.error, Image.DecompressionBombError) as error:
                raise ValueError(f"{sample_id}: {error}") from error
            pages.append({
                "sample_id": sample_id,
                "expected_crop": expected is not None,
                "detected_crop": detected is not None,
                "iou": overlap,
                "correct": correct,
            })
        if not pages:
            raise ValueError("No labeled photos match this evaluation.")
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")

    crop_pages = [page for page in pages if page["expected_crop"]]
    full_frame = [page for page in pages if not page["expected_crop"]]
    print(json.dumps({
        "split": args.split or "all",
        "iou_threshold": 0.85,
        "labeled_pages": len(pages),
        "unlabeled_pages": len(samples) - len(pages),
        "expected_crops": len(crop_pages),
        "correct_crops": sum(page["correct"] for page in crop_pages),
        "expected_full_frames": len(full_frame),
        "correct_full_frames": sum(page["correct"] for page in full_frame),
        "mean_crop_iou": sum(page["iou"] for page in crop_pages) / len(crop_pages) if crop_pages else None,
        "pages": pages,
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
