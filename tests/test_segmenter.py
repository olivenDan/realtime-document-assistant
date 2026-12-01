import numpy as np

from rtda.stt.engine import HALLUCINATIONS, normalise
from rtda.stt.segmenter import Segmenter

RATE = 16_000


def burst(seconds, amplitude=0.05):
    t = np.arange(int(seconds * RATE)) / RATE
    return (amplitude * np.sin(2 * np.pi * 220 * t) * (1 + 0.3 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)


def quiet(seconds):
    return np.random.default_rng(0).normal(0, 0.0003, int(seconds * RATE)).astype(np.float32)


def run(audio, **options):
    partials, finals = [], []
    segmenter = Segmenter(lambda i, a: partials.append((i, len(a))), lambda i, a, s: finals.append((i, len(a), s)),
                          **options)
    for start in range(0, len(audio), 1600):  # 100 ms chunks, as the capture delivers them
        segmenter.feed(audio[start:start + 1600])
    segmenter.flush()
    return partials, finals


def test_utterances_end_at_pauses_and_partials_come_while_speaking():
    audio = np.concatenate([quiet(1.0), burst(3.2), quiet(1.2), burst(1.0), quiet(1.0)])
    partials, finals = run(audio, silence_end=0.7, partial_interval=1.5)
    assert len(finals) == 2
    assert 3.0 <= finals[0][1] / RATE <= 3.9 and 0.7 <= finals[0][2] <= 1.0  # starts ~1 s in
    assert len([p for p in partials if p[0] == finals[0][0]]) == 2  # at ~1.5 s and ~3 s


def test_quiet_speech_counts_and_clicks_do_not():
    audio = np.concatenate([quiet(1.0), burst(2.0, amplitude=0.004), quiet(1.0), burst(0.15), quiet(1.0)])
    _partials, finals = run(audio, partial_interval=0)
    assert len(finals) == 1 and finals[0][1] / RATE > 1.8


def test_long_speech_is_cut_and_audio_is_levelled():
    _partials, finals = run(np.concatenate([quiet(0.5), burst(7.0), quiet(1.0)]), max_segment=3.0, partial_interval=0)
    assert len(finals) == 3
    assert abs(float(np.max(np.abs(normalise(burst(1, amplitude=0.05))))) - 0.9) < 0.01
    assert float(np.max(np.abs(normalise(burst(1, amplitude=0.001))))) < 0.1  # at most 30x: noise stays noise
    assert HALLUCINATIONS.match("Vielen Dank.") and not HALLUCINATIONS.match("Vielen Dank für die Frage zu SAP.")
