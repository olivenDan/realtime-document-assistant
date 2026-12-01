"""Speech to text with faster-whisper (CTranslate2, int8 on the CPU), German by default.

One worker thread transcribes the utterances of every speaker in order. Final results always go
first; a partial result that is already outdated (a newer one, or the final, is waiting) is dropped,
so the transcript keeps up even when the CPU is busy.

Words from the imported documents are given to Whisper as ``hotwords``, so names and technical terms
(e.g. "S/4HANA", "ServiceNow") are recognised as they are written there.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)

# What Whisper writes on silence or noise (it was trained on subtitles).
HALLUCINATIONS = re.compile(
    r"(?i)^\W*(untertitel|vielen dank( fürs zuschauen| für ihre aufmerksamkeit)?|danke( schön)?|"
    r"copyright|swr|zdf|ard|amara\.org|bis zum nächsten mal|tschüss|\.+|…)\W*$")


@dataclass
class Job:
    speaker: str
    segment_id: int
    audio: np.ndarray
    final: bool
    started: float = 0.0  # seconds since the recording started
    queued: float = 0.0


def normalise(audio: np.ndarray) -> np.ndarray:
    """Bring quiet speech (e.g. a call at low volume) to a usual level."""
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak < 1e-4:
        return audio
    return (audio * min(30.0, 0.9 / peak)).astype(np.float32)


class Transcriber:
    def __init__(self, model_name: str = "small", compute_type: str = "int8", threads: int = 0, language: str = "de",
                 on_partial: Callable[[str, int, str], None] = lambda *a: None,
                 on_final: Callable[[str, int, str, float, float], None] = lambda *a: None,
                 on_status: Callable[[str, str], None] = lambda *a: None):
        self.model_name = model_name
        self.compute_type = compute_type
        self.threads = threads
        self.language = language
        self.on_partial = on_partial
        self.on_final = on_final
        self.on_status = on_status
        self.hotwords = ""
        self._model = None
        self._queue: queue.Queue[Job | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._latest_partial: dict[tuple[str, int], float] = {}
        self._finalised: set[tuple[str, int]] = set()
        self.last_latency = 0.0

    # ------------------------------------------------------------ model
    def load(self) -> None:
        if self._model is not None:
            return
        from faster_whisper import WhisperModel  # heavy import, only when needed

        self.on_status("loading", f"Spracherkennung wird geladen (Whisper {self.model_name})…")
        started = time.monotonic()
        self._model = WhisperModel(self.model_name, device="cpu", compute_type=self.compute_type,
                                   cpu_threads=self.threads)
        log.info("Whisper %s loaded in %.1f s", self.model_name, time.monotonic() - started)

    # ------------------------------------------------------------ queue
    def start(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._work, name="transcriber", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        if self._thread is not None:
            self._queue.put(None)
            self._thread.join(timeout=30)
            self._thread = None

    def submit(self, job: Job) -> None:
        job.queued = time.monotonic()
        key = (job.speaker, job.segment_id)
        if job.final:
            self._finalised.add(key)
        else:
            self._latest_partial[key] = job.queued
        self._queue.put(job)

    def pending(self) -> int:
        return self._queue.qsize()

    def wait_idle(self, timeout: float = 120.0) -> bool:
        """Wait until every job is done (tests)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self._queue.unfinished_tasks == 0:
                return True
            time.sleep(0.05)
        return False

    def _work(self) -> None:
        try:
            self.load()
        except Exception as error:  # noqa: BLE001 - shown in the dashboard
            log.exception("Whisper could not be loaded")
            self.on_status("error", f"Spracherkennung konnte nicht geladen werden: {error}")
            # Drain the queue, so wait_idle() does not hang.
            while True:
                job = self._queue.get()
                self._queue.task_done()
                if job is None:
                    return
        self.on_status("ready", "Spracherkennung bereit")
        while True:
            job = self._queue.get()
            try:
                if job is None:
                    return
                key = (job.speaker, job.segment_id)
                if not job.final and (key in self._finalised or self._latest_partial.get(key, 0) > job.queued):
                    continue  # outdated partial
                text = self.transcribe(job.audio, final=job.final)
                if job.final:
                    self.last_latency = time.monotonic() - job.queued
                    self._latest_partial.pop(key, None)
                    if text:
                        self.on_final(job.speaker, job.segment_id, text, job.started, len(job.audio) / 16000)
                elif text:
                    self.on_partial(job.speaker, job.segment_id, text)
            except Exception:  # noqa: BLE001 - one utterance must not stop the transcription
                log.exception("utterance not transcribed")
            finally:
                self._queue.task_done()

    def transcribe(self, audio: np.ndarray, final: bool = True) -> str:
        self.load()
        segments, _info = self._model.transcribe(
            normalise(audio), language=self.language, beam_size=5 if final else 1, vad_filter=True,
            condition_on_previous_text=False, without_timestamps=True,
            hotwords=self.hotwords or None,
        )
        parts = []
        for segment in segments:
            if segment.no_speech_prob > 0.6 and segment.avg_logprob < -1.0:
                continue
            text = segment.text.strip()
            if text and not HALLUCINATIONS.match(text):
                parts.append(text)
        return " ".join(parts).strip()
