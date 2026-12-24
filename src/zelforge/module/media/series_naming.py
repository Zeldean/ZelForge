from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import models
from .models import is_video_file


# Word separators inside a folder / episode name. Hyphens are deliberately
# excluded so hyphenated titles (``Spider-Man``) and episode ranges survive.
_SPLIT = re.compile(r"[._ ]+")
_STRIP_GROUPS = re.compile(r"\[[^\]]*\]|\{[^}]*\}|\([^)]*\)")
_PAREN_YEAR = re.compile(r"\((?P<year>(?:19|20)\d{2})\)")
_YEAR_TOKEN = models.YEAR_TOKEN_PATTERN


@dataclass
class EpisodeFile:
    """One episode file, with the SxxExx numbers parsed from its filename."""

    path: Path
    season: int
    episode: int
    end_episode: int | None  # for a multi-episode file like S01E05-E06
    is_range: bool


@dataclass
class SpecialFile:
    """A locally labelled OVA/OAD/special awaiting TMDB season-0 confirmation."""

    path: Path
    season: int
    number_hint: int | None


@dataclass
class SeriesFolderAnalysis:
    """Result of an offline look at one series folder, before any TMDB lookup."""

    folder: Path
    raw_name: str
    name_tokens: list[str]  # cleaned tokens of the folder name
    offline_name: str  # ``" ".join(name_tokens)`` -- spaces, not yet cleaned
    year_hint: int | None  # a (YYYY) or a bare trailing/leading year token
    season_folders: dict[int, Path]  # {1: .../Season_01, ...}
    root_episode_files: list[EpisodeFile]  # episodes loose in the series folder
    season_episode_files: dict[int, list[EpisodeFile]]
    is_structure_ready: bool  # season folders + every episode file already canonical
    special_files: list[SpecialFile] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# season / episode parsing (moved verbatim from service.py)
# --------------------------------------------------------------------------


def season_from_folder(folder_name: str) -> int | None:
    """Return the season number named by a folder ("Season 3", "S03"), or ``None``.

    ``Specials`` / ``Extras`` and an explicit season ``0`` both yield ``None``.
    """
    match = re.search(
        r"(?i)(?:^|[._\-\s])(?:season|s)[\s._-]*0*(\d{1,2})(?=$|[._\-\s])",
        folder_name.strip(),
    )
    if not match:
        return None

    season = int(match.group(1))
    return season if season > 0 else None


def season_from_filename(filename: str) -> int | None:
    """Return the season number from an ``SxxExx`` filename, or ``None``."""
    match = re.search(r"(?i)\bS\s*0*(\d{1,2})\s*[-_ ]?\s*E", Path(filename).stem)
    return int(match.group(1)) if match else None


def episode_from_filename(
    filename: str, folder_season: int | None = None
) -> dict | None:
    """Parse ``SxxExx`` (and ``E05``, bare trailing numbers) from a filename.

    Returns ``{"season", "episode", "end_episode", "is_range"}`` or ``None``.
    ``folder_season`` supplies the season for the season-less patterns.
    """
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


def build_episode_name(file_path: Path, series_name: str, episode: dict) -> str:
    """Return ``<Series_Name>_SxxExx.ext`` (``-Exx`` appended for a range)."""
    base = models.clean_name_part(series_name)
    part = f"S{episode['season']:02d}E{episode['episode']:02d}"
    if episode["is_range"]:
        part = f"{part}-E{episode['end_episode']:02d}"

    return f"{base}_{part}{file_path.suffix}"


def special_from_filename(path: Path, season: int) -> SpecialFile | None:
    """Recognize a labelled OVA/OAD/special without stealing normal episodes."""
    if re.search(r"(?i)(?:^|[._\s-])S\s*\d{1,2}\s*[-_ ]?\s*E\s*\d{1,3}\b", path.stem):
        return None
    marker = re.search(r"(?i)(?:^|[._\s-])(?:ova|oad|special)(?=$|[._\s-])", path.stem)
    if marker is None:
        return None
    trailing = path.stem[marker.end():]
    number = re.search(r"(?:[._ -]+)(\d{1,3})(?=$|[._ -])", trailing)
    return SpecialFile(path, season, int(number.group(1)) if number else None)


def matching_special_number(special: SpecialFile, season_zero: dict) -> int | None:
    """Return a TMDB season-0 number only when the OVA's number is confirmed."""
    if special.number_hint is None:
        return None
    for episode in season_zero.get("episodes") or []:
        if episode.get("episode_number") == special.number_hint:
            return special.number_hint
    return None


# --------------------------------------------------------------------------
# folder analysis
# --------------------------------------------------------------------------


