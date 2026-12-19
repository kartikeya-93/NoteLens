#!/usr/bin/env python3
from pathlib import Path
import csv
import sys


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
GROUND_TRUTH_DIR = ROOT / "data" / "ground_truth"
MANIFEST_PATH = ROOT / "data" / "dataset.csv"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".webp"}


def main() -> int:
    images = sorted(
        path
        for path in RAW_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )
    transcripts = sorted(
        path
        for path in GROUND_TRUTH_DIR.iterdir()
        if path.is_file() and path.suffix.lower() == ".txt"
    )

    missing_transcripts = [
        image.name for image in images
        if not (GROUND_TRUTH_DIR / f"{image.stem}.txt").exists()
    ]

    split_counts = {"train": 0, "holdout": 0, "uncoded": 0}
    manifest_rows = []
    if MANIFEST_PATH.exists():
        with MANIFEST_PATH.open(newline="", encoding="utf-8") as manifest:
            manifest_rows = list(csv.DictReader(manifest))

    for row in manifest_rows:
        split = row.get("split", "uncoded").strip().lower() or "uncoded"
        split_counts[split if split in split_counts else "uncoded"] += 1

    print(f"Photos: {len(images)}")
    print(f"Ground-truth transcripts: {len(transcripts)}")
    print(
        "Manifest splits: "
        f"train={split_counts['train']}, "
        f"holdout={split_counts['holdout']}, "
        f"uncoded={split_counts['uncoded']}"
    )

    if missing_transcripts:
        print(
            "Photos without a matching transcript: "
            + ", ".join(missing_transcripts[:10])
        )

    errors = []
    if len(images) < 100:
        errors.append(f"need {100 - len(images)} more photos")
    if len(transcripts) < 30:
        errors.append(f"need {30 - len(transcripts)} more transcripts")
    if len(transcripts) > 50:
        print("Warning: transcript count exceeds the 30-50 target; that is allowed for later stages.")
    if split_counts["holdout"] == 0:
        errors.append("no holdout pages coded in data/dataset.csv")

    if errors:
        print("Stage 1 not complete:")
        for error in errors:
            print(f"- {error}")
        return 1

    print("Stage 1 data minimums reached.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
