from tests.fixtures import make_cv_pdf, make_notes_docx

from rtda.documents.ingest import UnsupportedDocument, ingest
from rtda.documents.store import DocumentStore


def test_pdf_passages_keep_their_page_and_line_rectangles(tmp_path):
    document = ingest(make_cv_pdf(tmp_path), "a" * 12)
    assert document.kind == "pdf" and len(document.pages) == 1
    sap = next(segment for segment in document.segments if "SAP-S/4HANA" in segment.text)
    assert sap.page == 0 and sap.rects
    width, height = document.pages[0]["width"], document.pages[0]["height"]
    assert all(0 <= r.x0 < r.x1 <= width and 0 <= r.y0 < r.y1 <= height for r in sap.rects)
    assert sap.context == "Berufserfahrung"  # the heading is context, not a passage of its own
    assert not any(segment.text == "Berufserfahrung" for segment in document.segments)


def test_docx_passages_point_to_their_paragraph_and_characters(tmp_path):
    document = ingest(make_notes_docx(tmp_path), "b" * 12)
    for segment in document.segments:
        paragraph = document.paragraphs[segment.paragraph]["text"]
        assert paragraph[segment.start:segment.end].split() == segment.text.split()
    salary = next(segment for segment in document.segments if "58.000" in segment.text)
    assert salary.context == "Gehaltsvorstellung"
    assert any("Monatsersten" in segment.text for segment in document.segments)  # from the table


def test_store_keeps_documents_and_rejects_other_files(tmp_path):
    store = DocumentStore(tmp_path / "store")
    document = store.add(make_cv_pdf(tmp_path).read_bytes(), "Lebenslauf.pdf")
    assert store.page_image(document.id, 0).read_bytes().startswith(b"\x89PNG")
    again = DocumentStore(tmp_path / "store")  # after a restart
    assert again.get(document.id).segments[0].text == document.segments[0].text
    try:
        store.add(b"{\\rtf1 hello}", "notes.rtf")
    except UnsupportedDocument:
        pass
    else:
        raise AssertionError("an .rtf file was accepted")
    assert store.remove(document.id) and not (tmp_path / "store" / document.id).exists()


def test_odt_paragraphs_lists_tables_and_spaces_are_read(tmp_path):
    from tests.fixtures import make_projects_odt
    document = ingest(make_projects_odt(tmp_path), "c" * 12)
    assert document.kind == "odt"
    texts = [paragraph["text"] for paragraph in document.paragraphs]
    assert texts[0] == "Projekte" and document.paragraphs[0]["style"] == "Heading"
    assert "Django" in texts[1] and "Fußnote" not in texts[1] and "gebaut.  Sie erkennt" in texts[1]
    assert "ich eine Web-App" in texts[1]  # the line breaks of the XML are one space each
    assert not any("Gelöschter Satz" in text for text in texts)  # a deleted tracked change
    project = next(segment for segment in document.segments if "Lagerverwaltung" in segment.text)
    assert project.context == "Projekte"
    assert any("pandas" in segment.text for segment in document.segments)  # from the list
    start = next(segment for segment in document.segments if "Monatsersten" in segment.text)
    assert start.context == "Verfügbarkeit"  # the table cell before it
    for segment in document.segments:
        assert document.paragraphs[segment.paragraph]["text"][segment.start:segment.end].split() == segment.text.split()


def test_txt_files_in_windows_encoding_are_read_in_paragraphs(tmp_path):
    from tests.fixtures import make_ad_txt
    document = ingest(make_ad_txt(tmp_path), "d" * 12)
    assert document.kind == "txt" and len(document.paragraphs) == 3
    assert document.paragraphs[0]["text"] == "Stellenanzeige"
    sap = next(segment for segment in document.segments if "SAP MM" in segment.text)
    assert "Abläufe" in sap.text and sap.context == "Stellenanzeige"  # umlauts from Windows-1252
    utf8 = ingest(make_ad_txt(tmp_path, "utf8.txt", encoding="utf-8"), "e" * 12)
    assert [p["text"] for p in utf8.paragraphs] == [p["text"] for p in document.paragraphs]
    (tmp_path / "binary.txt").write_bytes(b"\x00\x01\x02 binary")
    try:
        ingest(tmp_path / "binary.txt", "f" * 12)
    except UnsupportedDocument:
        pass
    else:
        raise AssertionError("binary content was accepted as text")
