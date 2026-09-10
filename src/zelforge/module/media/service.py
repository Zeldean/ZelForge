from __future__ import annotations

import json
import re
import shutil
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from zelforge.core import config

from . import candidates, matching, models, naming, storage, tmdb
from .models import (
    MEDIA_DIRS,
    Candidate,
    build_movie_filename,
    clean_name_part,
    is_video_file,
)
from .tmdb import ApiKeyInfo, ApiKeyStatus


@dataclass
class FileAction:
    action: str
    source: Path
    target: Path | None = None
    status: str = "planned"
    reason: str = ""


@dataclass
class RenameOutcome:
    """Result of a movie-rename run."""

    actions: list[FileAction]
    used_tmdb: bool
    api_key: ApiKeyInfo


# --------------------------------------------------------------------------
# init / paths / status
# --------------------------------------------------------------------------


def init_media(media_dir: str | None = None, *, api_key: str | None = None) -> dict:
    """Create the media folder structure and module state.

    Non-interactive: any prompting lives in ``cli.py``. When ``api_key`` is
    given it is validated and stored, and the returned dict gains an
    ``"api_key"`` :class:`ApiKeyInfo` entry.
    """
    root = Path(media_dir).expanduser() if media_dir else get_media_root()
    paths = {
        "media.root": root,
        "media.audio": root / MEDIA_DIRS["audio"],
        "media.documents": root / MEDIA_DIRS["documents"],
        "media.images": root / MEDIA_DIRS["images"],
        "media.video": root / MEDIA_DIRS["video"],
        "media.movies": root / MEDIA_DIRS["video"] / "Movies",
        "media.shows": root / MEDIA_DIRS["video"] / "Shows",
    }

    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)

    for key, path in paths.items():
        config.set_path(key, str(path))

    storage.init()

    result = {"status": "success", "root": root, "paths": paths}
    if api_key:
        result["api_key"] = set_api_key(api_key)
    return result


def get_media_root() -> Path:
    configured = config.get_path("media.root")
    return Path(configured).expanduser() if configured else Path.home() / "Media"


def get_media_path(key: str, override: str | None = None) -> Path:
    if override:
        return Path(override).expanduser()

    normalized = key if key.startswith("media.") else f"media.{key}"
    configured = config.get_path(normalized)
    if configured:
        return Path(configured).expanduser()

    root = get_media_root()
    defaults = {
        "media.root": root,
        "media.audio": root / MEDIA_DIRS["audio"],
        "media.documents": root / MEDIA_DIRS["documents"],
        "media.images": root / MEDIA_DIRS["images"],
        "media.video": root / MEDIA_DIRS["video"],
        "media.movies": root / MEDIA_DIRS["video"] / "Movies",
        "media.shows": root / MEDIA_DIRS["video"] / "Shows",
    }
    if normalized not in defaults:
        raise ValueError(f"Unknown media path: {key}")

    return defaults[normalized]


_PATH_KEYS = (
    "media.root",
    "media.audio",
    "media.documents",
    "media.images",
    "media.video",
    "media.movies",
    "media.shows",
)


def get_media_paths() -> dict[str, Path]:
    return {key: get_media_path(key) for key in _PATH_KEYS}


def media_status() -> dict:
    """Return a snapshot of the media module: state, store, key, paths.

    No network call is made unless an API key is configured.
    """
    key, _source = tmdb.resolve_api_key()
    if key is None:
        api_key = ApiKeyInfo(ApiKeyStatus.MISSING, "none", "")
    else:
        api_key = tmdb.check_api_key()

    movies_path = storage.get_movies_path()
    movie_count = (
        len(storage.load_movies_data()["movies"]) if movies_path.exists() else 0
    )

    paths = [
        {
            "key": path_key,
            "value": str(get_media_path(path_key)),
            "source": "set" if config.get_path(path_key) is not None else "default",
        }
        for path_key in _PATH_KEYS
    ]

    return {
        "state_dir": storage.get_media_state_dir(),
        "movies_path": movies_path,
        "movie_count": movie_count,
        "api_key": api_key,
        "paths": paths,
    }


