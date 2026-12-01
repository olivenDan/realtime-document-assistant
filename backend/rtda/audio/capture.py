"""Record a source into memory: 16 kHz mono float32 chunks for the speech recognition.

``ParecCapture`` reads a PipeWire / PulseAudio source with ``parec`` (no PortAudio needed).
``FileCapture`` plays an audio file in (decoded by ffmpeg), at real-time speed or faster - for
tests and demos without a call.

Nothing is written to disk: the chunks only pass through memory to the callback.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
CHUNK_SECONDS = 0.1
CHUNK_BYTES = int(SAMPLE_RATE * CHUNK_SECONDS) * 2  # s16le mono


def level(chunk: np.ndarray) -> float:
    """Loudness 0..1 of a chunk (RMS, on a dB scale from -60 dB to 0 dB)."""
    if chunk.size == 0:
        return 0.0
    rms = float(np.sqrt(np.mean(np.square(chunk))))
    if rms <= 1e-6:
        return 0.0
    return float(min(1.0, max(0.0, (20 * np.log10(rms) + 60) / 60)))


class Capture:
    """Base: a reader thread that hands float32 chunks to ``on_chunk``."""

    def __init__(self, on_chunk: Callable[[np.ndarray], None], on_error: Callable[[str], None] = lambda m: None):
        self.on_chunk = on_chunk
        self.on_error = on_error
        self._process: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def _command(self) -> list[str]:
        raise NotImplementedError

    def _pace(self) -> float:
        """Seconds to wait between chunks (0: as fast as they come)."""
        return 0.0

    def start(self) -> None:
        command = self._command()
        try:
            self._process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as error:
            raise RuntimeError(f"recording could not start: {error}") from error
        self._thread = threading.Thread(target=self._read, name=f"capture-{type(self).__name__}", daemon=True)
        self._thread.start()

    def _read(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        pace = self._pace()
        while not self._stop.is_set():
            data = self._process.stdout.read(CHUNK_BYTES)
            if not data:
                break
            chunk = np.frombuffer(data[: len(data) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
            try:
                self.on_chunk(chunk)
            except Exception:  # noqa: BLE001 - one bad chunk must not end the recording
                log.exception("audio chunk not processed")
            if pace:
                time.sleep(pace)
        if not self._stop.is_set():
            error = (self._process.stderr.read() or b"").decode(errors="replace").strip() if self._process.stderr else ""
            code = self._process.poll()
            if code not in (0, None) or error:
                self.on_error(f"recording ended: {error or f'exit code {code}'}")
        self.finished()

    def finished(self) -> None:
        """Called once the input has ended (file played to the end, source gone)."""

    def stop(self) -> None:
        self._stop.set()
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._process.kill()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=3)


class ParecCapture(Capture):
    """A live source of PipeWire / PulseAudio, e.g. ``....monitor`` (the call partner) or a microphone."""

    def __init__(self, source: str, on_chunk, on_error=lambda message: None):
        super().__init__(on_chunk, on_error)
        self.source = source

    def _command(self) -> list[str]:
        parec = shutil.which("parec")
        if parec is None:
            raise RuntimeError("parec not found: install pipewire-pulseaudio (or pulseaudio-utils)")
        return [parec, f"--device={self.source}", "--format=s16le", f"--rate={SAMPLE_RATE}", "--channels=1",
                "--raw", "--latency-msec=100", "--client-name=Real-Time Document Assistant",
                "--stream-name=Transkription"]


class FileCapture(Capture):
    """An audio file played in through ffmpeg; ``speed`` 1 = real time, 0 = as fast as possible."""

    def __init__(self, path: Path, on_chunk, on_error=lambda message: None, speed: float = 1.0,
                 on_end: Callable[[], None] = lambda: None):
        super().__init__(on_chunk, on_error)
        self.path = Path(path)
        self.speed = speed
        self.on_end = on_end

    def _command(self) -> list[str]:
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise RuntimeError("ffmpeg not found: it is needed to play an audio file in")
        if not self.path.is_file():
            raise RuntimeError(f"audio file not found: {self.path}")
        return [ffmpeg, "-nostdin", "-loglevel", "error", "-i", str(self.path), "-ac", "1", "-ar", str(SAMPLE_RATE),
                "-f", "s16le", "-"]

    def _pace(self) -> float:
        return CHUNK_SECONDS / self.speed if self.speed > 0 else 0.0

    def finished(self) -> None:
        self.on_end()
