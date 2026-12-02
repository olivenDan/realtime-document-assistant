"""What makes the assistant run on Windows: the soundcard (WASAPI) audio way, WAV files without
ffmpeg, the data folder, finding Claude Code. The Windows devices are imitated here."""

import sys
import time
import types
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

from rtda.audio import capture, sources

RATE = 16_000


def tone(rate, seconds=1.0, frequency=440.0):
    t = np.arange(int(rate * seconds)) / rate
    return (0.5 * np.sin(2 * np.pi * frequency * t)).astype(np.float32)


def dominant_frequency(audio, rate):
    spectrum = np.abs(np.fft.rfft(audio))
    return np.fft.rfftfreq(len(audio), 1 / rate)[int(np.argmax(spectrum))]


def test_resampling_keeps_the_pitch_and_drops_what_16_khz_cannot_carry():
    for rate in (48_000, 44_100):
        out = capture.resample(tone(rate), rate)
        assert abs(len(out) - RATE) <= 2
        assert abs(dominant_frequency(out, RATE) - 440) < 3
    high = capture.resample(tone(48_000, frequency=12_000), 48_000)  # above 8 kHz: would alias to 4 kHz
    assert np.max(np.abs(high[20:-20])) < 0.02  # -28 dB and more (the first/last samples: filter run-in)


def test_wav_files_are_played_in_without_ffmpeg(tmp_path):
    path = tmp_path / "stereo48.wav"
    left = tone(48_000)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(48_000)
        out.writeframes((np.column_stack([left, left]) * 32767).astype("<i2").tobytes())
    audio = capture.read_wav(path)
    assert abs(len(audio) - RATE) <= 2 and abs(dominant_frequency(audio, RATE) - 440) < 3
    chunks, ended = [], []
    with patch.object(capture.shutil, "which", return_value=None):  # no ffmpeg (usual on Windows)
        player = capture.FileCapture(path, chunks.append, speed=0, on_end=lambda: ended.append(True))
        player.start()
        player._thread.join(5)
    assert ended and abs(sum(len(c) for c in chunks) - RATE) <= 2


class FakeRecorder:
    """Like soundcard's WASAPI recorder: 48 kHz, two channels, blocks of the asked size."""

    def __init__(self, rate, channels, refuse_16k):
        if refuse_16k and rate == 16_000:
            raise RuntimeError("0x88890008 AUDCLNT_E_UNSUPPORTED_FORMAT")
        self.rate, self.channels = rate, channels
        self.sent = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def record(self, numframes):
        t = (self.sent + np.arange(numframes)) / self.rate
        self.sent += numframes
        mono = 0.3 * np.sin(2 * np.pi * 440 * t)
        time.sleep(0.001)
        return np.column_stack([mono] * self.channels).astype(np.float32)


class FakeDevice:
    def __init__(self, name, device_id, loopback, refuse_16k=False):
        self.name, self.id, self.isloopback, self.channels = name, device_id, loopback, 2
        self.refuse_16k = refuse_16k

    def recorder(self, samplerate, channels, blocksize=None):
        return FakeRecorder(samplerate, channels, self.refuse_16k)


def fake_soundcard(refuse_16k=False):
    speaker = FakeDevice("Lautsprecher (Realtek(R) Audio)", "{0.0.0.00000000}.{speaker}", True, refuse_16k)
    headset = FakeDevice("Kopfhörer (Jabra Evolve2)", "{0.0.0.00000000}.{headset}", True, refuse_16k)
    microphone = FakeDevice("Mikrofonarray (Realtek(R) Audio)", "{0.0.1.00000000}.{mic}", False, refuse_16k)
    module = types.SimpleNamespace(
        all_microphones=lambda include_loopback=False: [speaker, headset, microphone],
        default_speaker=lambda: types.SimpleNamespace(name=speaker.name),
        default_microphone=lambda: types.SimpleNamespace(id=microphone.id, name=microphone.name),
        get_microphone=lambda id, include_loopback=False: next(d for d in (speaker, headset, microphone)
                                                               if d.id == id))
    return module


def test_windows_lists_the_loopback_of_speakers_and_headsets_and_the_microphones():
    with patch.object(sys, "platform", "win32"), patch.object(sources, "soundcard_module", fake_soundcard):
        assert sources.backend() == "soundcard"
        found = sources.list_sources()
    # The default output first (as on Linux), then the headset, then the microphone.
    assert [(s.kind, s.is_default) for s in found] == [("monitor", True), ("monitor", False), ("input", True)]
    assert found[0].description == "Lautsprecher (Realtek(R) Audio) (Wiedergabe)"
    assert found[1].description == "Kopfhörer (Jabra Evolve2) (Wiedergabe)"
    assert sources.default_selection(found) == [
        {"name": "{0.0.0.00000000}.{speaker}", "speaker": "Gegenüber"},
        {"name": "{0.0.1.00000000}.{mic}", "speaker": "Ich"}]
    with patch.object(sys, "platform", "linux"):
        assert sources.backend() == "pulse" and sources.backend("soundcard") == "soundcard"


def test_windows_recording_gives_16_khz_mono_also_when_the_device_refuses_16_khz():
    for refuse in (False, True):
        chunks = []
        with patch.object(sources, "soundcard_module", lambda: fake_soundcard(refuse)), \
                patch.object(capture.sys, "platform", "linux"):  # no COM to initialise here
            recorder = capture.make_capture("{0.0.0.00000000}.{speaker}", chunks.append, audio_backend="soundcard")
            assert isinstance(recorder, capture.SoundcardCapture)
            recorder.start()
            deadline = time.time() + 5
            while sum(len(c) for c in chunks) < RATE and time.time() < deadline:
                time.sleep(0.01)
            recorder.stop()
        audio = np.concatenate(chunks)
        assert audio.ndim == 1 and len(audio) >= RATE
        assert abs(dominant_frequency(audio[:RATE], RATE) - 440) < 3  # 48 kHz stereo -> 16 kHz mono


def test_the_data_folder_and_claude_code_are_found_on_windows(tmp_path, monkeypatch):
    from rtda import config
    from rtda.analysis import claude

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    with patch.object(config.sys, "platform", "win32"):
        assert config._default_data_dir() == tmp_path / "Local" / "rtda"
    npm = tmp_path / "Roaming" / "npm"
    npm.mkdir(parents=True)
    (npm / "claude.cmd").write_text("@echo off")
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    with patch.object(claude.shutil, "which", return_value=None), patch.object(claude.Path, "home", return_value=tmp_path):
        assert claude.claude_code_path() == str(npm / "claude.cmd")


def test_claude_code_gets_its_instructions_as_a_file(tmp_path, monkeypatch):
    """On Windows "claude" is a .cmd script; cmd.exe cuts arguments with line breaks."""
    from rtda.analysis import claude

    seen = {}

    def fake_run(command, **options):
        system = Path(command[command.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
        seen.update(command=command, system=system, options=options)
        return types.SimpleNamespace(returncode=0, stdout='{"result": "- Punkt eins\\n- Punkt zwei"}', stderr="")

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with patch.object(claude, "claude_code_path", return_value="claude.cmd"), \
            patch.object(claude.subprocess, "run", fake_run):
        points, via = claude.answer_points("Wie gehen Sie mit Stress um?", "…", ["Ich bleibe ruhig."])
    assert points == ["Punkt eins", "Punkt zwei"] and via == "Claude Code"
    assert "--system-prompt" not in seen["command"] and "Stichpunkte" in seen["system"]
    assert seen["options"]["encoding"] == "utf-8"
