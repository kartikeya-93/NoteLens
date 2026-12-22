"""Search, collect, and revisit passages from saved study scans."""

from io import BytesIO
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from PIL import Image
from pydantic import BaseModel, Field

from backend.app.services.passages import find_passages, locate_passage, topic_coverage
from backend.app.services.recall_images import recall_snapshot, valid_mask
from backend.app.services.revision_topics import topic_label


router = APIRouter(prefix="/revision", tags=["Revision"])


class TopicDetails(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    subject: str = Field(default="", max_length=100)

    def labels(self) -> tuple[str, str]:
        name = topic_label(self.name)
        if not name:
            raise HTTPException(422, "Enter a topic name.")
        return name, topic_label(self.subject)


class SavePassage(BaseModel):
    page_id: UUID
    excerpt: str = Field(default="", max_length=600)


class ReviewPassage(BaseModel):
    rating: Literal["again", "got_it"]


class FindOnScan(BaseModel):
    excerpt: str = Field(min_length=1, max_length=600)
    revision: str = Field(min_length=1, max_length=40)


class RecallMask(BaseModel):
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    width: float = Field(ge=0.006, le=1, allow_inf_nan=False)
    height: float = Field(ge=0.006, le=1, allow_inf_nan=False)


class SaveImageCard(BaseModel):
    id: UUID
    page_id: UUID
    revision: str = Field(min_length=1, max_length=40)
    prompt: str = Field(default="", max_length=200)
    mask: RecallMask
    topic_id: UUID | None = None
    new_topic: TopicDetails | None = None


@router.get("/search")
def search_revision(
    request: Request, q: Annotated[str, Query(min_length=1, max_length=240)],
    subject: str = "", mode: Literal["meaning", "keywords"] = "meaning",
) -> dict:
    pages = request.app.state.library.search("", subject.strip())
    results, matched_by = find_passages(q.strip(), pages, meaning=mode == "meaning")
    return {"results": results, "mode": matched_by}


@router.get("/topics")
def list_topics(request: Request) -> list[dict]:
    topics = request.app.state.revision.list()
    return topic_coverage(topics, request.app.state.library.search("")) if topics else []


@router.get("/unread")
def unread_scans(request: Request) -> list[str]:
    return request.app.state.library.unread_pages()


@router.post("/topics")
def create_topic(request: Request, details: TopicDetails) -> dict:
    return request.app.state.revision.create(*details.labels())


@router.get("/topics/{topic_id}")
def get_topic(request: Request, topic_id: UUID) -> dict:
    topic = request.app.state.revision.detail(topic_id)
    if topic is None:
        raise HTTPException(404, "Topic not found.")
    return topic


@router.patch("/topics/{topic_id}", status_code=204)
def update_topic(request: Request, topic_id: UUID, details: TopicDetails) -> Response:
    try:
        updated = request.app.state.revision.update(topic_id, *details.labels())
    except sqlite3.IntegrityError as error:
        raise HTTPException(409, "This subject already has a topic with that name.") from error
    if not updated:
        raise HTTPException(404, "Topic not found.")
    return Response(status_code=204)


@router.delete("/topics/{topic_id}", status_code=204)
def remove_topic(request: Request, topic_id: UUID) -> Response:
    if not request.app.state.revision.remove(topic_id):
        raise HTTPException(404, "Topic not found.")
    return Response(status_code=204)


@router.post("/topics/{topic_id}/passages")
def save_passage(request: Request, topic_id: UUID, passage: SavePassage) -> dict[str, str]:
    try:
        saved = request.app.state.revision.add_passage(topic_id, passage.page_id, passage.excerpt.strip())
    except KeyError as error:
        raise HTTPException(404, f"{error.args[0]} not found.") from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {"id": saved}


@router.delete("/topics/{topic_id}/passages/{passage_id}", status_code=204)
def remove_passage(request: Request, topic_id: UUID, passage_id: UUID) -> Response:
    if not request.app.state.revision.remove_passage(topic_id, passage_id):
        raise HTTPException(404, "Saved passage not found.")
    return Response(status_code=204)


@router.put("/topics/{topic_id}/passages/{passage_id}/review", status_code=204)
def review_passage(request: Request, topic_id: UUID, passage_id: UUID, review: ReviewPassage) -> Response:
    if not request.app.state.revision.review(topic_id, passage_id, review.rating):
        raise HTTPException(404, "This passage is unavailable for review.")
    return Response(status_code=204)


@router.post("/image-cards")
def save_image_card(request: Request, card: SaveImageCard) -> dict[str, str]:
    if (card.topic_id is None) == (card.new_topic is None):
        raise HTTPException(422, "Choose a topic or enter a new topic name.")
    new_topic = card.new_topic.labels() if card.new_topic else None
    mask = (card.mask.x, card.mask.y, card.mask.width, card.mask.height)
    if not valid_mask(mask):
        raise HTTPException(422, "Keep the answer box inside the scan.")
    source = request.app.state.library.image_revision(card.page_id)
    if source is None:
        raise HTTPException(404, "Source page not found.")
    png, revision = source
    if revision != card.revision:
        raise HTTPException(409, "The scan changed. Reopen Hide & Recall to select the answer again.")
    image, adjusted = recall_snapshot(png, mask)
    try:
        topic = request.app.state.revision.add_image_card(
            card.id, card.page_id, revision, card.prompt.strip(), image, adjusted,
            topic_id=card.topic_id, new_topic=new_topic,
        )
    except KeyError as error:
        raise HTTPException(404, f"{error.args[0]} not found.") from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return {"id": str(card.id), "topic_id": topic}


@router.get("/topics/{topic_id}/image-cards/{card_id}/image")
def image_for_review(request: Request, topic_id: UUID, card_id: UUID) -> Response:
    image = request.app.state.revision.study_image(topic_id, card_id)
    if image is None:
        raise HTTPException(404, "Study card not found.")
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.put("/topics/{topic_id}/image-cards/{card_id}/review", status_code=204)
def review_image_card(request: Request, topic_id: UUID, card_id: UUID, review: ReviewPassage) -> Response:
    if not request.app.state.revision.review_image(topic_id, card_id, review.rating):
        raise HTTPException(404, "Study card not found.")
    return Response(status_code=204)


@router.delete("/topics/{topic_id}/image-cards/{card_id}", status_code=204)
def remove_image_card(request: Request, topic_id: UUID, card_id: UUID) -> Response:
    if not request.app.state.revision.remove_image_card(topic_id, card_id):
        raise HTTPException(404, "Study card not found.")
    return Response(status_code=204)


@router.get("/pages/{page_id}/preview")
def source_preview(request: Request, page_id: UUID, small: bool = False) -> Response:
    source = request.app.state.library.image_revision(page_id)
    if source is None:
        raise HTTPException(404, "Source page not found.")
    png, revision = source
    limit = 360 if small else 1400
    buffer = BytesIO()
    with Image.open(BytesIO(png)) as image:
        image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
        image.convert("RGB").save(buffer, format="JPEG", quality=86)
    return Response(buffer.getvalue(), media_type="image/jpeg", headers={
        "X-Page-Revision": revision, "Cache-Control": "no-store",
    })


@router.post("/pages/{page_id}/locate")
def locate_on_scan(request: Request, page_id: UUID, selection: FindOnScan) -> dict:
    source = request.app.state.library.image_revision(page_id)
    if source is None:
        raise HTTPException(404, "Source page not found.")
    png, revision = source
    if revision != selection.revision:
        raise HTTPException(409, "The page changed. Close and reopen this scan.")

    try:
        with TemporaryDirectory(prefix="notelens-revision-") as temporary:
            image = Path(temporary) / "page.png"
            image.write_bytes(png)
            fragments, = request.app.state.ocr.recognize_fragments(image)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        raise HTTPException(503, "Page text recognition is unavailable. You can still view the source scan.") from error
    return {"boxes": locate_passage(selection.excerpt, fragments)}


@router.post("/pages/{page_id}/read")
def read_saved_scan(request: Request, page_id: UUID) -> dict[str, str]:
    library = request.app.state.library
    page = library.page(page_id)
    if page is None:
        raise HTTPException(404, "Source page not found.")
    if page["transcript"].strip():
        return {"status": "skipped"}
    source = library.image_revision(page_id)
    if source is None:
        raise HTTPException(404, "Source page not found.")
    png, revision = source
    if page["updated_at"] != revision:
        return {"status": "skipped"}

    try:
        with TemporaryDirectory(prefix="notelens-read-saved-") as temporary:
            image = Path(temporary) / "page.png"
            image.write_bytes(png)
            text, = request.app.state.ocr.recognize(image)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        raise HTTPException(503, "Text recognition is unavailable for this scan.") from error
    text = text.strip()
    if not text:
        return {"status": "empty"}
    saved = library.write_missing_transcript(page_id, revision, text[:100_000])
    return {"status": "added" if saved else "skipped"}
