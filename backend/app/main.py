"""Local HTTP entry point for the NoteLens scanner."""

from io import BytesIO
from pathlib import Path
from typing import Annotated

import cv2
from fastapi import FastAPI, File, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import numpy as np
from PIL import Image

from backend.app.pipeline.images import load_photo
from backend.app.pipeline.scan import scan_page


MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
PHOTO_FORMATS = ("JPEG", "PNG", "HEIF", "WEBP")
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"

app = FastAPI(title="NoteLens")
app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")


@app.get("/", include_in_schema=False)
def scan_workspace() -> FileResponse:
    return FileResponse(FRONTEND / "index.html")


@app.post(
    "/scan",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}, "description": "Cleaned page"}},
)
def create_scan(photo: Annotated[UploadFile, File(description="JPEG, PNG, HEIC, or WebP")]) -> Response:
    """Clean an uploaded notebook photo and return the scan as a PNG."""
    if photo.size is not None and photo.size > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Upload a photo no larger than 20 MiB.")

    try:
        rgb = load_photo(photo.file, formats=PHOTO_FORMATS, max_pixels=MAX_IMAGE_PIXELS)
    except Image.DecompressionBombError as error:
        raise HTTPException(413, "Upload a photo no larger than 25 megapixels.") from error
    except (OSError, ValueError) as error:
        raise HTTPException(400, "Upload a readable JPEG, PNG, HEIC, or WebP photo.") from error

    try:
        result = scan_page(cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR))
    except ValueError as error:
        raise HTTPException(422, str(error)) from error

    png = BytesIO()
    Image.fromarray(result.clean).save(png, format="PNG")
    return Response(
        png.getvalue(),
        media_type="image/png",
        headers={"X-Page-Detected": "true" if result.corners is not None else "false"},
    )
