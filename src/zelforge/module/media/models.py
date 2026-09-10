from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path


MEDIA_DIRS = {"audio": "aud", "documents": "doc", "images": "img", "video": "vid"}

VIDEO_EXTENSIONS = frozenset(
    {
        ".mp4",
        ".mkv",
        ".avi",
        ".mov",
        ".wmv",
        ".flv",
        ".webm",
        ".m4v",
        ".mpg",
        ".mpeg",
        ".ogm",
        ".ogv",
        ".ts",
        ".m2ts",
    }
)

MIN_MOVIE_YEAR = 1900
# The maximum plausible year is computed at call time as ``date.today().year + 1``
# (see ``max_movie_year``) -- never hardcode the current year.

# Canonical target: Title_(YYYY).ext   e.g. Blade_Runner_2049_(2017)
MOVIE_READY_PATTERN = re.compile(r"^(?P<title>.+)_\((?P<year>(?:19|20)\d{2})\)$")

# A 4-digit "year-shaped" token (1900-2099). Used to spot bare years in a stem;
# a value outside a sane range still parses so noisy double-year names like
# ``Blade.Runner.2049.2017`` keep both tokens for later disambiguation.
YEAR_TOKEN_PATTERN = re.compile(r"(?:19|20)\d{2}")

# Hard scene-noise markers: once one of these tokens appears, everything from that
# token onward is release cruft. This single cut removes most garbage.
NOISE_HARD = frozenset(
    {
        # resolution
        "480p", "576p", "720p", "1080p", "1440p", "2160p", "4k", "uhd", "hd", "sd",
        "hdr", "hdr10", "sdr", "dv",
        # source
        "bluray", "blu-ray", "bdrip", "brrip", "bdremux", "remux", "webrip",
        "web-dl", "webdl", "web", "hdrip", "dvdrip", "dvdscr", "hdtv", "pdtv",
        "hdcam", "cam", "ts", "tc", "telesync", "dvd", "vhsrip",
        # video codec
        "x264", "x265", "h264", "h265", "h.264", "h.265", "hevc", "avc", "xvid",
        "divx", "av1", "10bit", "8bit",
        # audio
        "aac", "aac2", "ac3", "eac3", "dd5", "ddp5", "dd", "dts", "truehd",
        "atmos", "flac", "mp3", "2ch", "6ch", "5.1", "7.1", "dtshd", "dts-hd",
    }
)

# Soft noise: drop these tokens wherever they appear in the title region, but they
# do not by themselves mark the cut point. Kept deliberately narrow -- only tokens
# that are release-scene jargon and (almost) never a real title word. Words that
# collide with genuine titles ("English" -> Johnny English, "Open", "Complete",
# "Matinee") must NOT live here.
NOISE_SOFT = frozenset(
    {
        "yify", "yts", "rarbg", "evo", "fgt", "ntb", "tgx", "galaxytv", "galaxyrg",
        "ethel", "edge2020", "repack", "proper", "readnfo", "nfo", "webrip",
        "extended", "unrated", "uncut", "remastered", "theatrical", "imax",
        "dubbed", "subbed",
    }
)

# Edition markers worth keeping as a separate field one day. For now: just make
# sure offline cleaning does not silently merge them into the title.
EDITION_TERMS = frozenset(
    {
        "directors cut", "director's cut", "extended edition", "final cut",
        "theatrical cut", "special edition", "ultimate edition", "unrated", "uncut",
    }
)

ILLEGAL_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass
class FilenameAnalysis:
    """Result of parsing one movie filename, before any TMDB lookup."""

    original: Path
    suffix: str
    is_ready: bool  # already exactly Title_(YYYY).ext
    is_close_enough: bool  # trivially reformattable offline, no lookup needed
    title_tokens: list[str]  # cleaned alpha/number tokens in the title region
    offline_title: str  # best offline guess, spaces between words
    offline_year: int | None
    year_tokens: list[int]  # every plausible year seen, in file order
    year_in_parens: int | None  # a (YYYY) if present
    low_confidence: bool  # multiple year tokens / no year / title too short
    notes: list[str] = field(default_factory=list)


@dataclass
class Candidate:
    title: str
    year: int | None
    rank: int  # 0 = best prior; lower is tried/scored first
    origin: str  # short label: "full", "trim", "no-year", ...


def is_video_file(path: Path) -> bool:
    """Return whether ``path`` is an existing file with a known video suffix."""
    return path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS


def clean_name_part(value: str) -> str:
    """Return a filesystem-safe title fragment.

    Strips illegal characters, drops apostrophes, expands ``&`` to ``and``,
    removes bracketed groups, and collapses whitespace/underscores to a single
    ``_``. Returns the original value when the cleaned result is empty.
    """
    cleaned = ILLEGAL_CHARS.sub("", value).strip()
    cleaned = cleaned.replace("'", "").replace("’", "")
    cleaned = cleaned.replace("&", " and ")
    cleaned = re.sub(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}", "", cleaned)
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"[^\w\-]", "_", cleaned)
    cleaned = re.sub(r"_{2,}", "_", cleaned).strip("_")
    return cleaned or value


def build_movie_filename(title: str, year: int | str, suffix: str) -> str:
    """Return ``f'{clean_name_part(title)}_({year}){suffix}'``."""
    return f"{clean_name_part(title)}_({year}){suffix}"


def max_movie_year() -> int:
    """Return the newest plausible movie year: ``date.today().year + 1``."""
    return date.today().year + 1
