"""German test speech made with espeak-ng (no microphone needed), as a WAV in a given folder."""

from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

RATE = 16_000


def espeak_available() -> bool:
    return shutil.which("espeak-ng") is not None and shutil.which("ffmpeg") is not None


def _speak(text: str, folder: Path, index: int) -> np.ndarray:
    raw = folder / f"_part{index}.wav"
    subprocess.run(["espeak-ng", "-v", "de", "-s", "145", "-w", str(raw), text], check=True)
    done = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(raw), "-ac", "1", "-ar", str(RATE),
                           "-f", "s16le", "-"], check=True, capture_output=True)
    raw.unlink()
    return np.frombuffer(done.stdout, dtype="<i2").astype(np.float32) / 32768.0


def make_speech(sentences: list[str], folder: Path, pause: float = 1.2, gain: float = 1.0,
                name: str = "speech.wav") -> Path:
    """One WAV with every sentence, ``pause`` seconds of (slightly noisy) silence before and between."""
    rng = np.random.default_rng(1)
    silence = lambda: (rng.normal(0, 0.0005, int(pause * RATE))).astype(np.float32)  # noqa: E731
    parts = [silence()]
    for index, sentence in enumerate(sentences):
        parts += [_speak(sentence, folder, index) * gain, silence()]
    audio = np.clip(np.concatenate(parts), -1, 1)
    path = folder / name
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((audio * 32767).astype("<i2").tobytes())
    return path
