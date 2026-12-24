from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_env(tmp_path, monkeypatch):
    """Point every ZelForge path at a throwaway tmp dir and drop the TMDB key.

    Keeps tests off the real ``~/.local/state`` and ``~/.config`` and guarantees
    no test accidentally hits the network via a stray ``TMDB_API_KEY``.
    """
    monkeypatch.setenv("ZEL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ZEL_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ZEL_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
