from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from zelforge.core.paths import get_state_dir
from zelforge.core.storage import ensure_dir, get_meta, read_json, write_json


STATE_NAME = "media"
SCHEMA_VERSION = 1


def get_media_state_dir() -> Path:
    return get_state_dir() / STATE_NAME


def get_movies_path() -> Path:
    return get_media_state_dir() / "movies.json"


def get_series_path() -> Path:
    return get_media_state_dir() / "series.json"


def get_media_records_path() -> Path:
    """Return the cross-library verified-placement state file."""
    return get_media_state_dir() / "media_records.json"


def init() -> dict[str, Any]:
    ensure_dir(get_media_state_dir())
    if not get_movies_path().exists():
        write_json(get_movies_path(), _make_movies_data())
    if not get_series_path().exists():
        write_json(get_series_path(), _make_series_data())
    if not get_media_records_path().exists():
        write_json(get_media_records_path(), _make_media_records_data())

    return {"status": "success"}


def load_movies_data() -> dict[str, Any]:
    data = read_json(get_movies_path())
    if data is None:
        init()
        data = read_json(get_movies_path())

    data.setdefault("movies", [])
    return data


def save_movies_data(data: dict[str, Any]) -> dict[str, Any]:
    data.setdefault("movies", [])
    data["updated_at"] = _now()
    write_json(get_movies_path(), data)
    return data


def upsert_movie(movie: dict[str, Any]) -> dict[str, Any]:
    data = load_movies_data()
    movies = data["movies"]
    for index, existing in enumerate(movies):
        if (
            existing.get("path") == movie.get("path")
            or (
                existing.get("tmdb_id")
                and movie.get("tmdb_id")
                and existing.get("tmdb_id") == movie.get("tmdb_id")
            )
        ):
            movies[index] = {**existing, **movie, "updated_at": _now()}
            save_movies_data(data)
            return movies[index]

    now = _now()
    movie.setdefault("created_at", now)
    movie.setdefault("updated_at", now)
    movies.append(movie)
    save_movies_data(data)
    return movie


def get_movie_by_path(path: str | Path) -> dict[str, Any] | None:
    """Return the stored movie whose ``path`` matches, or ``None``."""
    target = str(Path(path).expanduser())
    for movie in load_movies_data()["movies"]:
        if movie.get("path") == target or movie.get("path") == str(path):
            return movie
    return None


def find_movie(ref: str) -> dict[str, Any] | None:
    """Find one stored movie by, in order: exact path, ``tmdb_id``, title substring.

    Raises ``ValueError`` when a title substring matches more than one movie.
    """
    movies = load_movies_data()["movies"]
    expanded = str(Path(ref).expanduser())
    for movie in movies:
        if movie.get("path") in (ref, expanded):
            return movie

    for movie in movies:
        if movie.get("tmdb_id") is not None and str(movie["tmdb_id"]) == ref:
            return movie

    needle = ref.casefold()
    matches = [
        movie for movie in movies if needle in (movie.get("title") or "").casefold()
    ]
    if len(matches) > 1:
        names = ", ".join(
            f"{movie.get('title', '?')} ({movie.get('year') or '????'})"
            for movie in matches
        )
        raise ValueError(f"ref matches {len(matches)} movies: {names}")
    return matches[0] if matches else None


def remove_movie(ref: str) -> dict[str, Any] | None:
    """Delete a stored movie by path or ``tmdb_id``. Returns the removed record."""
    data = load_movies_data()
    movies = data["movies"]
    for index, movie in enumerate(movies):
        if movie.get("path") == ref or (
            movie.get("tmdb_id") is not None and str(movie["tmdb_id"]) == ref
        ):
            removed = movies.pop(index)
            save_movies_data(data)
            return removed
    return None


def _make_movies_data() -> dict[str, Any]:
    data = get_meta(SCHEMA_VERSION, "ZelForge movie metadata.")
    data["movies"] = []
    return data


# --------------------------------------------------------------------------
# series.json CRUD (mirrors the movie functions above)
# --------------------------------------------------------------------------


def load_series_data() -> dict[str, Any]:
    data = read_json(get_series_path())
    if data is None:
        init()
        data = read_json(get_series_path())

    data.setdefault("series", [])
    return data


def save_series_data(data: dict[str, Any]) -> dict[str, Any]:
    data.setdefault("series", [])
    data["updated_at"] = _now()
    write_json(get_series_path(), data)
    return data


def upsert_series(series: dict[str, Any]) -> dict[str, Any]:
    data = load_series_data()
    records = data["series"]
    for index, existing in enumerate(records):
        if existing.get("path") == series.get("path") or (
            existing.get("tmdb_id")
            and series.get("tmdb_id")
            and existing.get("tmdb_id") == series.get("tmdb_id")
        ):
            records[index] = {**existing, **series, "updated_at": _now()}
            save_series_data(data)
            return records[index]

    now = _now()
    series.setdefault("created_at", now)
    series.setdefault("updated_at", now)
    records.append(series)
    save_series_data(data)
    return series


