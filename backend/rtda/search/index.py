"""Semantic search over the passages of the imported documents.

Embeddings: Sentence Transformers (default ``intfloat/multilingual-e5-small``, good for German and
for question -> passage search; e5 wants the prefixes "query: " / "passage: "). The cosine
similarity is mapped to a relevance of 0..1 (``RAW_LOW`` -> 0, ``RAW_HIGH`` -> 1) and a passage that
contains the spoken key terms gets a bonus, so exact names (SAP, ServiceNow) count fully.
"""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import asdict, dataclass

import numpy as np

from rtda.documents.model import Document, Segment

log = logging.getLogger(__name__)

# e5 cosine similarities lie between ~0.74 (unrelated) and ~0.9 (very close): spread them over 0..1
# (measured with German interview questions against a CV and notes, see tests/test_search.py).
RAW_LOW, RAW_HIGH = 0.74, 0.88
KEYWORD_BONUS = 0.25  # at most, when every key term of the query is in the passage
RELATIVE_WINDOW = 0.25  # only passages at most this much below the best one are shown


def stem(word: str) -> str:
    """A rough German stem for matching key terms ("Lieferanten" ~ "Lieferant")."""
    word = word.casefold()
    return word[:6] if len(word) > 6 else word


def terms(text: str) -> set[str]:
    return {stem(word) for word in re.findall(r"[\wÄÖÜäöüß/+#.-]{3,}", text)}


@dataclass
class Match:
    document_id: str
    segment_id: str
    score: float  # relevance 0..1
    similarity: float  # raw cosine similarity
    text: str
    page: int | None
    rects: list
    paragraph: int | None
    start: int
    end: int

    def to_dict(self) -> dict:
        return asdict(self)


class Embedder:
    def __init__(self, model_name: str):
        self.model_name = model_name
        self._model = None
        self._lock = threading.Lock()
        self.e5 = "e5" in model_name.casefold()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                log.info("loading embedding model %s", self.model_name)
                self._model = SentenceTransformer(self.model_name, device="cpu")

    def encode(self, texts: list[str], query: bool = False) -> np.ndarray:
        self.load()
        if self.e5:
            texts = [("query: " if query else "passage: ") + text for text in texts]
        vectors = self._model.encode(texts, batch_size=32, normalize_embeddings=True, convert_to_numpy=True,
                                     show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32)


class SearchIndex:
    """The passages of every document and their vectors; rebuilt when documents come or go."""

    def __init__(self, embedder: Embedder, store=None):
        self.embedder = embedder
        self.store = store  # DocumentStore (embedding cache), optional
        self._lock = threading.RLock()
        self._segments: list[tuple[str, Segment]] = []
        self._matrix = np.zeros((0, 1), dtype=np.float32)
        self._vectors: dict[str, np.ndarray] = {}
        self._terms: list[set[str]] = []

    def add(self, document: Document) -> None:
        vectors = self.store.load_embeddings(document.id, self.embedder.model_name) if self.store else None
        if vectors is None:
            vectors = self.embedder.encode([segment.search_text for segment in document.segments])
            if self.store:
                self.store.save_embeddings(document.id, self.embedder.model_name, vectors)
        with self._lock:
            self._vectors[document.id] = vectors
            self._segments = [item for item in self._segments if item[0] != document.id]
            self._segments += [(document.id, segment) for segment in document.segments]
            self._rebuild()

    def remove(self, document_id: str) -> None:
        with self._lock:
            self._vectors.pop(document_id, None)
            self._segments = [item for item in self._segments if item[0] != document_id]
            self._rebuild()

    def _rebuild(self) -> None:
        order: dict[str, int] = {}
        for document_id, _segment in self._segments:
            order[document_id] = order.get(document_id, 0) + 1
        parts = [self._vectors[document_id] for document_id in order if document_id in self._vectors]
        self._matrix = np.vstack(parts) if parts else np.zeros((0, 1), dtype=np.float32)
        # _segments is grouped per document in the same order as the vectors (add() appends per document)
        self._segments.sort(key=lambda item: list(order).index(item[0]))
        self._terms = [terms(segment.search_text) for _id, segment in self._segments]

    @property
    def size(self) -> int:
        return len(self._segments)

    @staticmethod
    def relevance(similarity: float) -> float:
        return float(min(1.0, max(0.0, (similarity - RAW_LOW) / (RAW_HIGH - RAW_LOW))))

    def search(self, query: str, limit: int = 8, min_score: float = 0.0, keywords: list[str] | None = None,
               document_id: str | None = None) -> list[Match]:
        """The passages that fit ``query`` best, most relevant first."""
        query = query.strip()
        with self._lock:
            if not query or not self._segments:
                return []
            vector = self.embedder.encode([query], query=True)[0]
            similarities = self._matrix @ vector
            wanted = terms(" ".join(keywords)) if keywords else set()
            scored = []
            for position, similarity in enumerate(similarities):
                doc_id, segment = self._segments[position]
                if document_id and doc_id != document_id:
                    continue
                score = self.relevance(float(similarity))
                if wanted:
                    score += KEYWORD_BONUS * len(wanted & self._terms[position]) / len(wanted)
                scored.append((min(1.0, score), float(similarity), doc_id, segment))
        scored.sort(key=lambda item: item[0], reverse=True)
        cutoff = max(min_score, (scored[0][0] - RELATIVE_WINDOW) if scored else min_score)
        matches, seen = [], set()
        for score, similarity, doc_id, segment in scored:
            if score < cutoff or len(matches) >= limit:
                break
            key = segment.text[:80].casefold()  # the same passage twice (e.g. a CV in PDF and DOCX)
            if key in seen:
                continue
            seen.add(key)
            matches.append(Match(document_id=doc_id, segment_id=segment.id, score=round(score, 3),
                                 similarity=round(similarity, 4), text=segment.text, page=segment.page,
                                 rects=[asdict(rect) for rect in segment.rects], paragraph=segment.paragraph,
                                 start=segment.start, end=segment.end))
        return matches
