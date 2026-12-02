"""Record a source into memory: 16 kHz mono float32 chunks for the speech recognition.

``ParecCapture`` reads a PipeWire / PulseAudio source with ``parec`` (Linux, no PortAudio needed).
``SoundcardCapture`` reads a device with the ``soundcard`` library (Windows: WASAPI, also the
loopback of a speaker / headset; macOS; Linux).
``FileCapture`` plays an audio file in (WAV directly, other formats through ffmpeg), at real-time
speed or faster - for tests and demos without a call.
``make_capture`` picks the one for a source and the audio backend.

Nothing is written to disk: the chunks only pass through memory to the callback.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 16_000
CHUNK_SECONDS = 0.1
CHUNK_BYTES = int(SAMPLE_RATE * CHUNK_SECONDS) * 2  # s16le mono


def resample(audio: np.ndarray, rate: int, target: int = SAMPLE_RATE) -> np.ndarray:
    """``audio`` at ``rate`` Hz as ``target`` Hz: low-pass, then every n-th sample (48 kHz -> 16 kHz),
    or linear interpolation for other ratios (44.1 kHz)."""
    if rate == target or audio.size == 0:
        return audio.astype(np.float32, copy=False)
    if rate > target:  # keep only what the target rate can carry (no aliasing)
        taps = np.arange(-32, 33)
        cutoff = 0.45 * target / rate
        kernel = 2 * cutoff * np.sinc(2 * cutoff * taps) * np.hamming(len(taps))
        audio = np.convolve(audio, kernel / kernel.sum(), mode="same")
    if rate % target == 0:
        return audio[:: rate // target].astype(np.float32)
    positions = np.arange(0, len(audio), rate / target)
    return np.interp(positions, np.arange(len(audio)), audio).astype(np.float32)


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


class SoundcardCapture(Capture):
    """A device of the ``soundcard`` library: on Windows a microphone or the loopback of a speaker /
    headset (what a Teams call plays), via WASAPI shared mode - other apps keep using the device."""

    RATES = (SAMPLE_RATE, 48_000, 44_100)  # asked in this order; the device converts if it can

    def __init__(self, device_id: str, on_chunk, on_error=lambda message: None):
        super().__init__(on_chunk, on_error)
        self.device_id = device_id

    def start(self) -> None:
        from rtda.audio.sources import soundcard_module

        soundcard = soundcard_module()
        try:
            self._device = soundcard.get_microphone(id=self.device_id, include_loopback=True)
        except Exception as error:  # noqa: BLE001 - IndexError / WASAPI errors
            raise RuntimeError(f"audio device not found: {self.device_id} ({error})") from error
        self._thread = threading.Thread(target=self._record, name="capture-soundcard", daemon=True)
        self._thread.start()

    def _record(self) -> None:
        if sys.platform == "win32":  # WASAPI is COM: every thread that uses it initialises COM
            import ctypes

            ctypes.windll.ole32.CoInitializeEx(None, 0x0)  # type: ignore[attr-defined]
        last_error = None
        for rate in self.RATES:
            try:
                channels = max(1, int(getattr(self._device, "channels", 1) or 1))
                with self._device.recorder(samplerate=rate, channels=channels,
                                           blocksize=int(rate * CHUNK_SECONDS)) as recorder:
                    while not self._stop.is_set():
                        data = recorder.record(numframes=int(rate * CHUNK_SECONDS))
                        if data.size == 0:
                            continue
                        mono = data.mean(axis=1) if data.ndim == 2 else data
                        try:
                            self.on_chunk(resample(np.asarray(mono, dtype=np.float32), rate))
                        except Exception:  # noqa: BLE001 - one bad chunk must not end the recording
                            log.exception("audio chunk not processed")
                return
            except Exception as error:  # noqa: BLE001 - this rate is not supported: try the next one
                last_error = error
                log.info("recording at %d Hz not possible (%s)", rate, error)
        if not self._stop.is_set():
            self.on_error(f"recording failed: {last_error}")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=3)


class FileCapture(Capture):
    """An audio file played in (WAV directly, other formats through ffmpeg); ``speed`` 1 = real time,
    0 = as fast as possible."""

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

    def start(self) -> None:
        if self.path.suffix.casefold() != ".wav" or not self.path.is_file():
            super().start()  # through ffmpeg
            return
        try:
            audio = read_wav(self.path)
        except (OSError, wave.Error, EOFError, ValueError):
            super().start()  # a WAV the wave module cannot read (e.g. float, compressed): ffmpeg
            return
        self._thread = threading.Thread(target=self._play, args=(audio,), name="capture-file", daemon=True)
        self._thread.start()

    def _play(self, audio: np.ndarray) -> None:
        step, pace = int(SAMPLE_RATE * CHUNK_SECONDS), self._pace()
        for start in range(0, len(audio), step):
            if self._stop.is_set():
                break
            try:
                self.on_chunk(audio[start:start + step])
            except Exception:  # noqa: BLE001
                log.exception("audio chunk not processed")
            if pace:
                time.sleep(pace)
        self.finished()

    def finished(self) -> None:
        self.on_end()


def read_wav(path: Path) -> np.ndarray:
    """A PCM WAV file (8, 16, 24 or 32 bit, any channels and rate) as 16 kHz mono float32."""
    with wave.open(str(path), "rb") as source:
        channels, width, rate = source.getnchannels(), source.getsampwidth(), source.getframerate()
        data = source.readframes(source.getnframes())
    if width == 1:
        audio = (np.frombuffer(data, dtype=np.uint8).astype(np.float32) - 128) / 128
    elif width == 2:
        audio = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
    elif width == 3:
        raw = np.frombuffer(data, dtype=np.uint8).reshape(-1, 3)
        values = (raw[:, 0].astype(np.int32) | (raw[:, 1].astype(np.int32) << 8) | (raw[:, 2].astype(np.int32) << 16))
        audio = np.where(values >= 1 << 23, values - (1 << 24), values).astype(np.float32) / (1 << 23)
    elif width == 4:
        audio = np.frombuffer(data, dtype="<i4").astype(np.float32) / 2**31
    else:
        raise ValueError(f"unsupported sample width {width}")
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return resample(audio, rate)


def make_capture(source: str, on_chunk, on_error=lambda message: None, audio_backend: str = "auto") -> Capture:
    """The recorder for a live source with the configured audio backend."""
    from rtda.audio.sources import backend

    if backend(audio_backend) == "soundcard":
        return SoundcardCapture(source, on_chunk, on_error)
    return ParecCapture(source, on_chunk, on_error)
