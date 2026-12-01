"""Imported documents on disk: ``<data dir>/documents/<id>/`` with the original file, ``document.json``
(passages and positions), the rendered PDF pages (``page-<n>.png``) and the embeddings
(``embeddings-<model>.npy``, so a document is only embedded once per model).

Everything stays in the local data folder; delete removes the whole folder.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np

from rtda.documents.ingest import SUFFIXES, UnsupportedDocument, ingest
from rtda.documents.model import Document

log = logging.getLogger(__name__)
PAGE_ZOOM = 1.6  # PDF page images: 1.6 x 72 dpi = 115 dpi


class DocumentStore:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.documents: dict[str, Document] = {}
        self._load()

    def _load(self) -> None:
        for meta in sorted(self.folder.glob("*/document.json")):
            try:
                document = Document.from_dict(json.loads(meta.read_text(encoding="utf-8")))
            except (OSError, ValueError, KeyError, TypeError) as error:
                log.warning("document %s not loaded: %s", meta.parent.name, error)
                continue
            self.documents[document.id] = document
        log.info("%d document(s) loaded", len(self.documents))

    def _dir(self, document_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{12}", document_id):
            raise KeyError(document_id)
        return self.folder / document_id

    def add(self, data: bytes, filename: str) -> Document:
        """Import a PDF, DOCX, ODT or TXT file (its bytes); raises UnsupportedDocument."""
        suffix = Path(filename).suffix.casefold()
        if suffix not in SUFFIXES:
            raise UnsupportedDocument(f"only PDF, DOCX, ODT and TXT can be imported, not {suffix or filename}")
        document_id = uuid.uuid4().hex[:12]
        folder = self._dir(document_id)
        folder.mkdir(parents=True)
        original = folder / f"original{suffix}"
        try:
            original.write_bytes(data)
            document = ingest(original, document_id, Path(filename).name)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        document.imported = datetime.now().isoformat(timespec="seconds")
        (folder / "document.json").write_text(json.dumps(document.to_dict(), ensure_ascii=False), encoding="utf-8")
        with self._lock:
            self.documents[document.id] = document
        log.info("document imported: %s (%d passages)", document.name, len(document.segments))
        return document

    def remove(self, document_id: str) -> bool:
        with self._lock:
            found = self.documents.pop(document_id, None)
        shutil.rmtree(self._dir(document_id), ignore_errors=True)
        return found is not None

    def get(self, document_id: str) -> Document | None:
        return self.documents.get(document_id)

    def all(self) -> list[Document]:
        return sorted(self.documents.values(), key=lambda document: document.imported)

    def page_image(self, document_id: str, page: int) -> Path:
        """The PNG of one PDF page (rendered once, then kept)."""
        document = self.documents.get(document_id)
        if document is None or document.kind != "pdf" or not 0 <= page < len(document.pages):
            raise KeyError(f"{document_id}/{page}")
        target = self._dir(document_id) / f"page-{page}.png"
        if not target.exists():
            import pymupdf

            with pymupdf.open(self._dir(document_id) / "original.pdf") as pdf:
                pdf[page].get_pixmap(matrix=pymupdf.Matrix(PAGE_ZOOM, PAGE_ZOOM)).save(str(target))
        return target

    # ------------------------------------------------------------ embeddings cache
    def _embedding_file(self, document_id: str, model: str) -> Path:
        return self._dir(document_id) / f"embeddings-{re.sub(r'[^A-Za-z0-9._-]+', '_', model)}.npy"

    def load_embeddings(self, document_id: str, model: str) -> np.ndarray | None:
        path = self._embedding_file(document_id, model)
        try:
            vectors = np.load(path)
        except (OSError, ValueError):
            return None
        document = self.documents.get(document_id)
        return vectors if document is not None and len(vectors) == len(document.segments) else None

    def save_embeddings(self, document_id: str, model: str, vectors: np.ndarray) -> None:
        try:
            np.save(self._embedding_file(document_id, model), vectors)
        except OSError as error:
            log.warning("embeddings not cached: %s", error)
