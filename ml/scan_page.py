"""Run the NoteLens scan baseline on a single local photo."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from backend.app.pipeline.scan import scan_page


def load_photo(path: Path) -> Image.Image:
    """Decode a photo as oriented RGB pixels over a white background."""
    register_heif_opener()
    with Image.open(path) as source:
        photo = ImageOps.exif_transpose(source)
        if "A" in photo.getbands() or "transparency" in photo.info:
            white = Image.new("RGBA", photo.size, "white")
            photo = Image.alpha_composite(white, photo.convert("RGBA"))
        return photo.convert("RGB")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("photo", type=Path, help="Input page photo")
    parser.add_argument("output", type=Path, help="Path for the cleaned PNG")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".png":
        parser.error("output must have a .png extension")
    if args.photo.resolve() == args.output.resolve():
        parser.error("input and output must be different files")

    try:
        rgb = load_photo(args.photo)
        result = scan_page(cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR))

        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as temporary:
            staged = Path(temporary) / "scan.png"
            Image.fromarray(result.clean).save(staged)
            staged.replace(args.output)
    except (OSError, ValueError, Image.DecompressionBombError, cv2.error) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")

    print(json.dumps({
        "output": str(args.output),
        "page_detected": result.corners is not None,
        "corners": None if result.corners is None else result.corners.tolist(),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