def get_series_by_path(path: str | Path) -> dict[str, Any] | None:
    """Return the stored series whose ``path`` matches, or ``None``."""
    target = str(Path(path).expanduser())
    for series in load_series_data()["series"]:
        if series.get("path") == target or series.get("path") == str(path):
            return series
    return None


def find_series(ref: str) -> dict[str, Any] | None:
    """Find one stored series by, in order: exact path, ``tmdb_id``, title substring.

    Raises ``ValueError`` when a title substring matches more than one series.
    """
    records = load_series_data()["series"]
    expanded = str(Path(ref).expanduser())
    for series in records:
        if series.get("path") in (ref, expanded):
            return series

    for series in records:
        if series.get("tmdb_id") is not None and str(series["tmdb_id"]) == ref:
            return series

    needle = ref.casefold()
    matches = [
        series for series in records if needle in (series.get("title") or "").casefold()
    ]
    if len(matches) > 1:
        names = ", ".join(
            f"{series.get('title', '?')} ({series.get('year') or '????'})"
            for series in matches
        )
        raise ValueError(f"ref matches {len(matches)} series: {names}")
    return matches[0] if matches else None


def remove_series(ref: str) -> dict[str, Any] | None:
    """Delete a stored series by path or ``tmdb_id``. Returns the removed record."""
    data = load_series_data()
    records = data["series"]
    for index, series in enumerate(records):
        if series.get("path") == ref or (
            series.get("tmdb_id") is not None and str(series["tmdb_id"]) == ref
        ):
            removed = records.pop(index)
            save_series_data(data)
            return removed
    return None


def _make_series_data() -> dict[str, Any]:
    data = get_meta(SCHEMA_VERSION, "ZelForge series metadata.")
    data["series"] = []
    return data


# --------------------------------------------------------------------------
# media_records.json CRUD (verified cross-library placement state)
# --------------------------------------------------------------------------


def load_media_records_data() -> dict[str, Any]:
    data = read_json(get_media_records_path())
    if data is None:
        init()
        data = read_json(get_media_records_path())
    data.setdefault("media_records", [])
    return data


def save_media_records_data(data: dict[str, Any]) -> dict[str, Any]:
    data.setdefault("media_records", [])
    data["updated_at"] = _now()
    write_json(get_media_records_path(), data)
    return data


def find_verified_media_record(media_type: str, tmdb_id: int | str) -> dict[str, Any] | None:
    """Return a verified placement by TMDB media namespace and id.

    Movie and TV TMDB ids are independent namespaces, so placement identity is
    the composite ``(media_type, tmdb_id)``. Legacy stores are bridged only for
    the matching type.
    """
    if media_type not in {"movie", "episodic"}:
        raise ValueError(f"Unknown media type: {media_type}")
    for record in load_media_records_data()["media_records"]:
        if record.get("verified") and record.get("media_type") == media_type and str(record.get("tmdb_id")) == str(tmdb_id):
            return record

    if media_type == "movie":
        for movie in load_movies_data()["movies"]:
            if (movie.get("match") or {}).get("verified") and movie.get("tmdb_id") is not None and str(movie["tmdb_id"]) == str(tmdb_id):
                return _legacy_media_record(movie, "movie", "movies")
    else:
        for series in load_series_data()["series"]:
            if (series.get("match") or {}).get("verified") and series.get("tmdb_id") is not None and str(series["tmdb_id"]) == str(tmdb_id):
                return _legacy_media_record(series, "episodic", series.get("library_kind") or "shows")

    return None


def _legacy_media_record(record: dict[str, Any], media_type: str, library_kind: str) -> dict[str, Any]:
    """Shape a ``movies.json`` / ``series.json`` record like a media record."""
    return {
        "media_type": media_type,
        "library_kind": library_kind,
        "tmdb_id": record.get("tmdb_id"),
        "canonical_title": record.get("title"),
        "installed_path": record.get("path"),
        "match_confidence": (record.get("match") or {}).get("score"),
        "verified": True,
    }


def upsert_media_record(record: dict[str, Any]) -> dict[str, Any]:
    """Store one verified media placement, keyed by its TMDB identity."""
    required = {"media_type", "library_kind", "tmdb_id", "canonical_title", "installed_path", "match_confidence"}
    missing = sorted(key for key in required if record.get(key) in (None, ""))
    if missing:
        raise ValueError(f"media record missing: {', '.join(missing)}")
    data = load_media_records_data()
    records = data["media_records"]
    for index, existing in enumerate(records):
        if (
            existing.get("media_type") == record["media_type"]
            and str(existing.get("tmdb_id")) == str(record["tmdb_id"])
        ):
            records[index] = {**existing, **record, "updated_at": _now()}
            save_media_records_data(data)
            return records[index]
    now = _now()
    stored = {**record, "created_at": record.get("created_at", now), "updated_at": now}
    records.append(stored)
    save_media_records_data(data)
    return stored


def _make_media_records_data() -> dict[str, Any]:
    data = get_meta(SCHEMA_VERSION, "ZelForge verified media placements.")
    data["media_records"] = []
    return data


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
