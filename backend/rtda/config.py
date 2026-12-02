"""Settings and logging.

Settings come from (later wins): the defaults below, ``<data dir>/config.toml``, environment
variables ``RTDA_<NAME>`` (e.g. ``RTDA_WHISPER_MODEL=medium``). Some can also be changed while the
app runs (``/api/settings``); those changes are written back to config.toml.

Privacy defaults: audio is never written to disk (``save_audio`` false), transcript text never goes
into the log (``log_content`` false), the server only listens on 127.0.0.1, Claude is off.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import tomllib
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict



def _default_data_dir() -> Path:
    """Windows: %LOCALAPPDATA%\\rtda; macOS: ~/Library/Application Support/rtda; Linux: ~/.local/share/rtda."""
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "rtda"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "rtda"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "rtda"


DEFAULT_DATA_DIR = _default_data_dir()

# Settings the dashboard may change at run time.
RUNTIME_SETTINGS = ("whisper_model", "min_score", "max_matches", "claude_enabled", "log_content", "partial_results")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RTDA_", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8765
    data_dir: Path = DEFAULT_DATA_DIR

    # Audio: "auto" = PipeWire/PulseAudio (pactl, parec) on Linux, "soundcard" (WASAPI) on Windows / macOS
    audio_backend: str = "auto"

    # Speech to text (faster-whisper on the CPU)
    whisper_model: str = "small"  # tiny, base, small, medium, large-v3-turbo, large-v3
    whisper_compute_type: str = "int8"
    whisper_threads: int = 0  # 0: CTranslate2 chooses
    language: str = "de"
    partial_results: bool = True  # show the sentence while it is spoken (costs CPU)
    partial_interval: float = 1.5  # seconds between partial results
    silence_end: float = 0.7  # seconds of silence that end a sentence
    max_segment: float = 12.0  # longest piece of speech transcribed at once (seconds)

    # Semantic search
    embedding_model: str = "intfloat/multilingual-e5-small"
    min_score: float = 0.45  # relevance 0..1 below which a passage is not shown
    max_matches: int = 8

    # Privacy
    save_audio: bool = False  # never write audio to disk unless switched on explicitly
    log_content: bool = False  # never write transcript text into the log
    offline: bool = False  # True: only use models already downloaded (no network)
    allow_file_source: bool = True  # an audio file may be played in instead of a live source (tests, demo)

    # Optional: Claude for the topic analysis (sends transcript text to Anthropic)
    claude_enabled: bool = False
    claude_model: str = "claude-opus-5-5"

    log_level: str = "INFO"
    frontend_dir: Path = Field(default_factory=lambda: Path(__file__).resolve().parents[2] / "frontend" / ".output"
                               / "public")

    @property
    def config_file(self) -> Path:
        return self.data_dir / "config.toml"


def load_settings(**overrides) -> Settings:
    """The settings: defaults < config.toml < environment < ``overrides``."""
    data_dir = Path(overrides.get("data_dir") or os.environ.get("RTDA_DATA_DIR") or DEFAULT_DATA_DIR)
    from_file: dict = {}
    path = data_dir / "config.toml"
    if path.is_file():
        try:
            from_file = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as error:
            logging.getLogger(__name__).warning("config.toml ignored: %s", error)
    environment = {key[5:].lower() for key in os.environ if key.startswith("RTDA_")}
    values = {key: value for key, value in from_file.items() if key not in environment}
    settings = Settings(**{**values, **overrides, "data_dir": data_dir})
    if settings.offline:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    return settings


def save_runtime_settings(settings: Settings) -> None:
    """Write the run-time settings into config.toml (other entries in it are kept)."""
    path = settings.config_file
    try:
        current = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, tomllib.TOMLDecodeError):
        current = {}
    for key in RUNTIME_SETTINGS:
        current[key] = getattr(settings, key)
    lines = []
    for key, value in current.items():
        if isinstance(value, bool):
            text = "true" if value else "false"
        elif isinstance(value, (int, float)):
            text = repr(value)
        else:
            text = '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'
        lines.append(f"{key} = {text}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def setup_logging(settings: Settings) -> None:
    """Log to the console and to ``<data dir>/logs/rtda.log`` (rotating, 3 x 1 MB)."""
    root = logging.getLogger()
    root.setLevel(settings.log_level.upper())
    for handler in list(root.handlers):
        root.removeHandler(handler)
    formatter = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    root.addHandler(console)
    try:
        (settings.data_dir / "logs").mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(settings.data_dir / "logs" / "rtda.log",
                                                            maxBytes=1_000_000, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError as error:
        root.warning("no log file: %s", error)
    for noisy in ("httpx", "urllib3", "huggingface_hub", "filelock", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
