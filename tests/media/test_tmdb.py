from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path

import pytest

from zelforge.core import config
from zelforge.module.media import tmdb


FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeResponse(io.BytesIO):
    """A minimal stand-in for an ``http.client.HTTPResponse``."""

    def __init__(self, payload, status: int = 200):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        super().__init__(raw)
        self.status = status

    def getcode(self) -> int:
        return self.status


def _http_error(url: str, code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(url, code, "error", {}, None)


@pytest.fixture(autouse=True)
def _clear_key_cache():
    tmdb._API_KEY_CACHE.clear()
    yield
    tmdb._API_KEY_CACHE.clear()


# --- resolve_api_key -------------------------------------------------------


def test_resolve_api_key_env_beats_config(monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "env-key-1234")
    config.set_setting("media.tmdb_api_key", "config-key-5678")
    assert tmdb.resolve_api_key() == ("env-key-1234", "env")


def test_resolve_api_key_falls_back_to_config(monkeypatch):
    monkeypatch.delenv("TMDB_API_KEY", raising=False)
    config.set_setting("media.tmdb_api_key", "config-key-5678")
    assert tmdb.resolve_api_key() == ("config-key-5678", "config")


def test_resolve_api_key_none_when_unset():
    assert tmdb.resolve_api_key() == (None, "none")


def test_resolve_api_key_treats_whitespace_as_absent(monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "   ")
    assert tmdb.resolve_api_key() == (None, "none")


# --- mask_key -------------------------------------------------------------


def test_mask_key_shows_only_last_four():
    masked = tmdb.mask_key("abcdef0189ab")
    assert masked == "•••• 89ab"
    assert "abcdef" not in masked
    assert "0189" not in masked


def test_mask_key_empty():
    assert tmdb.mask_key("") == ""


# --- check_api_key ------------------------------------------------------


def test_check_api_key_valid_is_cached(monkeypatch):
    calls: list[str] = []

    def fake_urlopen(url, timeout=None):
        calls.append(url)
        return FakeResponse({"success": True}, 200)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    info = tmdb.check_api_key("good-key-1234", "config")
    assert info.status is tmdb.ApiKeyStatus.VALID
    assert info.source == "config"
    assert info.masked == "•••• 1234"

    again = tmdb.check_api_key("good-key-1234", "config")
    assert again.status is tmdb.ApiKeyStatus.VALID
    assert len(calls) == 1  # second call served from cache, no network


def test_check_api_key_401_is_invalid(monkeypatch):
    def fake_urlopen(url, timeout=None):
        raise _http_error(url, 401)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    info = tmdb.check_api_key("bad-key-9999", "config")
    assert info.status is tmdb.ApiKeyStatus.INVALID


def test_check_api_key_urlerror_is_unreachable(monkeypatch):
    def fake_urlopen(url, timeout=None):
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    info = tmdb.check_api_key("some-key-0000", "config")
    assert info.status is tmdb.ApiKeyStatus.UNREACHABLE


def test_check_api_key_non_json_is_unreachable(monkeypatch):
    def fake_urlopen(url, timeout=None):
        return FakeResponse(b"<!doctype html>", 200)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    info = tmdb.check_api_key("some-key-0000", "config")
    assert info.status is tmdb.ApiKeyStatus.UNREACHABLE


def test_check_api_key_missing_when_no_key():
    info = tmdb.check_api_key()
    assert info.status is tmdb.ApiKeyStatus.MISSING
    assert info.source == "none"
    assert info.masked == ""


# --- parsing ------------------------------------------------------------


def test_parse_search_result_year_from_release_date():
    parsed = tmdb.parse_search_result(
        {"id": 1, "title": "X", "release_date": "1999-03-31", "vote_count": 12}
    )
    assert parsed["year"] == 1999
    assert parsed["tmdb_id"] == 1


def test_parse_search_result_missing_release_date():
    parsed = tmdb.parse_search_result({"id": 2, "title": "Y"})
    assert parsed["year"] is None
    assert parsed["release_date"] is None


def test_parse_details_blade_runner_2049():
    details = tmdb.parse_details(_load("blade_runner_2049_details.json"))

    assert details["title"] == "Blade Runner 2049"
    assert details["year"] == 2017
    assert details["imdb_id"] == "tt1856101"
    assert "Science Fiction" in details["genres"]
    assert details["runtime"] == 164
    assert details["cast"][0]["name"] == "Ryan Gosling"
    assert [member["name"] for member in details["cast"]][:2] == [
        "Ryan Gosling",
        "Harrison Ford",
    ]
    assert len(details["cast"]) <= 10
    assert details["directors"] == ["Denis Villeneuve"]
    assert details["collection"] == {"id": 422838, "name": "Blade Runner Collection"}
    assert any(
        item["title"] == "Blade Runner" and item["year"] == 1982
        for item in details["similar"]
    )
    assert len(details["similar"]) <= 12


def test_parse_details_is_defensive_about_missing_keys():
    details = tmdb.parse_details({"id": 5, "title": "Bare"})
    assert details["genres"] == []
    assert details["cast"] == []
    assert details["directors"] == []
    assert details["similar"] == []
    assert details["collection"] is None
    assert details["imdb_id"] is None


# --- TmdbClient -------------------------------------------------------


def test_client_search_movie_hits_right_endpoint(monkeypatch):
    seen: dict = {}

    def fake_get(self, endpoint, params=None):
        seen["endpoint"] = endpoint
        seen["params"] = params
        return {"results": [{"id": 1}]}

    monkeypatch.setattr(tmdb.TmdbClient, "_get", fake_get)
    client = tmdb.TmdbClient(api_key="k")
    results = client.search_movie("Blade Runner", 2017)

    assert seen["endpoint"] == "search/movie"
    assert seen["params"]["query"] == "Blade Runner"
    assert seen["params"]["year"] == 2017
    assert results == [{"id": 1}]


def test_client_search_movie_omits_year_when_none(monkeypatch):
    seen: dict = {}

    def fake_get(self, endpoint, params=None):
        seen["params"] = params
        return {"results": []}

    monkeypatch.setattr(tmdb.TmdbClient, "_get", fake_get)
    tmdb.TmdbClient(api_key="k").search_movie("Solaris")
    assert "year" not in seen["params"]


def test_client_movie_details_appends_extra_responses(monkeypatch):
    seen: dict = {}

    def fake_get(self, endpoint, params=None):
        seen["endpoint"] = endpoint
        seen["params"] = params
        return {"id": 335984}

    monkeypatch.setattr(tmdb.TmdbClient, "_get", fake_get)
    tmdb.TmdbClient(api_key="k").movie_details(335984)

    assert seen["endpoint"] == "movie/335984"
    assert seen["params"]["append_to_response"] == "credits,external_ids,recommendations"


def test_client_from_config_none_without_key():
    assert tmdb.TmdbClient.from_config() is None


def test_client_from_config_uses_env(monkeypatch):
    monkeypatch.setenv("TMDB_API_KEY", "env-key-1234")
    client = tmdb.TmdbClient.from_config()
    assert client is not None
    assert client.api_key == "env-key-1234"


def test_get_raises_tmdb_error_on_404(monkeypatch):
    def fake_urlopen(url, timeout=None):
        raise _http_error(url, 404)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(tmdb.TmdbError):
        tmdb.TmdbClient(api_key="k")._get("movie/1")


def test_get_raises_tmdb_error_on_non_json(monkeypatch):
    def fake_urlopen(url, timeout=None):
        return FakeResponse(b"not json at all", 200)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(tmdb.TmdbError):
        tmdb.TmdbClient(api_key="k")._get("movie/1")


def test_get_retries_once_on_503_then_raises(monkeypatch):
    calls: list[str] = []

    def fake_urlopen(url, timeout=None):
        calls.append(url)
        raise _http_error(url, 503)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr(tmdb, "RETRY_SLEEP_SECONDS", 0)
    with pytest.raises(tmdb.TmdbError):
        tmdb.TmdbClient(api_key="k")._get("movie/1")
    assert len(calls) == 2


def test_get_adds_api_key_and_returns_dict(monkeypatch):
    captured: dict = {}

    def fake_urlopen(url, timeout=None):
        captured["url"] = url
        return FakeResponse({"id": 42}, 200)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    data = tmdb.TmdbClient(api_key="secret")._get("movie/42")
    assert data == {"id": 42}
    assert "api_key=secret" in captured["url"]


# --- TV parsing ------------------------------------------------------


def test_parse_tv_search_result_year_from_first_air_date():
    parsed = tmdb.parse_tv_search_result(
        {"id": 1396, "name": "Breaking Bad", "first_air_date": "2008-01-20",
         "vote_count": 13000}
    )
    assert parsed["tmdb_id"] == 1396
    assert parsed["name"] == "Breaking Bad"
    assert parsed["year"] == 2008
    assert parsed["first_air_date"] == "2008-01-20"


def test_parse_tv_search_result_missing_first_air_date():
    parsed = tmdb.parse_tv_search_result({"id": 2, "name": "Y"})
    assert parsed["year"] is None
    assert parsed["first_air_date"] is None
    assert parsed["original_name"] == ""


def test_parse_tv_details_breaking_bad():
    details = tmdb.parse_tv_details(_load("breaking_bad_tv_details.json"))

    assert details["name"] == "Breaking Bad"
    assert details["year"] == 2008
    assert details["imdb_id"] == "tt0903747"
    assert details["tvdb_id"] == 81189
    assert details["status"] == "Ended"
    assert details["creators"] == ["Vince Gilligan"]
    assert details["networks"] == ["AMC"]
    assert "Drama" in details["genres"]
    assert details["number_of_seasons"] == 5
    assert details["number_of_episodes"] == 62
    assert details["first_air_date"] == "2008-01-20"
    assert details["last_air_date"] == "2013-09-29"


def test_parse_tv_details_is_defensive_about_missing_keys():
    details = tmdb.parse_tv_details({"id": 5, "name": "Bare"})
    assert details["genres"] == []
    assert details["networks"] == []
    assert details["creators"] == []
    assert details["imdb_id"] is None
    assert details["tvdb_id"] is None
    assert details["year"] is None
    assert details["first_air_date"] is None


def test_parse_tv_season_breaking_bad_season_1():
    season = tmdb.parse_tv_season(_load("breaking_bad_season_1.json"))

    assert season["season_number"] == 1
    assert season["name"] == "Season 1"
    numbers = [episode["episode_number"] for episode in season["episodes"]]
    assert numbers == [1, 2, 3]  # sorted despite fixture order
    assert season["episodes"][0]["name"] == "Pilot"
    assert season["episodes"][0]["runtime"] == 58
    assert all("episode_number" in ep and "name" in ep for ep in season["episodes"])


def test_parse_tv_season_tolerates_missing_episodes():
    season = tmdb.parse_tv_season({"season_number": 0, "name": "Specials"})
    assert season["episodes"] == []
    assert season["air_date"] is None


# --- TmdbClient TV endpoints -------------------------------------------


def test_client_search_tv_uses_first_air_date_year_param(monkeypatch):
    seen: dict = {}

    def fake_get(self, endpoint, params=None):
        seen["endpoint"] = endpoint
        seen["params"] = params
        return {"results": [{"id": 1396}]}

    monkeypatch.setattr(tmdb.TmdbClient, "_get", fake_get)
    results = tmdb.TmdbClient(api_key="k").search_tv("Breaking Bad", 2008)

    assert seen["endpoint"] == "search/tv"
    assert seen["params"]["query"] == "Breaking Bad"
    assert seen["params"]["first_air_date_year"] == 2008
    assert "year" not in seen["params"]
    assert results == [{"id": 1396}]


def test_client_search_tv_omits_year_when_none(monkeypatch):
    seen: dict = {}

    def fake_get(self, endpoint, params=None):
        seen["params"] = params
        return {"results": []}

    monkeypatch.setattr(tmdb.TmdbClient, "_get", fake_get)
    tmdb.TmdbClient(api_key="k").search_tv("Fargo")
    assert "first_air_date_year" not in seen["params"]


def test_client_tv_details_appends_external_ids(monkeypatch):
    seen: dict = {}

    def fake_get(self, endpoint, params=None):
        seen["endpoint"] = endpoint
        seen["params"] = params
        return {"id": 1396}

    monkeypatch.setattr(tmdb.TmdbClient, "_get", fake_get)
    tmdb.TmdbClient(api_key="k").tv_details(1396)

    assert seen["endpoint"] == "tv/1396"
    assert seen["params"]["append_to_response"] == "external_ids"


def test_client_tv_season_hits_right_endpoint(monkeypatch):
    seen: dict = {}

    def fake_get(self, endpoint, params=None):
        seen["endpoint"] = endpoint
        seen["params"] = params
        return {"season_number": 1}

    monkeypatch.setattr(tmdb.TmdbClient, "_get", fake_get)
    tmdb.TmdbClient(api_key="k").tv_season(1396, 1)

    assert seen["endpoint"] == "tv/1396/season/1"
