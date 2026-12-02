"""The audio sources of the computer.

Two kinds matter during a call:

* an input (microphone): your own voice, shown as "Ich",
* a monitor / loopback of an output: what the speakers or the headset play, i.e. the other people
  in a call (Microsoft Teams, Zoom, Meet ... in the browser or as an app), shown as "Gegenüber".

Two ways to list and record them (setting ``audio_backend``):

* ``pulse`` - Linux with PipeWire or PulseAudio: ``pactl`` lists, ``parec`` records (default on Linux),
* ``soundcard`` - the ``soundcard`` library: WASAPI loopback on Windows (default there; no "Stereo
  Mix" needed), PulseAudio on Linux, CoreAudio on macOS (no loopback there).
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass

log = logging.getLogger(__name__)


@dataclass
class AudioSource:
    name: str  # what the recorder opens: the PulseAudio name (pulse) or the device id (soundcard)
    description: str
    kind: str  # "monitor" (what an output plays) or "input" (microphone)
    state: str = ""
    is_default: bool = False  # the default microphone, or the monitor of the default output

    def to_dict(self) -> dict:
        return asdict(self)


class AudioUnavailable(RuntimeError):
    """No audio system, or its tools / library are missing."""


def backend(setting: str = "auto") -> str:
    """The audio way to use: "pulse" or "soundcard"."""
    if setting in ("pulse", "soundcard"):
        return setting
    return "pulse" if sys.platform.startswith("linux") else "soundcard"


def list_sources(setting: str = "auto") -> list[AudioSource]:
    """Every source: monitors of the outputs first (the call partner), then the microphones."""
    sources = _soundcard_sources() if backend(setting) == "soundcard" else _pulse_sources()
    sources.sort(key=lambda source: (source.kind != "monitor", not source.is_default, source.description))
    return sources


def default_selection(sources: list[AudioSource]) -> list[dict]:
    """The suggestion: the monitor of the default output ("Gegenüber") and the default microphone ("Ich")."""
    chosen = []
    monitor = next((s for s in sources if s.kind == "monitor" and s.is_default), None)
    microphone = next((s for s in sources if s.kind == "input" and s.is_default), None)
    if monitor:
        chosen.append({"name": monitor.name, "speaker": "Gegenüber"})
    if microphone:
        chosen.append({"name": microphone.name, "speaker": "Ich"})
    return chosen


# ------------------------------------------------------------------ PipeWire / PulseAudio (Linux)
def _pactl(*args: str) -> str:
    pactl = shutil.which("pactl")
    if pactl is None:
        raise AudioUnavailable("pactl not found: install pipewire-pulseaudio (or pulseaudio-utils)")
    try:
        done = subprocess.run([pactl, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AudioUnavailable(f"pactl failed: {error}") from error
    if done.returncode != 0:
        raise AudioUnavailable(f"pactl {' '.join(args)}: {done.stderr.strip() or done.returncode}")
    return done.stdout


def _pulse_sources() -> list[AudioSource]:
    data = json.loads(_pactl("-f", "json", "list", "sources") or "[]")
    try:
        default_sink = _pactl("get-default-sink").strip()
        default_source = _pactl("get-default-source").strip()
    except AudioUnavailable:
        default_sink = default_source = ""
    sources = []
    for entry in data:
        name = str(entry.get("name", ""))
        if not name:
            continue
        monitor = name.endswith(".monitor") or bool(entry.get("monitor_of_sink") not in (None, "", "n/a"))
        default = (name == f"{default_sink}.monitor") if monitor else (name == default_source)
        sources.append(AudioSource(name=name, description=str(entry.get("description") or name),
                                   kind="monitor" if monitor else "input", state=str(entry.get("state", "")),
                                   is_default=default))
    return sources


# ------------------------------------------------------------------ soundcard (Windows, macOS, Linux)
def soundcard_module():
    try:
        import soundcard
    except ImportError as error:
        raise AudioUnavailable("the Python package 'soundcard' is missing: pip install soundcard") from error
    except Exception as error:  # noqa: BLE001 - no audio system (e.g. no PulseAudio library)
        raise AudioUnavailable(f"audio cannot be used: {error}") from error
    return soundcard


def _soundcard_sources() -> list[AudioSource]:
    soundcard = soundcard_module()
    try:
        devices = soundcard.all_microphones(include_loopback=True)
        default_speaker = soundcard.default_speaker()
        default_microphone = soundcard.default_microphone()
    except Exception as error:  # noqa: BLE001 - WASAPI / PulseAudio errors have no common type
        raise AudioUnavailable(f"audio devices cannot be listed: {error}") from error
    speaker_name = getattr(default_speaker, "name", "")
    microphone_id = str(getattr(default_microphone, "id", ""))
    sources = []
    for device in devices:
        loopback = bool(getattr(device, "isloopback", False))
        device_id = str(device.id)
        if loopback:
            # A loopback carries the speaker's name ("Speakers (Realtek)") on Windows and
            # "Monitor of <speaker>" on PulseAudio.
            default = device.name == speaker_name or device.name.endswith(f"of {speaker_name}")
            description = device.name if device.name.startswith("Monitor") else f"{device.name} (Wiedergabe)"
        else:
            default = device_id == microphone_id
            description = device.name
        sources.append(AudioSource(name=device_id, description=description, kind="monitor" if loopback else "input",
                                   is_default=default))
    return sources