def set_api_key(key: str) -> ApiKeyInfo:
    """Validate ``key`` against TMDB and store it in the shared config.

    A ``VALID`` key is stored. An ``UNREACHABLE`` result is still stored (so the
    key can be configured offline) with its ``detail`` left intact. An
    ``INVALID`` key raises :class:`ValueError`.
    """
    info = tmdb.check_api_key(key, source="config")
    if info.status is ApiKeyStatus.INVALID:
        raise ValueError(f"TMDB rejected the API key: {info.detail or 'HTTP 401'}")

    config.set_setting(tmdb.CONFIG_KEY_SETTING, key)
    return info


def find_movie(ref: str) -> dict | None:
    """Look up one stored movie by path, tmdb_id, or title substring."""
    return storage.find_movie(ref)


# --------------------------------------------------------------------------
# scan / move (unchanged)
# --------------------------------------------------------------------------


def scan_videos(folder: str | Path) -> list[dict]:
    root = Path(folder).expanduser()
    _require_dir(root)
    return [
        {
            "name": path.name,
            "path": str(path),
            "size": path.stat().st_size,
        }
        for path in sorted(root.rglob("*"))
        if is_video_file(path)
    ]


def move_videos(source: str, destination: str, dry_run: bool = False) -> list[FileAction]:
    source_path = Path(source).expanduser()
    destination_path = Path(destination).expanduser()
    _require_dir(source_path)
    actions = []

    for file_path in sorted(path for path in source_path.rglob("*") if is_video_file(path)):
        target = _dedupe_target(destination_path / file_path.name)
        action = FileAction("move", file_path, target)
        actions.append(action)
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(file_path), str(target))
            action.status = "done"

    return actions


# --------------------------------------------------------------------------
# movie rename pipeline (Layer 1 offline -> Layer 2 TMDB-verified)
# --------------------------------------------------------------------------


@dataclass
class _Plan:
    action: FileAction
    method: str = ""  # "offline" | "tmdb" | ""
    verified: bool = False
    title: str | None = None
    year: int | None = None
    match: matching.ScoredMatch | None = None  # a fresh Layer 2 verification
    match_meta: dict | None = None  # a cached match block reused as-is


