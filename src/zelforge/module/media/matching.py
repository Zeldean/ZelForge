"""Layer 2c -- verification / scoring of TMDB results against filename guesses.

PURE: no network, no ``import tmdb``. :func:`evaluate` takes a ``search`` callable
so the whole pipeline is unit-testable with a dict-backed fake.

The title-normalisation / similarity / discriminator helpers are ported from the
private ``_title_*`` helpers in ``service.py`` -- same intent, made public and
slightly hardened (see notes below).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher

from .models import Candidate


MIN_TITLE_SIMILARITY = 0.86
MIN_TOKEN_OVERLAP = 0.80
YEAR_SLACK = 1  # +/-1 year tolerated, with a score penalty
YEAR_SLACK_PENALTY = 0.05
MAX_SEARCHES = 8  # cap TMDB calls per file
VOTE_BONUS_CAP = 5000
VOTE_BONUS_WEIGHT = 0.02  # max tie-break nudge added to score

# Discriminator keywords that take a following ordinal ("Part II", "Chapter 3").
_SEQUENCE_KEYWORDS = {"part", "episode", "chapter", "volume", "vol", "book"}
_ROMAN = {
    "i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7",
    "viii": "8", "ix": "9", "x": "10", "xi": "11", "xii": "12", "xiii": "13",
}
_NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11",
    "twelve": "12", "thirteen": "13",
}
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_WHITESPACE = re.compile(r"\s+")


@dataclass
class ScoredMatch:
    candidate: Candidate
    result: dict  # the raw TMDB search hit
    tmdb_id: int | None
    title: str
    year: int | None
    score: float  # 0..1
    verified: bool
    reason: str  # "" when verified, else the joined rejection reasons


def normalize_title(value: str) -> str:
    """NFKD ascii-fold, lowercase, ``&`` -> ``and``, drop apostrophes, and turn
    every other non-alphanumeric run (``:``, ``·``, ``-``, ...) into a space."""
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.lower().replace("&", " and ").replace("'", "").replace("’", "")
    text = _NON_ALNUM.sub(" ", text)
    return _WHITESPACE.sub(" ", text).strip()


def _tokens(value: str) -> list[str]:
    return [token for token in normalize_title(value).split() if token]


def title_similarity(a: str, b: str) -> float:
    """``SequenceMatcher`` ratio on the normalised titles (0..1)."""
    return SequenceMatcher(None, normalize_title(a), normalize_title(b)).ratio()


def token_overlap(a: str, b: str) -> float:
    """``|A ∩ B| / max(|A|, |B|)`` on the normalised token *sets* (0..1)."""
    left = set(_tokens(a))
    right = set(_tokens(b))
    if not left or not right:
        return 0.0
    return len(left & right) / max(len(left), len(right))


def _as_number(token: str) -> str | None:
    if token.isdigit():
        return token
    return _ROMAN.get(token) or _NUMBER_WORDS.get(token)


def title_discriminators(value: str) -> set[str]:
    """Return the set of "which entry in a series" markers in ``value``.

    ``"Part II"`` -> ``{"part:2"}``, ``"Chapter 3"`` -> ``{"chapter:3"}``,
    ``"Blade Runner 2049"`` -> ``{"2049"}``, ``"Ocean's Eleven"`` -> ``{"11"}``.
    Bare digits count anywhere; a trailing roman numeral / number-word counts as
    an ordinal (so ``"Rocky V"`` -> ``{"5"}``) -- but a non-trailing one does not,
    which keeps titles like ``"V for Vendetta"`` clean.
    """
    tokens = _tokens(value)
    discriminators: set[str] = set()
    consumed: set[int] = set()

    for index, token in enumerate(tokens[:-1]):
        if token in _SEQUENCE_KEYWORDS:
            number = _as_number(tokens[index + 1])
            if number is not None:
                discriminators.add(f"{token}:{number}")
                consumed.add(index + 1)

    last_index = len(tokens) - 1
    for index, token in enumerate(tokens):
        if index in consumed:
            continue
        if token.isdigit():
            discriminators.add(token)
        elif index == last_index and last_index > 0:
            number = _as_number(token)
            if number is not None:
                discriminators.add(number)

    return discriminators


def validate_discriminators(a: str, b: str) -> str | None:
    """Return a reason string when ``a`` and ``b`` carry different series
    markers (``"Iron Man 2"`` vs ``"Iron Man"``), else ``None``."""
    left = title_discriminators(a)
    right = title_discriminators(b)
    if left != right:
        return f"title marker mismatch: {sorted(left)} != {sorted(right)}"
    return None


def score_result(candidate: Candidate, result: dict, *, max_year: int) -> ScoredMatch:
    """Score one ``(candidate, raw TMDB search hit)`` pair.

    Gates (any failing gate => ``verified=False``; the score is still computed):
      1. year gate (only when ``candidate.year`` is set and plausible, i.e.
         ``<= max_year`` -- a value above that, like ``2049``, is treated as part
         of the title, not a release year, so the gate is skipped):
           no parseable result year -> reject;
           exact -> ok; within ``YEAR_SLACK`` -> ok with ``YEAR_SLACK_PENALTY``;
           else -> reject.
      2. discriminator gate: ``validate_discriminators(candidate.title, result title)``.
      3. similarity gate: ``base = max(title_similarity, token_overlap)`` measured
         against both ``title`` and ``original_title`` (best wins); verified needs
         ``similarity >= MIN_TITLE_SIMILARITY`` or ``token_overlap >= MIN_TOKEN_OVERLAP``.

    ``score = clamp(base - penalties + vote-count tie-break bonus, 0, 1)``.
    """
    result_title = result.get("title") or result.get("original_title") or ""
    result_original = result.get("original_title") or result_title
    result_year = _parse_year(result.get("release_date"))
    vote_count = _to_int(result.get("vote_count"))

    similarity = max(
        title_similarity(candidate.title, result_title),
        title_similarity(candidate.title, result_original),
    )
    overlap = max(
        token_overlap(candidate.title, result_title),
        token_overlap(candidate.title, result_original),
    )
    base = max(similarity, overlap)

    reasons: list[str] = []
    penalty = 0.0

    effective_year = candidate.year
    if effective_year is not None and effective_year > max_year:
        effective_year = None

    if effective_year is not None:
        if result_year is None:
            reasons.append("no release year on result")
        elif result_year == effective_year:
            pass
        elif abs(result_year - effective_year) <= YEAR_SLACK:
            penalty += YEAR_SLACK_PENALTY
        else:
            reasons.append(f"year mismatch: {effective_year} != {result_year}")

    discriminator_reason = validate_discriminators(candidate.title, result_title)
    if discriminator_reason:
        reasons.append(discriminator_reason)

    if not (similarity >= MIN_TITLE_SIMILARITY or overlap >= MIN_TOKEN_OVERLAP):
        reasons.append(
            f"weak title match: similarity={similarity:.2f} overlap={overlap:.2f}"
        )

    bonus = min(vote_count, VOTE_BONUS_CAP) / VOTE_BONUS_CAP * VOTE_BONUS_WEIGHT
    score = max(0.0, min(1.0, base - penalty + bonus))

    return ScoredMatch(
        candidate=candidate,
        result=result,
        tmdb_id=result.get("id"),
        title=result_title,
        year=result_year,
        score=score,
        verified=not reasons,
        reason="; ".join(reasons),
    )


def evaluate(
    candidates: list[Candidate],
    search: Callable[[str, int | None], list[dict]],
    *,
    max_year: int,
    max_searches: int = MAX_SEARCHES,
) -> ScoredMatch | None:
    """Drive the lookup and return the best verified match, or ``None``.

    Candidates are tried in order. Queries are deduped on the normalised
    ``(title, year)`` actually sent, so repeated queries across candidates cost
    one ``search`` call; at most ``max_searches`` distinct calls are made. Every
    ``(candidate, result)`` pair is scored. Tie-break for the winner:
    ``(score desc, vote_count desc, candidate.rank asc, tmdb_id asc)``.

    A ``search`` exception is allowed to propagate.
    """
    cache: dict[tuple[str, int | None], list[dict]] = {}
    calls = 0
    matches: list[ScoredMatch] = []

    for candidate in candidates:
        key = (normalize_title(candidate.title), candidate.year)
        if key not in cache:
            if calls >= max_searches:
                continue
            cache[key] = list(search(candidate.title, candidate.year) or [])
            calls += 1
        for result in cache[key]:
            matches.append(score_result(candidate, result, max_year=max_year))

    verified = [match for match in matches if match.verified]
    if not verified:
        return None

    verified.sort(
        key=lambda match: (
            -match.score,
            -_to_int(match.result.get("vote_count")),
            match.candidate.rank,
            _to_int(match.tmdb_id),
        )
    )
    return verified[0]


def _parse_year(value: object) -> int | None:
    if not value:
        return None
    head = str(value)[:4]
    return int(head) if head.isdigit() else None


def _to_int(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
