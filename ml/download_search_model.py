"""Download the public model files needed for local semantic search."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from backend.app.services.semantic import MODEL_DIR


MODEL_URL = "https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
FILES = {"tokenizer.json": "tokenizer.json", "model.onnx": "onnx/model.onnx"}


def main() -> None:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=MODEL_DIR) as directory:
        for filename, source in FILES.items():
            destination = MODEL_DIR / filename
            if destination.is_file():
                continue
            staged = Path(directory) / filename
            subprocess.run([
                "curl", "--fail", "--silent", "--show-error", "--location",
                "--connect-timeout", "15", "--max-time", "180",
                "--output", str(staged), f"{MODEL_URL}/{source}",
            ], check=True)
            staged.replace(destination)
    print("NoteLens semantic search model is ready.")


if __name__ == "__main__":
    main()
