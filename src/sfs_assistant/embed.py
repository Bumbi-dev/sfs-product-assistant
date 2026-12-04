import re
import zlib

import numpy as np

from .config import settings


class LiteEmbedder:
    dim = 1024
    name = "lite"

    def encode(self, texts, batch_size=64, progress=False):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            words = re.findall(r"[^\W_]+", text.lower())
            features = words + [f"{a} {b}" for a, b in zip(words, words[1:])]
            for feature in features:
                h = zlib.crc32(feature.encode("utf-8"))
                out[row, h % self.dim] += 1.0 if (h >> 20) & 1 else -1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.maximum(norms, 1e-9)


class BgeM3Embedder:
    def __init__(self, model_name, device):
        import torch
        from sentence_transformers import SentenceTransformer

        if device == "auto":
            if torch.cuda.is_available():
                device = "cuda"
            elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
                device = "mps"
            else:
                device = "cpu"
        self.name = model_name
        self.model = SentenceTransformer(model_name, device=device)
        self.model.max_seq_length = 512
        if device == "cuda":
            self.model.half()

    def encode(self, texts, batch_size=16, progress=False):
        vectors = self.model.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=progress,
            convert_to_numpy=True,
        )
        return vectors.astype(np.float32)


def make_embedder(backend=None):
    backend = backend or settings.embed_backend
    if backend == "lite":
        return LiteEmbedder()
    return BgeM3Embedder(settings.embed_model, settings.embed_device)
