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


CLOCKWISE_ROTATIONS = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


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
    parser.add_argument(
        "--corners", nargs=8, type=float,
        metavar=("TL_X", "TL_Y", "TR_X", "TR_Y", "BR_X", "BR_Y", "BL_X", "BL_Y"),
        help="Manually crop the page using top-left, top-right, bottom-right, and bottom-left corners",
    )
    parser.add_argument(
        "--rotate", type=int, choices=(90, 180, 270),
        help="Rotate the finished scan clockwise by this many degrees",
    )
    args = parser.parse_args()
    if args.output.suffix.lower() != ".png":
        parser.error("output must have a .png extension")
    if args.photo.resolve() == args.output.resolve():
        parser.error("input and output must be different files")

    try:
        rgb = load_photo(args.photo)
        corners = None if args.corners is None else np.asarray(args.corners).reshape(4, 2)
        result = scan_page(cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR), corners=corners)
        cleaned = Image.fromarray(result.clean)
        if args.rotate is not None:
            cleaned = cleaned.transpose(CLOCKWISE_ROTATIONS[args.rotate])

        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=args.output.parent) as temporary:
            staged = Path(temporary) / "scan.png"
            cleaned.save(staged)
            staged.replace(args.output)
    except (OSError, ValueError, Image.DecompressionBombError, cv2.error) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")

    report = {
        "output": str(args.output),
        "page_detected": args.corners is None and result.corners is not None,
        "corners": None if result.corners is None else result.corners.tolist(),
    }
    if args.corners is not None:
        report["manual_crop"] = True
    if args.rotate is not None:
        report["rotation_clockwise"] = args.rotate
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
