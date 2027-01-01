from __future__ import annotations

import json
import sys
import textwrap
from collections import Counter
from pathlib import Path

import typer

from zelforge.core import config

from . import service
from . import storage
from . import tmdb


cli = typer.Typer(help="Media commands.")
movies_app = typer.Typer(help="Movie library commands.")
series_app = typer.Typer(help="Legacy series library commands (use shows or anime).")
shows_app = typer.Typer(help="Show library commands.")
anime_app = typer.Typer(help="Anime library commands.")
intake_app = typer.Typer(help="Plan-first unsorted media intake.")
intake_plan_app = typer.Typer(help="Create or edit intake plans.")
paths_app = typer.Typer(help="Media path commands.")
cli.add_typer(movies_app, name="movies")
cli.add_typer(series_app, name="series")
cli.add_typer(shows_app, name="shows")
cli.add_typer(anime_app, name="anime")
cli.add_typer(intake_app, name="intake")
intake_app.add_typer(intake_plan_app, name="plan")
cli.add_typer(paths_app, name="paths")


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

_KEY_LABELS = {
    "valid": "Valid",
    "invalid": "Invalid",
    "missing": "Missing",
    "unreachable": "Unreachable",
}
_KEY_SOURCES = {"env": "env TMDB_API_KEY", "config": "config", "none": "—"}


@cli.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    """Manage media libraries. Bare command shows status (TUI later)."""
    if ctx.invoked_subcommand is None:
        _print_status()
        # TODO: open the media TUI here once it exists, like the other modules.


@cli.command()
def status() -> None:
    """Show media state, the movie store, the TMDB key, and path config."""
    _print_status()


