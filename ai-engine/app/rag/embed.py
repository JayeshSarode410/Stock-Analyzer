"""Embeddings.

Default: a deterministic feature-hashing embedder (unigrams + bigrams, sublinear TF, L2 norm) that
needs no model download and works offline. Set EMBEDDING_MODEL to a sentence-transformers model
(e.g. BAAI/bge-m3) to use dense multilingual embeddings instead (install sentence-transformers).
"""
from __future__ import annotations

import logging
import math
import re
import zlib

import numpy as np

from ..config import settings

log = logging.getLogger("embed")
DIM = 512
_TOKEN = re.compile(r"[a-z0-9][a-z0-9.%&-]*")
STOP = set("the a an and or of to in for on at by with from is are was were be been it its this that as which "
           "we our their they he she has have had not but also into than over such these those".split())


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall((text or "").lower()) if t not in STOP and len(t) > 1]


class HashingEmbedder:
    name = "hashing-512"
    dim = DIM

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for i, t in enumerate(texts):
            toks = tokenize(t)
            feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
            counts: dict[int, float] = {}
            for f in feats:
                h = zlib.crc32(f.encode())
                idx, sign = h % DIM, 1.0 if (h >> 16) & 1 else -1.0
                counts[idx] = counts.get(idx, 0.0) + sign
            for idx, c in counts.items():
                out[i, idx] = math.copysign(1 + math.log(abs(c)), c) if c else 0.0
            n = np.linalg.norm(out[i])
            if n:
                out[i] /= n
        return out


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name)
        self.name = model_name
        self.dim = self.model.get_sentence_embedding_dimension()

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype=np.float32)


_embedder = None


def get_embedder():
    global _embedder
    if _embedder is None:
        if settings.EMBEDDING_MODEL and settings.EMBEDDING_MODEL != "hashing":
            try:
                _embedder = SentenceTransformerEmbedder(settings.EMBEDDING_MODEL)
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not load %s (%s); falling back to hashing embedder", settings.EMBEDDING_MODEL, exc)
        if _embedder is None:
            _embedder = HashingEmbedder()
    return _embedder
