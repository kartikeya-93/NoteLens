"""Local HTTP entry point for the NoteLens scanner."""

from contextlib import asynccontextmanager, closing
from hmac import compare_digest
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, mkstemp
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import anyio
import cv2
from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPBasic
from fastapi.staticfiles import StaticFiles
import numpy as np
from PIL import Image
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from backend.app.pipeline.images import (
    MAX_IMAGE_PIXELS, MAX_UPLOAD_BYTES, PHOTO_FORMATS, encode_scan_png, load_photo, rotate_clockwise, validate_image,
)
from backend.app.pipeline.scan import ScanAppearance, clean_page, scan_page, straighten, validate_corners
from backend.app.revision_routes import router as revision_router
from backend.app.services.library import InvalidBackup, Library
from backend.app.services.ocr import VisionOCR, create_ocr
from backend.app.services.pdf import export_scans
from backend.app.services.revision_topics import RevisionTopics
from backend.app.services.semantic import search_model


MAX_BACKUP_BYTES = 1024 ** 3
BACKUP_MEDIA_TYPE = "application/vnd.sqlite3"
MAX_DOCUMENT_PAGES = 20
MAX_DOCUMENT_BYTES = 64 * 1024 * 1024
PHOTO_DOWNLOADS = {
    "JPEG": ("image/jpeg", "jpg"),
    "PNG": ("image/png", "png"),
    "HEIF": ("image/heif", "heic"),
    "WEBP": ("image/webp", "webp"),
}
ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
SIGN_IN = HTTPBasic(realm="NoteLens", auto_error=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.access_password = os.environ.get("NOTELENS_ACCESS_PASSWORD")
    if app.state.access_password is not None and (not app.state.access_password or not app.state.access_password.isascii()):
        raise RuntimeError("Use a nonempty ASCII password for NOTELENS_ACCESS_PASSWORD or omit it for local use.")
    app.state.library = Library(Path(os.environ.get("NOTELENS_LIBRARY_PATH", ROOT / "results/library.sqlite3")))
    app.state.revision = RevisionTopics(app.state.library.path)
    with TemporaryDirectory(prefix="notelens-vision-") as directory:
        default_engine = "vision" if sys.platform == "darwin" else "tesseract"
        app.state.ocr_engine = os.environ.get("NOTELENS_OCR_ENGINE", default_engine)
        app.state.ocr = create_ocr(app.state.ocr_engine, Path(directory))
        yield


app = FastAPI(title="NoteLens", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")
app.include_router(revision_router)


@app.middleware("http")
async def protect_hosted_library(request: Request, call_next):
    password = request.app.state.access_password
    if password is None or (request.method == "GET" and request.url.path == "/healthz"):
        return await call_next(request)

    try:
        credentials = await SIGN_IN(request)
    except HTTPException:
        credentials = None
    if (
        credentials is None or credentials.username != "notelens"
        or not compare_digest(credentials.password.encode("utf-8"), password.encode("utf-8"))
    ):
        return Response("Sign in to NoteLens.", status_code=401, headers={
            "WWW-Authenticate": 'Basic realm="NoteLens"', "Cache-Control": "no-store",
        })

    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("Origin")
        try:
            same_host = not origin or urlsplit(origin).netloc.lower() == request.url.netloc.lower()
        except ValueError:
            same_host = False
        if not same_host or request.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}:
            return Response("Open NoteLens to make changes.", status_code=403, headers={"Cache-Control": "no-store"})

    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/healthz", include_in_schema=False)
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def scan_workspace() -> FileResponse:
    return FileResponse(FRONTEND / "index.html")


@app.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest() -> FileResponse:
    return FileResponse(FRONTEND / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/service-worker.js", include_in_schema=False)
def service_worker() -> FileResponse:
    return FileResponse(
        FRONTEND / "service-worker.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"},
    )


def check_upload_size(upload: UploadFile) -> None:
    if upload.size is not None and upload.size > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Upload an image no larger than 20 MiB.")


def page_title(title: str) -> str:
    title = title.strip()
    if not title:
        raise HTTPException(422, "Enter a title for the page.")
    return title


def check_png(scan: UploadFile) -> None:
    check_upload_size(scan)
    try:
        validate_image(scan.file, ("PNG",))
    except Image.DecompressionBombError as error:
        raise HTTPException(413, "Upload a scan no larger than 25 megapixels.") from error
    except (OSError, ValueError, SyntaxError) as error:
        raise HTTPException(400, "Upload a readable PNG scan.") from error
    scan.file.seek(0)


def read_original(photo: UploadFile) -> tuple[bytes, str]:
    check_upload_size(photo)
    try:
        image_format = validate_image(photo.file, PHOTO_FORMATS, decode=True)
    except Image.DecompressionBombError as error:
        raise HTTPException(413, "Upload a photo no larger than 25 megapixels.") from error
    except (OSError, ValueError, SyntaxError) as error:
        raise HTTPException(400, "Upload a readable original photo.") from error
    photo.file.seek(0)
    return photo.file.read(), image_format


def decode_upload(photo: UploadFile) -> Image.Image:
    check_upload_size(photo)
    try:
        return load_photo(photo.file, formats=PHOTO_FORMATS, max_pixels=MAX_IMAGE_PIXELS)
    except Image.DecompressionBombError as error:
        raise HTTPException(413, "Upload a photo no larger than 25 megapixels.") from error
    except (OSError, ValueError, SyntaxError) as error:
        raise HTTPException(400, "Upload a readable JPEG, PNG, HEIC, or WebP photo.") from error


def photo_corners(corners: str, image: Image.Image) -> np.ndarray:
    relative = np.asarray(json.loads(corners), dtype=np.float64)
    if (
        relative.shape != (4, 2)
        or not np.isfinite(relative).all()
        or np.any((relative < 0) | (relative > 1))
    ):
        raise ValueError("Choose four crop corners inside the photo.")
    return relative * np.array([image.width - 1, image.height - 1])


@app.post("/preview", response_class=Response)
def photo_preview(photo: UploadFile) -> Response:
    """Preview an image using the same orientation as the scanner."""
    image = decode_upload(photo)
    image.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
    preview = BytesIO()
    image.save(preview, format="PNG")
    return Response(preview.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


def scan_preview_bundle(
    scan: BytesIO, original: Image.Image, cleaned: Image.Image, headers: dict[str, str],
) -> StreamingResponse:
    boundary = uuid4().hex

    def parts():
        yield (
            f'--{boundary}\r\nContent-Disposition: form-data; name="scan"; filename="scan.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode()
        yield scan.getvalue()
        yield b"\r\n"
        for name, image in (("original", original), ("cleaned", cleaned)):
            image.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
            preview = BytesIO()
            image.save(preview, format="JPEG", quality=88)
            yield (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.jpg"\r\n'
                "Content-Type: image/jpeg\r\n\r\n"
            ).encode()
            yield preview.getvalue()
            yield b"\r\n"
        yield f"--{boundary}--\r\n".encode()

    return StreamingResponse(
        parts(), media_type=f"multipart/form-data; boundary={boundary}",
        headers={**headers, "Cache-Control": "no-store"},
    )


@app.post(
    "/scan",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}, "description": "Cleaned page"}},
)
def create_scan(
    request: Request,
    photo: Annotated[UploadFile, File(description="JPEG, PNG, HEIC, or WebP")],
    corners: Annotated[str | None, Form(max_length=320, description="Four normalized corner pairs in clockwise order")] = None,
    rotation: Annotated[int, Form(ge=0, le=270, multiple_of=90)] = 0,
    previews: Annotated[bool, Form()] = False,
    appearance: Annotated[ScanAppearance, Form()] = "clean",
) -> Response:
    """Clean an uploaded notebook photo and return the scan as a PNG."""
    rgb = decode_upload(photo)

    frame = np.array([max(1, rgb.width - 1), max(1, rgb.height - 1)])
    try:
        points = None if corners is None else photo_corners(corners, rgb)
        reader = request.app.state.ocr
        estimate_page = reader.estimate_page_corners if isinstance(reader, VisionOCR) else None
        result = scan_page(cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR), corners=points,
                           estimate_page=estimate_page, appearance=appearance)
    except (ValueError, TypeError, OverflowError) as error:
        raise HTTPException(422, str(error)) from error

    pixels = result.clean if result.clean.ndim == 2 else cv2.cvtColor(result.clean, cv2.COLOR_BGR2RGB)
    png, cleaned = encode_scan_png(rotate_clockwise(Image.fromarray(pixels), rotation))
    headers = {"X-Page-Detected": "true" if corners is None and result.corners is not None else "false"}
    if result.corners is not None:
        relative = np.clip(result.corners / frame, 0, 1)
        headers["X-Page-Corners"] = json.dumps(relative.round(6).tolist(), separators=(",", ":"))
    if result.suggested_corners is not None:
        relative = np.clip(result.suggested_corners / frame, 0, 1)
        headers["X-Page-Crop-Suggestion"] = json.dumps(relative.round(6).tolist(), separators=(",", ":"))
    if previews:
        return scan_preview_bundle(png, rgb, cleaned, headers)
    return Response(png.getvalue(), media_type="image/png", headers=headers)


