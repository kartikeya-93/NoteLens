"""Export saved scans to print-ready A4 pages."""

from collections.abc import Iterable
from io import BytesIO

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def export_scans(scans: Iterable[bytes]) -> bytes | None:
    output = BytesIO()
    document = canvas.Canvas(output, pagesize=A4, pageCompression=1)
    document.setTitle("NoteLens scans")
    margin = 18
    has_pages = False

    for scan in scans:
        image = ImageReader(BytesIO(scan))
        width, height = image.getSize()
        page_width, page_height = landscape(A4) if width > height else A4
        scale = min((page_width - 2 * margin) / width, (page_height - 2 * margin) / height)
        draw_width, draw_height = width * scale, height * scale
        document.setPageSize((page_width, page_height))
        document.drawImage(
            image, (page_width - draw_width) / 2, (page_height - draw_height) / 2,
            width=draw_width, height=draw_height, mask="auto",
        )
        document.showPage()
        has_pages = True

    if not has_pages:
        return None
    document.save()
    return output.getvalue()
