"""From speech to highlighted passage: espeak-ng speech played in as audio file, through the real
segmenter, Whisper, analysis and search, to the events of the WebSocket."""

import time

import pytest
from fastapi.testclient import TestClient

from tests.fixtures import make_cv_pdf, make_notes_docx
from tests.speech import espeak_available, make_speech

from rtda.main import create_app

pytestmark = [pytest.mark.slow, pytest.mark.skipif(not espeak_available(), reason="espeak-ng / ffmpeg missing")]


def test_spoken_questions_highlight_the_fitting_passages(settings, tmp_path):
    settings.whisper_model = "small"
    speech = make_speech(["Guten Tag, schön dass es klappt.",
                          "Welche Erfahrung haben Sie mit SAP im Einkauf?",
                          "Wie gehen Sie mit Lieferanten um, die zu spät liefern?"], tmp_path, gain=0.05)
    with TestClient(create_app(settings, index_in_background=False)) as client:
        for path in (make_cv_pdf(tmp_path), make_notes_docx(tmp_path)):
            client.post("/api/documents", files=[("files", (path.name, path.read_bytes(), "application/octet-stream"))])
        with client.websocket_connect("/ws") as socket:
            assert socket.receive_json()["type"] == "snapshot"
            started = client.post("/api/session/start", json={"audio_file": str(speech), "file_speed": 4})
            assert started.status_code == 200, started.text
            finals, matches, levels = [], [], 0
            deadline = time.time() + 240
            while time.time() < deadline and len(matches) < 2:
                event = socket.receive_json()
                if event["type"] == "transcript.final":
                    finals.append(event["data"])
                elif event["type"] == "matches":
                    matches.append(event["data"])
                elif event["type"] == "level":
                    levels += 1
            deadline = time.time() + 30  # the file ends: the session stops by itself
            while time.time() < deadline and client.get("/api/state").json()["status"]["recording"]:
                time.sleep(0.5)
            assert not client.get("/api/state").json()["status"]["recording"]
        export = client.get("/api/transcript/export").text

    texts = [final["text"] for final in finals]
    assert len(finals) >= 3, texts
    assert levels > 0
    assert any("SAP" in text for text in texts) and any("Lieferanten" in text for text in texts)
    # The greeting is transcribed but not searched; each question finds its passage first.
    assert all(result["is_question"] for result in matches), matches
    assert "SAP-S/4HANA" in matches[0]["matches"][0]["text"]
    assert matches[0]["matches"][0]["rects"]  # highlight rectangles on the PDF page
    assert "Lieferverzug" in matches[1]["matches"][0]["text"]
    assert matches[1]["matches"][0]["paragraph"] is not None  # highlight in the DOCX paragraph
    assert "Gegenüber:" in export
    # Privacy: no audio file was written into the data folder.
    written = [p for p in settings.data_dir.rglob("*") if p.suffix.casefold() in (".wav", ".pcm", ".raw", ".mp3",
                                                                                     ".ogg", ".flac")]
    assert written == []