@app.post("/ocr")
def read_scan(
    request: Request,
    scan: Annotated[UploadFile | None, File(description="Cleaned PNG from the scanner")] = None,
    photo: Annotated[UploadFile | None, File(description="Original JPEG, PNG, HEIC, or WebP")] = None,
    rotation: Annotated[int, Form(ge=0, le=270, multiple_of=90)] = 0,
    corners: Annotated[str | None, Form(max_length=320, description="Crop corners for the original photo")] = None,
    compare: Annotated[bool, Form(description="Compare cleaned and original views of the same page")] = False,
) -> dict[str, str]:
    """Recognize text in a cleaned scan or an original photo using local OCR."""
    if scan is not None and photo is not None:
        raise HTTPException(422, "Upload one cleaned scan or one original photo.")
    if photo is None and (corners is not None or compare):
        raise HTTPException(422, "Upload the original photo to read a crop or compare both readings.")
    try:
        with TemporaryDirectory(prefix="notelens-read-") as directory:
            path = Path(directory) / "page.png"
            if photo is not None:
                image = decode_upload(photo)
                gray = None
                color = None
                if compare or corners is not None:
                    color = np.asarray(image)
                    gray = cv2.cvtColor(color, cv2.COLOR_RGB2GRAY)
                if corners is not None:
                    try:
                        points = validate_corners(photo_corners(corners, image), gray.shape)
                        if compare:
                            color = straighten(color, points)
                        gray = straighten(gray, points)
                        image = Image.fromarray(gray)
                    except (ValueError, TypeError, OverflowError) as error:
                        raise HTTPException(422, str(error)) from error
                rotate_clockwise(image, rotation).save(path, format="PNG")
                if compare:
                    cleaned = path.with_name("cleaned.png")
                    rotate_clockwise(Image.fromarray(clean_page(gray, color=color)), rotation).save(cleaned, format="PNG")
                    text = request.app.state.ocr.recognize_handwriting(cleaned, path, cropped=corners is not None)
                    return {"text": text}
            elif scan is not None:
                check_png(scan)
                with path.open("wb") as file:
                    shutil.copyfileobj(scan.file, file)
            else:
                raise HTTPException(422, "Upload one cleaned scan or one original photo.")
            text, = request.app.state.ocr.recognize(path)
    except FileNotFoundError as error:
        message = (
            "Install the macOS Command Line Tools to use Apple Vision OCR."
            if request.app.state.ocr_engine == "vision"
            else "Install Tesseract with English language data to use OCR."
        )
        raise HTTPException(503, message) from error
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error
    except subprocess.TimeoutExpired as error:
        raise HTTPException(504, "Text recognition took too long. Try again.") from error
    except subprocess.CalledProcessError as error:
        raise HTTPException(503, "Text recognition failed. Try again.") from error
    return {"text": text}