def rename_movies(
    folder: str | Path | None = None,
    *,
    dry_run: bool = False,
    refresh: bool = False,
    offline: bool = False,
    confirm: Callable[[list[FileAction]], bool] | None = None,
) -> RenameOutcome:
    """Rename movie files, Layer 1 (offline) first then Layer 2 (TMDB verified).

    ``confirm`` is called once with the list of ``planned`` actions before any
    disk write; returning ``False`` cancels those renames. ``dry_run`` plans
    without touching disk or the store.
    """
    root = get_media_path("movies", str(folder) if folder else None)
    _require_dir(root)

    client = None if offline else tmdb.TmdbClient.from_config()
    api_key = (
        ApiKeyInfo(ApiKeyStatus.MISSING, "none", "")
        if offline
        else tmdb.check_api_key()
    )
    has_key = tmdb.resolve_api_key()[0] is not None
    max_year = models.max_movie_year()
    searched = False

    plans: list[_Plan] = []
    for path in sorted(p for p in root.iterdir() if is_video_file(p)):
        analysis = naming.analyze(path)

        # 2. already canonical
        if analysis.is_ready:
            plans.append(
                _Plan(
                    FileAction("rename", path, path, "unchanged", "already named")
                )
            )
            continue

        # 3. trivially reformattable offline
        if analysis.is_close_enough:
            target = naming.reformat_close_enough(path, analysis)
            plans.append(
                _Plan(
                    _plan_action(path, target),
                    method="offline",
                    verified=False,
                    title=analysis.offline_title,
                    year=analysis.offline_year,
                )
            )
            continue

        # 4. already verified in the store -> rebuild from stored title/year
        existing = storage.get_movie_by_path(path)
        if (
            existing
            and (existing.get("match") or {}).get("verified")
            and not refresh
            and existing.get("title")
        ):
            target = path.with_name(
                build_movie_filename(
                    existing["title"], existing.get("year") or "", path.suffix
                )
            )
            plans.append(
                _Plan(
                    _plan_action(path, target),
                    method="tmdb",
                    verified=True,
                    title=existing["title"],
                    year=existing.get("year"),
                    match_meta=existing.get("match"),
                )
            )
            continue

        # 5. Layer 2: TMDB, verified
        match = None
        if client is not None:
            cands = candidates.build_candidates(analysis)
            try:
                searched = True
                match = matching.evaluate(
                    cands, client.search_movie, max_year=max_year
                )
            except tmdb.TmdbError:
                match = None

        if match is not None:
            target = path.with_name(
                build_movie_filename(match.title, match.year or "", path.suffix)
            )
            plans.append(
                _Plan(
                    _plan_action(path, target),
                    method="tmdb",
                    verified=True,
                    title=match.title,
                    year=match.year,
                    match=match,
                )
            )
            continue

        # 6. offline fallback
        target = naming.clean_offline(path, analysis)
        if target is not None:
            plans.append(
                _Plan(
                    _plan_action(path, target),
                    method="offline",
                    verified=False,
                    title=analysis.offline_title,
                    year=analysis.offline_year,
                )
            )
            continue

        reason = "needs TMDB (no API key)" if not has_key else "no confident match"
        plans.append(_Plan(FileAction("rename", path, None, "skipped", reason)))

    actions = [plan.action for plan in plans]
    planned = [plan for plan in plans if plan.action.status == "planned"]

    if dry_run:
        return RenameOutcome(actions, used_tmdb=searched, api_key=api_key)

    if confirm is not None and planned and confirm([p.action for p in planned]) is False:
        for plan in planned:
            plan.action.status = "cancelled"
        return RenameOutcome(actions, used_tmdb=searched, api_key=api_key)

    for plan in planned:
        source = plan.action.source
        target = plan.action.target
        assert target is not None
        source.rename(target)
        plan.action.status = "done"
        _persist_movie(plan, target, client)

    return RenameOutcome(actions, used_tmdb=searched, api_key=api_key)


def _plan_action(source: Path, target: Path) -> FileAction:
    action = FileAction("rename", source, target)
    if target == source:
        action.status = "unchanged"
    elif target.exists() and not _same_file(source, target):
        action.status = "skipped"
        action.reason = "target exists"
    else:
        action.status = "planned"
    return action


def _same_file(left: Path, right: Path) -> bool:
    try:
        return left.samefile(right)
    except OSError:
        return False


def _persist_movie(plan: _Plan, target: Path, client: "tmdb.TmdbClient | None") -> None:
    old = storage.get_movie_by_path(plan.action.source)
    now = _now()

    record: dict = {}
    if plan.match is not None and plan.match.tmdb_id and client is not None:
        try:
            record.update(tmdb.parse_details(client.movie_details(plan.match.tmdb_id)))
        except tmdb.TmdbError:
            record = {}

    record.update(
        {
            "path": str(target),
            "current_name": target.name,
            "renamed_from": plan.action.source.name,
            "source_name": (old or {}).get("source_name") or plan.action.source.name,
            "title": plan.title,
            "year": plan.year,
            "match": _match_block(plan),
            "updated_at": now,
        }
    )

    if old:
        record.setdefault("id", old.get("id"))
        record.setdefault("created_at", old.get("created_at", now))
        if old.get("path") and old["path"] != str(target):
            storage.remove_movie(old["path"])
    else:
        record.setdefault("id", str(uuid4()))
        record.setdefault("created_at", now)

    storage.upsert_movie(record)


def _match_block(plan: _Plan) -> dict:
    if plan.match is not None:
        return {
            "query": plan.match.candidate.title,
            "year_query": plan.match.candidate.year,
            "score": round(plan.match.score, 3),
            "method": "tmdb",
            "verified": True,
        }
    if plan.match_meta is not None:
        return plan.match_meta
    return {
        "query": plan.title,
        "year_query": plan.year,
        "score": None,
        "method": plan.method or "offline",
        "verified": plan.verified,
    }