def analyze(folder: Path) -> SeriesFolderAnalysis:
    """Parse one series folder into a :class:`SeriesFolderAnalysis`.

    Deterministic given the tree. ``iterdir()`` is used to list the season
    folders and episode files -- reading only: no renames, no writes, no config
    reads, no network.
    """
    raw_name = folder.name
    notes: list[str] = []

    paren = _PAREN_YEAR.search(raw_name)
    year_hint: int | None = int(paren.group("year")) if paren else None

    work = _STRIP_GROUPS.sub(" ", raw_name)
    work = models.ILLEGAL_CHARS.sub("", work)
    raw_tokens = [token for token in _SPLIT.split(work) if token]

    if year_hint is None:
        # Scan every token (not just the ends): scene folders put the year in
        # the middle -- ``Breaking.Bad.2008.COMPLETE.1080p``. Mirrors the movie
        # ``naming.analyze`` logic; the chosen year also cuts the title region
        # below so "2008" / "COMPLETE" never leak into the name.
        year_tokens = [
            int(token)
            for token in raw_tokens
            if _YEAR_TOKEN.fullmatch(token) and _plausible_year(int(token))
        ]
        if year_tokens:
            year_hint = year_tokens[-1]

    # Title region = tokens before the first hard-noise token or the chosen year.
    cut = len(raw_tokens)
    for index, token in enumerate(raw_tokens):
        if token.lower() in models.NOISE_HARD:
            cut = index
            break
        if (
            year_hint is not None
            and _YEAR_TOKEN.fullmatch(token)
            and int(token) == year_hint
        ):
            cut = index
            break

    name_tokens = [
        token
        for token in raw_tokens[:cut]
        if token.lower() not in models.NOISE_HARD
        and not (
            year_hint is not None
            and _YEAR_TOKEN.fullmatch(token)
            and int(token) == year_hint
        )
    ]
    offline_name = " ".join(name_tokens)
    base = models.clean_name_part(offline_name) if name_tokens else raw_name

    children = list(folder.iterdir()) if folder.is_dir() else []

    season_folders: dict[int, Path] = {}
    for child in sorted(path for path in children if path.is_dir()):
        season = season_from_folder(child.name)
        if season is not None:
            season_folders.setdefault(season, child)

    unparsed: list[str] = []

    root_episode_files: list[EpisodeFile] = []
    for child in sorted(path for path in children if is_video_file(path)):
        parsed = episode_from_filename(
            child.name, folder_season=season_from_filename(child.name)
        )
        if parsed is None:
            unparsed.append(child.name)
            continue
        root_episode_files.append(_episode_file(child, parsed))

    season_episode_files: dict[int, list[EpisodeFile]] = {}
    special_files: list[SpecialFile] = []
    for season, season_folder in sorted(season_folders.items()):
        episodes: list[EpisodeFile] = []
        for child in sorted(
            path for path in season_folder.iterdir() if is_video_file(path)
        ):
            special = special_from_filename(child, season)
            if special is not None:
                special_files.append(special)
                continue
            parsed = episode_from_filename(child.name, folder_season=season)
            if parsed is None:
                unparsed.append(child.name)
                continue
            episodes.append(_episode_file(child, parsed))
        season_episode_files[season] = episodes

    if root_episode_files:
        notes.append(
            f"{len(root_episode_files)} loose episode file(s) in the series root"
        )
    if unparsed:
        notes.append(f"{len(unparsed)} video file(s) with no parseable SxxExx")

    seasons_named = all(
        season_folder.name == f"Season_{season:02d}"
        for season, season_folder in season_folders.items()
    )
    episodes_named = all(
        episode.path.name == episode_target_name(base, episode, episode.path.suffix)
        for episodes in season_episode_files.values()
        for episode in episodes
    )
    is_structure_ready = (
        bool(season_folders)
        and not root_episode_files
        and not special_files
        and not unparsed
        and seasons_named
        and episodes_named
    )

    return SeriesFolderAnalysis(
        folder=folder,
        raw_name=raw_name,
        name_tokens=name_tokens,
        offline_name=offline_name,
        year_hint=year_hint,
        season_folders=season_folders,
        root_episode_files=root_episode_files,
        season_episode_files=season_episode_files,
        special_files=special_files,
        is_structure_ready=is_structure_ready,
        notes=notes,
    )


def clean_offline_name(analysis: SeriesFolderAnalysis) -> str:
    """Return the offline base name: ``models.clean_name_part(offline_name)``."""
    return models.clean_name_part(analysis.offline_name)


def episode_target_name(base: str, episode: EpisodeFile, suffix: str) -> str:
    """Return ``<Base>_SxxExx<suffix>`` (``-Exx`` appended for a range)."""
    part = f"S{episode.season:02d}E{episode.episode:02d}"
    if episode.is_range:
        part = f"{part}-E{episode.end_episode:02d}"

    return f"{models.clean_name_part(base)}_{part}{suffix}"


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------


def _episode_file(path: Path, parsed: dict) -> EpisodeFile:
    return EpisodeFile(
        path=path,
        season=parsed["season"],
        episode=parsed["episode"],
        end_episode=parsed["end_episode"],
        is_range=parsed["is_range"],
    )


def _plausible_year(value: int) -> bool:
    return models.MIN_MOVIE_YEAR <= value <= models.max_movie_year()
