"""Test documents: a short CV as PDF and interview notes as DOCX, with known passages."""

from __future__ import annotations

from pathlib import Path

CV_SECTIONS = [
    ("Berufserfahrung", [
        "Technischer Einkäufer bei einem Automobilzulieferer von 2019 bis 2024. Planung und Durchführung der "
        "Beschaffung von Ersatzteilen, Dienstleistungen und Maschinen sowie Lieferanten- und Reklamationsmanagement.",
        "SAP-S/4HANA-Migration: Bereinigung und Übernahme von rund 16.000 Datensätzen aus einem alten "
        "Warenwirtschaftssystem nach SAP, teilautomatisiert mit VBA und Selenium.",
        "IT-Spezialist von 2024 bis 2025: Automatisierung von Support-Abläufen in ServiceNow mit Python-Skripten "
        "und REST-API, Zeitersparnis von sechs Stunden pro Woche je Mitarbeiter.",
    ]),
    ("Kenntnisse", [
        "Programmiersprachen: Python, JavaScript, VBA. Datenbanken: PostgreSQL, Microsoft SQL Server.",
        "Sprachen: Deutsch als Muttersprache, Englisch auf C1-Niveau, Spanisch auf B1-Niveau.",
    ]),
]

NOTES = [
    ("Stärken", "Ich arbeite strukturiert und bleibe auch unter Zeitdruck ruhig. Probleme analysiere ich "
                "mit der 5-Why-Methode, bevor ich eine Lösung umsetze."),
    ("Gehaltsvorstellung", "Meine Gehaltsvorstellung liegt bei 58.000 Euro brutto im Jahr, abhängig von "
                           "Homeoffice-Anteil und Weiterbildungsmöglichkeiten."),
    ("Lieferverzug", "Bei Lieferverzug spreche ich den Lieferanten früh an, kläre die Ursache und vereinbare "
                     "einen neuen Termin; parallel prüfe ich alternative Bezugsquellen."),
]


def make_cv_pdf(folder: Path, name: str = "Lebenslauf.pdf") -> Path:
    import pymupdf

    path = folder / name
    pdf = pymupdf.open()
    page = pdf.new_page()
    y = 60
    page.insert_text((60, y), "Lebenslauf Max Mustermann", fontsize=16)
    y += 36
    for heading, paragraphs in CV_SECTIONS:
        page.insert_text((60, y), heading, fontsize=13)
        y += 22
        for paragraph in paragraphs:
            box = pymupdf.Rect(60, y, 535, y + 90)
            page.insert_textbox(box, paragraph, fontsize=10.5)
            y += 72
        y += 10
    pdf.save(path)
    pdf.close()
    return path


def make_notes_docx(folder: Path, name: str = "Notizen.docx") -> Path:
    import docx

    path = folder / name
    word = docx.Document()
    word.add_heading("Notizen für das Gespräch", level=1)
    for heading, text in NOTES:
        word.add_heading(heading, level=2)
        word.add_paragraph(text)
    table = word.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Kündigungsfrist"
    table.rows[0].cells[1].text = "Ich kann zum nächsten Monatsersten beginnen."
    word.save(path)
    return path


ODT_CONTENT = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
  xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" office:version="1.3">
 <office:body><office:text>
  <text:tracked-changes><text:changed-region text:id="c1"><text:deletion>
   <text:p>Gelöschter Satz über Kündigung.</text:p></text:deletion></text:changed-region></text:tracked-changes>
  <text:h text:outline-level="1">Projekte</text:h>
  <text:p text:style-name="Standard">Im Projekt <text:span text:style-name="T1">Lagerverwaltung</text:span> habe ich
   eine Web-App mit Django<text:note text:note-class="footnote"><text:note-body><text:p>Fußnote</text:p></text:note-body></text:note>
   und Vue.js gebaut.<text:s text:c="2"/>Sie erkennt Objekte per Google Cloud Vision.</text:p>
  <text:list><text:list-item><text:p>Automatisierte Berichtserstellung mit Python und pandas für das Controlling.</text:p></text:list-item></text:list>
  <table:table><table:table-row><table:table-cell><text:p>Verfügbarkeit</text:p></table:table-cell>
   <table:table-cell><text:p>Ich kann zum nächsten Monatsersten beginnen.</text:p></table:table-cell></table:table-row></table:table>
 </office:text></office:body>
</office:document-content>"""

ODT_MANIFEST = """<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">
 <manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>
 <manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
</manifest:manifest>"""


def make_projects_odt(folder: Path, name: str = "Projekte.odt") -> Path:
    import zipfile

    path = folder / name
    with zipfile.ZipFile(path, "w") as odt:
        odt.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text")
        odt.writestr("content.xml", ODT_CONTENT, compress_type=zipfile.ZIP_DEFLATED)
        odt.writestr("META-INF/manifest.xml", ODT_MANIFEST, compress_type=zipfile.ZIP_DEFLATED)
    return path


TXT_CONTENT = ("Stellenanzeige\r\n\r\nWir suchen einen Prozessmanager (m/w/d) für die Optimierung unserer Abläufe "
               "im Einkauf.\r\nSie bringen Erfahrung mit SAP MM und Lieferantenmanagement mit.\r\n\r\n"
               "Wir bieten flexible Arbeitszeiten und Homeoffice an zwei Tagen pro Woche.\r\n")


def make_ad_txt(folder: Path, name: str = "Stellenanzeige.txt", encoding: str = "cp1252") -> Path:
    path = folder / name
    path.write_bytes(TXT_CONTENT.encode(encoding))
    return path
