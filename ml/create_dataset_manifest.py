#!/usr/bin/env python3
from pathlib import Path
import csv


ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
GROUND_TRUTH_DIR = ROOT / "data" / "ground_truth"
MANIFEST_PATH = ROOT / "data" / "dataset.csv"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".webp"}


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    GROUND_TRUTH_DIR.mkdir(parents=True, exist_ok=True)

    existing = {}
    if MANIFEST_PATH.exists():
        with MANIFEST_PATH.open(newline="", encoding="utf-8") as manifest:
            for row in csv.DictReader(manifest):
                existing[row["sample_id"]] = row

    images = sorted(
        path
        for path in RAW_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )

    with MANIFEST_PATH.open("w", newline="", encoding="utf-8") as manifest:
        writer = csv.DictWriter(
            manifest,
            fieldnames=[
                "sample_id",
                "image_path",
                "ground_truth_path",
                "subject",
                "condition",
                "split",
            ],
        )
        writer.writeheader()

        for image in images:
            transcript = GROUND_TRUTH_DIR / f"{image.stem}.txt"
            previous = existing.get(image.stem, {})
            writer.writerow(
                {
                    "sample_id": image.stem,
                    "image_path": str(image.relative_to(ROOT)),
                    "ground_truth_path": (
                        str(transcript.relative_to(ROOT)) if transcript.exists() else ""
                    ),
                    "subject": previous.get("subject", ""),
                    "condition": previous.get("condition", ""),
                    "split": previous.get("split", "uncoded"),
                }
            )

    print(f"Wrote {len(images)} rows to {MANIFEST_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
