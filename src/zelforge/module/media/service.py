from __future__ import annotations

import json
import re
import shutil
import unicodedata
from copy import deepcopy
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from zelforge.core import config

from . import (
    candidates,
    matching,
    models,
    naming,
    series_candidates,
    series_matching,
    series_naming,
    storage,
    tmdb,
)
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


@dataclass
class SeriesRenameOutcome:
    """Result of a series-rename run."""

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
        "media.input": root / MEDIA_DIRS["video"] / "Input",
        "media.movies": root / MEDIA_DIRS["video"] / "Movies",
        "media.shows": root / MEDIA_DIRS["video"] / "Shows",
        "media.anime": root / MEDIA_DIRS["video"] / "Anime",
        "media.needs_review": root / MEDIA_DIRS["video"] / "Needs_Review",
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
        "media.input": root / MEDIA_DIRS["video"] / "Input",
        "media.movies": root / MEDIA_DIRS["video"] / "Movies",
        "media.shows": root / MEDIA_DIRS["video"] / "Shows",
        "media.anime": root / MEDIA_DIRS["video"] / "Anime",
        "media.needs_review": root / MEDIA_DIRS["video"] / "Needs_Review",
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
    "media.input",
    "media.movies",
    "media.shows",
    "media.anime",
    "media.needs_review",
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

    series_path = storage.get_series_path()
    series_count = (
        len(storage.load_series_data()["series"]) if series_path.exists() else 0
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
        "series_path": series_path,
        "series_count": series_count,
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


def find_series(ref: str) -> dict | None:
    """Look up one stored series by path, tmdb_id, or title substring."""
    return storage.find_series(ref)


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


LIBRARY_KINDS = ("movies", "shows", "anime")


def prune_input(folder: str | None = None, *, dry_run: bool = True) -> list[FileAction]:
    """Delete non-video files from ``media.input`` and remove folders left empty.

    ``folder`` may narrow the scope to a subfolder but must resolve inside the
    configured ``media.input`` root -- anything else raises ``ValueError``,
    so this can never be pointed at an unrelated part of the filesystem.
    Video files and any file named ``README`` (any extension, case
    insensitive) are never deleted. Subfolder structure is preserved for any
    folder that still contains a video file (or another non-empty folder)
    once non-video files are removed, so multi-episode/TV folders never get
    merged or flattened. Empty folders left behind by the deletions
    (including ones nested inside other now-empty folders) are removed
    afterward, but the input root itself is never removed. ``dry_run``
    (default ``True``) plans every action without touching the filesystem.
    """
    configured_root = get_media_path("input")
    root = Path(folder).expanduser() if folder else configured_root
    _require_within_root(root, configured_root, label="media.input")
    _require_dir(root)

    actions: list[FileAction] = []
    deleted_files: set[Path] = set()

    for file_path in sorted(path for path in root.rglob("*") if path.is_file()):
        if is_video_file(file_path) or _is_readme(file_path):
            continue
        action = FileAction("delete", file_path)
        actions.append(action)
        deleted_files.add(file_path)
        if not dry_run:
            file_path.unlink()
            action.status = "done"

    actions.extend(_prune_empty_dirs(root, dry_run=dry_run, planned_file_deletes=deleted_files))
    return actions


def prune_library_empty_dirs(*, dry_run: bool = True) -> dict[str, list[FileAction]]:
    """Remove empty nested folders under the Movies/Shows/Anime library roots.

    Only directories are ever removed here -- video files and any other file
    in these curated libraries are never touched, and each library root
    itself is preserved even when empty. ``dry_run`` (default ``True``)
    plans every action without touching the filesystem.
    """
    results: dict[str, list[FileAction]] = {}
    for kind in LIBRARY_KINDS:
        root = get_media_path(kind)
        if not root.is_dir():
            results[kind] = []
            continue
        results[kind] = _prune_empty_dirs(root, dry_run=dry_run)
    return results


def _is_readme(path: Path) -> bool:
    """Return whether ``path`` is a README file, any extension, any case."""
    return path.stem.casefold() == "readme"


def _require_within_root(path: Path, root: Path, *, label: str) -> None:
    """Refuse to operate when ``path`` does not resolve inside ``root``."""
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError as error:
        raise ValueError(
            f"Refusing to operate outside configured {label}: {path} is not inside {root}"
        ) from error


def _prune_empty_dirs(
    root: Path, *, dry_run: bool, planned_file_deletes: set[Path] | None = None
) -> list[FileAction]:
    """Remove (or plan removing) every empty nested folder under ``root``.

    Processes deepest folders first so a child folder's own removal is
    decided before its parent is checked, letting emptiness cascade upward
    through nested folders in one pass. ``root`` itself is never removed.
    """
    planned_file_deletes = planned_file_deletes or set()
    planned_rmdirs: set[Path] = set()
    actions: list[FileAction] = []

    for dir_path in sorted(
        (path for path in root.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    ):
        if dry_run:
            if _would_be_empty(dir_path, planned_file_deletes, planned_rmdirs):
                actions.append(FileAction("rmdir", dir_path))
                planned_rmdirs.add(dir_path)
            continue

        try:
            if not any(dir_path.iterdir()):
                dir_path.rmdir()
                actions.append(FileAction("rmdir", dir_path, status="done"))
        except OSError:
            continue

    return actions


def _would_be_empty(
    dir_path: Path, planned_deletes: set[Path], planned_rmdirs: set[Path]
) -> bool:
    """Return whether ``dir_path`` would have nothing left after a dry-run."""
    for entry in dir_path.iterdir():
        if entry.is_file():
            if entry not in planned_deletes:
                return False
        elif entry.is_dir():
            if entry not in planned_rmdirs:
                return False
    return True


# --------------------------------------------------------------------------
# plan-first unsorted intake
# --------------------------------------------------------------------------


def plan_intake(path: str | Path | None = None) -> dict:
    """Inspect one input root and return a durable, non-mutating intake plan."""
    root = get_media_path("input", str(path) if path else None)
    _require_dir(root)
    client = tmdb.TmdbClient.from_config()
    items = [_plan_intake_file(video, root, client) for video in sorted(root.rglob("*")) if is_video_file(video)]
    return {
        "schema_version": 1,
        "kind": "zelmedia-intake-plan",
        "created_at": _now(),
        "input_root": str(root),
        "items": items,
    }


def save_intake_plan(
    plan: dict, output: str | Path, *, overwrite: bool = False
) -> Path:
    """Save a caller-owned intake plan without silently replacing an old plan."""
    target = Path(output).expanduser()
    if target.exists() and not overwrite:
        raise ValueError(f"Plan output already exists: {target}; use --overwrite")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return target


def load_intake_plan(path: str | Path) -> dict:
    target = Path(path).expanduser()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Cannot read intake plan: {target}") from error
    if data.get("kind") != "zelmedia-intake-plan" or not isinstance(data.get("items"), list):
        raise ValueError("Not a zelmedia intake plan")
    return data


def skip_intake_plan_items(path: str | Path, selectors: list[str]) -> list[dict]:
    """Persist per-item deselection by zero-based index or source substring."""
    plan = load_intake_plan(path)
    changed: list[dict] = []
    for selector in selectors:
        matches = _select_plan_items(plan["items"], selector)
        if not matches:
            raise ValueError(f"No plan item matches {selector!r}")
        for item in matches:
            item["selected"] = False
            item["selection_reason"] = "skipped by user"
            changed.append(item)
    save_intake_plan(plan, path, overwrite=True)
    return changed


def flag_intake_plan_items(path: str | Path, selectors: list[str]) -> list[dict]:
    """Deliberately move reviewed intake items into ``media.needs_review``.

    Every selector and source is resolved beneath the plan's input root before
    the first move. This prevents a malformed plan from escaping the intake
    root and avoids a partial plan update when a later selector is invalid.
    """
    plan = load_intake_plan(path)
    input_root = _resolved_dir(Path(plan["input_root"]).expanduser(), "plan input root")
    selected = _resolve_plan_selection(plan["items"], selectors)
    prepared: list[tuple[dict, Path, Path]] = []
    reserved: set[Path] = set()
    review_root = _resolved_or_future_path(get_media_path("needs_review"))
    for item in selected:
        source = _validated_intake_source(item, input_root)
        target = _dedupe_target(review_root / source.name)
        resolved_target = _resolved_or_future_path(target)
        if resolved_target in reserved:
            raise ValueError("Selected items resolve to the same needs_review destination")
        reserved.add(resolved_target)
        prepared.append((item, source, target))

    review_root.mkdir(parents=True, exist_ok=True)
    changed: list[dict] = []
    for item, source, target in prepared:
        shutil.move(str(source), str(target))
        item["source"] = str(target)
        item["destination"] = None
        item["validation_state"] = "flagged_for_review"
        item["classification_reason"] = "moved to media.needs_review by user"
        item["selected"] = False
        changed.append(item)
    save_intake_plan(plan, path, overwrite=True)
    return changed


def apply_intake_plan(path: str | Path, *, dry_run: bool = False) -> list[dict]:
    """Preflight then apply selected verified moves from a saved intake plan."""
    plan = load_intake_plan(path)
    input_root = _resolved_dir(Path(plan["input_root"]).expanduser(), "plan input root")
    prepared: list[tuple[dict, Path, Path]] = []
    destinations: set[Path] = set()
    actions: list[dict] = []
    for item in plan["items"]:
        source = Path(item["source"]).expanduser()
        target = Path(item["destination"]).expanduser() if item.get("destination") else None
        action = {"source": str(source), "destination": str(target) if target else None}
        if not item.get("selected"):
            actions.append({**action, "status": "skipped", "reason": "not selected"})
            continue
        error = _validate_intake_item(item, source, target, input_root)
        if error:
            raise ValueError(f"Plan validation failed for {source}: {error}")
        assert target is not None
        resolved_target = _resolved_or_future_path(target)
        if resolved_target in destinations:
            raise ValueError(f"Plan validation failed: multiple items have the same destination {target}")
        destinations.add(resolved_target)
        prepared.append((item, source, target))

    if dry_run:
        actions.extend(
            {"source": str(source), "destination": str(target), "status": "planned"}
            for _item, source, target in prepared
        )
        return actions

    completed: list[tuple[Path, Path]] = []
    records_before = deepcopy(storage.load_media_records_data())
    try:
        for item, source, target in prepared:
            action = {"source": str(source), "destination": str(target)}
            # Revalidate directly before mutation to catch changes after preflight.
            error = _validate_intake_item(item, source, target, input_root)
            if error:
                raise ValueError(f"Plan changed before apply for {source}: {error}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(target))
            completed.append((source, target))
            actions.append({**action, "status": "done"})

        for item, _source, target in prepared:
            storage.upsert_media_record({
                "media_type": item["media_type"],
                "library_kind": item["library_kind"],
                "tmdb_id": item["tmdb_id"],
                "canonical_title": item["canonical_title"],
                "installed_path": str(target),
                "match_confidence": item["confidence"],
                "verified": True,
            })
    except Exception:
        for source, target in reversed(completed):
            if target.exists() and not source.exists():
                shutil.move(str(target), str(source))
        storage.save_media_records_data(records_before)
        raise
    return actions


def _plan_intake_file(path: Path, root: Path, client: "tmdb.TmdbClient | None") -> dict:
    episode = series_naming.episode_from_filename(path.name)
    if episode:
        return _plan_episodic_intake(path, root, episode, client)
    return _plan_movie_intake(path, root, client)


def _plan_movie_intake(path: Path, root: Path, client: "tmdb.TmdbClient | None") -> dict:
    analysis = naming.analyze(path)
    match = None
    if client is not None:
        try:
            match = matching.evaluate(candidates.build_candidates(analysis), client.search_movie, max_year=models.max_movie_year())
        except tmdb.TmdbError:
            match = None
    if match is None or not match.tmdb_id:
        return _unmatched_intake_item(path, root, "movie", "no confident TMDB movie match")
    title, year = match.title, match.year
    destination = get_media_path("movies") / build_movie_filename(title, year or "", path.suffix)
    return _verified_intake_item(path, root, "movie", "movies", match.tmdb_id, title, match.score, destination, "TMDB movie match")


def _plan_episodic_intake(path: Path, root: Path, episode: dict, client: "tmdb.TmdbClient | None") -> dict:
    raw_title = re.sub(r"(?i)[._ -]*S\s*\d{1,2}\s*[-_ ]?\s*E\s*\d{1,3}.*$", "", path.stem)
    title = " ".join(part for part in re.split(r"[._]+", raw_title) if part).strip()
    if not title or client is None:
        return _unmatched_intake_item(path, root, "episodic", "no confident TMDB TV match")
    candidate = Candidate(title=title, year=None, rank=0, origin="intake")
    try:
        match = series_matching.evaluate_series([candidate], client.search_tv, max_year=models.max_movie_year())
    except tmdb.TmdbError:
        match = None
    if match is None or not match.tmdb_id:
        return _unmatched_intake_item(path, root, "episodic", "no confident TMDB TV match")
    existing = storage.find_verified_media_record("episodic", match.tmdb_id)
    if existing and existing.get("library_kind") in {"shows", "anime"}:
        library_kind = existing["library_kind"]
        reason = "existing verified local placement"
    else:
        library_kind = _episodic_library_kind(client, match.tmdb_id)
        reason = "TMDB TV match"
    base = clean_name_part(match.title)
    filename = series_naming.build_episode_name(path, base, episode)
    destination = get_media_path(library_kind) / base / f"Season_{episode['season']:02d}" / filename
    return _verified_intake_item(path, root, "episodic", library_kind, match.tmdb_id, match.title, match.score, destination, reason)


def _episodic_library_kind(client: "tmdb.TmdbClient", tmdb_id: int) -> str:
    try:
        details = client.tv_details(tmdb_id)
    except tmdb.TmdbError:
        return "shows"
    genres = {str(genre.get("name", "")).casefold() for genre in details.get("genres", []) if isinstance(genre, dict)}
    if details.get("original_language") == "ja" and "animation" in genres:
        return "anime"
    return "shows"


def _verified_intake_item(source: Path, root: Path, media_type: str, library_kind: str, tmdb_id: int, title: str, confidence: float, destination: Path, reason: str) -> dict:
    return {
        "source": str(source), "source_relative": str(source.relative_to(root)), "destination": str(destination),
        "media_type": media_type, "library_kind": library_kind, "tmdb_id": tmdb_id,
        "canonical_title": title, "confidence": round(confidence, 3), "validation_state": "verified",
        "classification_reason": reason, "selected": True,
    }


def _unmatched_intake_item(source: Path, root: Path, media_type: str, reason: str) -> dict:
    return {
        "source": str(source), "source_relative": str(source.relative_to(root)), "destination": None,
        "media_type": media_type, "library_kind": None, "tmdb_id": None, "canonical_title": None,
        "confidence": None, "validation_state": "needs_review", "classification_reason": reason,
        "selected": False,
    }


def _resolve_plan_selection(items: list[dict], selectors: list[str]) -> list[dict]:
    selected: list[dict] = []
    seen: set[int] = set()
    for selector in selectors:
        if not selector.strip():
            raise ValueError("Selector cannot be blank")
        matches = _select_plan_items(items, selector)
        if not matches:
            raise ValueError(f"No plan item matches {selector!r}")
        for item in matches:
            index = items.index(item)
            if index in seen:
                raise ValueError(f"Plan item {index} was selected more than once")
            seen.add(index)
            selected.append(item)
    return selected


def _select_plan_items(items: list[dict], selector: str) -> list[dict]:
    if selector.isdigit() and int(selector) < len(items):
        return [items[int(selector)]]
    needle = selector.casefold()
    return [item for item in items if needle in item.get("source", "").casefold()]


def _resolved_dir(path: Path, label: str) -> Path:
    if not path.is_dir():
        raise ValueError(f"{label} does not exist: {path}")
    return path.resolve(strict=True)


def _resolved_or_future_path(path: Path) -> Path:
    if ".." in path.parts:
        raise ValueError(f"Path traversal is not allowed: {path}")
    return path.resolve(strict=False)


def _validated_intake_source(item: dict, input_root: Path) -> Path:
    source = Path(item["source"]).expanduser()
    if ".." in source.parts:
        raise ValueError(f"source outside plan input root: {source}")
    if not source.is_file():
        raise ValueError(f"source missing: {source}")
    resolved = source.resolve(strict=True)
    try:
        resolved.relative_to(input_root)
    except ValueError as error:
        raise ValueError(f"source outside plan input root: {source}") from error
    return resolved


def _validate_intake_item(item: dict, source: Path, target: Path | None, input_root: Path) -> str | None:
    if item.get("validation_state") != "verified" or not item.get("tmdb_id") or target is None:
        return "not a verified intake item"
    try:
        _validated_intake_source(item, input_root)
    except ValueError as error:
        return str(error)
    library_kind = item.get("library_kind")
    if library_kind not in {"movies", "shows", "anime"}:
        return "invalid library kind"
    try:
        root = _resolved_or_future_path(get_media_path(library_kind))
        resolved_target = _resolved_or_future_path(target)
        resolved_target.relative_to(root)
    except ValueError:
        return "destination outside configured library"
    if target.exists():
        return "destination exists"
    return None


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
    claimed: set[Path] = set()
    for path in sorted(p for p in root.iterdir() if is_video_file(p)):
        analysis = naming.analyze(path)

        # 2. already canonical
        if analysis.is_ready:
            claimed.add(path)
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
                    _plan_action(path, target, claimed),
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
                    _plan_action(path, target, claimed),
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
                    _plan_action(path, target, claimed),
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
                    _plan_action(path, target, claimed),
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


def _plan_action(source: Path, target: Path, claimed: set[Path]) -> FileAction:
    action = FileAction("rename", source, target)
    if target == source:
        action.status = "unchanged"
        claimed.add(target)
        return action

    conflict = target in claimed or (target.exists() and not _same_file(source, target))
    if conflict:
        target = _dedupe_movie_target(source, target, claimed)
        action.target = target

    action.status = "planned"
    claimed.add(target)
    return action


def _dedupe_movie_target(source: Path, target: Path, claimed: set[Path]) -> Path:
    """Return ``target`` with ``-2``, ``-3``, ... appended after the year.

    Used when ``target`` is already taken by another file on disk, or by another
    file planned for rename in this same run -- e.g. two differently-named copies
    of the same movie. ``Title_(YYYY).ext`` becomes ``Title_(YYYY)-2.ext``.
    """
    counter = 2
    while True:
        candidate = target.with_name(f"{target.stem}-{counter}{target.suffix}")
        if candidate not in claimed and (
            not candidate.exists() or _same_file(source, candidate)
        ):
            return candidate
        counter += 1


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
# series rename pipeline (Layer 1 offline structure -> Layer 2 TMDB name)
# --------------------------------------------------------------------------


@dataclass
class _SeriesPlan:
    folder: Path  # current on-disk series folder
    analysis: series_naming.SeriesFolderAnalysis
    clean_base: str
    method: str  # "offline" | "tmdb"
    match: series_matching.ScoredMatch | None
    existing: dict | None
    reused: bool  # rebuilt from a stored verified record, no fresh lookup
    folder_action: FileAction
    season_actions: list[tuple[FileAction, int]]
    move_actions: list[tuple[FileAction, series_naming.EpisodeFile]]
    special_actions: list[tuple[FileAction, series_naming.SpecialFile]]
    # (action, season, current filename, target filename)
    episode_actions: list[tuple[FileAction, int, str, str]]

    def all_actions(self) -> list[FileAction]:
        out = [self.folder_action]
        out.extend(action for action, _ in self.season_actions)
        out.extend(action for action, _ in self.move_actions)
        out.extend(action for action, _ in self.special_actions)
        out.extend(action for action, *_ in self.episode_actions)
        return out


def rename_series_library(
    folder: str | Path | None = None,
    *,
    library_kind: str = "shows",
    dry_run: bool = False,
    refresh: bool = False,
    offline: bool = False,
    fix_structure: bool = False,
    confirm: Callable[[list[FileAction]], bool] | None = None,
) -> SeriesRenameOutcome:
    """Rename series folders: Layer 1 (offline structure) then Layer 2 (TMDB name).

    Episode ``SxxExx`` numbers come only from the filename -- TMDB supplies the
    canonical *series name* and stored metadata, never episode numbering. Two
    phases: plan (disk untouched) -> ``confirm([planned])`` -> apply. ``dry_run``
    plans without touching disk or the store. ``offline`` skips the network and
    bases every name on the folder.
    """
    if library_kind not in {"shows", "anime"}:
        raise ValueError(f"Unknown episodic library: {library_kind}")
    root = get_media_path(library_kind, str(folder) if folder else None)
    _require_dir(root)

    client = None if offline else tmdb.TmdbClient.from_config()
    api_key = (
        ApiKeyInfo(ApiKeyStatus.MISSING, "none", "")
        if offline
        else tmdb.check_api_key()
    )
    max_year = models.max_movie_year()
    searched = False

    plans: list[_SeriesPlan] = []
    for series_folder in sorted(p for p in root.iterdir() if p.is_dir()):
        analysis = series_naming.analyze(series_folder)
        existing = storage.get_series_by_path(series_folder)

        match: series_matching.ScoredMatch | None = None
        reused = False
        if (
            existing
            and (existing.get("match") or {}).get("verified")
            and not refresh
            and existing.get("title")
        ):
            base = existing["title"]
            method = "tmdb"
            reused = True
        elif client is not None:
            cands = series_candidates.build_series_candidates(analysis)
            if cands:
                try:
                    searched = True
                    match = series_matching.evaluate_series(
                        cands, client.search_tv, max_year=max_year
                    )
                except tmdb.TmdbError:
                    match = None
            if match is not None:
                base = match.title
                method = "tmdb"
            else:
                base = series_naming.clean_offline_name(analysis)
                method = "offline"
        else:
            base = series_naming.clean_offline_name(analysis)
            method = "offline"

        special_numbers = _confirmed_special_numbers(
            analysis, match, existing, client
        )
        clean_base = models.clean_name_part(base)
        (
            folder_action,
            season_actions,
            move_actions,
            special_actions,
            episode_actions,
        ) = _plan_series(
            analysis, clean_base, special_numbers=special_numbers, fix_structure=fix_structure
        )
        plans.append(
            _SeriesPlan(
                folder=series_folder,
                analysis=analysis,
                clean_base=clean_base,
                method=method,
                match=match,
                existing=existing,
                reused=reused,
                folder_action=folder_action,
                season_actions=season_actions,
                move_actions=move_actions,
                special_actions=special_actions,
                episode_actions=episode_actions,
            )
        )

    all_actions = [action for plan in plans for action in plan.all_actions()]

    if dry_run:
        return SeriesRenameOutcome(all_actions, used_tmdb=searched, api_key=api_key)

    planned = [action for action in all_actions if action.status == "planned"]
    if confirm is not None and planned and confirm(planned) is False:
        for action in planned:
            action.status = "cancelled"
        return SeriesRenameOutcome(all_actions, used_tmdb=searched, api_key=api_key)

    for plan in plans:
        final_folder = _apply_series(plan)
        _persist_series(
            final_folder,
            plan.analysis,
            plan.clean_base,
            plan.method,
            plan.match,
            plan.existing,
            reused=plan.reused,
            client=client,
            library_kind=library_kind,
        )

    return SeriesRenameOutcome(all_actions, used_tmdb=searched, api_key=api_key)


def _confirmed_special_numbers(
    analysis: series_naming.SeriesFolderAnalysis,
    match: series_matching.ScoredMatch | None,
    existing: dict | None,
    client: "tmdb.TmdbClient | None",
) -> dict[Path, int]:
    """Map locally labelled OVAs to TMDB-confirmed season-0 episode numbers."""
    if not analysis.special_files or client is None:
        return {}
    existing_match = (existing or {}).get("match") or {}
    if match is not None and match.verified:
        tmdb_id = match.tmdb_id
    elif existing_match.get("verified"):
        tmdb_id = (existing or {}).get("tmdb_id")
    else:
        return {}
    if not tmdb_id:
        return {}
    try:
        season_zero = client.tv_season(tmdb_id, 0)
    except tmdb.TmdbError:
        return {}
    return {
        special.path: number
        for special in analysis.special_files
        if (number := series_naming.matching_special_number(special, season_zero)) is not None
    }


def _plan_series(
    analysis: series_naming.SeriesFolderAnalysis,
    clean_base: str,
    *,
    special_numbers: dict[Path, int],
    fix_structure: bool,
) -> tuple[
    FileAction,
    list[tuple[FileAction, int]],
    list[tuple[FileAction, series_naming.EpisodeFile]],
    list[tuple[FileAction, series_naming.SpecialFile]],
    list[tuple[FileAction, int, str, str]],
]:
    """Plan every action for one series folder. No disk writes.

    Targets are shown against the *future* parent path, but ``action.source``
    stays the real current path.
    """
    folder = analysis.folder
    target_folder = folder.with_name(clean_base)
    if target_folder == folder:
        folder_action = FileAction("rename", folder, folder, "unchanged")
        future = folder
    elif target_folder.exists() and not _same_file(folder, target_folder):
        folder_action = FileAction(
            "rename", folder, target_folder, "skipped", "target exists"
        )
        future = folder
    else:
        folder_action = FileAction("rename", folder, target_folder, "planned")
        future = target_folder

    season_actions: list[tuple[FileAction, int]] = []
    season_targets: dict[int, Path] = {}
    for season, season_folder in sorted(analysis.season_folders.items()):
        canonical = f"Season_{season:02d}"
        display_target = future / canonical
        if season_folder.name == canonical:
            action = FileAction("rename", season_folder, display_target, "unchanged")
            season_targets[season] = future / canonical
        elif display_target.exists() and not _same_file(season_folder, display_target):
            action = FileAction(
                "rename", season_folder, display_target, "skipped", "target exists"
            )
            season_targets[season] = future / season_folder.name
        else:
            action = FileAction("rename", season_folder, display_target, "planned")
            season_targets[season] = future / canonical
        season_actions.append((action, season))

    move_actions: list[tuple[FileAction, series_naming.EpisodeFile]] = []
    moved_seasons: set[int] = set()
    if fix_structure:
        for episode in analysis.root_episode_files:
            season_dir = future / f"Season_{episode.season:02d}"
            action = FileAction(
                "move", episode.path, season_dir / episode.path.name, "planned"
            )
            move_actions.append((action, episode))
            moved_seasons.add(episode.season)
            season_targets.setdefault(episode.season, season_dir)

    special_actions: list[tuple[FileAction, series_naming.SpecialFile]] = []
    claimed_special_targets: set[Path] = set()
    for special in analysis.special_files:
        number = special_numbers.get(special.path)
        if number is None:
            continue
        target = future / "Specials" / f"{clean_base}_S00E{number:02d}{special.path.suffix}"
        if target in claimed_special_targets or (
            target.exists() and not _same_file(special.path, target)
        ):
            action = FileAction("move", special.path, target, "skipped", "target exists")
        else:
            action = FileAction("move", special.path, target, "planned")
            claimed_special_targets.add(target)
        special_actions.append((action, special))

    episode_actions: list[tuple[FileAction, int, str, str]] = []
    for season, episodes in sorted(analysis.season_episode_files.items()):
        season_dir = season_targets.get(season, future / f"Season_{season:02d}")
        for episode in episodes:
            target_name = series_naming.episode_target_name(
                clean_base, episode, episode.path.suffix
            )
            display_target = season_dir / target_name
            if episode.path.name == target_name:
                action = FileAction("rename", episode.path, display_target, "unchanged")
            elif display_target.exists() and not _same_file(
                episode.path, display_target
            ):
                action = FileAction(
                    "rename", episode.path, display_target, "skipped", "target exists"
                )
            else:
                action = FileAction("rename", episode.path, display_target, "planned")
            episode_actions.append((action, season, episode.path.name, target_name))

    for action, episode in move_actions:
        target_name = series_naming.episode_target_name(
            clean_base, episode, episode.path.suffix
        )
        if episode.path.name == target_name:
            continue
        season_dir = season_targets.get(
            episode.season, future / f"Season_{episode.season:02d}"
        )
        rename_action = FileAction(
            "rename",
            season_dir / episode.path.name,
            season_dir / target_name,
            "planned",
        )
        episode_actions.append(
            (rename_action, episode.season, episode.path.name, target_name)
        )

    return folder_action, season_actions, move_actions, special_actions, episode_actions


def _apply_series(plan: _SeriesPlan) -> Path:
    """Apply one planned series, recomputing child paths after each parent rename.

    Order: series folder -> season folders -> fix_structure moves -> episodes.
    Returns the final series-folder path.
    """
    folder = plan.folder
    folder_action = plan.folder_action
    if folder_action.status == "planned":
        assert folder_action.target is not None
        folder.rename(folder_action.target)
        folder_action.status = "done"
        current = folder_action.target
    else:
        current = folder

    season_dirs: dict[int, Path] = {}
    for action, season in plan.season_actions:
        canonical = current / f"Season_{season:02d}"
        source = current / action.source.name
        if action.status == "planned":
            if canonical.exists() and not _same_file(source, canonical):
                action.status = "skipped"
                action.reason = "target exists"
                season_dirs[season] = source
            else:
                source.rename(canonical)
                action.status = "done"
                season_dirs[season] = canonical
        elif action.status == "unchanged":
            season_dirs[season] = canonical
        else:  # skipped
            season_dirs[season] = source

    for action, episode in plan.move_actions:
        if action.status != "planned":
            continue
        season_dir = season_dirs.get(
            episode.season, current / f"Season_{episode.season:02d}"
        )
        season_dir.mkdir(parents=True, exist_ok=True)
        source = current / episode.path.name
        destination = season_dir / episode.path.name
        if destination.exists() and not _same_file(source, destination):
            action.status = "skipped"
            action.reason = "target exists"
            continue
        source.rename(destination)
        action.status = "done"
        season_dirs.setdefault(episode.season, season_dir)

    for action, special in plan.special_actions:
        if action.status != "planned":
            continue
        source_dir = season_dirs.get(special.season, current / f"Season_{special.season:02d}")
        source = source_dir / special.path.name
        assert action.target is not None
        destination = current / "Specials" / action.target.name
        if not source.exists():
            action.status = "skipped"
            action.reason = "source missing"
            continue
        if destination.exists() and not _same_file(source, destination):
            action.status = "skipped"
            action.reason = "target exists"
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        source.rename(destination)
        action.status = "done"

    for action, season, current_name, target_name in plan.episode_actions:
        if action.status != "planned":
            continue
        season_dir = season_dirs.get(season, current / f"Season_{season:02d}")
        source = season_dir / current_name
        destination = season_dir / target_name
        if not source.exists():
            action.status = "skipped"
            action.reason = "source missing"
            continue
        if destination.exists() and not _same_file(source, destination):
            action.status = "skipped"
            action.reason = "target exists"
            continue
        source.rename(destination)
        action.status = "done"

    return current


def _persist_series(
    final_folder: Path,
    analysis: series_naming.SeriesFolderAnalysis,
    clean_base: str,
    method: str,
    match: series_matching.ScoredMatch | None,
    existing: dict | None,
    *,
    reused: bool,
    client: "tmdb.TmdbClient | None",
    library_kind: str = "shows",
) -> None:
    now = _now()
    original_name = analysis.folder.name
    seasons_on_disk = sorted(analysis.season_episode_files)
    episode_count = sum(
        len(episodes) for episodes in analysis.season_episode_files.values()
    ) + len(analysis.root_episode_files)

    record: dict = {}
    verified = False
    if reused and existing and existing.get("match"):
        match_block = dict(existing["match"])
        verified = bool(match_block.get("verified"))
        title = existing.get("title") or _spaced_name(clean_base)
        year = existing.get("year") or analysis.year_hint
    elif match is not None:
        verified = bool(match.verified)
        if match.tmdb_id and client is not None and verified:
            try:
                record.update(tmdb.parse_tv_details(client.tv_details(match.tmdb_id)))
            except tmdb.TmdbError:
                record = {}
            else:
                # A season the show does not have on TMDB (common for anime /
                # mismatched numbering) must not wipe the details we just got.
                seasons: list[dict] = []
                for season in seasons_on_disk:
                    try:
                        seasons.append(
                            tmdb.parse_tv_season(
                                client.tv_season(match.tmdb_id, season)
                            )
                        )
                    except tmdb.TmdbError:
                        continue
                record["seasons"] = seasons
        title = match.title or _spaced_name(clean_base)
        year = record.get("year") or match.year or analysis.year_hint
        match_block = {
            "query": match.candidate.title,
            "year_query": match.candidate.year,
            "score": round(match.score, 3),
            "method": method,
            "verified": verified,
        }
    else:
        title = _spaced_name(clean_base)
        year = analysis.year_hint
        match_block = {
            "query": _spaced_name(clean_base),
            "year_query": analysis.year_hint,
            "score": None,
            "method": method,
            "verified": False,
        }

    record.update(
        {
            "path": str(final_folder),
            "current_name": final_folder.name,
            "renamed_from": original_name,
            "source_name": (existing or {}).get("source_name") or original_name,
            "title": title,
            "year": year,
            "library_kind": library_kind,
            "match": match_block,
            "local": {
                "seasons_on_disk": seasons_on_disk,
                "episode_files": episode_count,
            },
            "updated_at": now,
        }
    )

    if existing:
        record.setdefault("id", existing.get("id"))
        record.setdefault("created_at", existing.get("created_at", now))
        if existing.get("path") and existing["path"] != str(final_folder):
            storage.remove_series(existing["path"])
    else:
        record.setdefault("id", str(uuid4()))
        record.setdefault("created_at", now)

    storage.upsert_series(record)


def enrich_series(
    folder: str | Path | None = None, *, refresh: bool = False
) -> list[FileAction]:
    """Fill in TMDB metadata for stored series that lack a verified match.

    With ``refresh`` a series that already has a ``tmdb_id`` is re-fetched too.
    Series are skipped (with a reason) when no API key is configured.
    """
    client = tmdb.TmdbClient.from_config()
    max_year = models.max_movie_year()
    scope = None
    if folder is not None:
        scope = str(get_media_path("shows", str(folder)))

    actions: list[FileAction] = []
    for series in storage.load_series_data()["series"]:
        path = (
            series.get("path")
            or series.get("current_name")
            or series.get("title")
            or "?"
        )
        if scope is not None and not str(path).startswith(scope):
            continue

        verified = (series.get("match") or {}).get("verified")
        wants_refresh = refresh and series.get("tmdb_id")
        if verified and not wants_refresh:
            continue

        source = Path(path)
        if client is None:
            actions.append(
                FileAction("update", source, None, "skipped", "needs TMDB (no API key)")
            )
            continue

        cands: list[Candidate] = []
        seasons_on_disk = list((series.get("local") or {}).get("seasons_on_disk") or [])
        if source.is_dir():
            analysis = series_naming.analyze(source)
            cands.extend(series_candidates.build_series_candidates(analysis))
            if analysis.season_episode_files:
                seasons_on_disk = sorted(analysis.season_episode_files)
        if series.get("title"):
            cands.insert(
                0,
                Candidate(
                    title=series["title"],
                    year=series.get("year"),
                    rank=0,
                    origin="stored",
                ),
            )

        try:
            match = series_matching.evaluate_series(
                cands, client.search_tv, max_year=max_year
            )
        except tmdb.TmdbError as error:
            actions.append(FileAction("update", source, None, "skipped", str(error)))
            continue

        if match is None or not match.tmdb_id:
            actions.append(
                FileAction("update", source, None, "skipped", "no confident match")
            )
            continue

        try:
            details = tmdb.parse_tv_details(client.tv_details(match.tmdb_id))
        except tmdb.TmdbError as error:
            actions.append(FileAction("update", source, None, "skipped", str(error)))
            continue
        seasons: list[dict] = []
        for season in seasons_on_disk:
            try:
                seasons.append(
                    tmdb.parse_tv_season(client.tv_season(match.tmdb_id, season))
                )
            except tmdb.TmdbError:
                continue

        record = {**series, **details}
        record["path"] = str(path)
        record["title"] = match.title or series.get("title") or details.get("name")
        record["year"] = series.get("year") or details.get("year")
        record["seasons"] = seasons
        record["match"] = {
            "query": match.candidate.title,
            "year_query": match.candidate.year,
            "score": round(match.score, 3),
            "method": "tmdb",
            "verified": True,
        }
        record["updated_at"] = _now()
        storage.upsert_series(record)
        actions.append(FileAction("update", source, source, "done"))

    return actions


def _spaced_name(clean_base: str) -> str:
    """Turn a filesystem base name back into a spaced title guess."""
    return " ".join(part for part in clean_base.replace("_", " ").split() if part)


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
