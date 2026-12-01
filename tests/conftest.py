from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rtda.config import load_settings  # noqa: E402


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for key in [key for key in __import__("os").environ if key.startswith("RTDA_")]:
        monkeypatch.delenv(key)
    return load_settings(data_dir=tmp_path / "data", frontend_dir=tmp_path / "no-frontend")


@pytest.fixture(scope="session")
def embedder():
    from rtda.search.index import Embedder

    model = Embedder("intfloat/multilingual-e5-small")
    model.load()
    return model
