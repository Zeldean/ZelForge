from __future__ import annotations

import pytest

from zelforge.core import config
from zelforge.module.media import service, storage
from zelforge.module.media.tmdb import ApiKeyInfo, ApiKeyStatus


def test_media_status_no_key_makes_no_network_call(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("check_api_key must not be called without a key")

    monkeypatch.setattr(service.tmdb, "check_api_key", boom)

    data = service.media_status()

    assert data["api_key"].status is ApiKeyStatus.MISSING
    assert data["movie_count"] == 0
    keys = {entry["key"] for entry in data["paths"]}
    assert {"media.root", "media.movies", "media.shows"} <= keys
    assert all(entry["source"] == "default" for entry in data["paths"])


def test_media_status_reports_set_vs_default_paths(tmp_path):
    config.set_path("media.movies", str(tmp_path / "flicks"))

    data = service.media_status()
    by_key = {entry["key"]: entry for entry in data["paths"]}

    assert by_key["media.movies"]["source"] == "set"
    assert by_key["media.movies"]["value"].endswith("flicks")
    assert by_key["media.shows"]["source"] == "default"


def test_init_media_creates_dirs_and_config(tmp_path):
    result = service.init_media(str(tmp_path / "Media"))

    assert (tmp_path / "Media" / "vid" / "Movies").is_dir()
    assert (tmp_path / "Media" / "vid" / "Shows").is_dir()
    assert config.get_path("media.movies") is not None
    assert storage.get_movies_path().exists()
    assert result["status"] == "success"


def test_init_creates_series_store_and_status_counts_zero():
    storage.init()

    assert storage.get_series_path().exists()
    assert storage.load_series_data()["series"] == []

    data = service.media_status()
    assert data["series_count"] == 0
    assert data["series_path"] == storage.get_series_path()


def test_set_api_key_valid_is_stored(monkeypatch):
    monkeypatch.setattr(
        service.tmdb,
        "check_api_key",
        lambda key, source=None, **k: ApiKeyInfo(ApiKeyStatus.VALID, "config", "•••• 6789"),
    )

    info = service.set_api_key("secret-key-6789")

    assert info.status is ApiKeyStatus.VALID
    assert config.get_setting("media.tmdb_api_key") == "secret-key-6789"


def test_set_api_key_invalid_raises_and_stores_nothing(monkeypatch):
    monkeypatch.setattr(
        service.tmdb,
        "check_api_key",
        lambda key, source=None, **k: ApiKeyInfo(
            ApiKeyStatus.INVALID, "config", "•••• 0000", "rejected by TMDB (HTTP 401)"
        ),
    )

    with pytest.raises(ValueError):
        service.set_api_key("bad-key-0000")

    assert config.get_setting("media.tmdb_api_key") is None


def test_init_media_with_api_key(tmp_path, monkeypatch):
    monkeypatch.setattr(
        service.tmdb,
        "check_api_key",
        lambda key, source=None, **k: ApiKeyInfo(ApiKeyStatus.VALID, "config", "•••• 1234"),
    )

    result = service.init_media(str(tmp_path / "Media"), api_key="key-1234")

    assert result["api_key"].status is ApiKeyStatus.VALID
    assert config.get_setting("media.tmdb_api_key") == "key-1234"
