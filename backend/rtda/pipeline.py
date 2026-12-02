"""The assistant: recording -> utterances -> transcript -> questions / key terms -> search -> events.

Per audio source: a capture (parec, soundcard / WASAPI, or a file) feeds a Segmenter; each finished utterance is
transcribed (one shared Transcriber), analysed, searched in the documents, and the dashboard gets
``transcript.final``, ``topics`` and ``matches``. Partial results and audio levels go out while
someone speaks.

State kept in memory only: the transcript, the topics, the recent matches. Nothing of the audio is
kept: chunks go from the capture straight into the segmenter and are dropped after transcription.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from rtda.analysis import claude
from rtda.analysis.text import TopicTracker, analyse, worth_searching
from rtda.audio.capture import FileCapture, level, make_capture
from rtda.config import Settings
from rtda.documents.store import DocumentStore
from rtda.events import EventBus
from rtda.search.index import Embedder, SearchIndex
from rtda.stt.engine import Job, Transcriber
from rtda.stt.segmenter import Segmenter

log = logging.getLogger(__name__)

LEVEL_INTERVAL = 0.2  # seconds between level events per source
HIGHLIGHT_MEMORY = 6  # the matches of this many utterances stay highlighted (fading)


@dataclass
class SourceRun:
    name: str
    speaker: str
    capture: object
    segmenter: Segmenter
    level: float = 0.0
    last_level_event: float = 0.0


@dataclass
class Utterance:
    id: str
    speaker: str
    text: str
    time: float
    duration: float
    questions: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)


class Assistant:
    def __init__(self, settings: Settings, bus: EventBus):
        self.settings = settings
        self.bus = bus
        self.store = DocumentStore(settings.data_dir / "documents")
        self.embedder = Embedder(settings.embedding_model)
        self.index = SearchIndex(self.embedder, self.store)
        self.topics = TopicTracker()
        self.transcriber: Transcriber | None = None
        self.sources: dict[str, SourceRun] = {}
        self.transcript: list[Utterance] = []
        self.recent_matches: deque[dict] = deque(maxlen=HIGHLIGHT_MEMORY)
        self.status = {"recording": False, "transcription": "idle", "message": "Bereit", "indexing": False,
                       "documents_ready": False, "model": settings.whisper_model, "latency": 0.0, "pending": 0}
        self.vocabulary: set[str] = set()
        self._hotword_source: dict[str, int] = {}
        self._lock = threading.RLock()
        self._session_started = 0.0

    # ------------------------------------------------------------ documents
    def index_documents(self) -> None:
        """Embed every stored document (from the cache when possible); runs in the background at start."""
        self._set_status(indexing=True, message="Dokumente werden für die Suche vorbereitet…")
        try:
            for document in self.store.all():
                self.index.add(document)
            self._refresh_vocabulary()
            self._set_status(indexing=False, documents_ready=True,
                             message=f"{len(self.store.documents)} Dokument(e) bereit")
        except Exception as error:  # noqa: BLE001 - shown in the dashboard
            log.exception("documents not indexed")
            self._set_status(indexing=False, message=f"Suche nicht bereit: {error}")
            self.bus.publish("error", {"message": f"Die Suche konnte nicht vorbereitet werden: {error}"})

    def add_document(self, data: bytes, filename: str):
        document = self.store.add(data, filename)
        try:
            self.index.add(document)
        except Exception:
            self.store.remove(document.id)
            raise
        self._refresh_vocabulary()
        self.bus.publish("documents", [d.to_dict(with_segments=False) for d in self.store.all()])
        self._set_status(documents_ready=True, message=f"{len(self.store.documents)} Dokument(e) bereit")
        return document

    def remove_document(self, document_id: str) -> bool:
        removed = self.store.remove(document_id)
        self.index.remove(document_id)
        self._refresh_vocabulary()
        self.bus.publish("documents", [d.to_dict(with_segments=False) for d in self.store.all()])
        self._set_status(message=f"{len(self.store.documents)} Dokument(e) bereit")
        return removed

    def _refresh_vocabulary(self) -> None:
        words: dict[str, int] = {}
        for document in self.store.all():
            for segment in document.segments:
                for word in segment.search_text.split():
                    word = word.strip(".,;:!?()[]\"'„“")
                    if len(word) >= 3:
                        words[word] = words.get(word, 0) + 1
        self.vocabulary = {word.casefold() for word in words}
        if self.transcriber is not None:
            self.transcriber.hotwords = self._hotwords(words)
        self._hotword_source = words

    @staticmethod
    def _hotwords(words: dict[str, int]) -> str:
        """Names and technical terms of the documents (capitalised, with digits or symbols) for Whisper."""
        special = [word for word in words if (word[:1].isupper() and len(word) >= 4) or any(c in word for c in "/+#")
                   or (word.isupper() and len(word) >= 2)]
        special.sort(key=lambda word: words[word], reverse=True)
        return " ".join(special[:60])

    # ------------------------------------------------------------ session
    def start_session(self, sources: list[dict] | None = None, audio_file: str | None = None,
                      file_speed: float = 1.0) -> None:
        """Record ``sources`` ([{"name", "speaker"}]) or play ``audio_file`` in."""
        with self._lock:
            if self.status["recording"]:
                self.stop_session()
            if not sources and not audio_file:
                raise ValueError("Keine Audioquelle gewählt.")
            if audio_file and not self.settings.allow_file_source:
                raise ValueError("Das Einspielen von Audiodateien ist abgeschaltet.")
            self._ensure_transcriber()
            self._session_started = time.monotonic()
            planned = [{"name": audio_file, "speaker": "Gegenüber", "file": True}] if audio_file else sources
            for source in planned:
                self._start_source(source["name"], source.get("speaker") or "Gegenüber", bool(source.get("file")),
                                   file_speed)
            self._set_status(recording=True, message="Aufnahme läuft",
                             sources=[{"name": s.name, "speaker": s.speaker} for s in self.sources.values()])
            log.info("session started with %d source(s)", len(self.sources))

    def _ensure_transcriber(self) -> None:
        if self.transcriber is not None and self.transcriber.model_name == self.settings.whisper_model:
            self.transcriber.start()
            return
        if self.transcriber is not None:
            self.transcriber.stop()
        self.transcriber = Transcriber(
            self.settings.whisper_model, self.settings.whisper_compute_type, self.settings.whisper_threads,
            self.settings.language, on_partial=self._on_partial, on_final=self._on_final,
            on_status=lambda state, message: self._set_status(transcription=state, message=message))
        self.transcriber.hotwords = self._hotwords(self._hotword_source)
        self._set_status(model=self.settings.whisper_model)
        self.transcriber.start()

    def _start_source(self, name: str, speaker: str, is_file: bool, file_speed: float) -> None:
        key = f"{speaker}:{name}"

        def partial(segment_id: int, audio: np.ndarray) -> None:
            if self.settings.partial_results and self.transcriber is not None:
                self.transcriber.submit(Job(speaker, segment_id, audio, False))

        def final(segment_id: int, audio: np.ndarray, started: float) -> None:
            if self.transcriber is not None:
                self.transcriber.submit(Job(speaker, segment_id, audio, True, started))
                self._set_status(pending=self.transcriber.pending())

        segmenter = Segmenter(partial, final, self.settings.silence_end, self.settings.max_segment,
                              self.settings.partial_interval)

        def on_chunk(chunk: np.ndarray) -> None:
            run = self.sources.get(key)
            segmenter.feed(chunk)
            if run is None:
                return
            run.level = max(level(chunk), run.level * 0.6)
            now = time.monotonic()
            if now - run.last_level_event >= LEVEL_INTERVAL:
                run.last_level_event = now
                self.bus.publish("level", {"speaker": speaker, "name": name, "level": round(run.level, 3),
                                           "speaking": segmenter.speaking})

        def on_error(message: str) -> None:
            log.warning("%s: %s", speaker, message)
            self.bus.publish("error", {"message": f"Aufnahme {speaker}: {message}"})

        def file_ended() -> None:
            segmenter.flush()
            self.bus.publish("source_ended", {"name": name})
            # The file was the only source: the session is over (stopped from another thread, as
            # this one is the capture's own reader).
            threading.Thread(target=self._end_if_current, args=(key,), daemon=True).start()

        if is_file:
            capture = FileCapture(Path(name), on_chunk, on_error, speed=file_speed, on_end=file_ended)
        else:
            capture = make_capture(name, on_chunk, on_error, self.settings.audio_backend)
        self.sources[key] = SourceRun(name, speaker, capture, segmenter)
        capture.start()

    def _end_if_current(self, key: str) -> None:
        with self._lock:
            current = key in self.sources
        if current:
            self.stop_session()

    def stop_session(self) -> None:
        with self._lock:
            runs = list(self.sources.values())
            self.sources.clear()
        for run in runs:
            run.capture.stop()
            run.segmenter.flush()
        self._set_status(recording=False, sources=[], message="Aufnahme beendet")
        log.info("session stopped")

    def shutdown(self) -> None:
        self.stop_session()
        if self.transcriber is not None:
            self.transcriber.stop()

    # ------------------------------------------------------------ results
    def _on_partial(self, speaker: str, segment_id: int, text: str) -> None:
        self.bus.publish("transcript.partial", {"id": f"{speaker}-{segment_id}", "speaker": speaker, "text": text})

    def _on_final(self, speaker: str, segment_id: int, text: str, started: float, duration: float) -> None:
        analysis = analyse(text, self.vocabulary)
        utterance = Utterance(id=f"{speaker}-{segment_id}", speaker=speaker, text=text, time=time.time(),
                              duration=round(duration, 1), questions=analysis.questions, keywords=analysis.keywords)
        with self._lock:
            self.transcript.append(utterance)
        if self.settings.log_content:
            log.info("%s: %s", speaker, text)
        else:
            log.debug("utterance %s: %d characters", utterance.id, len(text))
        self.topics.add(analysis, speaker)
        self.bus.publish("transcript.final", utterance.__dict__)
        self.bus.publish("topics", {"topics": self.topics.topics(), "questions": list(self.topics.recent_questions)})
        if self.transcriber is not None:
            self._set_status(latency=round(self.transcriber.last_latency, 1), pending=self.transcriber.pending())
        if worth_searching(analysis, self.vocabulary):
            self.search_for(utterance)

    def _query(self, utterance: Utterance) -> str:
        """The utterance; a short one ("Und bei SAP?") with the previous utterance of the same speaker."""
        if len(utterance.text.split()) >= 6:
            return utterance.text
        with self._lock:
            earlier = [u for u in self.transcript if u.speaker == utterance.speaker and u.id != utterance.id]
        return f"{earlier[-1].text} {utterance.text}" if earlier else utterance.text

    def search_for(self, utterance: Utterance) -> list[dict]:
        if self.index.size == 0:
            return []
        try:
            matches = self.index.search(self._query(utterance), limit=self.settings.max_matches,
                                        min_score=self.settings.min_score, keywords=utterance.keywords)
        except Exception as error:  # noqa: BLE001 - shown in the dashboard
            log.exception("search failed")
            self.bus.publish("error", {"message": f"Suche fehlgeschlagen: {error}"})
            return []
        result = {"utterance_id": utterance.id, "speaker": utterance.speaker, "query": utterance.text,
                  "is_question": bool(utterance.questions), "time": utterance.time,
                  "matches": [match.to_dict() for match in matches]}
        with self._lock:
            self.recent_matches.appendleft(result)
        self.bus.publish("matches", result)
        if matches and utterance.questions and self.settings.claude_enabled:
            threading.Thread(target=self._claude_points, args=(utterance, result), daemon=True).start()
        return result["matches"]

    def manual_search(self, text: str) -> dict:
        """A search typed in the dashboard (not part of the transcript)."""
        analysis = analyse(text, self.vocabulary)
        utterance = Utterance(id=f"suche-{int(time.time() * 1000)}", speaker="Suche", text=text, time=time.time(),
                              duration=0, questions=analysis.questions, keywords=analysis.keywords)
        self.search_for(utterance)
        return self.recent_matches[0] if self.recent_matches else {}

    def _claude_points(self, utterance: Utterance, result: dict) -> None:
        context = " ".join(u.text for u in self.transcript[-6:])
        passages = [match["text"] for match in result["matches"][:5]]
        try:
            points, via = claude.answer_points(utterance.questions[-1], context, passages,
                                               model=self.settings.claude_model)
        except claude.ClaudeUnavailable as error:
            self.bus.publish("error", {"message": f"Claude nicht verfügbar: {error}"})
            return
        self.bus.publish("insight", {"utterance_id": utterance.id, "question": utterance.questions[-1],
                                     "points": points, "via": via})

    # ------------------------------------------------------------ state
    def _set_status(self, **changes) -> None:
        with self._lock:
            self.status.update(changes)
            snapshot = dict(self.status)
        self.bus.publish("status", snapshot)

    def clear_transcript(self) -> None:
        with self._lock:
            self.transcript.clear()
            self.recent_matches.clear()
        self.topics.clear()
        self.bus.publish("cleared", {})

    def export_transcript(self) -> str:
        with self._lock:
            lines = [f"[{time.strftime('%H:%M:%S', time.localtime(u.time))}] {u.speaker}: {u.text}"
                     for u in self.transcript]
        return "\n".join(lines) + ("\n" if lines else "")

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "status": dict(self.status),
                "documents": [d.to_dict(with_segments=False) for d in self.store.all()],
                "transcript": [u.__dict__ for u in self.transcript[-200:]],
                "topics": {"topics": self.topics.topics(), "questions": list(self.topics.recent_questions)},
                "matches": list(self.recent_matches),
            }
