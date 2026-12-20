"""Compare a TrOCR line recognizer with NoteLens's page OCR on the same scans."""

import argparse
import csv
import json
from pathlib import Path
import random
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter

import cv2
import numpy as np
from PIL import Image

from backend.app.pipeline.images import load_photo
from backend.app.pipeline.scan import scan_page
from backend.app.services.ocr import TesseractOCR, VisionOCR, reading_order
from ml.create_dataset_manifest import ROOT
from ml.evaluate_ocr import character_edits, normalize


MODEL_DIR = ROOT / "results" / "models" / "trocr-small-handwritten"


class TrOCRLines:
    """Run the quantized Xenova TrOCR small handwritten export locally."""

    def __init__(self, directory: Path):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        preprocessor = json.loads((directory / "preprocessor_config.json").read_text())
        generation = json.loads((directory / "generation_config.json").read_text())
        self.size = (preprocessor["size"]["width"], preprocessor["size"]["height"])
        self.resample = Image.Resampling(preprocessor["resample"])
        self.scale = preprocessor["rescale_factor"]
        self.mean = np.float32(preprocessor["image_mean"])
        self.std = np.float32(preprocessor["image_std"])
        self.start = generation["decoder_start_token_id"]
        self.end = generation["eos_token_id"]
        self.pad = generation["pad_token_id"]
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.encoder = ort.InferenceSession(
            str(directory / "encoder_model_quantized.onnx"), sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.decoder = ort.InferenceSession(
            str(directory / "decoder_model_quantized.onnx"), sess_options=options,
            providers=["CPUExecutionProvider"],
        )

    def recognize(self, images: list[Image.Image]) -> tuple[list[str], int]:
        if not images:
            return [], 0
        pixels = np.stack([
            np.asarray(image.resize(self.size, self.resample).convert("RGB"), dtype=np.float32)
            for image in images
        ])
        normalized = (pixels * self.scale - self.mean) / self.std
        features, = self.encoder.run(
            ["last_hidden_state"], {"pixel_values": np.ascontiguousarray(normalized.transpose(0, 3, 1, 2))},
        )
        ids = np.full((len(images), 1), self.start, dtype=np.int64)
        finished = np.zeros(len(images), dtype=bool)
        for _ in range(96):
            logits, = self.decoder.run(["logits"], {"input_ids": ids, "encoder_hidden_states": features})
            next_ids = np.argmax(logits[:, -1, :], axis=-1)
            next_ids[finished] = self.pad
            ids = np.concatenate((ids, next_ids[:, None]), axis=1)
            finished |= next_ids == self.end
            if finished.all():
                break
        return self.tokenizer.decode_batch(ids.tolist(), skip_special_tokens=True), int(np.count_nonzero(~finished))


def line_crops(image: Image.Image, fragments: list[dict]) -> list[Image.Image]:
    width, height = image.size
    crops = []
    for fragment in fragments:
        left = fragment["x"] * width
        center_y = (1 - fragment["y"]) * height
        line_width = fragment["width"] * width
        line_height = fragment["height"] * height
        padding_x = max(2, line_height * 0.25)
        padding_y = max(2, line_height * 0.15)
        bounds = (
            max(0, int(left - padding_x)),
            max(0, int(center_y - line_height / 2 - padding_y)),
            min(width, int(np.ceil(left + line_width + padding_x))),
            min(height, int(np.ceil(center_y + line_height / 2 + padding_y))),
        )
        crops.append(image.crop(bounds))
    return crops


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, default=MODEL_DIR)
    parser.add_argument("--pages", type=int, default=16)
    args = parser.parse_args()
    results = []
    try:
        with args.manifest.open(newline="", encoding="utf-8") as handle:
            samples = [row for row in csv.DictReader(handle) if row["ground_truth_path"]]
        if not 1 <= args.pages <= len(samples):
            raise ValueError(f"Select between 1 and {len(samples)} pages with reference transcripts.")
        indices = sorted(random.Random(11965).sample(range(len(samples)), args.pages))
        trocr = TrOCRLines(args.model_dir)
        tesseract = TesseractOCR()
        with TemporaryDirectory(prefix="notelens-trocr-") as directory:
            work = Path(directory)
            vision = VisionOCR(work)
            cleaned = work / "cleaned.png"
            for index in indices:
                sample = samples[index]
                photo = np.asarray(load_photo(ROOT / sample["image_path"]))
                image = Image.fromarray(scan_page(cv2.cvtColor(photo, cv2.COLOR_RGB2BGR)).clean)
                image.save(cleaned)
                reference = normalize((ROOT / sample["ground_truth_path"]).read_text(encoding="utf-8"))
                if not reference:
                    raise ValueError(f"The transcript is empty for {sample['sample_id']}.")
                fragments, = vision.recognize_fragments(cleaned)
                tesseract_text, = tesseract.recognize(cleaned)
                cropped = line_crops(image, fragments)
                start = perf_counter()
                readings = []
                truncated = 0
                for offset in range(0, len(cropped), 4):
                    decoded, limited = trocr.recognize(cropped[offset:offset + 4])
                    readings.extend(decoded)
                    truncated += limited
                trocr_text = reading_order([
                    {**fragment, "text": reading.strip()}
                    for fragment, reading in zip(fragments, readings, strict=True) if reading.strip()
                ])
                elapsed = perf_counter() - start
                results.append({
                    "sample_id": sample["sample_id"],
                    "reference_characters": len(reference),
                    "vision_edits": character_edits(reference, normalize(reading_order(fragments))),
                    "tesseract_edits": character_edits(reference, normalize(tesseract_text)),
                    "trocr_edits": character_edits(reference, normalize(trocr_text)),
                    "line_proposals": len(fragments),
                    "additional_seconds": round(elapsed, 3),
                    "truncated_lines": truncated,
                })
    except (
        ImportError, OSError, ValueError, KeyError, RuntimeError,
        cv2.error, Image.DecompressionBombError, subprocess.SubprocessError,
    ) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            parser.exit(1, f"{parser.prog}: {error.stderr.strip()}\n")
        parser.exit(1, f"{parser.prog}: {error}\n")

    characters = sum(row["reference_characters"] for row in results)
    cer = {name: sum(row[f"{name}_edits"] for row in results) / characters for name in ("vision", "tesseract", "trocr")}
    print(json.dumps({"reference_characters": characters, "cer": cer, "rows": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
