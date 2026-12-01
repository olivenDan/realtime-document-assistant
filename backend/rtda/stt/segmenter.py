"""Cut a live audio stream into utterances (speech between pauses).

An energy detector against an adaptive noise floor: a frame counts as speech when it is clearly
louder than the recent background. This works for the quiet monitor of a call (its loudness follows
the app's volume) and a noisy microphone alike. faster-whisper's own VAD (Silero) then trims what is
left of silence inside an utterance.

While someone speaks, ``on_partial`` gets the utterance so far every ``partial_interval`` seconds; at
a pause of ``silence_end`` seconds (or after ``max_segment`` seconds) ``on_final`` gets all of it.
"""

from __future__ import annotations

import itertools
from collections import deque
from collections.abc import Callable

import numpy as np

from rtda.audio.capture import SAMPLE_RATE

FRAME = int(0.03 * SAMPLE_RATE)  # 30 ms
SPEECH_OVER_FLOOR_DB = 12.0  # a frame this much louder than the background is speech
ABSOLUTE_FLOOR_DB = -65.0  # anything quieter is silence, whatever the background
START_FRAMES = 3  # 90 ms of speech start an utterance
PRE_ROLL = 0.3  # seconds of audio kept from before the start (the first syllable)
MIN_SPEECH = 0.3  # seconds of speech an utterance needs: shorter bursts (a click, a cough) are dropped

_ids = itertools.count(1)


def frame_db(frame: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(frame)))) if frame.size else 0.0
    return 20 * np.log10(rms) if rms > 1e-9 else -120.0


class Segmenter:
    def __init__(self, on_partial: Callable[[int, np.ndarray], None], on_final: Callable[[int, np.ndarray, float], None],
                 silence_end: float = 0.7, max_segment: float = 12.0, partial_interval: float = 1.5):
        self.on_partial = on_partial
        self.on_final = on_final
        self.silence_frames = max(1, int(silence_end * SAMPLE_RATE / FRAME))
        self.max_samples = int(max_segment * SAMPLE_RATE)
        self.partial_samples = int(partial_interval * SAMPLE_RATE) if partial_interval > 0 else 0
        self.floor_db = -50.0
        self._rest = np.zeros(0, dtype=np.float32)
        self._pre = deque(maxlen=max(1, int(PRE_ROLL * SAMPLE_RATE / FRAME)))
        self._frames: list[np.ndarray] = []
        self._speech_run = 0
        self._silence_run = 0
        self._speech_frames = 0
        self._since_partial = 0
        self._samples_seen = 0
        self._started_at = 0.0
        self.segment_id = 0
        self.speaking = False

    def _is_speech(self, db: float) -> bool:
        return db > ABSOLUTE_FLOOR_DB and db > self.floor_db + SPEECH_OVER_FLOOR_DB

    def _track_floor(self, db: float) -> None:
        # Follows the background quickly downwards and slowly upwards (speech does not raise it much).
        if db < self.floor_db:
            self.floor_db = 0.7 * self.floor_db + 0.3 * db
        else:
            self.floor_db = 0.995 * self.floor_db + 0.005 * db

    def feed(self, chunk: np.ndarray) -> None:
        audio = np.concatenate([self._rest, chunk.astype(np.float32, copy=False)])
        count = len(audio) // FRAME
        for index in range(count):
            self._frame(audio[index * FRAME:(index + 1) * FRAME])
        self._rest = audio[count * FRAME:]

    def _frame(self, frame: np.ndarray) -> None:
        self._samples_seen += len(frame)
        db = frame_db(frame)
        speech = self._is_speech(db)
        if not self.speaking:
            self._track_floor(db)
            self._pre.append(frame)
            self._speech_run = self._speech_run + 1 if speech else 0
            if self._speech_run >= START_FRAMES:
                self.speaking = True
                self.segment_id = next(_ids)
                self._frames = list(self._pre)
                self._started_at = (self._samples_seen - len(self._frames) * FRAME) / SAMPLE_RATE
                self._silence_run = 0
                self._since_partial = 0
                self._speech_frames = self._speech_run
            return
        self._frames.append(frame)
        self._since_partial += len(frame)
        self._silence_run = 0 if speech else self._silence_run + 1
        self._speech_frames += 1 if speech else 0
        length = len(self._frames) * FRAME
        if self._silence_run >= self.silence_frames or length >= self.max_samples:
            self._finish()
        elif self.partial_samples and self._since_partial >= self.partial_samples:
            self._since_partial = 0
            self.on_partial(self.segment_id, np.concatenate(self._frames))

    def _finish(self) -> None:
        audio = np.concatenate(self._frames) if self._frames else np.zeros(0, dtype=np.float32)
        # Leave out the closing pause.
        audio = audio[: max(0, len(audio) - max(0, self._silence_run - 3) * FRAME)]
        segment_id, started = self.segment_id, self._started_at
        self.speaking = False
        self._frames, self._speech_run, self._silence_run = [], 0, 0
        self._pre.clear()
        if self._speech_frames * FRAME >= MIN_SPEECH * SAMPLE_RATE:
            self.on_final(segment_id, audio, started)
        self._speech_frames = 0

    def flush(self) -> None:
        """End the current utterance (the recording stops)."""
        if self.speaking:
            self._finish()
