"""Compare Apple Vision character error rates on original and cleaned photos."""

import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata

import cv2
import numpy as np
from PIL import Image

from backend.app.pipeline.images import load_photo
from backend.app.pipeline.scan import scan_page
from ml.create_dataset_manifest import MANIFEST_PATH, ROOT


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def character_edits(reference: str, recognized: str) -> int:
    previous = list(range(len(recognized) + 1))
    for index, expected in enumerate(reference, 1):
        current = [index]
        for offset, actual in enumerate(recognized, 1):
            current.append(min(
                previous[offset] + 1,
                current[-1] + 1,
                previous[offset - 1] + (expected != actual),
            ))
        previous = current
    return previous[-1]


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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("train", "holdout", "uncoded"))
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("Apple Vision requires macOS.")

    try:
        with MANIFEST_PATH.open(newline="", encoding="utf-8") as manifest:
            samples = [
                row for row in csv.DictReader(manifest)
                if row["ground_truth_path"] and (args.split is None or row["split"] == args.split)
            ]
        if not samples:
            raise ValueError("No transcripts match this evaluation. Update the dataset manifest.")

        pages = []
        with TemporaryDirectory(prefix="notelens-ocr-") as directory:
            work = Path(directory)
            vision = work / "vision_ocr"
            subprocess.run([
                "swiftc", str(Path(__file__).with_name("vision_ocr.swift")),
                "-o", str(vision),
            ], capture_output=True, text=True, check=True)

            cleaned_path = work / "cleaned.png"
            for sample in samples:
                reference_path = ROOT / sample["ground_truth_path"]
                reference = normalize(reference_path.read_text(encoding="utf-8"))
                if not reference:
                    raise ValueError(f"The transcript is empty: {reference_path}")

                original_path = ROOT / sample["image_path"]
                photo = load_photo(original_path)
                scan = scan_page(cv2.cvtColor(np.asarray(photo), cv2.COLOR_RGB2BGR))
                Image.fromarray(scan.clean).save(cleaned_path)
                ocr = subprocess.run(
                    [vision, original_path, cleaned_path],
                    capture_output=True, text=True, check=True,
                )
                original, cleaned = (reading_order(page) for page in json.loads(ocr.stdout))
                pages.append({
                    "sample_id": sample["sample_id"],
                    "reference_characters": len(reference),
                    "page_detected": scan.corners is not None,
                    "original_edits": character_edits(reference, normalize(original)),
                    "cleaned_edits": character_edits(reference, normalize(cleaned)),
                    "original_text": original,
                    "cleaned_text": cleaned,
                })
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"{parser.prog}: {error.stderr.strip() or error}\n")
    except (OSError, ValueError, KeyError, Image.DecompressionBombError, cv2.error) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")

    total = sum(page["reference_characters"] for page in pages)
    print(json.dumps({
        "engine": "Apple Vision (accurate, en-US)",
        "original_cer": sum(page["original_edits"] for page in pages) / total,
        "cleaned_cer": sum(page["cleaned_edits"] for page in pages) / total,
        "pages": pages,
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
