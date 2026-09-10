"""Layer 2b -- TMDB v3 client and API-key handling.

Stdlib only. No import-time side effects, no network at import. v3 ``api_key``
query-param auth only (no v4 bearer tokens). The full key is never logged or
returned -- callers get a masked form (last 4 chars) at most.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from enum import Enum

from zelforge.core import config


TMDB_API_BASE = "https://api.themoviedb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p/original"
CONFIG_KEY_SETTING = "media.tmdb_api_key"
ENV_VAR = "TMDB_API_KEY"
DEFAULT_TIMEOUT = 15
DETAILS_APPEND = "credits,external_ids,recommendations"
TV_DETAILS_APPEND = "external_ids"  # created_by/networks/genres are in the base payload
RETRY_SLEEP_SECONDS = 1.0
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}

# Process-lifetime cache of VALID key checks, keyed by the raw key string. Only
# VALID results are cached; INVALID / UNREACHABLE are always re-checked.
_API_KEY_CACHE: dict[str, "ApiKeyInfo"] = {}


class ApiKeyStatus(str, Enum):
    VALID = "valid"
    INVALID = "invalid"
    MISSING = "missing"
    UNREACHABLE = "unreachable"


@dataclass(frozen=True)
class ApiKeyInfo:
    status: ApiKeyStatus
    source: str  # "env", "config", or "none"
    masked: str  # "•••• 1a2b" style, or "" when missing
    detail: str = ""


class TmdbError(RuntimeError):
    """Any TMDB HTTP / payload failure."""


def resolve_api_key() -> tuple[str | None, str]:
    """Return ``(key, source)``. The env var wins over the config setting.

    ``source`` is one of ``{"env", "config", "none"}``. Empty / whitespace-only
    values count as absent.
    """
    env_value = os.environ.get(ENV_VAR)
    if env_value and env_value.strip():
        return env_value.strip(), "env"

    try:
        stored = config.get_setting(CONFIG_KEY_SETTING)
    except Exception:  # pragma: no cover - config never raises here in practice
        stored = None
    if stored and str(stored).strip():
        return str(stored).strip(), "config"

    return None, "none"


def mask_key(key: str) -> str:
    """Return e.g. ``'•••• 89ab'`` (last 4). ``''`` for a falsy key."""
    if not key:
        return ""
    return f"•••• {key[-4:]}"


def check_api_key(
    key: str | None = None,
    source: str | None = None,
    *,
    timeout: int = DEFAULT_TIMEOUT,
) -> ApiKeyInfo:
    """Verify an API key against ``GET /authentication``.

    ``key is None`` -> resolve from env / config. Still ``None`` -> ``MISSING``.
    Otherwise: HTTP 200 -> ``VALID``; HTTP 401 -> ``INVALID``; URLError / timeout
    / non-JSON body -> ``UNREACHABLE``. A ``VALID`` result is cached for the life
    of the process; ``INVALID`` / ``UNREACHABLE`` are not.
    """
    if key is None:
        key, resolved_source = resolve_api_key()
        source = source or resolved_source
    if key is None:
        return ApiKeyInfo(ApiKeyStatus.MISSING, "none", "", "no API key configured")

    source = source or "config"
    cached = _API_KEY_CACHE.get(key)
    if cached is not None:
        return cached

    url = f"{TMDB_API_BASE}/authentication?" + urllib.parse.urlencode({"api_key": key})
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            raw = response.read()
        json.loads(raw)  # a valid response body is always JSON
    except urllib.error.HTTPError as error:
        if error.code == 401:
            return ApiKeyInfo(
                ApiKeyStatus.INVALID, source, mask_key(key), "rejected by TMDB (HTTP 401)"
            )
        return ApiKeyInfo(
            ApiKeyStatus.UNREACHABLE, source, mask_key(key), f"HTTP {error.code}"
        )
    except (urllib.error.URLError, TimeoutError, ValueError):
        return ApiKeyInfo(
            ApiKeyStatus.UNREACHABLE, source, mask_key(key), "network unreachable"
        )

    info = ApiKeyInfo(ApiKeyStatus.VALID, source, mask_key(key))
    _API_KEY_CACHE[key] = info
    return info


@dataclass
class TmdbClient:
    api_key: str
    timeout: int = DEFAULT_TIMEOUT

    @classmethod
    def from_config(cls, *, timeout: int = DEFAULT_TIMEOUT) -> "TmdbClient | None":
        """Build a client from the resolved key, or ``None`` when none is set."""
        key, _ = resolve_api_key()
        if not key:
            return None
        return cls(api_key=key, timeout=timeout)

    def _get(self, endpoint: str, params: dict[str, str | int] | None = None) -> dict:
        """``GET {BASE}/{endpoint}`` with ``api_key`` added.

        Raises :class:`TmdbError` on an HTTP error status, ``URLError``, timeout,
        or non-dict JSON. A 5xx / 429 is retried once after a short sleep.
        """
        query = {str(k): str(v) for k, v in (params or {}).items()}
        query["api_key"] = self.api_key
        url = f"{TMDB_API_BASE}/{endpoint.strip('/')}?" + urllib.parse.urlencode(query)

        last_error: Exception | None = None
        for attempt in range(2):
            try:
                with urllib.request.urlopen(url, timeout=self.timeout) as response:
                    raw = response.read()
                data = json.loads(raw)
            except urllib.error.HTTPError as error:
                if error.code in _RETRYABLE_STATUS and attempt == 0:
                    last_error = error
                    time.sleep(RETRY_SLEEP_SECONDS)
                    continue
                raise TmdbError(f"TMDB HTTP {error.code} for {endpoint}") from error
            except (urllib.error.URLError, TimeoutError) as error:
                raise TmdbError(f"TMDB request failed for {endpoint}: {error}") from error
            except ValueError as error:
                raise TmdbError(f"TMDB returned a non-JSON body for {endpoint}") from error

            if not isinstance(data, dict):
                raise TmdbError(f"TMDB returned non-object JSON for {endpoint}")
            return data

        raise TmdbError(f"TMDB unavailable for {endpoint}: {last_error}")

    def search_movie(self, query: str, year: int | None = None) -> list[dict]:
        """``GET search/movie`` -> the ``results`` list (possibly empty)."""
        params: dict[str, str | int] = {"query": query}
        if year is not None:
            params["year"] = int(year)
        results = self._get("search/movie", params).get("results", [])
        return results if isinstance(results, list) else []

    def movie_details(self, tmdb_id: int) -> dict:
        """``GET movie/{id}?append_to_response=credits,external_ids,recommendations``."""
        return self._get(
            f"movie/{int(tmdb_id)}", {"append_to_response": DETAILS_APPEND}
        )

    def search_tv(self, query: str, first_air_year: int | None = None) -> list[dict]:
        """``GET search/tv`` -> the ``results`` list (possibly empty).

        A ``first_air_year`` is sent as the ``first_air_date_year`` query param
        (TV uses that name, not the movie endpoint's ``year``).
        """
        params: dict[str, str | int] = {"query": query}
        if first_air_year is not None:
            params["first_air_date_year"] = int(first_air_year)
        results = self._get("search/tv", params).get("results", [])
        return results if isinstance(results, list) else []

    def tv_details(self, tv_id: int) -> dict:
        """``GET tv/{id}?append_to_response=external_ids``."""
        return self._get(
            f"tv/{int(tv_id)}", {"append_to_response": TV_DETAILS_APPEND}
        )

    def tv_season(self, tv_id: int, season_number: int) -> dict:
        """``GET tv/{id}/season/{season_number}``."""
        return self._get(f"tv/{int(tv_id)}/season/{int(season_number)}")


def parse_search_result(result: dict) -> dict:
    """Normalize one ``search/movie`` hit to a small, stable dict."""
    release_date = result.get("release_date") or ""
    return {
        "tmdb_id": result.get("id"),
        "title": result.get("title") or result.get("original_title") or "",
        "original_title": result.get("original_title") or "",
        "year": _year_from(release_date),
        "release_date": release_date or None,
        "overview": result.get("overview") or "",
        "poster_path": result.get("poster_path"),
        "popularity": result.get("popularity") or 0,
        "vote_count": result.get("vote_count") or 0,
    }


def parse_details(details: dict) -> dict:
    """Normalize a ``movie_details`` payload to the TMDB slice of ``movies.json``.

    Defensive: every nested key may be missing.
    """
    credits = details.get("credits") or {}
    cast = sorted(
        (
            {
                "name": member.get("name"),
                "character": member.get("character"),
                "order": member.get("order") if isinstance(member.get("order"), int) else 0,
            }
            for member in (credits.get("cast") or [])
            if member.get("name")
        ),
        key=lambda member: member["order"],
    )[:10]

    directors = [
        member.get("name")
        for member in (credits.get("crew") or [])
        if member.get("job") == "Director" and member.get("name")
    ]

    recommendations = (details.get("recommendations") or {}).get("results") or []
    similar = [
        {
            "tmdb_id": movie.get("id"),
            "title": movie.get("title") or movie.get("original_title") or "",
            "year": _year_from(movie.get("release_date") or ""),
        }
        for movie in recommendations[:12]
        if movie.get("title") or movie.get("original_title")
    ]

    collection = details.get("belongs_to_collection") or None
    if collection:
        collection = {"id": collection.get("id"), "name": collection.get("name")}

    external_ids = details.get("external_ids") or {}
    release_date = details.get("release_date") or ""

    return {
        "tmdb_id": details.get("id"),
        "imdb_id": details.get("imdb_id") or external_ids.get("imdb_id"),
        "title": details.get("title") or details.get("original_title") or "",
        "original_title": details.get("original_title") or "",
        "year": _year_from(release_date),
        "release_date": release_date or None,
        "overview": details.get("overview") or "",
        "runtime": details.get("runtime"),
        "genres": [
            genre.get("name")
            for genre in (details.get("genres") or [])
            if genre.get("name")
        ],
        "poster_path": details.get("poster_path"),
        "backdrop_path": details.get("backdrop_path"),
        "cast": cast,
        "directors": directors,
        "similar": similar,
        "collection": collection,
    }


def parse_tv_search_result(result: dict) -> dict:
    """Normalize one ``search/tv`` hit to a small, stable dict."""
    first_air_date = result.get("first_air_date") or ""
    return {
        "tmdb_id": result.get("id"),
        "name": result.get("name") or result.get("original_name") or "",
        "original_name": result.get("original_name") or "",
        "year": _year_from(first_air_date),
        "first_air_date": first_air_date or None,
        "overview": result.get("overview") or "",
        "poster_path": result.get("poster_path"),
        "popularity": result.get("popularity") or 0,
        "vote_count": result.get("vote_count") or 0,
    }


def parse_tv_details(details: dict) -> dict:
    """Normalize a ``tv_details`` payload to the TMDB slice of ``series.json``.

    Defensive: every nested key may be missing. ``imdb_id`` / ``tvdb_id`` come
    from ``details["external_ids"]``.
    """
    external_ids = details.get("external_ids") or {}
    first_air_date = details.get("first_air_date") or ""
    last_air_date = details.get("last_air_date") or ""

    return {
        "tmdb_id": details.get("id"),
        "imdb_id": details.get("imdb_id") or external_ids.get("imdb_id"),
        "tvdb_id": external_ids.get("tvdb_id"),
        "name": details.get("name") or details.get("original_name") or "",
        "original_name": details.get("original_name") or "",
        "year": _year_from(first_air_date),
        "first_air_date": first_air_date or None,
        "last_air_date": last_air_date or None,
        "status": details.get("status") or "",
        "overview": details.get("overview") or "",
        "genres": [
            genre.get("name")
            for genre in (details.get("genres") or [])
            if genre.get("name")
        ],
        "networks": [
            network.get("name")
            for network in (details.get("networks") or [])
            if network.get("name")
        ],
        "creators": [
            person.get("name")
            for person in (details.get("created_by") or [])
            if person.get("name")
        ],
        "number_of_seasons": details.get("number_of_seasons"),
        "number_of_episodes": details.get("number_of_episodes"),
        "poster_path": details.get("poster_path"),
        "backdrop_path": details.get("backdrop_path"),
    }


def parse_tv_season(payload: dict) -> dict:
    """Normalize a ``tv_season`` payload; episodes sorted by ``episode_number``.

    Defensive: a missing ``episodes`` list yields ``[]``.
    """
    episodes = sorted(
        (
            {
                "episode_number": episode.get("episode_number"),
                "name": episode.get("name") or "",
                "air_date": episode.get("air_date") or None,
                "overview": episode.get("overview") or "",
                "runtime": episode.get("runtime"),
            }
            for episode in (payload.get("episodes") or [])
        ),
        key=lambda episode: episode["episode_number"]
        if isinstance(episode["episode_number"], int)
        else 0,
    )
    return {
        "season_number": payload.get("season_number"),
        "name": payload.get("name") or "",
        "overview": payload.get("overview") or "",
        "air_date": payload.get("air_date") or None,
        "episodes": episodes,
    }


def _year_from(release_date: str | None) -> int | None:
    if not release_date:
        return None
    head = str(release_date)[:4]
    return int(head) if head.isdigit() else None
