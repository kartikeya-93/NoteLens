# NoteLens

NoteLens turns phone photos of handwritten study notes into clean scans and a searchable study library.

The local web app includes camera capture, automatic and manual cropping, OCR,
meaning search, and searchable PDF export. The OpenCV pipeline finds page edges,
corrects perspective, reduces shadows, and enhances ink.

[Evaluation results](docs/evaluation.md) · [Phone workflow demo](docs/notelens-phone-demo.webm)

## Stage 1 assumptions

- English text for the first version
- PWA web app
- Local OCR with Apple Vision on macOS or Tesseract where installed
- Equations are out of scope

## Dataset layout

- `data/raw/` contains source page photos.
- `data/ground_truth/` contains hand-typed transcripts. Filenames match the photo stem, for example `page-001.jpg` and `page-001.txt`.
- `data/dataset.csv` records metadata and assigns each page to `train`, `holdout`, or `uncoded`.

Recommended minimum:

- 100 photographs across bright, dim, angled, curved, and binding-condition variations
- 30 to 50 typed transcripts
- A holdout set that is not used while tuning the pipeline

## Create or update the manifest

```bash
python3 ml/create_dataset_manifest.py
```

This creates a local `data/dataset.csv` for every image in `data/raw/`. The
manifest, photos, transcripts, and generated scans stay outside Git.

Update `subject`, `condition`, and `split` for each row. Use `holdout` for pages that must remain unseen during tuning.

## Validate the dataset

```bash
python3 ml/validate_dataset.py
```

The validator reports:

- photo count
- transcript count
- missing transcripts
- holdout coverage
- whether the recommended minimums are reached

## Scan a photo locally

From the project root, activate the existing `.venv` or create one with
`python3 -m venv .venv`. Then run:

```bash
source .venv/bin/activate
python -m pip install -r ml/requirements.txt
python -m ml.scan_page data/raw/page-001.jpg results/page-001-clean.png
```

Replace `page-001.jpg` with a photo of your own. The scanner accepts JPEG, PNG,
HEIC, and WebP. It supports EXIF orientation for JPEG and container rotation
for HEIC. The command saves a grayscale PNG and prints the inferred corners
in the coordinates of the decoded, orientation-corrected photo. Automatic
cropping looks for page edges first, then checks bright paper regions and tries
smoothing fine detail around broken edges. It checks the contrast around the
outline to avoid cropping to printed boxes inside a page. Color contrast can
recover paper with faint grayscale edges. For large, straight-on pages, the
scanner can also join faint edge segments. When the page boundary is uncertain,
or several lines of writing appear outside the crop, NoteLens keeps the original
framing and still applies cleanup.

Use `--rotate 90`, `--rotate 180`, or `--rotate 270` to turn a finished scan
clockwise. To straighten a page manually, supply its four corners as pixel
coordinates, starting at the top left and proceeding clockwise. Coordinates
are measured from the upper-left pixel of the photo after metadata rotation.

```bash
python -m ml.scan_page data/raw/page-001.jpg results/page-001-manual.png \
  --corners 140 205 1125 145 1135 1570 30 1565
```

Replace the example coordinates with those of your page. If you combine
`--corners` and `--rotate`, the crop happens first.

Use these outputs to inspect the baseline on real notes before tuning it.
Page detection accuracy and OCR error rates require labeled photos.

## Try a browser upload

From the project root, start the local API:

```bash
.venv/bin/python -m pip install -r backend/requirements.txt
.venv/bin/python -m uvicorn backend.app.main:app --host 127.0.0.1
```