def enrich_movie(
    folder: str | Path | None = None, *, refresh: bool = False
) -> list[FileAction]:
    """Fill in TMDB metadata for stored movies that lack a verified match.

    With ``refresh`` a movie that already has a ``tmdb_id`` is re-fetched too.
    Movies are skipped (with a reason) when no API key is configured.
    """
    client = tmdb.TmdbClient.from_config()
    max_year = models.max_movie_year()
    scope = None
    if folder is not None:
        scope = str(get_media_path("movies", str(folder)))

    actions: list[FileAction] = []
    for movie in storage.load_movies_data()["movies"]:
        path = movie.get("path") or movie.get("current_name") or movie.get("title") or "?"
        if scope is not None and not str(path).startswith(scope):
            continue

        verified = (movie.get("match") or {}).get("verified")
        wants_refresh = refresh and movie.get("tmdb_id")
        if verified and not wants_refresh:
            continue

        source = Path(path)
        if client is None:
            actions.append(
                FileAction("update", source, None, "skipped", "needs TMDB (no API key)")
            )
            continue

        analysis = naming.analyze(Path(movie.get("current_name") or source.name))
        title = movie.get("title") or analysis.offline_title
        year = movie.get("year") or analysis.offline_year
        cands: list[Candidate] = []
        if title:
            cands.append(Candidate(title=title, year=year, rank=0, origin="stored"))
        cands.extend(candidates.build_candidates(analysis))

        try:
            match = matching.evaluate(cands, client.search_movie, max_year=max_year)
        except tmdb.TmdbError as error:
            actions.append(FileAction("update", source, None, "skipped", str(error)))
            continue

        if match is None or not match.tmdb_id:
            actions.append(
                FileAction("update", source, None, "skipped", "no confident match")
            )
            continue

        try:
            details = tmdb.parse_details(client.movie_details(match.tmdb_id))
        except tmdb.TmdbError as error:
            actions.append(FileAction("update", source, None, "skipped", str(error)))
            continue

        record = {**movie, **details}
        record["path"] = str(path)
        record["title"] = movie.get("title") or details.get("title")
        record["year"] = movie.get("year") or details.get("year")
        record["match"] = {
            "query": match.candidate.title,
            "year_query": match.candidate.year,
            "score": round(match.score, 3),
            "method": "tmdb",
            "verified": True,
        }
        record["updated_at"] = _now()
        storage.upsert_movie(record)
        actions.append(FileAction("update", source, source, "done"))

    return actions


# --------------------------------------------------------------------------
# notes / links (unchanged)
# --------------------------------------------------------------------------


def generate_movie_notes(output: str) -> list[FileAction]:
    """Generate one Markdown note per stored movie."""
    output_dir = Path(output).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    actions = []

    for movie in storage.load_movies_data()["movies"]:
        title = movie.get("title")
        year = movie.get("year") or "????"
        if not title:
            continue

        note_path = output_dir / f"{clean_name_part(title)}_({year}).md"
        note_path.write_text(_movie_note(movie), encoding="utf-8")
        actions.append(FileAction("write", note_path, status="done"))

    return actions


def movie_links(recommended: bool = False) -> list[tuple[str, str, str]]:
    """Return YTS-style links for stored or recommended movies."""
    movies = storage.load_movies_data()["movies"]
    if not recommended:
        return [
            (
                movie.get("title", ""),
                str(movie.get("year") or "????"),
                _yts_url(movie.get("title", ""), movie.get("year") or "????"),
            )
            for movie in movies
            if movie.get("title")
        ]

    owned = {
        (movie.get("title", "").lower(), str(movie.get("year") or "????"))
        for movie in movies
    }
    seen = set()
    links = []
    for movie in movies:
        for similar in movie.get("similar", []):
            title = similar.get("title", "")
            year = similar.get("year") or _year_from_release_date(
                similar.get("release_date")
            )
            key = (title.lower(), str(year))
            if not title or key in owned or key in seen:
                continue

            seen.add(key)
            links.append((title, str(year), _yts_url(title, year)))

    return links


