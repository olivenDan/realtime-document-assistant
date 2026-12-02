import time

import pytest
from fastapi.testclient import TestClient

from tests.fixtures import make_cv_pdf, make_notes_docx

from rtda.main import create_app

pytestmark = pytest.mark.slow  # the documents are embedded


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings, index_in_background=False)) as client:
        yield client


def test_documents_can_be_imported_shown_and_removed(client, tmp_path):
    pdf, docx = make_cv_pdf(tmp_path), make_notes_docx(tmp_path)
    response = client.post("/api/documents", files=[
        ("files", (pdf.name, pdf.read_bytes(), "application/pdf")),
        ("files", (docx.name, docx.read_bytes(), "application/octet-stream"))])
    assert response.status_code == 200, response.text
    imported = response.json()
    assert [d["kind"] for d in imported] == ["pdf", "docx"] and all(d["segment_count"] > 0 for d in imported)
    detail = client.get(f"/api/documents/{imported[0]['id']}").json()
    assert detail["pages"] and detail["segments"][0]["rects"]
    page = client.get(f"/api/documents/{imported[0]['id']}/pages/0.png")
    assert page.status_code == 200 and page.content.startswith(b"\x89PNG")
    assert client.get(f"/api/documents/{imported[0]['id']}/pages/9.png").status_code == 404

    bad = client.post("/api/documents", files=[("files", ("x.rtf", b"{\\rtf1 hello}", "application/rtf"))])
    assert bad.status_code == 415

    found = client.post("/api/search", json={"text": "Was sind Ihre Gehaltsvorstellungen?"}).json()
    assert "58.000" in found["matches"][0]["text"] and found["matches"][0]["document_id"] == imported[1]["id"]

    from tests.fixtures import make_ad_txt, make_projects_odt
    odt, txt = make_projects_odt(tmp_path), make_ad_txt(tmp_path)
    more = client.post("/api/documents", files=[("files", (odt.name, odt.read_bytes(), "application/octet-stream")),
                                                 ("files", (txt.name, txt.read_bytes(), "text/plain"))])
    assert more.status_code == 200, more.text
    assert [d["kind"] for d in more.json()] == ["odt", "txt"]
    assert client.get("/api/state").json()["status"]["message"] == "4 Dokument(e) bereit"
    found = client.post("/api/search", json={"text": "Haben Sie eine Web-App programmiert?"}).json()
    assert "Lagerverwaltung" in found["matches"][0]["text"]
    for extra in more.json():
        client.delete(f"/api/documents/{extra['id']}")

    assert client.delete(f"/api/documents/{imported[1]['id']}").status_code == 200
    assert [d["id"] for d in client.get("/api/documents").json()] == [imported[0]["id"]]


def test_health_tells_the_process_its_start_and_whether_it_records(client):
    import os
    health = client.get("/api/health").json()
    assert health["ok"] and health["pid"] == os.getpid() and health["recording"] is False
    assert health["transcript"] == 0
    assert 0 < time.time() - health["started"] < 3600


def test_requests_from_other_web_sites_are_refused_and_shutdown_needs_the_launcher(client):
    import pytest as _pytest
    from starlette.websockets import WebSocketDisconnect

    evil = {"Origin": "https://evil.example"}
    assert client.get("/api/documents", headers=evil).status_code == 403
    assert client.post("/api/session/start", json={"sources": []}, headers=evil).status_code == 403
    assert client.get("/api/documents", headers={"Origin": "http://localhost:3000"}).status_code == 200
    assert client.get("/api/documents", headers={"Origin": "http://127.0.0.1:8765"}).status_code == 200
    assert client.get("/api/documents").status_code == 200  # no Origin: curl, the launcher
    with _pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers=evil) as socket:
            socket.receive_json()
    assert client.post("/api/shutdown").status_code == 403  # a web page cannot set the header
    stopped = client.post("/api/shutdown", headers={"X-RTDA-Launcher": "1"})
    assert stopped.status_code == 200 and stopped.json() == {"stopping": True}


def test_settings_are_checked_and_kept(client, settings):
    assert client.put("/api/settings", json={"whisper_model": "gigantic"}).status_code == 400
    assert client.put("/api/settings", json={"min_score": 2}).status_code == 400
    changed = client.put("/api/settings", json={"min_score": 0.5, "whisper_model": "base"}).json()
    assert changed["min_score"] == 0.5 and changed["whisper_model"] == "base"
    assert 'whisper_model = "base"' in settings.config_file.read_text()


def test_the_websocket_sends_a_snapshot_and_search_results(client, tmp_path):
    pdf = make_cv_pdf(tmp_path)
    client.post("/api/documents", files=[("files", (pdf.name, pdf.read_bytes(), "application/pdf"))])
    with client.websocket_connect("/ws") as socket:
        snapshot = socket.receive_json()
        assert snapshot["type"] == "snapshot" and len(snapshot["data"]["documents"]) == 1
        socket.send_json({"type": "search", "text": "Welche Erfahrung haben Sie mit SAP?"})
        deadline = time.time() + 20
        while time.time() < deadline:
            event = socket.receive_json()
            if event["type"] == "matches":
                assert "SAP-S/4HANA" in event["data"]["matches"][0]["text"]
                break
        else:
            raise AssertionError("no matches event")


def test_a_session_needs_a_source_and_audio_sources_are_listed(client):
    assert client.post("/api/session/start", json={"sources": []}).status_code == 400
    sources = client.get("/api/audio/sources")
    assert sources.status_code in (200, 503)  # 503 where there is no PipeWire / PulseAudio
    if sources.status_code == 200:
        assert all(s["kind"] in ("monitor", "input") for s in sources.json()["sources"])
