"""Retrieval for novel planning that needs no embedding or reranker service.

Novel planning looks up the passages of the novel that belong to each event.
With an embedding service and a reranker configured it uses those. Without
them it still has to work, for example when a local agent CLI is the brain and
nothing else is running, so this module provides stand-ins that run in-process:
word-overlap vectors instead of learned embeddings, and a reranker that keeps
the order the vector search already produced.
"""

from __future__ import annotations

import logging
import math
import re
import zlib
from typing import Any, List

from langchain_core.embeddings import Embeddings

_WORD = re.compile(r"[a-z0-9]+|[^\sa-z0-9]", re.IGNORECASE)


class LexicalEmbeddings(Embeddings):
    """Vectors from the words and character pairs of a text, so passages sharing wording land close together.

    Weaker than a learned embedding at paraphrase, but names, places and
    objects, which is what ties a passage to an event, match exactly.
    """

    def __init__(self, dimensions: int = 2048):
        self.dimensions = dimensions

    def _features(self, text: str) -> list[str]:
        tokens = _WORD.findall(text.lower())
        # Latin words count whole; CJK has no spaces, so adjacent characters are paired.
        words = [token for token in tokens if len(token) > 1]
        pairs = [a + b for a, b in zip(tokens, tokens[1:]) if len(a) == 1 and len(b) == 1 and a.isalnum() and b.isalnum()]
        return words + pairs

    def _embed(self, text: str) -> List[float]:
        vector = [0.0] * self.dimensions
        for feature in self._features(text):
            # crc32 rather than hash(): the index is saved to disk and must match across processes.
            vector[zlib.crc32(feature.encode("utf-8")) % self.dimensions] += 1.0
        vector = [math.sqrt(value) for value in vector]
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> List[float]:
        return self._embed(text)


class FallbackEmbeddings(Embeddings):
    """Use the configured embedding service; if it cannot be reached, switch to lexical vectors for the rest of the run."""

    def __init__(self, primary: Any, fallback: Embeddings | None = None):
        self.primary = primary
        self.fallback = fallback or LexicalEmbeddings()
        self.failed = False

    def _call(self, method: str, argument: Any) -> Any:
        if not self.failed:
            try:
                return getattr(self.primary, method)(argument)
            except Exception as exc:  # the service is down or misconfigured
                logging.warning("Embedding service unavailable (%s); using built-in lexical retrieval instead.", exc)
                self.failed = True
        return getattr(self.fallback, method)(argument)

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        return self._call("embed_documents", texts)

    def embed_query(self, text: str) -> List[float]:
        return self._call("embed_query", text)


class PassThroughReranker:
    """Stands in for a reranker: keeps the vector search's order and accepts its closest matches."""

    def __init__(self, keep: int = 5):
        self.keep = keep

    async def __call__(self, documents: List[str], query: str, top_n: int) -> list[tuple[str, float]]:
        return [(document, 1.0) for document in documents[: min(top_n, self.keep)]]
