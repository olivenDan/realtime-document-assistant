"""The data of an imported document: its passages (segments) and where each one is in the original."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Rect:
    """A rectangle on a PDF page, in PDF points (origin top left, as PyMuPDF gives it)."""
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class Segment:
    """A passage the search can find: a few sentences or lines.

    PDF: ``page`` and the ``rects`` of its lines. DOCX: ``paragraph`` and the character range
    ``start``..``end`` inside that paragraph's text.
    """
    id: str  # "<document id>:<number>"
    text: str
    page: int | None = None
    rects: list[Rect] = field(default_factory=list)
    paragraph: int | None = None
    start: int = 0
    end: int = 0
    context: str = ""  # the heading above it: searched with it, not highlighted

    @property
    def search_text(self) -> str:
        return f"{self.context}: {self.text}" if self.context else self.text


@dataclass
class Document:
    id: str
    name: str
    kind: str  # "pdf", "docx", "odt" or "txt"
    pages: list[dict] = field(default_factory=list)  # PDF: {"width", "height"} in points
    paragraphs: list[dict] = field(default_factory=list)  # DOCX: {"text", "style"} in order
    segments: list[Segment] = field(default_factory=list)
    imported: str = ""

    def to_dict(self, with_segments: bool = True) -> dict:
        data = asdict(self)
        if not with_segments:
            data.pop("segments")
            data.pop("paragraphs")
            data["segment_count"] = len(self.segments)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Document":
        segments = [Segment(**{**s, "rects": [Rect(**r) for r in s.get("rects", [])]}) for s in data.get("segments", [])]
        return cls(id=data["id"], name=data["name"], kind=data["kind"], pages=data.get("pages", []),
                   paragraphs=data.get("paragraphs", []), segments=segments, imported=data.get("imported", ""))