async def submitted_tags(request: Request, tags: Annotated[str | None, Form(max_length=400)] = None) -> str | None:
    # A blank field clears the labels. Older clients omit the field and preserve them.
    if tags is None and "tags" in await request.form():
        return ""
    return tags


@app.put("/pages/{page_id}", status_code=204)
def save_page(
    request: Request, page_id: UUID, scan: UploadFile,
    title: Annotated[str, Form(min_length=1, max_length=160)],
    tags: Annotated[str | None, Depends(submitted_tags)],
    transcript: Annotated[str, Form(max_length=100_000)] = "",
    subject: Annotated[str, Form(max_length=100)] = "",
    original: UploadFile | None = None,
    appearance: Annotated[ScanAppearance | None, Form()] = None,
) -> Response:
    title = page_title(title)
    check_png(scan)
    source = read_original(original) if original is not None else None
    request.app.state.library.save(page_id, title, transcript, scan.file.read(), subject.strip(), source,
                                   tags=tags, appearance=appearance)
    return Response(status_code=204)


@app.patch("/pages/{page_id}", status_code=204)
def update_page(
    request: Request, page_id: UUID,
    title: Annotated[str, Form(min_length=1, max_length=160)],
    tags: Annotated[str | None, Depends(submitted_tags)],
    transcript: Annotated[str, Form(max_length=100_000)] = "",
    subject: Annotated[str, Form(max_length=100)] = "",
) -> Response:
    if not request.app.state.library.update(page_id, page_title(title), subject.strip(), transcript, tags=tags):
        raise HTTPException(404, "Page not found.")
    return Response(status_code=204)