# --------------------------------------------------------------------------
# series (unchanged)
# --------------------------------------------------------------------------


def rename_series_library(
    folder: str | Path | None = None,
    dry_run: bool = False,
    fix_structure: bool = False,
) -> list[FileAction]:
    root = get_media_path("shows", str(folder) if folder else None)
    _require_dir(root)
    actions = []
    for series_folder in sorted(path for path in root.iterdir() if path.is_dir()):
        actions.extend(
            clean_single_series_folder(
                series_folder,
                dry_run=dry_run,
                fix_structure=fix_structure,
            )
        )
    return actions


def clean_single_series_folder(
    series_folder: Path,
    dry_run: bool = False,
    fix_structure: bool = False,
) -> list[FileAction]:
    actions = []
    normalized_series = _safe_rename(
        series_folder,
        clean_name_part(series_folder.name),
        dry_run=dry_run,
    )
    actions.append(normalized_series)
    if normalized_series.target and normalized_series.status == "done":
        series_folder = normalized_series.target

    actions.extend(_normalize_season_folders(series_folder, dry_run=dry_run))
    if fix_structure:
        actions.extend(_move_root_episodes(series_folder, dry_run=dry_run))
        actions.extend(_normalize_season_folders(series_folder, dry_run=dry_run))

    actions.extend(_rename_episode_files(series_folder, dry_run=dry_run))
    return [action for action in actions if action.status != "unchanged"]


def _normalize_season_folders(series_folder: Path, dry_run: bool) -> list[FileAction]:
    actions = []
    for item in sorted(path for path in series_folder.iterdir() if path.is_dir()):
        season = _season_from_folder(item.name)
        if season is None:
            continue

        actions.append(_safe_rename(item, f"Season_{season:02d}", dry_run=dry_run))

    return actions


def _move_root_episodes(series_folder: Path, dry_run: bool) -> list[FileAction]:
    actions = []
    for item in sorted(path for path in series_folder.iterdir() if is_video_file(path)):
        season = _season_from_filename(item.name)
        if season is None:
            continue

        destination = series_folder / f"Season_{season:02d}"
        target = destination / item.name
        action = FileAction("move", item, target)
        if not dry_run:
            destination.mkdir(parents=True, exist_ok=True)
            item.rename(target)
            action.status = "done"
        actions.append(action)

    return actions


def _rename_episode_files(series_folder: Path, dry_run: bool) -> list[FileAction]:
    actions = []
    for season_folder in sorted(path for path in series_folder.iterdir() if path.is_dir()):
        season = _season_from_folder(season_folder.name)
        if season is None:
            continue

        for file_path in sorted(path for path in season_folder.iterdir() if is_video_file(path)):
            episode = _episode_from_filename(file_path.name, folder_season=season)
            if not episode:
                continue

            target = file_path.with_name(
                _build_episode_name(file_path, series_folder.name, episode)
            )
            actions.append(_safe_rename(file_path, target.name, dry_run=dry_run))

    return actions


def _safe_rename(path: Path, new_name: str, dry_run: bool) -> FileAction:
    target = path.with_name(new_name)
    action = FileAction("rename", path, target)
    if target == path:
        action.status = "unchanged"
    elif target.exists():
        action.status = "skipped"
        action.reason = "target exists"
    elif not dry_run:
        path.rename(target)
        action.status = "done"

    return action


def _season_from_folder(folder_name: str) -> int | None:
    match = re.search(
        r"(?i)(?:^|[._\-\s])(?:season|s)[\s._-]*0*(\d{1,2})(?=$|[._\-\s])",
        folder_name.strip(),
    )
    if not match:
        return None

    season = int(match.group(1))
    return season if season > 0 else None


