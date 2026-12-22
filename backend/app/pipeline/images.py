"""Decode camera photos for the scan pipeline."""

from io import BytesIO
from math import sqrt
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener


register_heif_opener()

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
PHOTO_FORMATS = ("JPEG", "PNG", "HEIF", "WEBP")

CLOCKWISE_ROTATIONS = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def rotate_clockwise(image: Image.Image, degrees: int) -> Image.Image:
    return image if degrees == 0 else image.transpose(CLOCKWISE_ROTATIONS[degrees])


def encode_scan_png(image: Image.Image) -> tuple[BytesIO, Image.Image]:
    """Keep generated scans within the limits used by storage, OCR, and PDF export."""
    def fit_pixels(maximum: int) -> Image.Image:
        scale = min(1, sqrt(maximum / (image.width * image.height)))
        size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
        return image if size == image.size else image.resize(size, Image.Resampling.LANCZOS)

    bounded = fit_pixels(MAX_IMAGE_PIXELS)
    result = BytesIO()
    bounded.save(result, format="PNG")
    if result.tell() > MAX_UPLOAD_BYTES:
        bounded = fit_pixels(MAX_UPLOAD_BYTES // 4)
        result = BytesIO()
        bounded.save(result, format="PNG")
    return result, bounded


def validate_image(source: BinaryIO, formats: tuple[str, ...], *, decode: bool = False) -> str:
    with Image.open(source, formats=formats) as image:
        if image.width * image.height > MAX_IMAGE_PIXELS:
            raise Image.DecompressionBombError()
        image_format = image.format or ""
        if decode:
            image.load()
        else:
            image.verify()
        return image_format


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
