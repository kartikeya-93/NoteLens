# NoteLens evaluation

## Handwriting recognition

The benchmark uses 100 English handwriting photos from the published GNHK test split. The images and reference transcripts were selected before scoring, without reusing the seven pages in the initial pilot. The references come from the page-level repack of GNHK's word annotations. They omit printed labels and some crossed-out or unreadable text. Mixed layouts and handwritten content that the reference omits can increase measured errors. [GNHK dataset and license](https://github.com/GoodNotes/GNHK-dataset) · [Page-level repack](https://huggingface.co/datasets/radhakrishnadeshpande/gnhk-pagelevel)

Character error rate (CER) is the total number of insertions, deletions, and substitutions divided by the number of reference characters. Whitespace is collapsed, and case and punctuation count. Both engines saw the same images and transcripts.

| OCR engine | Original CER | Cleaned CER | Pages improved / same / worse |
| --- | ---: | ---: | ---: |
| Apple Vision, accurate English | 50.7% | 51.2% | 51 / 5 / 44 |
| Tesseract 5.5.5, English, PSM 3 | 83.4% | 77.3% | 57 / 5 / 38 |

The reference transcripts contain 27,167 characters after normalization. Cleanup improved Tesseract overall. Apple Vision improved on 51 pages while its aggregate error rose by 0.6 percentage points. Rerunning both engines on the two scans affected by color fallback left the rounded rates unchanged. Both engines still require substantial correction on this set. Use **Read original photo** to compare an alternative reading alongside the editable transcript.

The benchmark sampled 100 zero-based test rows with `sorted(random.Random(1201).sample(range(16, 172), 100))`. With a manifest containing those photos and reference transcripts, run the following command from the project root.

```bash
.venv/bin/python -m ml.evaluate_ocr --manifest results/public-benchmark/gnhk-expanded-manifest.csv --split holdout --engine both
```

### TrOCR handwriting pilot

This pilot used 16 cleaned scans sampled from the same GNHK manifest before recognition. Microsoft trained the small TrOCR model for single handwritten lines. The pilot fed it crops proposed by Apple Vision and kept the app's reading order. Both page baselines used the same cleaned images. The comparison measures this line detection and recognition setup. [Microsoft model card](https://huggingface.co/microsoft/trocr-small-handwritten) · [Pinned ONNX export](https://huggingface.co/Xenova/trocr-small-handwritten/tree/9ef961fec33b56615026fbe77b9da68d6237cddb)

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
| Initial GNHK crop sample, replayed | 3 of 4 crops and 17 of 21 full frames | 25 handwriting photos that informed the color fallback. The grayscale version passed 1 of 4 crops. |
| Separate GNHK validation sample | 3 of 3 crops and 20 of 22 full frames | 25 additional handwriting photos labeled before scoring. Both versions passed the same cases. |

The SmartDoc count includes repeated frames from the same three sequences. The color fallback recovered two colored notes with faint grayscale edges. It still missed one white receipt in the initial sample and proposed crops on six photos labeled as full frame across both GNHK samples. When a crop omits something you want to keep, choose **Adjust crop**, then **Use full frame**. [SmartDoc dataset and license](https://zenodo.org/records/1230218)

Use the crop evaluator with the local labels to reproduce the handwriting result.

```bash
.venv/bin/python -m ml.evaluate_crop --split holdout --annotations results/public-benchmark/gnhk-crop-corners.json
.venv/bin/python -m ml.evaluate_crop --split holdout --annotations results/public-benchmark/gnhk-color-validation-corners.json
```

## Meaning search

Sixteen synthetic study notes across four subjects were tested with 16 natural-language questions and four exact-phrase controls. Meaning search ranked the expected page first for 17 of 20 queries and within the first three for all 20. The exact-substring search returned the target first for four queries. The benchmark used one labeled target per query and clean reference text.

```bash
.venv/bin/python -m ml.evaluate_search
```

## Phone workflow

The flow was tested in Chromium with a phone viewport and a simulated camera feed. It covered the framing, dark-image, and low-detail warnings, capture, automatic crop, OCR correction, save, meaning search, searchable PDF export, and restoring and rotating the full frame while retaining transcript edits. The demo uses a synthetic study page. Physical phone camera behavior remains to be verified. [Watch the recorded workflow](notelens-phone-demo.webm)
