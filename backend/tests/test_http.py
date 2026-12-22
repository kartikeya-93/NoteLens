from contextlib import closing
from email import policy
from email.parser import BytesParser
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import cv2
import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageOps
from pypdf import PdfReader

from backend.app.main import BACKUP_MEDIA_TYPE, app
from backend.app.pipeline.images import encode_scan_png
from backend.app.pipeline.scan import clean_page, straighten
from backend.app.services.library import Library


def photo_png() -> bytes:
    image = Image.new("RGB", (480, 560), "#272423")
    draw = ImageDraw.Draw(image)
    draw.polygon([(105, 85), (390, 65), (420, 475), (65, 505)], fill="white")
    draw.text((160, 180), "Graph theory", fill="black")
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


class HttpTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        path = self.directory / "active.sqlite3"
        self.enterContext(patch.dict("os.environ", {"NOTELENS_LIBRARY_PATH": str(path), "NOTELENS_OCR_ENGINE": "tesseract"}))
        os.environ.pop("NOTELENS_ACCESS_PASSWORD", None)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.http = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ))
        self.original = photo_png()

    async def scan(self, **fields):
        return await self.http.post(
            "/scan", data=fields, files={"photo": ("photo.png", self.original, "image/png")},
        )

    async def test_color_and_original_tones_match_the_crop_and_save_the_appearance(self):
        photo = Image.new("RGB", (460, 540), "#27342f")
        draw = ImageDraw.Draw(photo)
        draw.rectangle((65, 50, 390, 485), fill="#efecea")
        draw.rectangle((130, 96, 325, 126), fill="#f5dc49")
        draw.line((136, 155, 300, 181), fill="#303fb2", width=6)
        original = BytesIO()
        photo.save(original, "PNG")
        self.original = original.getvalue()

        clean = await self.scan(rotation="90")
        color = await self.scan(rotation="90", appearance="color")
        unfiltered = await self.scan(rotation="90", appearance="original")
        self.assertEqual(clean.status_code, 200)
        self.assertEqual(color.status_code, 200)
        self.assertEqual(unfiltered.status_code, 200)
        self.assertEqual(color.headers["x-page-corners"], clean.headers["x-page-corners"])
        self.assertEqual(unfiltered.headers["x-page-corners"], clean.headers["x-page-corners"])
        grayscale = Image.open(BytesIO(clean.content))
        rendered = Image.open(BytesIO(color.content))
        self.assertEqual(rendered.size, grayscale.size)
        self.assertEqual((grayscale.mode, rendered.mode), ("L", "RGB"))
        rgb = np.asarray(rendered).astype(np.int16)
        self.assertGreater(np.count_nonzero((rgb[:, :, 0] - rgb[:, :, 2]) > 80), 1_000)
        self.assertGreater(np.count_nonzero((rgb[:, :, 2] - rgb[:, :, 0]) > 80), 500)

        route = f"/pages/{uuid4()}"
        result = await self.http.put(route, data={"title": "Colored notes", "appearance": "color"}, files={
            "scan": ("scan.png", color.content, "image/png"),
        })
        self.assertEqual(result.status_code, 204)
        await self.http.patch(route, data={"title": "Edited colored notes"})
        self.assertEqual((await self.http.get(route)).json()["appearance"], "color")
        self.assertEqual((await self.http.get(route + "/image")).content, color.content)

    def test_png_encoder_bounds_noisy_color_pages_for_upload(self):
        pixels = np.random.default_rng(19).integers(0, 256, (160, 190, 3), dtype=np.uint8)
        with patch("backend.app.pipeline.images.MAX_UPLOAD_BYTES", 16_000):
            png, image = encode_scan_png(Image.fromarray(pixels))
        self.assertLessEqual(len(png.getvalue()), 16_000)
        self.assertLess(image.width, 190)
        self.assertEqual(Image.open(png).mode, "RGB")

    async def test_compact_pdf_keeps_search_text_and_page_order(self):
        random = np.random.default_rng(15)
        image = Image.fromarray(random.integers(182, 256, (2100, 1600, 3), dtype=np.uint8))
        ImageDraw.Draw(image).text((100, 200), "Notebook page", fill="#21308a")
        png = BytesIO()
        image.save(png, "PNG")
        files = [("scans", ("page.png", png.getvalue(), "image/png")) for _ in range(2)]
        files.extend([("transcripts", (None, "First page")), ("transcripts", (None, "Second page"))])
        full = await self.http.post("/scan/document.pdf?include_text=true", files=files)
        small = await self.http.post("/scan/document.pdf?include_text=true&compact=true", files=files)
        self.assertEqual((full.status_code, small.status_code), (200, 200))
        self.assertLess(len(small.content), len(full.content) * 0.65)
        pages = PdfReader(BytesIO(small.content)).pages
        self.assertEqual(len(pages), 2)
        self.assertIn("First page", pages[0].extract_text())
        self.assertIn("Second page", pages[1].extract_text())

    async def test_revision_search_collects_passages_and_highlights_a_source_line(self):
        library = app.state.library
        page_id = uuid4()
        excerpt = "Every cut separates vertices into two sets."
        library.save(page_id, "Lecture 8", f"Definitions\n{excerpt}\n\nSpanning trees.", self.original, "Graph Theory")
        library.save(uuid4(), "Circuits", "A cut separates signal paths.", self.original, "Electronics")
        library.save(uuid4(), "Connectivity diagram", "", self.original, "Graph Theory")

        topic = (await self.http.post("/revision/topics", json={
            "name": "  Cut ", "subject": "Graph Theory",
        })).json()
        duplicate = await self.http.post("/revision/topics", json={"name": "cut", "subject": "graph theory"})
        self.assertEqual(duplicate.json()["id"], topic["id"])
        detail_url = f"/revision/topics/{topic['id']}"
        results = await self.http.get("/revision/search", params={
            "q": "What separates vertices?", "subject": topic["subject"], "mode": "keywords",
        })
        match, = results.json()["results"]
        self.assertEqual(match["page_id"], str(page_id))
        self.assertIn(excerpt, match["excerpt"])
        self.assertIn("vertices", match["matches"])
        with patch("backend.app.services.passages.search_model", side_effect=FileNotFoundError):
            meaning = await self.http.get("/revision/search", params={
                "q": "cut", "subject": topic["subject"], "mode": "meaning",
            })
        self.assertEqual(meaning.json()["mode"], "keywords")
        whole_scan, = (await self.http.get("/revision/search", params={
            "q": "Connectivity diagram", "mode": "keywords",
        })).json()["results"]
        self.assertEqual(whole_scan["excerpt"], "")

        saved = await self.http.post(f"{detail_url}/passages", json=match)
        repeated = await self.http.post(f"{detail_url}/passages", json=match)
        self.assertEqual(saved.json(), repeated.json())
        self.assertEqual((await self.http.post(f"{detail_url}/passages", json={
            "page_id": str(page_id), "excerpt": "Content absent from the notes.",
        })).status_code, 409)
        topics = (await self.http.get("/revision/topics")).json()
        self.assertEqual((topics[0]["saved_count"], topics[0]["matching_pages"]), (1, 1))
        stored, = (await self.http.get(detail_url)).json()["passages"]
        self.assertEqual(stored["excerpt"], match["excerpt"])

        source_url = f"/revision/pages/{page_id}"
        preview = await self.http.get(source_url + "/preview", params={"small": True})
        self.assertEqual(preview.headers["content-type"], "image/jpeg")
        self.assertLessEqual(max(Image.open(BytesIO(preview.content)).size), 360)
        request = {"excerpt": stored["excerpt"], "revision": preview.headers["x-page-revision"]}
        fragments = [
            {"text": "A separate drawing", "confidence": 0.9, "x": 0.1, "y": 0.8, "width": 0.4, "height": 0.1},
            {"text": excerpt, "confidence": 0.9, "x": 0.2, "y": 0.5, "width": 0.5, "height": 0.1},
        ]
        with patch.object(app.state.ocr, "recognize_fragments", return_value=[fragments]):
            location = await self.http.post(source_url + "/locate", json=request)
        box, = location.json()["boxes"]
        self.assertAlmostEqual(box["x"], 0.2)
        self.assertAlmostEqual(box["y"], 0.45)
        library.update(page_id, "Lecture 8", "Graph Theory", "The transcript has been corrected.")
        self.assertEqual((await self.http.post(source_url + "/locate", json=request)).status_code, 409)
        stored, = (await self.http.get(detail_url)).json()["passages"]
        self.assertTrue(stored["excerpt_changed"])
        self.assertTrue(library.remove(page_id))
        self.assertEqual((await self.http.get(detail_url)).json()["passages"], [])

    async def test_revision_reads_blank_scans_and_preserves_later_transcript_edits(self):
        library = app.state.library
        unread_id, edited_id = uuid4(), uuid4()
        library.save(unread_id, "Reading list", " \u00a0", self.original, "Graph Theory")
        library.save(edited_id, "Tutorial", "", self.original, "Graph Theory")
        self.assertCountEqual((await self.http.get("/revision/unread")).json(), [str(unread_id), str(edited_id)])

        transcript = "Cut vertices occur in this example."
        with patch.object(app.state.ocr, "recognize", return_value=[transcript]) as recognize:
            read_url = f"/revision/pages/{unread_id}/read"
            self.assertEqual((await self.http.post(read_url)).json(), {"status": "added"})
            self.assertEqual((await self.http.post(read_url)).json(), {"status": "skipped"})
            recognize.assert_called_once()
        self.assertEqual(library.image(unread_id), self.original)
        result, = (await self.http.get("/revision/search", params={
            "q": "cut vertices", "mode": "keywords",
        })).json()["results"]
        self.assertEqual(result["excerpt"], transcript)
        self.assertEqual((await self.http.get("/revision/unread")).json(), [str(edited_id)])

        def edit_while_reading(_image):
            library.update(edited_id, "Tutorial", "Graph Theory", "A corrected transcript.")
            return ["The delayed OCR result."]

        with patch.object(app.state.ocr, "recognize", side_effect=edit_while_reading):
            response = await self.http.post(f"/revision/pages/{edited_id}/read")
        self.assertEqual(response.json(), {"status": "skipped"})
        self.assertEqual(library.page(edited_id)["transcript"], "A corrected transcript.")
        self.assertEqual((await self.http.get("/revision/unread")).json(), [])

    async def test_revision_keeps_context_after_an_ocr_line_with_the_match(self):
        transcript = "Notes from this morning\nThe transmitter was put in the next room.\nWatson was stationed\nwith the receiver by the door."
        app.state.library.save(uuid4(), "Lab notes", transcript, self.original)
        response = await self.http.get("/revision/search", params={"q": "Watson", "mode": "keywords"})
        passage = response.json()["results"][0]["excerpt"]
        self.assertIn("Watson was stationed\nwith the receiver by the door.", passage)
        self.assertIn(passage, transcript)

        last_page = "They placed the receiver near the door.\nThen I called to Watson."
        app.state.library.save(uuid4(), "Experiment log", last_page, self.original, "Engineering")
        response = await self.http.get("/revision/search", params={"q": "Watson", "mode": "keywords", "subject": "Engineering"})
        self.assertEqual(response.json()["results"][0]["excerpt"], last_page)

    async def test_revision_topics_restore_with_library_and_merge_under_existing_topic(self):
        library = app.state.library
        page_id = uuid4()
        excerpt = "A graph is connected when paths join every pair of vertices."
        library.save(page_id, "Lecture 7", excerpt, self.original, "Graph Theory")
        labels = {"name": "Connectivity", "subject": "Graph Theory"}
        original_topic = (await self.http.post("/revision/topics", json=labels)).json()["id"]
        attachment = {"page_id": str(page_id), "excerpt": excerpt}
        original_url = f"/revision/topics/{original_topic}/passages"
        saved = await self.http.post(original_url, json=attachment)
        self.assertEqual(saved.status_code, 200)
        review_url = f"{original_url}/{saved.json()['id']}/review"
        self.assertEqual((await self.http.put(review_url, json={"rating": "again"})).status_code, 204)
        backup = (await self.http.get("/library.sqlite3")).content
        self.assertEqual((await self.http.delete(f"/revision/topics/{original_topic}")).status_code, 204)
        new_topic = (await self.http.post("/revision/topics", json=labels)).json()["id"]
        with patch.object(app.state, "access_password", "revision-test"):
            rejected = await self.http.get("/revision/topics")
            self.assertEqual(rejected.status_code, 401)
        library.update(page_id, "Edited lecture 7", "Graph Theory", excerpt)

        headers = {"Content-Type": BACKUP_MEDIA_TYPE}
        for _ in range(2):
            restored = await self.http.post("/library/restore", content=backup, headers=headers)
            self.assertEqual(restored.json(), {"added": 0, "skipped": 1})
        listed, = (await self.http.get("/revision/topics")).json()
        self.assertEqual(listed["id"], new_topic)
        self.assertEqual(listed["missed_count"], 1)
        detail_url = f"/revision/topics/{new_topic}"
        passage, = (await self.http.get(detail_url)).json()["passages"]
        self.assertEqual(passage["title"], "Edited lecture 7")
        self.assertEqual(passage["excerpt"], excerpt)
        self.assertEqual(passage["review_state"], "again")
        review_url = f"{detail_url}/passages/{passage['id']}/review"
        self.assertEqual((await self.http.put(review_url, json={"rating": "easy"})).status_code, 422)
        self.assertEqual((await self.http.put(review_url, json={"rating": "got_it"})).status_code, 204)
        await self.http.post("/library/restore", content=backup, headers=headers)
        self.assertEqual((await self.http.get(detail_url)).json()["passages"][0]["review_state"], "got_it")
        self.assertEqual((await self.http.get("/revision/topics")).json()[0]["missed_count"], 0)
        renamed = await self.http.patch(detail_url, json={"name": "Paths and cuts", "subject": "Graph Theory"})
        self.assertEqual(renamed.status_code, 204)
        self.assertEqual((await self.http.get(detail_url)).json()["name"], "Paths and cuts")
        removed = await self.http.delete(f"{detail_url}/passages/{passage['id']}")
        self.assertEqual(removed.status_code, 204)
        self.assertEqual((await self.http.get(detail_url)).json()["passages"], [])
        self.assertEqual(library.image(page_id), self.original)

    async def test_revision_restores_topics_from_before_review_and_skips_whole_scans(self):
        library = app.state.library
        page_id = uuid4()
        excerpt = "A graph with no cycles is acyclic."
        library.save(page_id, "Definitions", excerpt, self.original)
        topic = (await self.http.post("/revision/topics", json={"name": "Graphs"})).json()
        detail_url = f"/revision/topics/{topic['id']}"
        for text in (excerpt, ""):
            saved = await self.http.post(f"{detail_url}/passages", json={"page_id": str(page_id), "excerpt": text})
        whole_scan = saved.json()["id"]
        review = await self.http.put(f"{detail_url}/passages/{whole_scan}/review", json={"rating": "again"})
        self.assertEqual(review.status_code, 404)

        backup = self.directory / "older-topics.sqlite3"
        library.backup(backup)
        with closing(sqlite3.connect(backup)) as connection, connection:
            connection.execute("ALTER TABLE revision_passages DROP COLUMN review_state")
            connection.execute("DROP TABLE revision_image_cards")
        await self.http.delete(detail_url)
        restored = await self.http.post("/library/restore", content=backup.read_bytes(), headers={"Content-Type": BACKUP_MEDIA_TYPE})
        self.assertEqual(restored.status_code, 200)
        passages = (await self.http.get(detail_url)).json()["passages"]
        self.assertCountEqual([passage["excerpt"] for passage in passages], [excerpt, ""])
        self.assertEqual([passage["review_state"] for passage in passages], ["", ""])

    async def test_hide_and_recall_keeps_the_answer_aligned_through_retake_and_restore(self):
        library = app.state.library
        page_id, card_id = uuid4(), uuid4()
        photo = Image.new("RGB", (600, 900), "white")
        ImageDraw.Draw(photo).rectangle((480, 13, 590, 84), fill="red")
        buffer = BytesIO()
        photo.save(buffer, "PNG")
        library.save(page_id, "Handwritten diagram", "", buffer.getvalue(), "Physics")
        source_url = f"/revision/pages/{page_id}/preview"
        original = await self.http.get(source_url)
        request = {
            "id": str(card_id), "page_id": str(page_id), "revision": original.headers["x-page-revision"],
            "new_topic": {"name": "Wave diagrams", "subject": "Physics"}, "prompt": "What is the label?",
            "mask": {"x": 0.8, "y": 0.01, "width": 0.19, "height": 0.09},
        }
        invalid = await self.http.post("/revision/image-cards", json={**request, "mask": {**request["mask"], "x": 0.99}})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual((await self.http.get("/revision/topics")).json(), [])
        created = await self.http.post("/revision/image-cards", json=request)
        self.assertEqual(created.status_code, 200)
        self.assertEqual((await self.http.post("/revision/image-cards", json=request)).json(), created.json())
        topic = created.json()["topic_id"]
        detail_url = f"/revision/topics/{topic}"
        card_url = f"{detail_url}/image-cards/{card_id}"
        card, = (await self.http.get(detail_url)).json()["image_cards"]
        self.assertEqual(card["prompt"], "What is the label?")
        self.assertEqual(card["page_id"], str(page_id))

        snapshot = await self.http.get(f"{card_url}/image")
        self.assertEqual(snapshot.headers["content-type"], "image/jpeg")
        image = Image.open(BytesIO(snapshot.content))
        mask = card["mask"]
        point = (int((mask["x"] + mask["width"] / 2) * image.width), int((mask["y"] + mask["height"] / 2) * image.height))
        self.assertGreater(image.getpixel(point)[0] - image.getpixel(point)[1], 130)
        self.assertLess(image.width, photo.width)
        self.assertLess(image.height, photo.height)

        self.assertEqual((await self.http.put(f"{card_url}/review", json={"rating": "again"})).status_code, 204)
        listed, = (await self.http.get("/revision/topics")).json()
        self.assertEqual((listed["saved_count"], listed["missed_count"]), (1, 1))
        revision = request["revision"]
        self.assertIsNotNone(library.replace_scan(page_id, "Recropped diagram", "Physics", "", self.original, revision))
        stale = await self.http.post("/revision/image-cards", json={**request, "id": str(uuid4())})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual((await self.http.get(f"{card_url}/image")).content, snapshot.content)

        backup = (await self.http.get("/library.sqlite3")).content
        self.assertEqual((await self.http.delete(card_url)).status_code, 204)
        self.assertEqual((await self.http.get(f"{card_url}/image")).status_code, 404)
        restored = await self.http.post("/library/restore", content=backup, headers={"Content-Type": BACKUP_MEDIA_TYPE})
        self.assertEqual(restored.status_code, 200)
        restored_card, = (await self.http.get(detail_url)).json()["image_cards"]
        self.assertEqual(restored_card["review_state"], "again")
        self.assertEqual(restored_card["mask"], mask)
        self.assertEqual((await self.http.get(f"{card_url}/image")).content, snapshot.content)
        self.assertTrue(library.remove(page_id))
        self.assertEqual((await self.http.get(detail_url)).json()["image_cards"], [])

    async def test_hosted_password_protects_library_and_preserves_same_origin_requests(self):
        auth = ("notelens", "hosted-test-password")
        with patch.object(app.state, "access_password", auth[1]):
            for path in ("/", "/pages", "/library.sqlite3", "/manifest.webmanifest"):
                with self.subTest(path=path):
                    response = await self.http.get(path)
                    self.assertEqual(response.status_code, 401)
                    self.assertEqual(response.headers["WWW-Authenticate"], 'Basic realm="NoteLens"')
            self.assertEqual((await self.http.get("/healthz")).json(), {"status": "ok"})
            self.assertEqual((await self.http.get("/pages", auth=("notelens", "wrong"))).status_code, 401)
            response = await self.http.get("/pages", auth=auth)
            self.assertEqual(response.json(), [])
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            source = {"photo": ("photo.png", self.original, "image/png")}
            blocked = await self.http.post("/scan", auth=auth, files=source, headers={"Origin": "https://other.test"})
            self.assertEqual(blocked.status_code, 403)
            scanned = await self.http.post("/scan", auth=auth, files=source, headers={"Origin": "http://testserver"})
            self.assertEqual(scanned.status_code, 200)
            self.assertEqual(scanned.headers["X-Page-Detected"], "true")
            self.assertEqual((await self.http.get("/library.sqlite3", auth=auth)).status_code, 200)

    async def test_scan_preview_rotation_and_manual_crop(self):
        image = await self.http.post("/preview", files={"photo": ("photo.png", self.original, "image/png")})
        self.assertEqual(image.status_code, 200)
        self.assertEqual(Image.open(BytesIO(image.content)).size, (480, 560))

        scan = await self.scan()
        self.assertEqual(scan.status_code, 200)
        self.assertEqual(scan.headers["X-Page-Detected"], "true")
        turned = await self.scan(rotation="90")
        self.assertEqual(turned.status_code, 200)
        expected = Image.open(BytesIO(scan.content)).transpose(Image.Transpose.ROTATE_270)
        self.assertEqual(Image.open(BytesIO(turned.content)).tobytes(), expected.tobytes())

        manual = await self.scan(corners="[[0.2,0.15],[0.8,0.15],[0.8,0.85],[0.2,0.85]]")
        self.assertEqual(manual.status_code, 200)
        self.assertEqual(manual.headers["X-Page-Detected"], "false")
        self.assertIn("X-Page-Corners", manual.headers)
        invalid = await self.scan(corners="[[0,0],[1,1],[1,0],[0,1]]")
        self.assertEqual(invalid.status_code, 422)

    async def test_optional_scan_bundle_keeps_full_png_and_bounds_phone_previews(self):
        jpeg = BytesIO()
        with Image.open(BytesIO(self.original)) as photo:
            exif = photo.getexif()
            exif[274] = 6
            photo.resize((1440, 1680)).save(jpeg, format="JPEG", exif=exif)
        files = {"photo": ("camera.jpg", jpeg.getvalue(), "image/jpeg")}
        plain = await self.http.post("/scan", files=files)
        bundle = await self.http.post("/scan", data={"previews": "true"}, files=files)
        self.assertEqual(bundle.status_code, 200)
        self.assertEqual(bundle.headers["x-page-corners"], plain.headers["x-page-corners"])
        message = BytesParser(policy=policy.default).parsebytes(
            f'Content-Type: {bundle.headers["content-type"]}\r\n\r\n'.encode() + bundle.content,
        )
        parts = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                 for part in message.iter_parts()}
        self.assertEqual(parts["scan"], plain.content)
        with Image.open(BytesIO(parts["original"])) as original, Image.open(BytesIO(parts["cleaned"])) as cleaned:
            self.assertEqual(original.size, (1400, 1200))
            self.assertEqual(original.format, "JPEG")
            self.assertLessEqual(max(cleaned.size), 1400)

    async def test_ocr_reads_the_cleaned_scan_or_an_oriented_original_with_optional_crop(self):
        scan = await self.scan()
        jpeg = BytesIO()
        with Image.open(BytesIO(self.original)) as image:
            exif = image.getexif()
            exif[274] = 6
            image.save(jpeg, format="JPEG", exif=exif)
        with Image.open(jpeg) as image:
            oriented = ImageOps.exif_transpose(image)
        expected_original = oriented.transpose(Image.Transpose.ROTATE_270)
        left, top, right, bottom = 90, 80, 420, 350
        crop = json.dumps([
            [x / (oriented.width - 1), y / (oriented.height - 1)]
            for x, y in [(left, top), (right, top), (right, bottom), (left, bottom)]
        ])
        raw_gray = cv2.cvtColor(np.asarray(oriented), cv2.COLOR_RGB2GRAY)
        expected_crop = Image.fromarray(raw_gray[top:bottom + 1, left:right + 1]).transpose(
            Image.Transpose.ROTATE_270,
        )

        inputs = []

        def recognize(path):
            with Image.open(path) as image:
                inputs.append((image.size, image.tobytes()))
            return ["Graph theory"]

        cleaned_file = ("scan.png", scan.content, "image/png")
        original_file = ("photo.jpg", jpeg.getvalue(), "image/jpeg")
        with patch.object(app.state.ocr, "recognize", side_effect=recognize) as ocr:
            cleaned = await self.http.post("/ocr", files={"scan": cleaned_file})
            original = await self.http.post("/ocr", data={"rotation": 90}, files={"photo": original_file})
            cropped = await self.http.post("/ocr", data={"rotation": 90, "corners": crop}, files={"photo": original_file})
            wrong_source = await self.http.post("/ocr", data={"corners": crop}, files={"scan": cleaned_file})
            invalid_crop = await self.http.post(
                "/ocr", data={"corners": "[[0,0],[1,1],[1,0],[0,1]]"}, files={"photo": original_file},
            )
            ambiguous = await self.http.post("/ocr", files={"scan": cleaned_file, "photo": original_file})
            missing = await self.http.post("/ocr")
        self.assertEqual(cleaned.status_code, 200)
        self.assertEqual(original.status_code, 200)
        self.assertEqual(cropped.status_code, 200)
        self.assertEqual(cleaned.json(), original.json())
        self.assertEqual(cropped.json(), original.json())
        with Image.open(BytesIO(scan.content)) as expected_scan:
            self.assertEqual(inputs[0], (expected_scan.size, expected_scan.tobytes()))
        self.assertEqual(inputs[1], (expected_original.size, expected_original.tobytes()))
        self.assertEqual(inputs[2], (expected_crop.size, expected_crop.tobytes()))
        self.assertEqual(wrong_source.status_code, 422)
        self.assertEqual(invalid_crop.status_code, 422)
        self.assertEqual(ambiguous.status_code, 422)
        self.assertEqual(missing.status_code, 422)
        self.assertEqual(ocr.call_count, 3)

    async def test_ocr_comparison_reads_the_same_rotated_crop_in_both_views(self):
        scan = await self.scan(rotation="90")
        corners = scan.headers["X-Page-Corners"]
        source = {"photo": ("photo.png", self.original, "image/png")}
        fields = {"rotation": "90", "corners": corners}
        original_views = []

        def recognize(path):
            with Image.open(path) as image:
                original_views.append(np.asarray(image).copy())
            return ["Graph theory"]

        comparisons = []

        def compare(cleaned, original, *, cropped):
            with Image.open(cleaned) as scan_image, Image.open(original) as original_image:
                comparisons.append((np.asarray(scan_image).copy(), np.asarray(original_image).copy(), cropped))
            return "Graph theory"

        with patch.object(app.state.ocr, "recognize", side_effect=recognize):
            await self.http.post("/ocr", data=fields, files=source)
        with patch.object(app.state.ocr, "recognize_handwriting", side_effect=compare):
            compared = await self.http.post("/ocr", data={**fields, "compare": "true"}, files=source)
            invalid = await self.http.post(
                "/ocr", data={"compare": "true"}, files={"scan": ("scan.png", scan.content, "image/png")},
            )

        self.assertEqual(compared.json(), {"text": "Graph theory"})
        self.assertEqual(invalid.status_code, 422)
        cleaned, raw, cropped = comparisons[0]
        self.assertTrue(cropped)
        np.testing.assert_array_equal(raw, original_views[0])
        with Image.open(BytesIO(self.original)) as photo:
            points = np.float32(np.array(json.loads(corners)) * [photo.width - 1, photo.height - 1])
            color_crop = straighten(np.asarray(photo), points)
        np.testing.assert_array_equal(cleaned, np.rot90(clean_page(np.rot90(raw), color=color_crop), -1))

    async def test_export_scans_to_pdf_without_saving_pages(self):
        landscape = BytesIO()
        with Image.open(BytesIO(self.original)) as photo:
            photo.transpose(Image.Transpose.ROTATE_90).save(landscape, format="PNG")
        response = await self.http.post("/scan/document.pdf", params={"include_text": "true"}, files=[
            ("scans", ("first.png", landscape.getvalue(), "image/png")),
            ("transcripts", (None, "First handwritten page")),
            ("scans", ("second.png", self.original, "image/png")),
            ("transcripts", (None, "")),
        ])
        self.assertEqual(response.status_code, 200, response.text[:200] if not response.is_success else "")
        self.assertEqual(response.headers["cache-control"], "no-store")
        pages = PdfReader(BytesIO(response.content)).pages
        self.assertEqual(len(pages), 2)
        self.assertGreater(pages[0].mediabox.width, pages[0].mediabox.height)
        self.assertLess(pages[1].mediabox.width, pages[1].mediabox.height)
        self.assertIn("First handwritten page", pages[0].extract_text())
        self.assertEqual(pages[1].extract_text(), "")
        self.assertEqual((await self.http.get("/pages")).json(), [])

    async def test_draft_pdf_rejects_invalid_uploads_and_checks_size_limits(self):
        file = ("scans", ("scan.png", self.original, "image/png"))
        invalid = await self.http.post(
            "/scan/document.pdf", files=[("scans", ("wrong.png", b"damaged", "image/png"))],
        )
        self.assertEqual(invalid.status_code, 400)
        mismatched = await self.http.post(
            "/scan/document.pdf", files=[file, file, ("transcripts", (None, "Only one transcript"))],
        )
        self.assertEqual(mismatched.status_code, 422)
        too_many = await self.http.post("/scan/document.pdf", files=[file] * 21)
        self.assertEqual(too_many.status_code, 422)
        with patch("backend.app.main.MAX_DOCUMENT_BYTES", len(self.original)):
            too_large = await self.http.post("/scan/document.pdf", files=[file, file])
        self.assertEqual(too_large.status_code, 413)

    async def test_library_keeps_images_and_can_export_and_back_up(self):
        scan = await self.scan()
        page_id = uuid4()
        path = f"/pages/{page_id}"
        saved = await self.http.put(
            path, data={"title": "Lecture", "subject": "Math", "transcript": "Edges connect vertices. Café Δ ℝ"},
            files={"scan": ("scan.png", scan.content, "image/png"),
                   "original": ("original.png", self.original, "image/png")},
        )
        self.assertEqual(saved.status_code, 204)
        found = await self.http.get("/pages", params={"q": "VERTICES", "subject": "math"})
        self.assertEqual([page["id"] for page in found.json()], [str(page_id)])
        self.assertEqual((await self.http.get(f"{path}/original")).content, self.original)
        self.assertEqual((await self.http.get(f"{path}/image")).content, scan.content)
        details = (await self.http.get(path)).json()
        replacement = await self.scan(rotation="90")
        fields = {
            "title": details["title"], "subject": details["subject"], "transcript": details["transcript"],
            "updated_at": details["updated_at"],
        }
        replacement_file = {"scan": ("rescan.png", replacement.content, "image/png")}
        updated = await self.http.put(f"{path}/scan", data=fields, files=replacement_file)
        self.assertEqual(updated.status_code, 200)
        self.assertNotEqual(updated.json()["updated_at"], details["updated_at"])
        self.assertEqual((await self.http.get(f"{path}/image")).content, replacement.content)
        self.assertEqual((await self.http.get(f"{path}/original")).content, self.original)
        stale = await self.http.put(f"{path}/scan", data=fields, files=replacement_file)
        self.assertEqual(stale.status_code, 409)
        pdf = await self.http.get("/library.pdf", params={"subject": "Math"})
        self.assertEqual(pdf.headers["content-type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertEqual(PdfReader(BytesIO(pdf.content)).pages[0].extract_text(), "")
        searchable = await self.http.get(f"{path}/pdf", params={"include_text": True})
        self.assertEqual(searchable.status_code, 200)
        self.assertIn("Edges connect vertices. Café Δ ℝ", PdfReader(BytesIO(searchable.content)).pages[0].extract_text())
        picked = await self.http.post("/library/selection.pdf", json=[str(page_id)])
        self.assertEqual(picked.status_code, 200)
        self.assertTrue(picked.content.startswith(b"%PDF"))
        repeated = await self.http.post("/library/selection.pdf", json=[str(page_id), str(page_id)])
        self.assertEqual(repeated.status_code, 422)

        backup = await self.http.get("/library.sqlite3")
        self.assertEqual(backup.status_code, 200)
        backup_path = self.directory / "backup.sqlite3"
        backup_path.write_bytes(backup.content)
        self.assertEqual((await self.http.delete(path)).status_code, 204)
        self.assertEqual((await self.http.get(f"{path}/image")).status_code, 404)
        missing = await self.http.post("/library/selection.pdf", json=[str(page_id)])
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(
            (await self.http.put(f"{path}/scan", data=fields, files=replacement_file)).status_code, 409,
        )
        self.assertEqual(Library(backup_path).original(page_id), (self.original, "PNG"))

    async def test_restore_merges_a_downloaded_backup_without_replacing_edits(self):
        active = app.state.library
        saved, edited = uuid4(), uuid4()
        active.save(saved, "Lecture", "Edited notes", self.original, "Math",
                    (self.original, "PNG"), tags="Revision")
        active.save(edited, "Earlier title", "", self.original)
        backup = (await self.http.get("/library.sqlite3")).content
        self.assertTrue(active.remove(saved))
        self.assertTrue(active.update(edited, "Current title", "", "Newer transcript"))
        current = active.page(edited)

        headers = {"Content-Type": BACKUP_MEDIA_TYPE}
        auth = ("notelens", "hosted-test-password")
        with patch.object(app.state, "access_password", auth[1]):
            unsigned = await self.http.post("/library/restore", headers=headers, content=backup)
            self.assertEqual(unsigned.status_code, 401)
            restored = await self.http.post("/library/restore", auth=auth, headers=headers, content=backup)
            self.assertEqual(restored.status_code, 200, restored.text)
            self.assertEqual(restored.json(), {"added": 1, "skipped": 1})
            repeated = await self.http.post("/library/restore", auth=auth, headers=headers, content=backup)
            self.assertEqual(repeated.json(), {"added": 0, "skipped": 2})
        self.assertEqual(active.page(edited), current)
        self.assertEqual(active.original(saved), (self.original, "PNG"))
        self.assertEqual(active.image(saved), self.original)
        self.assertEqual(active.search("Edited notes", "math", "revision")[0]["id"], str(saved))

    async def test_restore_accepts_an_older_backup_and_rejects_invalid_files_atomically(self):
        path = self.directory / "earlier.sqlite3"
        page_id = uuid4()
        with closing(sqlite3.connect(path)) as earlier, earlier:
            earlier.execute("""
                CREATE TABLE pages (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, transcript TEXT NOT NULL,
                    png BLOB NOT NULL, updated_at TEXT NOT NULL
                )
            """)
            earlier.execute(
                "INSERT INTO pages VALUES (?, 'Earlier page', 'Reference text', ?, '2026-12-19')",
                (str(page_id), self.original),
            )

        invalid_id = uuid4()
        with closing(sqlite3.connect(path)) as earlier, earlier:
            earlier.execute(
                "INSERT INTO pages VALUES (?, 'Damaged page', '', ?, '2026-12-19')",
                (str(invalid_id), b"unreadable scan"),
            )
        headers = {"Content-Type": BACKUP_MEDIA_TYPE}
        damaged = await self.http.post("/library/restore", headers=headers, content=path.read_bytes())
        self.assertEqual(damaged.status_code, 400)
        self.assertEqual((await self.http.get("/pages")).json(), [])

        with closing(sqlite3.connect(path)) as earlier, earlier:
            earlier.execute("DELETE FROM pages WHERE id=?", (str(invalid_id),))
        restored = await self.http.post("/library/restore", headers=headers, content=path.read_bytes())
        self.assertEqual(restored.json(), {"added": 1, "skipped": 0})
        details = (await self.http.get(f"/pages/{page_id}")).json()
        self.assertEqual(details["transcript"], "Reference text")
        self.assertEqual(details["tags"], "")
        self.assertEqual(details["original_format"], "")
        unrelated = await self.http.post("/library/restore", headers=headers, content=b"unrelated file")
        self.assertEqual(unrelated.status_code, 400)

    async def test_restore_enforces_its_size_limit_on_streamed_uploads(self):
        async def chunks():
            yield b"some "
            yield b"more bytes"

        with patch("backend.app.main.MAX_BACKUP_BYTES", 10):
            response = await self.http.post(
                "/library/restore", headers={"Content-Type": BACKUP_MEDIA_TYPE}, content=chunks(),
            )
        self.assertEqual(response.status_code, 413)
        self.assertEqual((await self.http.get("/pages")).json(), [])

    async def test_tags_survive_legacy_edits_and_control_search_and_export(self):
        page = f"/pages/{uuid4()}"
        fields = {"title": "Study notes", "subject": "Biology", "transcript": "Cell membranes"}
        scan_file = {"scan": ("scan.png", self.original, "image/png")}
        saved = await self.http.put(page, data={**fields, "tags": " Exam, exam,  Week  2 "}, files=scan_file)
        self.assertEqual(saved.status_code, 204, saved.text)
        details = (await self.http.get(page)).json()
        self.assertEqual(details["tags"], "Exam, Week 2")
        self.assertEqual((await self.http.get("/tags")).json(), ["Exam", "Week 2"])

        listing = await self.http.get("/pages", params={"q": "week 2", "tag": "EXAM", "subject": "biology"})
        self.assertEqual([row["id"] for row in listing.json()], [details["id"]])
        self.assertEqual((await self.http.get("/pages", params={"tag": "week"})).json(), [])
        exported = await self.http.get("/library.pdf", params={"tag": "exam", "include_text": True})
        self.assertEqual(exported.status_code, 200)
        self.assertIn("Cell membranes", PdfReader(BytesIO(exported.content)).pages[0].extract_text())

        edited = await self.http.patch(page, data=fields)
        self.assertEqual(edited.status_code, 204)
        rescan = {**fields, "updated_at": (await self.http.get(page)).json()["updated_at"]}
        replaced = await self.http.put(f"{page}/scan", data=rescan, files=scan_file)
        self.assertEqual(replaced.status_code, 200)
        self.assertEqual((await self.http.get(page)).json()["tags"], "Exam, Week 2")

        cleared = await self.http.patch(page, data={**fields, "tags": ""})
        self.assertEqual(cleared.status_code, 204)
        self.assertEqual((await self.http.get(page)).json()["tags"], "")
        self.assertEqual((await self.http.get("/library.pdf", params={"tag": "Exam"})).status_code, 404)