@app.get("/pages")
def list_pages(
    request: Request, q: str = "", subject: str = "", mode: Literal["keyword", "meaning"] = "keyword", tag: str = "",
) -> list[dict[str, str]]:
    library = request.app.state.library
    if mode == "keyword" or not q.strip():
        return library.search(q.strip(), subject.strip(), tag)
    try:
        return search_model().rank(q.strip(), library.search("", subject.strip(), tag))
    except (ImportError, FileNotFoundError) as error:
        raise HTTPException(503, "Set up the local semantic search model first.") from error


@app.get("/pages/{page_id}")
def saved_page(request: Request, page_id: UUID, response: Response) -> dict[str, str]:
    page = request.app.state.library.page(page_id)
    if page is None:
        raise HTTPException(404, "Page not found.")
    response.headers["Cache-Control"] = "no-store"
    return page


@app.put("/pages/{page_id}/scan")
def replace_saved_scan(
    request: Request, page_id: UUID, scan: UploadFile,
    title: Annotated[str, Form(min_length=1, max_length=160)],
    updated_at: Annotated[str, Form(max_length=40)],
    tags: Annotated[str | None, Depends(submitted_tags)],
    transcript: Annotated[str, Form(max_length=100_000)] = "",
    subject: Annotated[str, Form(max_length=100)] = "",
    appearance: Annotated[ScanAppearance | None, Form()] = None,
) -> dict[str, str]:
    title = page_title(title)
    check_png(scan)
    revision = request.app.state.library.replace_scan(
        page_id, title, subject.strip(), transcript, scan.file.read(), updated_at, tags=tags, appearance=appearance,
    )
    if revision is None:
        raise HTTPException(409, "The saved page changed or was removed. Reopen it from the library.")
    return {"updated_at": revision}


@app.get("/subjects")
def list_subjects(request: Request) -> list[str]:
    return request.app.state.library.subjects()


@app.get("/tags")
def list_tags(request: Request) -> list[str]:
    return request.app.state.library.tags()


@app.get("/library.sqlite3")
def library_backup(request: Request) -> FileResponse:
    descriptor, filename = mkstemp(prefix="notelens-backup-", suffix=".sqlite3")
    os.close(descriptor)
    path = Path(filename)
    try:
        request.app.state.library.backup(path)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return FileResponse(
        path, filename="notelens-library.sqlite3", media_type=BACKUP_MEDIA_TYPE,
        headers={"Cache-Control": "no-store"}, background=BackgroundTask(path.unlink, missing_ok=True),
    )


@app.post("/library/restore")
async def restore_library(request: Request) -> dict[str, int]:
    if request.headers.get("Content-Type") != BACKUP_MEDIA_TYPE:
        raise HTTPException(415, "Choose a NoteLens library backup.")
    size_message = "Choose a library backup no larger than 1 GiB."
    content_length = request.headers.get("Content-Length", "")
    if content_length.isdecimal() and int(content_length) > MAX_BACKUP_BYTES:
        raise HTTPException(413, size_message)

    with TemporaryDirectory(prefix="notelens-restore-") as directory:
        path = Path(directory) / "backup.sqlite3"
        size = 0
        async with await anyio.open_file(path, "wb") as backup:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_BACKUP_BYTES:
                    raise HTTPException(413, size_message)
                await backup.write(chunk)
        try:
            added, skipped = await run_in_threadpool(request.app.state.library.restore, path)
        except InvalidBackup as error:
            raise HTTPException(400, str(error)) from error
    return {"added": added, "skipped": skipped}


