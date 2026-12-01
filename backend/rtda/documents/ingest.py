"""Read PDF, DOCX, ODT and TXT files into passages with their positions.

PDF (PyMuPDF): every text block of a page is a paragraph; its lines are grouped into passages of about
``TARGET_CHARS`` characters, each with the rectangles of its lines (for the highlight on the page).

DOCX (python-docx), ODT (its content.xml, read directly) and TXT (paragraphs between blank lines):
every paragraph (also those in tables and lists) keeps its text; long paragraphs are split at
sentence ends into passages with their character range (for the highlight in the text). Headings
and short lines are the context of the passages after them.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from rtda.documents.model import Document, Rect, Segment

TARGET_CHARS = 320  # a passage: about 2-3 sentences or 3-5 lines
MIN_CHARS = 25  # shorter text (a page number, a lone heading) is joined to its neighbours
# Where a passage may end: after a sentence, or at a line break (lists, bullet points in text files).
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÄÖÜ0-9„\"(])|\n+")
LABEL_LINE = re.compile(r"^[^:]{1,40}:\s*\S")  # "Sprachen: Deutsch, Englisch" is content, not a heading


class UnsupportedDocument(ValueError):
    pass


SUFFIXES = (".pdf", ".docx", ".odt", ".txt")


def ingest(path: Path, document_id: str, name: str | None = None) -> Document:
    suffix = Path(path).suffix.casefold()
    readers = {".pdf": ingest_pdf, ".docx": ingest_docx, ".odt": ingest_odt, ".txt": ingest_txt}
    if suffix not in readers:
        raise UnsupportedDocument(f"only PDF, DOCX, ODT and TXT can be imported, not {suffix or 'this file'}")
    return readers[suffix](path, document_id, name)


def _clean(text: str) -> str:
    text = text.replace("­", "")  # soft hyphen
    return re.sub(r"\s+", " ", text).strip()


# ------------------------------------------------------------------ PDF
def ingest_pdf(path: Path, document_id: str, name: str | None = None) -> Document:
    import pymupdf

    document = Document(id=document_id, name=name or Path(path).name, kind="pdf")
    try:
        pdf = pymupdf.open(path)
    except Exception as error:  # noqa: BLE001 - PyMuPDF raises various types
        raise UnsupportedDocument(f"PDF cannot be read: {error}") from error
    heading = ""  # a short block (a heading): the context of the passages after it
    with pdf:
        for page_number, page in enumerate(pdf):
            document.pages.append({"width": page.rect.width, "height": page.rect.height})
            for block in page.get_text("dict", sort=True)["blocks"]:
                if block.get("type") != 0:  # not text (images)
                    continue
                lines = []
                for line in block.get("lines", []):
                    text = _clean("".join(span["text"] for span in line.get("spans", [])))
                    if text:
                        lines.append((text, Rect(*line["bbox"])))
                heading = _add_pdf_passages(document, page_number, lines, heading)
    if not document.segments:
        raise UnsupportedDocument("the PDF holds no text (a scan? It would need OCR first)")
    return document


def _add_pdf_passages(document: Document, page: int, lines: list[tuple[str, Rect]], heading: str) -> str:
    """Add the passages of one text block; returns the heading for the blocks after it."""
    whole = _join_lines([text for text, _rect in lines])
    if not whole:
        return heading
    if len(whole) < MIN_CHARS * 2 and not re.search(r"[.!?]$", whole):
        return whole  # a heading: context of what follows, not a passage of its own
    texts: list[str] = []
    rects: list[Rect] = []

    def flush() -> None:
        if not texts:
            return
        document.segments.append(Segment(id=f"{document.id}:{len(document.segments)}", text=_join_lines(texts),
                                          page=page, rects=list(rects), context=heading))
        texts.clear()
        rects.clear()

    for text, rect in lines:
        texts.append(text)
        rects.append(rect)
        if sum(len(t) for t in texts) >= TARGET_CHARS and re.search(r"[.!?:;]$", text):
            flush()
    flush()
    return heading


def _join_lines(lines: list[str]) -> str:
    """Join the lines of a block; a word broken with a hyphen at the line end is joined again."""
    text = ""
    for line in lines:
        if text.endswith("-") and line[:1].islower():
            text = text[:-1] + line
        else:
            text = f"{text} {line}" if text else line
    return text


# ------------------------------------------------------------------ DOCX
def ingest_docx(path: Path, document_id: str, name: str | None = None) -> Document:
    import docx

    try:
        word = docx.Document(str(path))
    except Exception as error:  # noqa: BLE001 - python-docx raises various types
        raise UnsupportedDocument(f"DOCX cannot be read: {error}") from error
    return _paragraph_document(document_id, name or Path(path).name, "docx", _docx_paragraphs(word))


def _paragraph_document(document_id: str, name: str, kind: str, paragraphs: list[tuple[str, str]]) -> Document:
    """A document of paragraphs ((text, style) in reading order): DOCX, ODT, TXT."""
    document = Document(id=document_id, name=name, kind=kind)
    heading = ""
    for paragraph, style in paragraphs:
        index = len(document.paragraphs)
        document.paragraphs.append({"text": paragraph, "style": style})
        stripped = paragraph.strip()
        if not stripped:
            continue
        if style.casefold().startswith(("heading", "überschrift", "title", "titel")) or (
                len(stripped) < MIN_CHARS and not re.search(r"[.!?]$", stripped) and not LABEL_LINE.match(stripped)):
            heading = _clean(stripped)  # context of the paragraphs after it
            continue
        _add_docx_passages(document, index, paragraph, heading)
    if not document.segments:
        raise UnsupportedDocument(f"the {kind.upper()} holds no text")
    return document


# ------------------------------------------------------------------ ODT
ODF_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
ODF_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_T = f"{{{ODF_TEXT}}}"
# Parts of a paragraph that are not its running text.
ODF_SKIPPED = {f"{_T}note", f"{_T}tracked-changes", f"{{{ODF_OFFICE}}}annotation", f"{_T}bookmark-ref"}


def ingest_odt(path: Path, document_id: str, name: str | None = None) -> Document:
    """An OpenDocument text (LibreOffice Writer): the paragraphs and headings of its content.xml."""
    try:
        with zipfile.ZipFile(path) as odt:
            root = ET.fromstring(odt.read("content.xml"))
    except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError) as error:
        raise UnsupportedDocument(f"ODT cannot be read: {error}") from error
    body = root.find(f"{{{ODF_OFFICE}}}body/{{{ODF_OFFICE}}}text")
    if body is None:
        raise UnsupportedDocument("ODT cannot be read: it holds no text document")
    paragraphs: list[tuple[str, str]] = []
    _odf_walk(body, paragraphs)
    return _paragraph_document(document_id, name or Path(path).name, "odt", paragraphs)


def _odf_walk(element, paragraphs: list[tuple[str, str]]) -> None:
    """Every paragraph / heading in reading order, also inside lists, tables, sections and frames."""
    for child in element:
        if child.tag in ODF_SKIPPED:
            continue
        if child.tag in (f"{_T}p", f"{_T}h"):
            style = child.get(f"{_T}style-name", "")
            if child.tag == f"{_T}h" or re.match(r"(?i)(heading|title|überschrift)", style.replace("_20_", " ")):
                style = "Heading"
            paragraphs.append((_odf_text(child).replace("­", ""), style))
            _odf_walk_frames(child, paragraphs)
        else:
            _odf_walk(child, paragraphs)


def _odf_walk_frames(paragraph, paragraphs: list[tuple[str, str]]) -> None:
    """Text boxes anchored in a paragraph hold paragraphs of their own."""
    for frame in paragraph.iter("{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}text-box"):
        _odf_walk(frame, paragraphs)


def _odf_space(text: str | None) -> str:
    """ODF character data: every run of white space (also the line breaks of the XML) is one space."""
    return re.sub(r"[ \t\r\n]+", " ", text or "")


def _odf_text(element) -> str:
    """The text of a paragraph: spans and links included; <text:s/> spaces, tabs and line breaks kept."""
    parts = [_odf_space(element.text)]
    for child in element:
        if child.tag == f"{_T}s":
            parts.append(" " * int(child.get(f"{_T}c", "1") or 1))
        elif child.tag == f"{_T}tab":
            parts.append("\t")
        elif child.tag == f"{_T}line-break":
            parts.append("\n")
        elif child.tag in ODF_SKIPPED or child.tag.startswith("{urn:oasis:names:tc:opendocument:xmlns:drawing"):
            pass  # footnotes, comments, frames (their text is read as paragraphs of their own)
        else:
            parts.append(_odf_text(child))
        parts.append(_odf_space(child.tail))
    return "".join(parts)


# ------------------------------------------------------------------ TXT
def ingest_txt(path: Path, document_id: str, name: str | None = None) -> Document:
    """A plain text file: paragraphs are separated by blank lines (UTF-8, else Windows-1252)."""
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise UnsupportedDocument(f"TXT cannot be read: {error}") from error
    if b"\x00" in data[:4096]:
        raise UnsupportedDocument("this is not a text file (binary content)")
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [(block.strip("\n"), "") for block in re.split(r"\n[ \t]*\n", text) if block.strip()]
    return _paragraph_document(document_id, name or Path(path).name, "txt", paragraphs)


def _docx_paragraphs(word) -> list[tuple[str, str]]:
    """The paragraphs in reading order, also those inside tables (each cell's paragraphs)."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    found: list[tuple[str, str]] = []
    for item in word.iter_inner_content():
        if isinstance(item, Paragraph):
            found.append((item.text.replace("­", ""), getattr(item.style, "name", "") or ""))
        elif isinstance(item, Table):
            for row in item.rows:
                seen = set()
                for cell in row.cells:
                    if id(cell._tc) in seen:  # merged cells repeat
                        continue
                    seen.add(id(cell._tc))
                    for paragraph in cell.paragraphs:
                        found.append((paragraph.text.replace("­", ""), "Table"))
    return found


def _add_docx_passages(document: Document, index: int, text: str, heading: str = "") -> None:
    """Split one paragraph at sentence ends into passages of about TARGET_CHARS characters."""
    bounds = [0] + [match.end() for match in SENTENCE_END.finditer(text)] + [len(text)]
    start = 0
    for position, end in enumerate(bounds[1:], 1):
        last = position == len(bounds) - 1
        if end - start >= TARGET_CHARS or last:
            piece = text[start:end]
            if piece.strip():
                lead = len(piece) - len(piece.lstrip())
                stripped = piece.strip()
                if (len(stripped) < MIN_CHARS and not LABEL_LINE.match(stripped) and document.segments
                        and document.segments[-1].paragraph == index):
                    previous = document.segments[-1]
                    previous.end = start + lead + len(stripped)
                    previous.text = _clean(text[previous.start:previous.end])
                else:
                    document.segments.append(Segment(
                        id=f"{document.id}:{len(document.segments)}", text=_clean(stripped), paragraph=index,
                        start=start + lead, end=start + lead + len(stripped), context=heading))
            start = end
