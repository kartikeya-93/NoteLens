"""Decode camera photos for the scan pipeline."""

from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener


register_heif_opener()

CLOCKWISE_ROTATIONS = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def rotate_clockwise(image: Image.Image, degrees: int) -> Image.Image:
    return image if degrees == 0 else image.transpose(CLOCKWISE_ROTATIONS[degrees])


def load_photo(
    source: Path | BinaryIO,
    *,
    formats: tuple[str, ...] | None = None,
    max_pixels: int | None = None,
) -> Image.Image:
    """Decode a photo as oriented RGB pixels over a white background."""
    with Image.open(source, formats=formats) as image:
        if max_pixels is not None and image.width * image.height > max_pixels:
            raise Image.DecompressionBombError(f"The photo exceeds the {max_pixels:,}-pixel limit.")
        photo = ImageOps.exif_transpose(image)
        if "A" in photo.getbands() or "transparency" in photo.info:
            white = Image.new("RGBA", photo.size, "white")
            photo = Image.alpha_composite(white, photo.convert("RGBA"))
        return photo.convert("RGB")