Open [NoteLens](http://127.0.0.1:8000/) for a short guide to Scan, Library,
and Revise. Select **Start a scan**, choose or drop a photo, and click
**Scan photo**. Compare the original with the result, then use **Download PNG**
to save it. Uploads can be up to 20 MiB and 25 megapixels.

To open NoteLens on a phone, connect both devices to the same Wi-Fi network. Start the server with
`--host YOUR_MAC_WIFI_IP` in place of `--host 127.0.0.1`, using the Mac's current
Wi-Fi address. Open `http://YOUR_MAC_WIFI_IP:8000/` on the phone, using the port
shown by the server. If the Mac receives a new address, update the phone link.

Use **Bulk import to library** to scan and save several photos under one
optional subject and set of tags. Each page takes its title from the filename. Select
**Read text during import** if you want an OCR draft for each page. The
importer shows which photos were saved and lets you retry failed files.

**Use camera** opens a live preview on localhost or over HTTPS when camera
access is available. It checks for low light, low detail, and pages that may
extend out of the frame. Other browsers can use their built-in camera picker
when supported. Taking a photo starts the scan and opens its review.

Choose **Single page** to scan a page, save it to the library, or download it.
Choose **Multiple pages** to build a PDF as you scan. Review the crop and use
**Retake** to replace the current photo if needed. **Scan next page** and
**Choose next photo** add the reviewed page and open the next capture. To
include recognized text, read and review it before moving on. Choose
**Finish PDF** after the last page, then reorder pages and download the file.
You can name the PDF and use **Smaller PDF for sharing** to reduce its size.
Choose **Start new PDF** after download to clear the draft and start again.
The draft holds up to 20 scans with a combined limit of 64 MiB. NoteLens
temporarily keeps the captured photo, PDF draft, and reviewed page in your
browser. Reloading restores the crop, rotation, appearance, page details, and
transcript edits. If the phone's camera does not hand
back the photo, take it in the Camera app and use **Choose photo**.

On localhost or an HTTPS deployment, supporting browsers can install NoteLens
as a standalone app. Use **Install NoteLens** if shown, or your browser's
install option. The installed interface can open offline. Scanning, OCR, and
library access still require the NoteLens server. The service worker caches
the interface files.

Use **Adjust crop** to move the four page corners with a pointer or the arrow
keys, then click **Apply crop**. After a crop, choose **Restore full photo** from
the preview to restore the entire photo while keeping cleanup and rotation.
When NoteLens keeps the full frame because an outline could cut off writing,
choose **Review crop** to start from the detected corners and adjust them.
Expand **Original photo** to see the page outline on the source image.
In the crop editor, **Use detected outline** returns to the automatic corners
so you can check them before applying the crop.
With Apple Vision enabled on the Mac, NoteLens can suggest an outline when
OpenCV cannot confirm the edges. It applies that crop automatically only when
multiple views agree and the crop passes the writing check. Scan cleanup uses
the photo's color channels to retain faint blue and other colored pen strokes
in the grayscale output.
Use **Appearance** below the scan to choose **Clean grayscale**, **Color**, or
**Original tones**. Color brightens the page while keeping colored ink and
highlights. Original tones applies the crop and rotation to the photo's original
colors and lighting. Changing appearance keeps your selected crop.
For formats the browser can't preview,
such as HEIC on some browsers, NoteLens generates a preview locally on the server.
Transcript edits stay in place. Save again to update an existing library entry.
Use **Rotate right** to turn the cleaned scan by 90 degrees while keeping its
crop and transcript. The rotation is included in downloads and library saves.

Click **Read text** on a cleaned scan to run local OCR. NoteLens defaults to
Apple Vision on macOS with Swift installed, and to Tesseract on other systems.
On macOS, NoteLens can put transcript lines in reading order when handwriting
is sideways or upside down or when two columns have a clear gap. **Read text**
and batch import compare the cleaned and uncleaned views of the same crop when
using Apple Vision. Tesseract reads the cleaned scan.
Select an engine with `NOTELENS_OCR_ENGINE=vision` or `NOTELENS_OCR_ENGINE=tesseract`
when starting the server. Tesseract requires the CLI and English language
data. Set `NOTELENS_TESSERACT_CMD` if the executable is outside your PATH.
Review the editable text and click **Download TXT** to
keep your corrections after leaving the page or starting another scan.
Choose **Read crop without cleanup** or **Read original photo** to compare a
second reading with the current draft. Select and copy individual passages, or
use **Replace transcript** to adopt the whole reading.

Enter a title, optional subject, and comma-separated tags, then click **Save to
library** to keep the PNG and current transcript together. Search by title, tag,
or transcript and filter by subject and an exact tag. Expand a saved page to
apply one of its tags as a filter or choose **Edit details** to update its
metadata and transcript. New library saves also keep the
original upload, available through **Download original**. The local SQLite library lives at
`results/library.sqlite3`. Set
`NOTELENS_LIBRARY_PATH` to use a different database file.

**Rescan original** opens a new workspace tab for a saved photo and carries
over its title, subject, and transcript. Use **Update saved page** to replace
the existing scan after adjusting the crop or rotation.

Use **Download PDF** on a saved page, or **Export shown pages as PDF** for
the current search and subject filter. The PDF follows the library's display
order and fits each scan to an A4 page with portrait or landscape orientation.
Turn on **Smaller PDFs for sharing** in **Export and backup** to use a more
compact image when it reduces the file size. The original saved scan stays at
its current resolution.
To choose your own order, check pages in the library, move them up or down in
**PDF selection**, and click **Download selected PDF**. The selection stays in
place while you change the library search or subject filter.
Check **Include searchable transcript text in PDFs** to embed each saved
transcript as an invisible text layer for PDF search and copy. Text selection
follows the transcript's reading order and uses approximate positions across
the scan. The PDF uses [DejaVu Sans](https://dejavu-fonts.github.io/) for this
layer and substitutes a replacement character when it cannot encode a
character. The full transcript remains available in your library.

**Download library backup** saves a snapshot of all library entries, including
their images and transcripts. To bring that backup into another NoteLens
installation, open **Library → Export and backup → Restore library backup**
and choose the downloaded SQLite file. Restore adds missing pages and keeps
the current version of any page already in the library. It accepts backups
up to 1 GiB. To open a larger backup as a library, point
`NOTELENS_LIBRARY_PATH` at a copy of the SQLite file when starting the server.
Use **Remove saved page** inside an entry to remove it from the current library.

### Search by meaning

For local semantic search, install the optional runtime and download the public
[MiniLM model](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2):

```bash
.venv/bin/python -m pip install -r backend/requirements-semantic.txt
.venv/bin/python -m ml.download_search_model
```

Choose **Meaning** in the library search. It ranks up to 20 related pages in
the selected subject using their titles and transcripts. Model setup downloads
weights only. Queries and note text are processed on your machine.

### Revise by Topic

Open **Revise** to search all your saved scans. **Read saved scans** makes older
pages without a transcript searchable. Save a result into an existing topic or
create a topic from it. A topic can have an optional subject that narrows its
search. Meaning search uses the local MiniLM model when available and falls
back to keywords otherwise.

Save a passage or an entire matching scan to the topic, then reopen it in the
topic's saved tab. **View source** opens the scan alongside the excerpt.
**Locate passage on scan** zooms to matching lines when the local OCR engine
finds them in the image. Use **Fit page** to return to the whole scan.

Use **Start review** to try recalling each saved
excerpt before revealing it. Open the scan from the answer to verify it against
the handwriting. Use **Again** or **Got it** to mark how well you recalled it.
**Review missed** starts a session with items you last marked **Again**.

### Hide & Recall

After saving a scan, tap **Hide & Recall**. You can also open a saved page in
**Library** or use **View source** in Revise to find the same action. Drag a box
over the answer, choose a topic, and save the card. A question is optional. Use
**Zoom in** to select small writing and **Scroll scan** to move around a zoomed
page. The saved card uses the image, which works for diagrams and equations
even when the page has no transcript.

Open the topic in **Revise** and select **Start review**. Reveal the writing
with **Show answer**, then choose **Again** or **Got it**. Image cards and text
passages share the same review session. Each image card keeps a copy of the
area around your answer, so the mask stays aligned if you recrop the source
page. Library backups include topics, passages, image cards, and their latest
ratings.

The workspace uses `POST /scan`, available in the [API reference](http://127.0.0.1:8000/docs).
The endpoint returns a PNG. `X-Page-Detected` reports whether an automatic crop
was applied. `X-Page-Corners` gives the corners of an applied crop, including a
manual one. `X-Page-Crop-Suggestion` gives corners to review when the original
frame was kept. The API returns each scan directly without adding it to the dataset.

### Start with Docker Compose

If Docker Compose is available, run `docker compose up --build` from the
project root and open [NoteLens](http://127.0.0.1:8000/). The container uses
Tesseract for OCR and stores the library in the `library` volume. Set
`NOTELENS_PORT` to use another local port. This library starts separately from
the one used by the virtual environment.

To set up semantic search in the container, run
`docker compose run --rm notelens python -m ml.download_search_model`.

### Use NoteLens without the Mac running

Run NoteLens on a cloud server with Docker Engine and the Compose plugin.
Point a public DNS hostname to the server's public IP and allow inbound TCP
ports 80 and 443 in the cloud network and the server firewall. The hosted
Compose file runs Caddy, which gets and renews the HTTPS certificate.

Create an `.env` file in the server's NoteLens checkout. Set
`NOTELENS_DOMAIN` to the hostname without a scheme or path and
`NOTELENS_ACCESS_PASSWORD` to a strong, unique ASCII password. The sign-in
username is `notelens`.

```bash
sudo docker compose -f compose.yaml -f compose.hosted.yaml up -d --build
```

On a Linux host that uses systemd, enable Docker at boot with
`sudo systemctl enable --now docker`. Docker restarts NoteLens and Caddy if
they exit and starts them again when Docker restarts, unless you stopped the
containers manually. Set an external uptime monitor to alert you if
`https://YOUR_HOSTNAME/healthz` stops responding.

Compose keeps the library in a named volume mounted at `/app/results`, so it
survives container restarts. For other deployment methods, mount persistent
storage at that path. The container listens on `PORT`, which defaults to
`8000`. An empty deployment starts with a fresh library. Transfer your notes
using **Restore library backup** from the hosted app. For backups larger than
1 GiB, place a copy at `/app/results/library.sqlite3` before starting the app.
The Docker image reads handwriting with Tesseract. For meaning search, run
`python -m ml.download_search_model` once with the persistent disk attached.

Open the hosted HTTPS URL in Chrome on Android and sign in. Use Chrome's
**Install** option to put NoteLens on the home screen.

## Run the tests

```bash
.venv/bin/python -m pip install -r backend/requirements-test.txt
.venv/bin/python -m unittest discover -s backend/tests -v
```

The HTTP tests use generated photos and a temporary library, independent of
your saved notes and OCR model setup.

## Compare OCR before and after cleanup

Use `--compare-inputs` to also score the uncleaned crop and the reading selected
by the app. The evaluator reports crop scores for pages with detected corners.

On macOS with Swift installed, add matching transcripts to
`data/ground_truth/`. From the project root, run:

```bash
.venv/bin/python ml/create_dataset_manifest.py
.venv/bin/python -m ml.evaluate_ocr
```

The comparison runs OCR locally on each labeled original and a fresh scan.
Use `--engine tesseract` for Tesseract or `--engine both` on a Mac with both
engines installed to compare them on the same pages. The report includes both
readings and their character error rates. The
score divides the total character edits by the total number of reference
characters after collapsing whitespace. Case and punctuation count.
Pass `--split holdout` to score only the pages assigned to that split, or
`--manifest path/to/samples.csv` to use a separate sample list.

## Measure automatic cropping

In the local `data/page_corners.json`, map each labeled manifest sample ID to
four pixel coordinates in top-left, top-right, bottom-right, bottom-left order.
Use `null` for a photo you expect to remain full-frame, such as a clipped page.
The coordinates refer to the photo after its orientation metadata is applied.

```json
{
  "page-001": [[120, 80], [1100, 100], [1150, 1550], [100, 1530]],
  "page-002": null
}
```

```bash
.venv/bin/python -m ml.evaluate_crop
```

A crop passes when the predicted and annotated polygons have an
intersection-over-union of at least 0.85. The report counts full-frame results
separately and includes the per-page overlap. Use `--split holdout` once you
have labeled photos that were kept aside during tuning.

See the [evaluation results](docs/evaluation.md) for the OCR, crop, and retrieval
measurements and their sample sizes.
