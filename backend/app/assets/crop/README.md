# DocCornerNet LEAN

`doccornernet_lean.onnx` is the unmodified Scanic model from the
[pinned upstream revision](https://github.com/marquaye/scanic/tree/7fbb23531b84e0faa97ab02142ac8cae0045bedd/scripts/ml-spike/model).
Scanic is distributed under the MIT license. Its predictor adapts the
[DocCornerNet architecture](https://github.com/mapo80/DocCornerNet-CoordClass).
The [upstream model card](https://github.com/marquaye/scanic/blob/7fbb23531b84e0faa97ab02142ac8cae0045bedd/scripts/ml-spike/model/doccornernet_lean_MODEL_CARD.md)
describes its training and input format.

SHA-256 `4882f465e4fc57b6b1ade4d50efe0f245fd73e5bb294f74f2d97256ca4fcf48c`

NoteLens loads the model from this directory through OpenCV. The Docker build
includes the model, so inference uses the server's CPU and requires no
runtime model download.
