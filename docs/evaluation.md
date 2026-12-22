# NoteLens evaluation

## Handwriting recognition

The benchmark uses 100 English handwriting photos from the published GNHK test split. The images and reference transcripts were selected before scoring, without reusing the seven pages in the initial pilot. The references come from the page-level repack of GNHK's word annotations. They omit printed labels and some crossed-out or unreadable text. Mixed layouts and handwritten content that the reference omits can increase measured errors. [GNHK dataset and license](https://github.com/GoodNotes/GNHK-dataset) · [Page-level repack](https://huggingface.co/datasets/radhakrishnadeshpande/gnhk-pagelevel)

Character error rate (CER) is the total number of insertions, deletions, and substitutions divided by the number of reference characters. Whitespace is collapsed, and case and punctuation count. Both engines saw the same images and transcripts.

| OCR engine | Original CER | Cleaned CER | Pages improved / same / worse |
| --- | ---: | ---: | ---: |
| Apple Vision, accurate English | 40.9% | 42.7% | 44 / 5 / 51 |
| Tesseract 5.5.5, English, PSM 3 | 83.4% | 78.0% | 58 / 5 / 37 |

The reference transcripts contain 27,167 characters after normalization. Cleanup improved Tesseract overall. Apple Vision improved on 44 pages while its aggregate error rose by 1.8 percentage points. Before the reading-order fixes, the page-margin check changed 13 scans and moved cleaned CER from 51.2% to 52.4% for Vision and from 77.3% to 78.0% for Tesseract. Keeping a full image can retain printed text that the handwriting reference omits. Both engines still require substantial correction on this set. Use **Read original photo** to compare an alternative reading alongside the editable transcript.

The benchmark sampled 100 zero-based test rows with `sorted(random.Random(1201).sample(range(16, 172), 100))`. With a manifest containing those photos and reference transcripts, run the following command from the project root.

```bash
.venv/bin/python -m ml.evaluate_ocr --manifest results/public-benchmark/gnhk-expanded-manifest.csv --split holdout --engine both
```

### Same-crop OCR comparison and line order

The updated reader keeps OCR fragments on separate rows when they occupy the
same horizontal space. It also compares the cleaned image with the same crop
before cleanup. Apple Vision prefers the uncleaned crop when it retains at
least 90% of the cleaned reading's confidence-weighted alphanumeric coverage.
For full-frame photos the threshold is 95%. These rules were chosen on 60 of
the 100 existing benchmark pages. The remaining 40 pages were reserved for
this change's validation, with 10,793 reference characters in total.

| Apple Vision on the 40 reserved pages | Character edits | CER |
| --- | ---: | ---: |
| Cleaned scan with the previous reading order (`d5190db`) | 4,575 | 42.39% |
| Cleaned scan with revised line order | 3,269 | 30.29% |
| Revised line order and automatic input comparison | 3,266 | 30.26% |

The final change improved 28 pages, left two at the same error count, and made
10 worse. Reading order accounted for most of the gain. The full original
alone scored 29.70% on this set. Only four photos had detected crops, so the
crop-only scores are a small sample. On one local handwritten programming
page, using the full original also picked up text from the desk. The default
comparison uses the chosen page area, and the alternate readings remain
available alongside the editable draft.

To recreate the split, shuffle the 100-row expanded manifest in its original
order with `random.Random(8064).shuffle(rows)` and use rows 61 through 100 as a
separate manifest. Run `ml.evaluate_ocr` with that manifest, `--engine vision`,
and `--compare-inputs`. Run the same reserved set at `d5190db` for the
cleaned-only baseline.

### Reading order on rotated handwriting

