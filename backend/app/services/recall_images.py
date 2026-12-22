"""Make a compact study image with context around the selected answer."""

from io import BytesIO
from math import ceil, floor, isfinite

from PIL import Image


MAX_CARD_EDGE = 1200
MAX_CARD_BYTES = 2 * 1024 * 1024
Mask = tuple[float, float, float, float]


def valid_mask(mask: Mask) -> bool:
    if not all(isinstance(value, (int, float)) and isfinite(value) for value in mask):
        return False
    x, y, width, height = mask
    return x >= 0 and y >= 0 and width > 0 and height > 0 and x + width <= 1.000001 and y + height <= 1.000001


def context_interval(first: int, last: int, size: int, minimum: float) -> tuple[int, int]:
    span = min(size, ceil(max(size * minimum, (last - first) * 2.7)))
    start = min(size - span, max(0, (first + last - span) // 2))
    return start, start + span


def recall_snapshot(png: bytes, mask: Mask) -> tuple[bytes, Mask]:
    x, y, width, height = mask
    with Image.open(BytesIO(png)) as scan:
        left, top = floor(x * scan.width), floor(y * scan.height)
        right = min(scan.width, ceil((x + width) * scan.width))
        bottom = min(scan.height, ceil((y + height) * scan.height))
        start_x, end_x = context_interval(left, right, scan.width, 0.50)
        start_y, end_y = context_interval(top, bottom, scan.height, 0.24)
        context = scan.crop((start_x, start_y, end_x, end_y)).convert("RGB")
        selection = (
            (left - start_x) / context.width, (top - start_y) / context.height,
            (right - left) / context.width, (bottom - top) / context.height,
        )
        context.thumbnail((MAX_CARD_EDGE, MAX_CARD_EDGE), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        context.save(buffer, format="JPEG", quality=88)
    return buffer.getvalue(), selection


def validate_recall_image(data: bytes) -> None:
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_CARD_BYTES:
        raise ValueError("Invalid study image")
    with Image.open(BytesIO(data)) as image:
        if image.format != "JPEG" or not 0 < max(image.size) <= MAX_CARD_EDGE:
            raise ValueError("Invalid study image")
        image.load()
