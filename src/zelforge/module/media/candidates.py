from __future__ import annotations

import re

from . import models
from .models import Candidate, FilenameAnalysis


_ARTICLES = {"the", "a", "an"}
_MOVIE_SUFFIXES = (": the movie", " the movie", " the movies", " the film")
_NUMERIC = re.compile(r"\d+")


def year_candidates(analysis: FilenameAnalysis) -> list[int | None]:
    """Return ordered, deduped year guesses.

    ``[year_in_parens?, *year_tokens (last file position first), None]``.
    """
    ordered: list[int | None] = []

    def add(value: int | None) -> None:
        if value not in ordered:
            ordered.append(value)

    if analysis.year_in_parens is not None:
        add(analysis.year_in_parens)
    for year in reversed(analysis.year_tokens):
        add(year)
    add(None)
    return ordered


def title_candidates(analysis: FilenameAnalysis) -> list[str]:
    """Return ordered, deduped title guesses (most complete first, capped at 6)."""
    tokens = list(analysis.title_tokens)
    ordered: list[str] = []

    def add(value: str) -> None:
        value = value.strip()
        if not value or _NUMERIC.fullmatch(value):
            return
        if value not in ordered:
            ordered.append(value)

    full = " ".join(tokens)
    add(full)

    # Progressively drop trailing tokens that are numeric or very short.
    work = list(tokens)
    while len(work) > 1 and (_NUMERIC.fullmatch(work[-1]) or len(work[-1]) <= 2):
        work = work[:-1]
        add(" ".join(work))

    # '&' <-> 'and' variants.
    for base in list(ordered):
        if "&" in base:
            add(base.replace("&", "and"))
        if re.search(r"\band\b", base):
            add(re.sub(r"\band\b", "&", base))

    # Drop a leading article, but only when the title has more than two tokens.
    if len(tokens) > 2 and tokens[0].lower() in _ARTICLES:
        add(" ".join(tokens[1:]))

    # "X the movie" / "X: the movie" -> "X".
    lowered = full.lower()
    for suffix in _MOVIE_SUFFIXES:
        if lowered.endswith(suffix) and len(full) > len(suffix):
            add(full[: len(full) - len(suffix)])
            break

    return ordered[:6]


def build_candidates(analysis: FilenameAnalysis, *, cap: int = 8) -> list[Candidate]:
    """Return ranked ``Candidate`` objects: title x year, best interpretation first.

    Ranking (ascending -- tried first): title uses ALL original tokens, then the
    year is the parenthesised year, then the year is not ``None``, then shorter
    title. Deduped on ``(normalised title, year)``; a ``year=None`` fallback for
    the top title is always present.
    """
    titles = title_candidates(analysis)
    if not titles and analysis.offline_title:
        titles = [analysis.offline_title.strip()]

    all_tokens = _normalize(" ".join(analysis.title_tokens))
    years = year_candidates(analysis)

    seen: set[tuple[str, int | None]] = set()
    pairs: list[tuple[str, int | None]] = []
    for title in titles:
        for year in years:
            key = (_normalize(title), year)
            if key in seen:
                continue
            seen.add(key)
            pairs.append((title, year))

    if titles:
        fallback = (_normalize(titles[0]), None)
        if fallback not in seen:
            seen.add(fallback)
            pairs.append((titles[0], None))

    def sort_key(pair: tuple[str, int | None]) -> tuple[bool, bool, bool, int]:
        title, year = pair
        uses_all = _normalize(title) == all_tokens
        is_paren_year = year is not None and year == analysis.year_in_parens
        has_year = year is not None
        return (not uses_all, not is_paren_year, not has_year, len(title))

    pairs.sort(key=sort_key)

    result: list[Candidate] = []
    for rank, (title, year) in enumerate(pairs[:cap]):
        result.append(
            Candidate(
                title=title,
                year=year,
                rank=rank,
                origin=_origin(title, year, analysis, all_tokens),
            )
        )
    return result


def _origin(
    title: str, year: int | None, analysis: FilenameAnalysis, all_tokens: str
) -> str:
    base = "full" if _normalize(title) == all_tokens else "trim"
    if year is None:
        return f"{base}-no-year"
    if year == analysis.year_in_parens:
        return f"{base}-paren-year"
    return f"{base}-year"


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()
