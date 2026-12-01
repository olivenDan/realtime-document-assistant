"""The audio sources of PipeWire / PulseAudio (``pactl``).

Two kinds matter during a call:

* an input (microphone): your own voice, shown as "Ich",
* a monitor of an output (``....monitor``): what the speakers play, i.e. the other people in a
  Microsoft Teams call (Teams in the browser or as an app), shown as "Gegenüber".
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from dataclasses import asdict, dataclass

log = logging.getLogger(__name__)


@dataclass
class AudioSource:
    name: str  # the PulseAudio name, passed to parec --device
    description: str
    kind: str  # "monitor" (what the speakers play) or "input" (microphone)
    state: str = ""
    is_default: bool = False  # the default microphone, or the monitor of the default output

    def to_dict(self) -> dict:
        return asdict(self)


class AudioUnavailable(RuntimeError):
    """No PipeWire / PulseAudio, or pactl / parec is missing."""


def _pactl(*args: str) -> str:
    pactl = shutil.which("pactl")
    if pactl is None:
        raise AudioUnavailable("pactl not found: install pipewire-pulseaudio (or pulseaudio-utils)")
    try:
        done = subprocess.run([pactl, *args], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AudioUnavailable(f"pactl failed: {error}") from error
    if done.returncode != 0:
        raise AudioUnavailable(f"pactl {' '.join(args)}: {done.stderr.strip() or done.returncode}")
    return done.stdout


def list_sources() -> list[AudioSource]:
    """Every source: monitors of the outputs first (the call partner), then the microphones."""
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
