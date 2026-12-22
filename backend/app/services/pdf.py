"""Export saved scans to print-ready A4 pages."""

from collections.abc import Iterable
from contextlib import nullcontext
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from textwrap import TextWrapper
from threading import Lock
import unicodedata

from PIL import Image
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


TEXT_EXPORT_LOCK = Lock()


@lru_cache(maxsize=1)
def transcript_font() -> TTFont:
    path = Path(__file__).resolve().parents[1] / "assets/DejaVuSans.ttf"
    font = TTFont("NoteLensTranscript", str(path))
    pdfmetrics.registerFont(font)
    return font


def draw_transcript(
    document: canvas.Canvas, transcript: str, left: float, bottom: float, width: float, height: float,
) -> None:
    font = transcript_font()
    glyphs = font.face.charToGlyph
    # ReportLab's text subsets encode BMP code points in their PDF Unicode maps.
    display = "".join(
        character if character in "\r\n\t" or (ord(character) <= 0xFFFF and ord(character) in glyphs)
        else "\uFFFD"
        for character in unicodedata.normalize("NFC", transcript).strip()
    )
    wrapper = TextWrapper(width=max(20, int(width / 6)), break_on_hyphens=False)
    lines = [wrapped for line in display.splitlines() for wrapped in (wrapper.wrap(line) or [""])]
    if not lines:
        return

    longest = max(pdfmetrics.stringWidth(line, font.fontName, 1) for line in lines)
    size = min(11, width / max(1, longest), height / (1.2 * len(lines)))
    text = document.beginText(left, bottom + height - size)
    text.setFont(font.fontName, size, leading=size * 1.2)
    text.setTextRenderMode(3)
    text.textLines(lines)
    document.drawText(text)


def export_scans(scans: Iterable[tuple[bytes, str]], *, include_text: bool = False, compact: bool = False) -> bytes | None:
    # A shared TrueType font can be subsetted by only one export at a time.
    with TEXT_EXPORT_LOCK if include_text else nullcontext():
        return render_scans(scans, include_text, compact)


def pdf_image(scan: bytes, compact: bool) -> ImageReader:
    if compact:
        with Image.open(BytesIO(scan)) as source:
            if "A" in source.getbands() or "transparency" in source.info:
                white = Image.new("RGBA", source.size, "white")
                reduced = Image.alpha_composite(white, source.convert("RGBA")).convert("RGB")
            else:
                reduced = source.convert("L" if source.mode in ("1", "L") else "RGB")
            reduced.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
            packed = BytesIO()
            reduced.save(packed, format="JPEG", quality=83, optimize=True)
        if packed.tell() < len(scan):
            packed.seek(0)
            return ImageReader(packed)
    return ImageReader(BytesIO(scan))


def render_scans(scans: Iterable[tuple[bytes, str]], include_text: bool, compact: bool) -> bytes | None:
    output = BytesIO()
    document = canvas.Canvas(output, pagesize=A4, pageCompression=1)
    document.setTitle("NoteLens scans")
    margin = 18
    has_pages = False

    for scan, transcript in scans:
        image = pdf_image(scan, compact)
        width, height = image.getSize()
        page_width, page_height = landscape(A4) if width > height else A4
        scale = min((page_width - 2 * margin) / width, (page_height - 2 * margin) / height)
        draw_width, draw_height = width * scale, height * scale
        left, bottom = (page_width - draw_width) / 2, (page_height - draw_height) / 2
        document.setPageSize((page_width, page_height))
        document.drawImage(
            image, left, bottom, width=draw_width, height=draw_height, mask="auto",
        )
        if include_text and transcript.strip():
            draw_transcript(document, transcript, left, bottom, draw_width, draw_height)
        document.showPage()
        has_pages = True

    if not has_pages:
        return None
    document.save()
    return output.getvalue()
