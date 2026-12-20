"""Compare local OCR character error rates on original and cleaned photos."""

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
from backend.app.pipeline.scan import scan_page, straighten
from backend.app.services.ocr import ENGINE_LABELS, create_ocr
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST_PATH,
                        help="Use a separate set of samples with project-relative or absolute paths")
    parser.add_argument("--split", choices=("train", "holdout", "uncoded"))
    parser.add_argument("--compare-inputs", action="store_true",
                        help="Also score the uncleaned crop and the same comparison used by Read text")
    default_engine = "vision" if sys.platform == "darwin" else "tesseract"
    parser.add_argument("--engine", choices=(*ENGINE_LABELS, "both"), default=default_engine)
    args = parser.parse_args()
    engines = list(ENGINE_LABELS) if args.engine == "both" else [args.engine]

    try:
        with args.manifest.open(newline="", encoding="utf-8") as manifest:
            samples = [
                row for row in csv.DictReader(manifest)
                if row["ground_truth_path"] and (args.split is None or row["split"] == args.split)
            ]
        if not samples:
            raise ValueError("No transcripts match this evaluation. Update the dataset manifest.")

        results = {engine: [] for engine in engines}
        with TemporaryDirectory(prefix="notelens-ocr-") as directory:
            work = Path(directory)
            readers = {engine: create_ocr(engine, work) for engine in engines}

            cleaned_path = work / "cleaned.png"
            oriented_path = work / "original.png"
            raw_crop_path = work / "raw-crop.png"
            for sample in samples:
                reference_path = ROOT / sample["ground_truth_path"]
                reference = normalize(reference_path.read_text(encoding="utf-8"))
                if not reference:
                    raise ValueError(f"The transcript is empty: {reference_path}")

                original_path = ROOT / sample["image_path"]
                photo = load_photo(original_path)
                pixels = np.asarray(photo)
                scan = scan_page(cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR))
                Image.fromarray(scan.clean).save(cleaned_path)
                comparison_source = oriented_path
                if args.compare_inputs:
                    photo.save(oriented_path)
                    original_path = oriented_path
                    if scan.corners is not None:
                        gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
                        Image.fromarray(straighten(gray, scan.corners)).save(raw_crop_path)
                        comparison_source = raw_crop_path
                for engine, reader in readers.items():
                    original, cleaned = reader.recognize(original_path, cleaned_path)
                    page = {
                        "sample_id": sample["sample_id"],
                        "reference_characters": len(reference),
                        "page_detected": scan.corners is not None,
                        "original_edits": character_edits(reference, normalize(original)),
                        "cleaned_edits": character_edits(reference, normalize(cleaned)),
                        "original_text": original,
                        "cleaned_text": cleaned,
                    }
                    if args.compare_inputs:
                        if scan.corners is not None:
                            uncleaned_crop, = reader.recognize(comparison_source)
                            page["uncleaned_crop_edits"] = character_edits(reference, normalize(uncleaned_crop))
                        compared = reader.recognize_handwriting(
                            cleaned_path, comparison_source, cropped=scan.corners is not None,
                        )
                        page["comparison_text"] = compared
                        page["comparison_edits"] = character_edits(reference, normalize(compared))
                    results[engine].append(page)
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"{parser.prog}: {error.stderr.strip() or error}\n")
    except (
        OSError, ValueError, KeyError, RuntimeError, Image.DecompressionBombError,
        subprocess.TimeoutExpired, cv2.error,
    ) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")

    reports = []
    for engine, pages in results.items():
        total = sum(page["reference_characters"] for page in pages)
        report = {
            "engine": ENGINE_LABELS[engine],
            "original_cer": sum(page["original_edits"] for page in pages) / total,
            "cleaned_cer": sum(page["cleaned_edits"] for page in pages) / total,
            "pages": pages,
        }
        if args.compare_inputs:
            report["comparison_cer"] = sum(page["comparison_edits"] for page in pages) / total
            crops = [page for page in pages if page["page_detected"]]
            if crops:
                crop_total = sum(page["reference_characters"] for page in crops)
                report["uncleaned_crop_cer"] = sum(page["uncleaned_crop_edits"] for page in crops) / crop_total
                report["cleaned_detected_crop_cer"] = sum(page["cleaned_edits"] for page in crops) / crop_total
        reports.append(report)
    print(json.dumps(reports[0] if len(reports) == 1 else {"engines": reports}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