@cli.command()
def init(
    media_dir: str | None = typer.Argument(None, help="Media root. Default ~/Media."),
    api_key: str | None = typer.Option(None, "--api-key", help="TMDB v3 API key."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Accept defaults, no prompts."),
) -> None:
    """Create media folders, save path config, and set the TMDB API key."""
    root = Path(media_dir).expanduser() if media_dir else service.get_media_root()
    typer.echo(f"Media root: {root}")
    typer.echo("Path keys to write:")
    for key in _PATH_KEYS:
        typer.echo(f"  {key}")

    if not yes and not typer.confirm(
        "Create these folders and save these paths?", default=True
    ):
        typer.echo("Init cancelled.")
        raise typer.Exit()

    try:
        service.init_media(media_dir)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    _init_api_key(api_key, yes=yes)
    typer.echo("")
    _print_status()


def _init_api_key(api_key: str | None, *, yes: bool) -> None:
    if api_key:
        try:
            info = service.set_api_key(api_key)
        except ValueError as error:
            typer.echo(f"TMDB API key: rejected ({error})")
            return
        typer.echo(f"TMDB API key: {_KEY_LABELS[info.status.value]}")
        return

    key, source = tmdb.resolve_api_key()
    if key:
        info = tmdb.check_api_key(key, source=source)
        typer.echo(f"TMDB API key: {_KEY_LABELS[info.status.value]}")
        return

    if not yes and sys.stdin.isatty():
        for _ in range(3):
            entered = typer.prompt(
                "TMDB v3 API key (blank to skip)", default="", show_default=False
            )
            if not entered.strip():
                break
            try:
                info = service.set_api_key(entered.strip())
            except ValueError as error:
                typer.echo(f"  rejected: {error}")
                continue
            typer.echo(f"TMDB API key: {_KEY_LABELS[info.status.value]}")
            return

    typer.echo("TMDB API key: not set — offline renaming only.")


@cli.command()
def info() -> None:
    """Show media diagnostics."""
    typer.echo("ZelForge Media")
    typer.echo(f"state           {storage.get_media_state_dir()}")
    typer.echo(f"movies.json     {storage.get_movies_path()}")
    for key, path in service.get_media_paths().items():
        typer.echo(f"{key:<16} {path}")


@cli.command()
def scan(
    folder: str | None = typer.Argument(None, help="Folder to scan."),
    json_output: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """Recursively list video files."""
    root = Path(folder).expanduser() if folder else service.get_media_path("video")
    videos = service.scan_videos(root)
    if json_output:
        typer.echo(json.dumps(videos, indent=2))
        return

    if not videos:
        typer.echo("no video files found")
        return

    for video in videos:
        typer.echo(video["path"])


@cli.command()
def move(
    source: str,
    destination: str,
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview changes."),
) -> None:
    """Move videos from source to destination, flattening recursively."""
    try:
        actions = service.move_videos(source, destination, dry_run=dry_run)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    _echo_actions(actions, dry_run=dry_run)


@intake_app.command("prune")
def prune_intake_cmd(
    path: str | None = typer.Option(
        None, "--path", "-p", help="Input folder override; must stay inside media.input."
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Preview only. This is the default unless --yes is given."
    ),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Actually delete. Without it the command only previews."
    ),
    include_libraries: bool = typer.Option(
        False,
        "--include-libraries",
        help="Also remove empty nested folders under Movies/Shows/Anime (never deletes files).",
    ),
) -> None:
    """Delete non-video clutter from media.input and remove emptied folders.

    Defaults to a dry-run preview; pass --yes to actually delete (--dry-run
    always wins if both are given). Video files and any README are never
    removed, and only the configured media.input tree (or a folder inside
    it) is ever touched -- a --path outside it is refused.
    --include-libraries additionally removes empty nested folders under the
    Movies/Shows/Anime library roots; files there are never touched.
    """
    effective_dry_run = dry_run or not yes
    try:
        actions = service.prune_input(path, dry_run=effective_dry_run)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    typer.echo("media.input")
    _echo_prune_actions(actions, dry_run=effective_dry_run)

    if include_libraries:
        library_actions = service.prune_library_empty_dirs(dry_run=effective_dry_run)
        for kind, kind_actions in library_actions.items():
            typer.echo(f"{kind}")
            _echo_prune_actions(kind_actions, dry_run=effective_dry_run)


@intake_plan_app.callback(invoke_without_command=True)
def plan_intake_cmd(
    ctx: typer.Context,
    path: str | None = typer.Option(None, "--path", "-p", help="Unsorted input root."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Generate a plan preview; the requested --out file is its only write."),
    out: str | None = typer.Option(None, "--out", "-o", help="Write the durable plan JSON."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Replace an existing plan output file."),
) -> None:
    """Inspect input and save a selected, verified-only move plan."""
    if ctx.invoked_subcommand is not None:
        return
    if out is None:
        raise typer.BadParameter("--out is required when creating a plan")
    try:
        plan = service.plan_intake(path)
        target = service.save_intake_plan(plan, out, overwrite=overwrite)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    verified = sum(item["validation_state"] == "verified" for item in plan["items"])
    review = len(plan["items"]) - verified
    suffix = " (dry-run)" if dry_run else ""
    typer.echo(f"saved {len(plan['items'])} intake item(s) to {target}{suffix}")
    typer.echo(f"verified: {verified}  needs review: {review}")


@intake_plan_app.command("skip")
def skip_intake_plan(plan: str, selectors: list[str] = typer.Argument(..., help="Item index or source substring.")) -> None:
    """Deselect one or more planned items without changing media files."""
    try:
        changed = service.skip_intake_plan_items(plan, selectors)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    typer.echo(f"deselected {len(changed)} item(s)")


@intake_app.command("flag")
def flag_intake_plan(plan: str, selectors: list[str] = typer.Argument(..., help="Item index or source substring.")) -> None:
    """Deliberately move flagged items into media.needs_review (not automatic)."""
    try:
        changed = service.flag_intake_plan_items(plan, selectors)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    for item in changed:
        typer.echo(f"flagged: {item['source']}")
    typer.echo(f"moved {len(changed)} item(s) to needs_review")


@intake_app.command("apply")
def apply_intake_plan(plan: str, dry_run: bool = typer.Option(False, "--dry-run", help="Revalidate without moving files.")) -> None:
    """Revalidate and apply the selected, verified items in a saved plan."""
    try:
        actions = service.apply_intake_plan(plan, dry_run=dry_run)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    for action in actions:
        reason = f" ({action['reason']})" if action.get("reason") else ""
        typer.echo(f"{action['status']}: {action['source']}{reason}")


@paths_app.callback(invoke_without_command=True)
def paths_root(ctx: typer.Context) -> None:
    """List media paths."""
    if ctx.invoked_subcommand is None:
        _list_paths()


@paths_app.command("list")
def list_paths() -> None:
    """List media paths."""
    _list_paths()


@paths_app.command("get")
def get_path(key: str) -> None:
    """Show one media path."""
    normalized = _media_path_key(key)
    value = config.get_path(normalized)
    if value is None:
        value = str(service.get_media_path(normalized))

    typer.echo(value)


@paths_app.command("set")
def set_path(key: str, value: str) -> None:
    """Set one media path."""
    normalized = _media_path_key(key)
    try:
        config.set_path(normalized, value)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    typer.echo(f"set {normalized} = {Path(value).expanduser()}")


def _list_paths() -> None:
    for key, path in service.get_media_paths().items():
        typer.echo(f"{key:<16} {path}")


def _media_path_key(key: str) -> str:
    return key if key.startswith("media.") else f"media.{key}"


@movies_app.command("scan")
def scan_movies(
    folder: str | None = typer.Option(None, "--path", "-p", help="Movie folder."),
    json_output: bool = typer.Option(False, "--json", help="Print JSON."),
) -> None:
    """List movie video files."""
    root = service.get_media_path("movies", folder)
    videos = service.scan_videos(root)
    if json_output:
        typer.echo(json.dumps(videos, indent=2))
        return

    if not videos:
        typer.echo("no movie files found")
        return

    for video in videos:
        typer.echo(video["path"])


@movies_app.command("rename")
def rename_movies_cmd(
    path: str | None = typer.Option(None, "--path", "-p", help="Movie folder."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview only; touch nothing."),
    refresh: bool = typer.Option(False, "--refresh", help="Re-query TMDB for known files."),
    offline: bool = typer.Option(False, "--offline", help="Layer 1 only; no network."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Apply without confirming."),
) -> None:
    """Rename movie files: Layer 1 offline, then TMDB-verified Layer 2."""
    auto = yes or dry_run or not sys.stdin.isatty()
    confirm = None if auto else _rename_confirm

    try:
        outcome = service.rename_movies(
            path, dry_run=dry_run, refresh=refresh, offline=offline, confirm=confirm
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    if outcome.api_key.status is tmdb.ApiKeyStatus.MISSING and not offline:
        typer.echo(
            "TMDB API key: missing — offline only. "
            "Set one with 'zelmedia init' or TMDB_API_KEY."
        )

    _echo_change_summary(
        outcome.actions, dry_run=dry_run, empty_message="no movie files found"
    )


def _rename_confirm(actions: list[service.FileAction]) -> bool:
    for action in actions:
        target = action.target.name if action.target else "?"
        typer.echo(f"  {action.source.name} -> {target}")
    return typer.confirm(f"Rename {len(actions)} file(s)?", default=False)


@movies_app.command("list")
def list_movies() -> None:
    """List stored movie metadata."""
    movies = storage.load_movies_data()["movies"]
    if not movies:
        typer.echo("no movies stored")
        return

    for movie in movies:
        year = movie.get("year") or "????"
        typer.echo(f"{movie.get('title', '-'):<40} {year}  {movie.get('path', '-')}")


@movies_app.command("show")
def show_movie(
    ref: str,
    json_output: bool = typer.Option(False, "--json", help="Print the raw record."),
) -> None:
    """Show one stored movie. REF = title substring, tmdb_id, or path."""
    try:
        record = service.find_movie(ref)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    if record is None:
        raise typer.BadParameter(f"no stored movie matches {ref!r}")

    if json_output:
        typer.echo(json.dumps(record, indent=2))
        return

    _print_movie(record)


@movies_app.command("enrich")
def enrich_cmd(
    path: str | None = typer.Option(None, "--path", "-p", help="Movie folder."),
    refresh: bool = typer.Option(False, "--refresh", help="Re-fetch verified records too."),
) -> None:
    """Fill in TMDB metadata for offline / unverified movie records."""
    actions = service.enrich_movie(path, refresh=refresh)
    _echo_actions(actions)


@movies_app.command("notes")
def generate_notes(
    output: str = typer.Option(..., "--out", "-o", help="Output notes directory."),
) -> None:
    """Generate Markdown notes from stored movie metadata."""
    actions = service.generate_movie_notes(output)
    _echo_actions(actions)


@movies_app.command("links")
def links(
    output: str | None = typer.Option(None, "--out", "-o", help="Write links to a file."),
) -> None:
    """Print YTS links for stored movies."""
    _echo_links(service.movie_links(), output)


@movies_app.command("rec-links")
def rec_links(
    output: str | None = typer.Option(None, "--out", "-o", help="Write links to a file."),
) -> None:
    """Print YTS links for recommended movies not already stored."""
    _echo_links(service.movie_links(recommended=True), output)


@series_app.command("rename")
@shows_app.command("rename")
def rename_series(
    folder: str | None = typer.Option(None, "--path", "-p", help="Shows folder."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview only; touch nothing."),
    refresh: bool = typer.Option(False, "--refresh", help="Re-query TMDB for known series."),
    offline: bool = typer.Option(False, "--offline", help="Layer 1 only; no network."),
    fix_structure: bool = typer.Option(
        False,
        "--fix-structure",
        help="Move root-level episodes into Season_XX folders.",
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Apply without confirming."),
) -> None:
    """Rename series: Layer 1 folder structure, then TMDB-verified series name."""
    auto = yes or dry_run or not sys.stdin.isatty()
    confirm = None if auto else _rename_confirm

    try:
        outcome = service.rename_series_library(
            folder,
            dry_run=dry_run,
            refresh=refresh,
            offline=offline,
            fix_structure=fix_structure,
            confirm=confirm,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    if outcome.api_key.status is tmdb.ApiKeyStatus.MISSING and not offline:
        typer.echo(
            "TMDB API key: missing — offline only. "
            "Set one with 'zelmedia init' or TMDB_API_KEY."
        )

    _echo_change_summary(
        outcome.actions, dry_run=dry_run, empty_message="no series folders found"
    )


@anime_app.command("rename")
def rename_anime(
    folder: str | None = typer.Option(None, "--path", "-p", help="Anime folder."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview only; touch nothing."),
    refresh: bool = typer.Option(False, "--refresh", help="Re-query TMDB for known series."),
    offline: bool = typer.Option(False, "--offline", help="Layer 1 only; no network."),
    fix_structure: bool = typer.Option(False, "--fix-structure", help="Move root-level episodes into Season_XX folders."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Apply without confirming."),
) -> None:
    """Rename the dedicated Anime library using episodic layout rules."""
    auto = yes or dry_run or not sys.stdin.isatty()
    confirm = None if auto else _rename_confirm
    try:
        outcome = service.rename_series_library(
            folder, library_kind="anime", dry_run=dry_run, refresh=refresh,
            offline=offline, fix_structure=fix_structure, confirm=confirm,
        )
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error
    _echo_change_summary(outcome.actions, dry_run=dry_run, empty_message="no anime folders found")


@series_app.command("list")
def list_series() -> None:
    """List stored series metadata."""
    records = storage.load_series_data()["series"]
    if not records:
        typer.echo("no series stored")
        return

    for series in records:
        year = series.get("year") or "????"
        typer.echo(
            f"{series.get('title', '-'):<40} {year}  {series.get('path', '-')}"
        )


@series_app.command("show")
def show_series(
    ref: str,
    json_output: bool = typer.Option(False, "--json", help="Print the raw record."),
) -> None:
    """Show one stored series. REF = title substring, tmdb_id, or path."""
    try:
        record = service.find_series(ref)
    except ValueError as error:
        raise typer.BadParameter(str(error)) from error

    if record is None:
        raise typer.BadParameter(f"no stored series matches {ref!r}")

    if json_output:
        typer.echo(json.dumps(record, indent=2))
        return

    _print_series(record)


@series_app.command("enrich")
def enrich_series_cmd(
    path: str | None = typer.Option(None, "--path", "-p", help="Shows folder."),
    refresh: bool = typer.Option(False, "--refresh", help="Re-fetch verified records too."),
) -> None:
    """Fill in TMDB metadata for offline / unverified series records."""
    actions = service.enrich_series(path, refresh=refresh)
    _echo_actions(actions)


# --------------------------------------------------------------------------
# output helpers
# --------------------------------------------------------------------------


def _print_status() -> None:
    data = service.media_status()
    info = data["api_key"]

    typer.echo("zelmedia")
    typer.echo(f"  state         {data['state_dir']}")
    typer.echo(
        f"  movies.json   {data['movies_path']}   ({data['movie_count']} movies)"
    )
    typer.echo(
        f"  series.json   {data['series_path']}   ({data['series_count']} series)"
    )

    label = _KEY_LABELS.get(info.status.value, info.status.value)
    source = _KEY_SOURCES.get(info.source, info.source)
    masked = f"  {info.masked}" if info.masked else ""
    typer.echo(f"  TMDB API key  {label:<11} ({source}){masked}")

    typer.echo("  paths")
    for entry in data["paths"]:
        typer.echo(
            f"    {entry['key']:<15} {entry['value']:<32} {entry['source']}"
        )


def _print_movie(record: dict) -> None:
    year = record.get("year") or "????"
    typer.echo(f"{record.get('title', 'Untitled')} ({year})")

    ids = []
    if record.get("tmdb_id"):
        ids.append(f"tmdb:{record['tmdb_id']}")
    if record.get("imdb_id"):
        ids.append(f"imdb:{record['imdb_id']}")
    if ids:
        typer.echo("  " + "  ".join(ids))

    if record.get("runtime"):
        typer.echo(f"  runtime    {record['runtime']} min")
    if record.get("genres"):
        typer.echo(f"  genres     {', '.join(record['genres'])}")
    if record.get("directors"):
        typer.echo(f"  directors  {', '.join(record['directors'])}")

    cast = [member.get("name") for member in record.get("cast", []) if member.get("name")]
    if cast:
        typer.echo(f"  cast       {', '.join(cast[:5])}")

    overview = record.get("overview") or ""
    if overview:
        typer.echo("  overview")
        for line in textwrap.wrap(overview, width=76):
            typer.echo(f"    {line}")

    similar = record.get("similar") or []
    if similar:
        typer.echo(f"  similar    {len(similar)} titles")

    typer.echo(f"  path       {record.get('path', '-')}")

    match = record.get("match") or {}
    if match:
        typer.echo(
            f"  match      method={match.get('method', '-')} "
            f"verified={match.get('verified')} score={match.get('score')}"
        )


_RENAME_SUMMARY_ORDER = ("done", "planned", "unchanged", "skipped", "cancelled")
_RENAME_SUMMARY_LABELS = {
    "done": "Renamed",
    "planned": "To rename",
    "unchanged": "Unchanged",
    "skipped": "Skipped",
    "cancelled": "Cancelled",
}
_CHANGE_VERBS = {
    "move": ("would move", "moved"),
    "rename": ("would rename", "renamed"),
}


def _echo_change_summary(
    actions: list[service.FileAction],
    *,
    dry_run: bool,
    empty_message: str = "no changes",
) -> None:
    """Print only the entries that change, then a one-line count summary.

    Shared by ``movies rename`` and ``series rename``.
    """
    if not actions:
        typer.echo(empty_message)
        return

    for action in actions:
        if action.status in ("planned", "done") and action.target is not None:
            verb = _CHANGE_VERBS.get(action.action, _CHANGE_VERBS["rename"])[
                0 if dry_run else 1
            ]
            typer.echo(f"{verb}: {action.source.name} -> {action.target.name}")
    for action in actions:
        if action.status in ("skipped", "cancelled"):
            reason = f" ({action.reason})" if action.reason else ""
            typer.echo(f"{action.status}: {action.source.name}{reason}")

    counts = Counter(action.status for action in actions)
    summary = "   ".join(
        f"{_RENAME_SUMMARY_LABELS[status]}: {counts[status]}"
        for status in _RENAME_SUMMARY_ORDER
        if counts.get(status)
    )
    typer.echo("")
    typer.echo(summary or "nothing to do")


def _print_series(record: dict) -> None:
    year = record.get("year") or "????"
    typer.echo(f"{record.get('title', 'Untitled')} ({year})")

    ids = []
    if record.get("tmdb_id"):
        ids.append(f"tmdb:{record['tmdb_id']}")
    if record.get("imdb_id"):
        ids.append(f"imdb:{record['imdb_id']}")
    if record.get("tvdb_id"):
        ids.append(f"tvdb:{record['tvdb_id']}")
    if ids:
        typer.echo("  " + "  ".join(ids))

    if record.get("status"):
        typer.echo(f"  status     {record['status']}")
    if record.get("networks"):
        typer.echo(f"  networks   {', '.join(record['networks'])}")
    if record.get("creators"):
        typer.echo(f"  creators   {', '.join(record['creators'])}")
    if record.get("genres"):
        typer.echo(f"  genres     {', '.join(record['genres'])}")

    local = record.get("local") or {}
    on_disk = local.get("seasons_on_disk") or []
    total = record.get("number_of_seasons")
    total_text = total if total is not None else "?"
    typer.echo(f"  seasons    {len(on_disk)} on disk / {total_text} total")
    episodes = local.get("episode_files")
    if episodes is not None:
        typer.echo(f"  episodes   {episodes}")

    overview = record.get("overview") or ""
    if overview:
        typer.echo("  overview")
        for line in textwrap.wrap(overview, width=76):
            typer.echo(f"    {line}")

    typer.echo(f"  path       {record.get('path', '-')}")

    match = record.get("match") or {}
    if match:
        typer.echo(
            f"  match      method={match.get('method', '-')} "
            f"verified={match.get('verified')} score={match.get('score')}"
        )


def _echo_actions(actions: list[service.FileAction], dry_run: bool = False) -> None:
    if not actions:
        typer.echo("no changes")
        return

    for action in actions:
        prefix = "would " if dry_run and action.status == "planned" else ""
        target = f" -> {action.target}" if action.target else ""
        reason = f" ({action.reason})" if action.reason else ""
        typer.echo(
            f"{prefix}{action.action}: {action.source}{target} [{action.status}]{reason}"
        )


_PRUNE_VERBS = {"delete": ("would delete", "deleted"), "rmdir": ("would remove", "removed")}


def _echo_prune_actions(actions: list[service.FileAction], dry_run: bool = False) -> None:
    if not actions:
        typer.echo("nothing to prune")
        return

    for action in actions:
        verb = _PRUNE_VERBS[action.action][0 if dry_run else 1]
        typer.echo(f"{verb}: {action.source}")

    counts = Counter(action.action for action in actions)
    summary = "   ".join(
        f"{'Files' if action == 'delete' else 'Folders removed'}: {counts[action]}"
        for action in ("delete", "rmdir")
        if counts.get(action)
    )
    typer.echo("")
    typer.echo(summary or "nothing to do")


def _echo_links(links: list[tuple[str, str, str]], output: str | None = None) -> None:
    lines = [url for _, _, url in links]
    text = "\n".join(lines)
    if output:
        Path(output).expanduser().write_text(text, encoding="utf-8")
        typer.echo(f"wrote {len(lines)} links to {output}")
        return

    typer.echo(text)


if __name__ == "__main__":
    cli()
