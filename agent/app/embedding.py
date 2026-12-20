"""Text → numbers (11.1, ADR 0034): the embedding model, and a fake one for tests.

An embedding turns a text into a list of 768 numbers so that texts with a similar meaning get similar numbers. The
memory (app/memory.py) stores them in Postgres and asks "which stored texts are closest to this one?". Two
implementations of the same small interface:
- BgeEmbedder: the real model, BAAI/bge-base-en-v1.5 through sentence-transformers (Hugging Face), run on the CPU,
  inside this process. Its files are in the image (the pod's network is closed, ADR 0034 decision 2) and it loads on
  the first use, so a start-up and the health checks never wait for it.
- FakeEmbedder: no model at all, each word counts towards a few of the 768 numbers. Texts that share words come out
  close, which is enough to test the memory's logic fast; whether the real model finds the right runbook is what the
  offline retrieval check (11.2) and the image check measure. The laptop (8 GB) only ever uses this one.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import threading
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

DIMENSIONS = 768  # bge-base's size, and what `vector(768)` in the tables says (Part B §B5.5)
MODEL = "BAAI/bge-base-en-v1.5"
REVISION = "a5beb1e3e68b9ab74eb54cfd186867f64f240e1a"  # a commit of the model's repository: the same files every build
# bge's own advice: a short *question* is given this sentence in front when it searches for longer passages. The stored
# texts get nothing.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[list[float]]:
        """One vector of DIMENSIONS numbers per text, each of length 1 (so a dot product is the cosine).
        `query=True`: the texts are searches, not stored passages."""
        ...


class FakeEmbedder:
    """Words hashed into 768 slots (md5 is not secrecy here, only a stable spread: Python's own hash() differs from one
    run to the next). Same text → same vector, shared words → closer vectors, nothing shared → about 0."""

    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[list[float]]:
        return [self._one(text) for text in texts]

    @staticmethod
    def _one(text: str) -> list[float]:
        vector = [0.0] * DIMENSIONS
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            digest = hashlib.md5(word.encode(), usedforsecurity=False).digest()
            slot = int.from_bytes(digest[:4], "big") % DIMENSIONS
            vector[slot] += 1.0 if digest[4] % 2 == 0 else -1.0  # a sign too, so unrelated words can cancel
        length = math.sqrt(sum(x * x for x in vector))
        return [x / length for x in vector] if length else vector


class BgeEmbedder:
    def __init__(self, path: str) -> None:
        self._path = path  # a folder with the model's files (the image: /opt/model)
        self._model: Any = None
        self._load = threading.Lock()  # the graph's nodes run in threads: load once

    def embed(self, texts: Sequence[str], *, query: bool = False) -> list[list[float]]:
        if not texts:
            return []
        model = self._loaded()
        prepared = [QUERY_PREFIX + t for t in texts] if query else list(texts)
        # normalize_embeddings: length 1, as the interface promises. The text is cut by the model at 512 tokens.
        vectors = model.encode(prepared, normalize_embeddings=True, batch_size=16, show_progress_bar=False)
        return [[float(x) for x in row] for row in vectors]

    def _loaded(self) -> Any:
        with self._load:
            if self._model is None:
                # Imported here: torch takes seconds to import and ~0.5 GB, and a pod without a memory uses neither
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self._path, device="cpu")
            return self._model


def embedder_from_env(env: Mapping[str, str] = os.environ) -> Embedder | None:
    """The real model if EMBEDDING_MODEL_DIR names its folder (the image sets it), else None: no memory."""
    path = env.get("EMBEDDING_MODEL_DIR")
    return BgeEmbedder(path) if path else None
