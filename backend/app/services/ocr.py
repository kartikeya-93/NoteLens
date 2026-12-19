"""Run Apple Vision locally for the app and OCR evaluator."""

import json
from pathlib import Path
import subprocess
import sys
from threading import Lock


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


class VisionOCR:
    def __init__(self, work: Path):
        self.binary = work / "vision_ocr"
        self.compile_lock = Lock()

    def recognize(self, *images: Path) -> list[str]:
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
        return [reading_order(fragments) for fragments in json.loads(result.stdout)]
