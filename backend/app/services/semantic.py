"""Rank notebook pages with local Sentence Transformers embeddings."""

from functools import lru_cache
from pathlib import Path
import re

import numpy as np


MODEL_DIR = Path(__file__).resolve().parents[3] / "results/models/minilm"


class SemanticSearch:
    def __init__(self):
        if not all((MODEL_DIR / name).is_file() for name in ("model.onnx", "tokenizer.json")):
            raise FileNotFoundError("Download the semantic search model first.")

        import onnxruntime as ort
        from tokenizers import Tokenizer

        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(MODEL_DIR / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.inputs = {item.name for item in self.session.get_inputs()}
        self.tokenizer = Tokenizer.from_file(str(MODEL_DIR / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=128, stride=24)
        self.tokenizer.no_padding()

    # Keep a semester's page embeddings resident across consecutive full-library searches.
    @lru_cache(maxsize=1024)
    def _embed(self, text: str) -> np.ndarray:
        paragraphs = re.split(r"\n\s*\n", text.strip())
        chunks = [
            chunk
            for encoding in self.tokenizer.encode_batch(paragraphs)
            for chunk in (encoding, *encoding.overflowing)
        ]
        vectors = []
        for start in range(0, len(chunks), 16):
            batch = chunks[start:start + 16]
            width = max(len(chunk.ids) for chunk in batch)
            ids = np.zeros((len(batch), width), dtype=np.int64)
            mask = np.zeros_like(ids)
            types = np.zeros_like(ids)
            for index, chunk in enumerate(batch):
                length = len(chunk.ids)
                ids[index, :length] = chunk.ids
                mask[index, :length] = chunk.attention_mask
                types[index, :length] = chunk.type_ids
            inputs = {"input_ids": ids, "attention_mask": mask, "token_type_ids": types}
            tokens, = self.session.run(["last_hidden_state"], {k: inputs[k] for k in self.inputs})
            weights = mask[..., None].astype(tokens.dtype)
            pooled = (tokens * weights).sum(axis=1) / weights.sum(axis=1)
            vectors.append(pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12))
        return np.concatenate(vectors)

    def rank(self, query: str, pages: list[dict[str, str]]) -> list[dict[str, str]]:
        query_vectors = self._embed(query)
        ranked = []
        for page in pages:
            heading = " ".join(filter(None, (page["title"], page["subject"], page.get("tags"))))
            text = f"{heading}\n\n{page['transcript']}"
            similarity = float((self._embed(text) @ query_vectors.T).max())
            if similarity >= 0.20:
                ranked.append((similarity, page))
        ranked.sort(key=lambda item: item[0], reverse=True)
        return [page for _, page in ranked[:20]]

    def scores(self, query: str, passages: list[str]) -> list[float]:
        query_vectors = self._embed(query)
        return [float((self._embed(passage) @ query_vectors.T).max()) for passage in passages]


@lru_cache(maxsize=1)
def search_model() -> SemanticSearch:
    return SemanticSearch()
