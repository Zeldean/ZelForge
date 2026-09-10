from __future__ import annotations

import re

from . import models
from .models import Candidate
from .series_naming import SeriesFolderAnalysis


_ARTICLES = {"the", "a", "an"}
# Trailing region qualifiers a series folder may carry that are not part of the
# canonical name ("The Office US" -> "The Office").
_COUNTRY_TOKENS = {"us", "uk", "au", "ca", "nz", "usa"}
_YEAR_TOKEN = models.YEAR_TOKEN_PATTERN
_NUMERIC = re.compile(r"\d+")


def name_candidates(analysis: SeriesFolderAnalysis) -> list[str]:
    """Return ordered, deduped series-name guesses (most complete first, cap 5).

    Full offline name, then the name minus a trailing year token, minus a
    leading article (only when the name has more than two tokens), an
    ``&``/``and`` variant, and -- when a country qualifier trails -- the name
    without it. Never empty, never a pure number.
    """
    tokens = list(analysis.name_tokens) or [
        part for part in analysis.offline_name.split() if part
    ]
    ordered: list[str] = []

    def add(value: str) -> None:
        value = " ".join(value.split()).strip()
        if not value or _NUMERIC.fullmatch(value):
            return
        if value not in ordered:
            ordered.append(value)

    full = " ".join(tokens)
    add(full)

    if len(tokens) > 1 and _YEAR_TOKEN.fullmatch(tokens[-1]):
        add(" ".join(tokens[:-1]))

    if len(tokens) > 2 and tokens[0].lower() in _ARTICLES:
        add(" ".join(tokens[1:]))

    if len(tokens) > 1 and tokens[-1].lower() in _COUNTRY_TOKENS:
        add(" ".join(tokens[:-1]))

    for base in list(ordered):
        if "&" in base:
            add(base.replace("&", "and"))
        if re.search(r"\band\b", base):
            add(re.sub(r"\band\b", "&", base))

    if not ordered and analysis.offline_name.strip():
        ordered.append(analysis.offline_name.strip())

    return ordered[:5]


def year_candidates(analysis: SeriesFolderAnalysis) -> list[int | None]:
    """Return ``[year_hint, None]`` (deduped) -- ``[None]`` when no hint."""
    ordered: list[int | None] = []
    for value in (analysis.year_hint, None):
        if value not in ordered:
            ordered.append(value)
    return ordered


def build_series_candidates(
    analysis: SeriesFolderAnalysis, *, cap: int = 6
) -> list[Candidate]:
    """Return ranked ``Candidate`` objects: name x year, best guess first.

    Ranking (tried first): the full name, then a year-bearing pair, then a
    shorter name. Deduped on ``(normalised name, year)``; the ``(top name,
    None)`` fallback is always present.
    """
    names = name_candidates(analysis)
    if not names:
        return []

    full = _normalize(names[0])
    years = year_candidates(analysis)

    seen: set[tuple[str, int | None]] = set()
    pairs: list[tuple[str, int | None]] = []
    for name in names:
        for year in years:
            key = (_normalize(name), year)
            if key in seen:
                continue
            seen.add(key)
            pairs.append((name, year))

    fallback = (_normalize(names[0]), None)
    if fallback not in seen:
        seen.add(fallback)
        pairs.append((names[0], None))

    def sort_key(pair: tuple[str, int | None]) -> tuple[bool, bool, int]:
        name, year = pair
        is_full = _normalize(name) == full
        return (not is_full, year is None, len(name))

    pairs.sort(key=sort_key)

    result: list[Candidate] = []
    for rank, (name, year) in enumerate(pairs[:cap]):
        base = "full" if _normalize(name) == full else "trim"
        origin = base if year is not None else f"{base}-no-year"
        result.append(Candidate(title=name, year=year, rank=rank, origin=origin))
    return result


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()