@app.delete("/pages/{page_id}", status_code=204)
def remove_page(request: Request, page_id: UUID) -> Response:
    if not request.app.state.library.remove(page_id):
        raise HTTPException(404, "Page not found.")
    return Response(status_code=204)


@app.get("/pages/{page_id}/image")
def page_image(request: Request, page_id: UUID) -> Response:
    png = request.app.state.library.image(page_id)
    if png is None:
        raise HTTPException(404, "Page not found.")
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/pages/{page_id}/original")
def page_original(request: Request, page_id: UUID) -> Response:
    original = request.app.state.library.original(page_id)
    if original is None:
        raise HTTPException(404, "No original photo is saved for this page.")
    data, image_format = original
    media_type, suffix = PHOTO_DOWNLOADS[image_format]
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="notelens-original.{suffix}"',
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    })


def pdf_attachment(pdf: bytes | None, filename: str) -> Response:
    if pdf is None:
        raise HTTPException(404, "No pages match this export.")
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "no-store",
    })


@app.post("/scan/document.pdf")
def scanned_document_pdf(
    scans: Annotated[list[UploadFile], File(min_length=1, max_length=MAX_DOCUMENT_PAGES)],
    transcripts: Annotated[list[str] | None, Form()] = None,
    include_text: bool = False,
    compact: bool = False,
) -> Response:
    if sum(scan.size or 0 for scan in scans) > MAX_DOCUMENT_BYTES:
        raise HTTPException(413, "Keep the PDF's scans under 64 MiB in total.")
    texts = transcripts if transcripts is not None else [""] * len(scans)
    if len(texts) != len(scans) or any(len(text) > 100_000 for text in texts):
        raise HTTPException(422, "Provide up to 100,000 characters of text per scan.")
    for scan in scans:
        check_png(scan)
    pages = ((scan.file.read(), text) for scan, text in zip(scans, texts, strict=True))
    try:
        return pdf_attachment(export_scans(pages, include_text=include_text, compact=compact), "notelens-document.pdf")
    except (OSError, ValueError) as error:
        raise HTTPException(400, "One of the scans could not be included in the PDF.") from error


@app.get("/pages/{page_id}/pdf")
def page_pdf(request: Request, page_id: UUID, include_text: bool = False, compact: bool = False) -> Response:
    library = request.app.state.library
    with closing(library.ordered_pdf_pages([str(page_id)])) as scans:
        pdf = export_scans(scans, include_text=include_text, compact=compact)
    if pdf is None:
        raise HTTPException(404, "Page not found.")
    return pdf_attachment(pdf, "notelens-page.pdf")


@app.post("/library/selection.pdf")
def selected_pages_pdf(
    request: Request, page_ids: Annotated[list[UUID], Body(min_length=1)], include_text: bool = False, compact: bool = False,
) -> Response:
    if len(set(page_ids)) != len(page_ids):
        raise HTTPException(422, "Select each page once.")
    library = request.app.state.library
    try:
        with closing(library.ordered_pdf_pages([str(page_id) for page_id in page_ids], require_all=True)) as scans:
            return pdf_attachment(export_scans(scans, include_text=include_text, compact=compact), "notelens-selection.pdf")
    except KeyError as error:
        raise HTTPException(404, "A selected page was removed. Refresh your selection and try again.") from error


@app.get("/library.pdf")
def library_pdf(
    request: Request, q: str = "", subject: str = "", mode: Literal["keyword", "meaning"] = "keyword",
    include_text: bool = False, tag: str = "", compact: bool = False,
) -> Response:
    library = request.app.state.library
    if mode == "meaning" and q.strip():
        pages = list_pages(request, q, subject, mode, tag)
        images = library.ordered_pdf_pages([page["id"] for page in pages])
    else:
        images = library.matching_pdf_pages(q.strip(), subject.strip(), tag)
    with closing(images) as scans:
        return pdf_attachment(export_scans(scans, include_text=include_text, compact=compact), "notelens-library.pdf")