def _season_from_filename(filename: str) -> int | None:
    match = re.search(r"(?i)\bS\s*0*(\d{1,2})\s*[-_ ]?\s*E", Path(filename).stem)
    return int(match.group(1)) if match else None


def _episode_from_filename(filename: str, folder_season: int | None = None) -> dict | None:
    stem = Path(filename).stem
    patterns = [
        re.compile(r"(?i)\bS\s*0*(\d{1,2})\s*[-_ ]?\s*E\s*0*(\d{1,3})(?:\s*[-_ ]?\s*E\s*0*(\d{1,3}))?\b"),
        re.compile(r"(?i)\bE\s*0*(\d{1,3})(?:\s*[-_ ]?\s*E\s*0*(\d{1,3}))?\b"),
        re.compile(r"(?<!\d)(\d{1,3})(?!\d)\s*$"),
        re.compile(r"(?:^|[\s._-])0*(\d{1,3})(?=$|[\s._-])"),
        re.compile(r"^\s*0*(\d{1,3})(?=$|[^0-9])"),
    ]
    for index, pattern in enumerate(patterns):
        match = pattern.search(stem)
        if not match:
            continue

        if index == 0:
            season = int(match.group(1))
            episode = int(match.group(2))
            end_episode = int(match.group(3)) if match.group(3) else None
        else:
            if folder_season is None:
                continue
            season = folder_season
            episode = int(match.group(1))
            end_episode = int(match.group(2)) if index == 1 and match.group(2) else None

        return {
            "season": season,
            "episode": episode,
            "end_episode": end_episode,
            "is_range": end_episode is not None,
        }

    return None


def _build_episode_name(file_path: Path, series_name: str, episode: dict) -> str:
    base = clean_name_part(series_name)
    part = f"S{episode['season']:02d}E{episode['episode']:02d}"
    if episode["is_range"]:
        part = f"{part}-E{episode['end_episode']:02d}"

    return f"{base}_{part}{file_path.suffix}"


# --------------------------------------------------------------------------
# small shared helpers (unchanged)
# --------------------------------------------------------------------------


def _movie_note(movie: dict) -> str:
    title = movie.get("title", "Untitled")
    year = movie.get("year") or "????"
    genres = movie.get("genres", [])
    poster_path = movie.get("poster_path") or ""
    poster = f"https://image.tmdb.org/t/p/original{poster_path}" if poster_path else ""
    similar = movie.get("similar", [])
    similar_lines = [
        f"- [[{clean_name_part(item['title'])}_({item.get('year') or _year_from_release_date(item.get('release_date'))})|"
        f"{item['title']} ({item.get('year') or _year_from_release_date(item.get('release_date'))})]]"
        for item in similar
        if item.get("title")
    ]

    return (
        "---\n"
        "cssclasses: mediaNote\n"
        "tags:\n"
        "  - media/movie\n"
        f"title: {title} ({year})\n"
        f"yearReleased: {year}\n"
        f"runtime: {movie.get('runtime') or ''}\n"
        f"genres: {json.dumps(genres)}\n"
        f"poster: {poster}\n"
        "---\n"
        "# Synopsis\n"
        f"{movie.get('overview') or ''}\n\n"
        "---\n"
        "# More Like This\n"
        f"{chr(10).join(similar_lines) if similar_lines else '- TODO'}\n"
    )


def _yts_url(title: str, year: int | str) -> str:
    return f"https://yts.mx/movies/{_slugify(title)}-{year}"


def _slugify(value: str) -> str:
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^\w]+", "-", text.lower()).strip("-")


def _year_from_release_date(value: str | None) -> int | str:
    return int(value[:4]) if value and value[:4].isdigit() else "????"


def _dedupe_target(target: Path) -> Path:
    if not target.exists():
        return target

    counter = 1
    while True:
        candidate = target.with_name(f"[DUP {counter}] {target.name}")
        if not candidate.exists():
            return candidate
        counter += 1


def _require_dir(path: Path) -> None:
    if not path.exists() or not path.is_dir():
        raise ValueError(f"Directory does not exist: {path}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