Apple Vision supplies coordinates for the first and last words of a recognized line. NoteLens uses those positions to infer the dominant reading direction, then sorts the transcript in that orientation when the lines agree. Both sides of the benchmark used the same recognition results so the comparison isolates line ordering. [Apple Vision text coordinates](https://developer.apple.com/documentation/vision/vnrecognizedtext/boundingbox(for:))

The test covered four quarter-turn orientations through the app's OCR endpoint and an original JPEG with an EXIF orientation tag. The 28-photo validation sample was drawn with seed `48123` from the 100-photo manifest before the reading-order rule was evaluated on it.

| Apple Vision sample | Original CER before → after | Cleaned CER before → after |
| --- | ---: | ---: |
| 28-photo validation subset | 54.6% → 41.8% | 56.5% → 44.7% |
| Full 100-photo benchmark | 50.6% → 42.4% | 52.4% → 44.6% |

On the full set, ordering improved 17 original photos and 15 cleaned scans. Two pages each had higher error in both versions of the image. On the validation subset, three pages improved and the other 25 scored the same for both versions.

### Two-column reading order

With two aligned text blocks and a clear central gap, NoteLens reads down the left column and then the right. A shared title or footer stays in place. On the same 100 photos, this changed the normalized text on two pages in both the original and cleaned images. Both improved. Cleaned CER fell from 44.6% to 42.7%, and original CER fell from 42.4% to 40.9%, using identical Apple Vision line detections for each comparison. The dense two-column page fell from 619 to 241 character edits after cleanup. The OCR endpoint also passed a generated page with two columns, a shared title, and a footer.

### TrOCR handwriting pilot

This pilot used 16 cleaned scans from NoteLens version `ab52788`, sampled from the same GNHK manifest before recognition. Microsoft trained the small TrOCR model for single handwritten lines. The pilot fed it crops proposed by Apple Vision and kept the app's reading order. Both page baselines used the same cleaned images. The comparison measures this line detection and recognition setup. [Microsoft model card](https://huggingface.co/microsoft/trocr-small-handwritten) · [Pinned ONNX export](https://huggingface.co/Xenova/trocr-small-handwritten/tree/9ef961fec33b56615026fbe77b9da68d6237cddb)

| Engine | CER on the 16 cleaned pages |
| --- | ---: |
| Apple Vision | 52.8% |
| Tesseract | 69.8% |
| TrOCR small, quantized, on Vision line crops | 70.7% |

The 16 reference transcripts contained 4,725 normalized characters. Apple Vision proposed 239 line regions. TrOCR was less accurate than Vision on all 16 pages, and its median added runtime was about three seconds per page. The second run reproduced the Tesseract and TrOCR totals and differed by one character edit for Vision. TrOCR is available in the evaluation script.

To reproduce on a Mac, install the optional ONNX runtime dependencies and set up Tesseract as described in the README. Download the following checkpoint files to `results/models/trocr-small-handwritten`, then run the pilot.

```bash
model_dir=results/models/trocr-small-handwritten
checkpoint=https://huggingface.co/Xenova/trocr-small-handwritten/resolve/9ef961fec33b56615026fbe77b9da68d6237cddb
mkdir -p "$model_dir"
curl --fail --location --remote-name-all --output-dir "$model_dir" \
  "$checkpoint/preprocessor_config.json" "$checkpoint/generation_config.json" \
  "$checkpoint/tokenizer.json" "$checkpoint/onnx/encoder_model_quantized.onnx" \
  "$checkpoint/onnx/decoder_model_quantized.onnx"
.venv/bin/python -m ml.evaluate_trocr --manifest results/public-benchmark/gnhk-expanded-manifest.csv
```

## Automatic cropping

A crop passes when its polygon has at least 0.85 intersection over union with the annotated page. Images with clipped edges or several notes where a single-page crop could discard content are scored on whether NoteLens keeps the full frame.

| Sample | Result | What the sample covers |
| --- | --- | --- |
| Local notebook pilot | 4 of 4 crops and 3 of 3 full frames | Seven photos inspected during development, including the spiral notebook |
| SmartDoc public sample | 548 of 588 crops | Printed pages from three video sequences with published corner coordinates |
| Initial GNHK crop sample, replayed | 4 of 4 crops and 20 of 21 full frames | 25 handwriting photos that informed the color, page-margin, and faint-edge checks |
| Second GNHK crop sample, replayed | 3 of 3 crops and 22 of 22 full frames | 25 additional handwriting photos. The previous version kept 20 of 22 full frames. |
| Third GNHK validation sample | 1 of 1 crops and 24 of 24 full frames | 25 further photos with no overlap with the other crop samples. The previous version passed the crop and kept 20 of 24 full frames. |
| Fourth GNHK validation sample | 2 of 2 crops and 21 of 23 full frames | The remaining 25 photos from the 100-page sample, labeled before scoring. The faint-edge check produced the same decisions on this subset. |

Across the 100 GNHK photos, the detector cropped all 10 labeled full pages and kept the full frame for 87 of 90 photos. The faint-edge check recovered a white receipt with 0.956 overlap and produced the same result on the other 99 photos. In the third sample, one label was revised after inspecting the original photo and confirming that a paper corner was outside the image. The original label set and score are saved with the local results. The SmartDoc count includes repeated frames from the same three sequences. [SmartDoc dataset and license](https://zenodo.org/records/1230218)

An ink check rejected a half-page crop on a generated handwritten page with a hard shadow. The full-frame shortcut was verified in a phone browser emulator, where it restored the original dimensions and retained transcript edits. Use **Restore full photo** under **Cleaned scan** to recover the entire image after an automatic crop.

### Broken page edges

When the usual detectors cannot confirm a crop, NoteLens can reconstruct
corners from visible stretches of the page sides. An automatic crop requires
edge support and a light-to-dark transition on all four sides, with no
competing outline of similar strength. The writing check still applies.
We verified this on two angles of a generated photo with shadows and blocked
corners. Each recovered outline overlapped the annotated page by more than
97%.

On the same 100 GNHK photos, the automatic results stayed at 10 of 10
page crops and 87 of 90 full frames. On the 12 labeled SmartDoc photos
included in the local manifest, all 12 automatic crops still passed.
In a spot check of 14 saved phone originals, the number of automatic
crops rose from five to six, with one further outline offered for review.
The phone spot check records detector outcomes and has no corner annotations.

Use the crop evaluator with the local labels to reproduce the handwriting result.

```bash
.venv/bin/python -m ml.evaluate_crop --split holdout --annotations results/public-benchmark/gnhk-crop-corners.json
.venv/bin/python -m ml.evaluate_crop --split holdout --annotations results/public-benchmark/gnhk-color-validation-corners.json
.venv/bin/python -m ml.evaluate_crop --split holdout --annotations results/public-benchmark/gnhk-box-validation-corners.json
.venv/bin/python -m ml.evaluate_crop --split holdout --annotations results/public-benchmark/gnhk-faint-validation-corners.json
```

### Automatic cropping on Linux hosting

The hosted scanner uses the bundled Scanic DocCornerNet LEAN model through
OpenCV to check candidate page corners in four rotations. It aligns those
corners to the visible paper edges and keeps a small margin. Three agreeing
views, supported edges, and a content check are required to apply a learned
crop. An uncertain outline is offered in **Review crop** while the full photo
stays available. An outline supported by a spiral binding stays on the
intended sheet when a learned candidate extends onto the facing page.
[Model card](https://github.com/marquaye/scanic/blob/7fbb23531b84e0faa97ab02142ac8cae0045bedd/scripts/ml-spike/model/doccornernet_lean_MODEL_CARD.md)

The comparison started from the previous hosted build (`c10aeb8`) and used
the OpenCV path without Apple Vision. A fresh sample of 224 GNHK handwriting
photos was selected from the 515-row train split of the published page-level
repack with `sorted(random.Random(221226).sample(range(515), 224))`.
Word retention counts a handwritten annotation as lost if more than half its
polygon is outside an automatic crop. That measures preservation of writing,
while the corner-labeled photos measure crop accuracy. Automatic crops rose
from 20 to 23, and review suggestions rose from 12 to 35. Neither build
removed more than half of any of the 12,838 handwritten word annotations.
[GNHK dataset](https://github.com/GoodNotes/GNHK-dataset)
· [Page-level annotations](https://huggingface.co/datasets/radhakrishnadeshpande/gnhk-pagelevel)

In the existing 100-photo handwriting benchmark, both builds passed the
10 labeled page crops and kept all 90 labeled full frames. The same 12
individual SmartDoc photos passed in both builds. Across all 588 frames in
the three official SmartDoc sample clips, crops with IoU of at least 0.85
rose from 548 to 554. SmartDoc is a regression comparison with recurring
documents across frames. [Official SmartDoc sample and annotations](https://smartdoc.univ-lr.fr/smartdoc-2015-challenge-1/smartdoc-2015-challenge-1-dataset/)

In 96 controlled scenes made using public handwriting samples, the number
of complete pages with automatic crop IoU of at least 0.85 rose from 19 to
43 out of 80. The number of automatic crops that omitted more than 10% of
the page fell from eight to one. Both versions kept the full image on all
16 deliberately clipped pages.

A separate check on 14 saved phone photos found six automatic crops in each
version. One crop moved from the table or laptop edge to the paper edge,
and three photos that previously had no outline gained a review suggestion.
These phone photos had no manual corner labels. A password-protected
Android Chrome emulation tested two pages end to end with Tesseract, including
automatic crop, manual confirmation, saving, and reopening the library.

### Recovering more automatic crops

The scanner can apply a crop with a wider margin when all four edges show
a clear transition, or when all four model views agree on a page with a
faint side and enough space around it. The wider margin is checked for
writing outside the crop before use.

On the same 80 controlled full-page photos, passing automatic crops rose
from 43 to 60. The remaining 20 photos had 19 review suggestions and one
crop that omitted more than 10% of the page. All 16 clipped photos and all
90 labeled full-frame handwriting photos still kept the full image. The
SmartDoc result stayed at 554 of 588, and the 224 additional handwriting
photos still had no annotation lose more than half its area.

One of 14 saved phone photos changed from a review suggestion to an
automatic crop. The page was on a laptop with another sheet beside it.

## Meaning search

Sixteen synthetic study notes across four subjects were tested with 16 natural-language questions and four exact-phrase controls. Meaning search ranked the expected page first for 17 of 20 queries and within the first three for all 20. The exact-substring search returned the target first for four queries. The benchmark used one labeled target per query and clean reference text.

```bash
.venv/bin/python -m ml.evaluate_search
```

### Semester-sized library

A temporary library held the 16 labeled benchmark pages and 496 synthetic
pages on nearby topics. Through the app's search endpoint, meaning search
found the expected page first for 13 of 20 queries and within the first three
for 16. Exact keyword search found the expected page first for four queries.

On the development Mac, the first meaning search took 6.7 seconds. Two repeat
searches took 6–11 milliseconds after the embedding cache was enlarged to hold
the full library. With the previous cache, those repeat searches took 6.4–8.8
seconds because page embeddings were recomputed. A backup downloaded through
the app restored all 512 metadata records, transcripts, tags, original photos,
and cleaned scans. The synthetic fixture measured recovery and search behavior
at this size with short transcripts.

## Phone workflow

The recorded Chromium flow uses a simulated camera feed and covers the framing,
dark-image, and low-detail warnings, capture, crop, OCR correction, save,
meaning search, searchable PDF export, and full-frame restoration. A physical
phone also verified capture through the Wi-Fi camera picker and reviewed crops.
[Watch the recorded workflow](notelens-phone-demo.webm)

For release testing, a fresh Python 3.13 environment on macOS installed the
pinned requirements and passed all 30 backend tests. A Chromium phone profile
passed capture, warnings, crop, OCR, save, keyword search, and PDF export over
local HTTPS with Apple Vision and Tesseract. It reloaded the cached app shell
offline. An iPhone-sized WebKit profile recovered from a stalled simulated
preview, accepted a photo through the camera-picker path, and completed OCR,
save, search, and PDF export. It also opened the cached shell with its test
server stopped. Real camera capture and home-screen installation on a second
physical phone still need a device check.
