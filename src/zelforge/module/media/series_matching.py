"""Layer 2c -- verification / scoring of TMDB /search/tv results for series.

PURE: no network, no ``import tmdb``. :func:`evaluate_series` takes a ``search``
callable so the whole pipeline is unit-testable with a dict-backed fake.

Mirrors :mod:`zelforge.module.media.matching` (movies) but with two changes for
series:

* the first-air-year gate is **SOFT** -- a far year is a score *penalty*, never a
  hard rejection, because series folders rarely carry a reliable year.
* the scorer works over the ``search/tv`` shape (``name`` / ``original_name`` /
  ``first_air_date``) instead of the movie shape.

All string helpers (:func:`normalize_title`, :func:`title_similarity`,
:func:`token_overlap`, :func:`validate_discriminators`), the :class:`ScoredMatch`
dataclass, the vote-bonus constants and the tiny ``_to_int`` / ``_parse_year``
helpers are reused from :mod:`matching` unchanged. The ~15-line evaluate loop is
*copied* (not imported) because the per-pair scorer differs.
"""

from __future__ import annotations

from collections.abc import Callable

from . import matching
from .matching import ScoredMatch, _parse_year, _to_int
from .models import Candidate


MIN_NAME_SIMILARITY = 0.86
MIN_NAME_OVERLAP = 0.80
FIRST_AIR_SLACK = 1  # +/-1 year tolerated with no score change
FIRST_AIR_BONUS = 0.05  # exact first-air-year match -> small nudge up
FIRST_AIR_PENALTY = 0.15  # a far first-air-year is penalised, NOT rejected
MAX_SEARCHES = 6  # cap TMDB calls per series folder


def score_series_result(
    candidate: Candidate, tv_result: dict, *, max_year: int
) -> ScoredMatch:
    """Score one ``(series-name candidate, raw /search/tv hit)`` pair.

    ``tv_result`` keys used: ``id``, ``name``, ``original_name``,
    ``first_air_date``, ``popularity``, ``vote_count``.

    Gates (a failing gate => ``verified=False``; the score is still computed):
      1. discriminator gate: ``validate_discriminators(candidate.title, name)``
         ("Star Wars Episode 1" vs "Star Wars").
      2. similarity gate: ``base = max(title_similarity, token_overlap)`` measured
         against both ``name`` and ``original_name`` (best wins); verified needs
         ``similarity >= MIN_NAME_SIMILARITY`` or ``overlap >= MIN_NAME_OVERLAP``.

    Year is **SOFT** -- it only shifts the score, never the ``verified`` flag.
    When ``candidate.year`` is set, ``<= max_year`` and a first-air year parses:
    exact -> ``+FIRST_AIR_BONUS``; ``|diff| <= FIRST_AIR_SLACK`` -> no change;
    else -> ``-FIRST_AIR_PENALTY``. Otherwise year is ignored.

    ``score = clamp(base + year_delta + vote-count tie-break bonus, 0, 1)``.
    """
    result_name = tv_result.get("name") or tv_result.get("original_name") or ""
    result_original = tv_result.get("original_name") or result_name
    result_year = _parse_year(tv_result.get("first_air_date"))
    vote_count = _to_int(tv_result.get("vote_count"))

    similarity = max(
        matching.title_similarity(candidate.title, result_name),
        matching.title_similarity(candidate.title, result_original),
    )
    overlap = max(
        matching.token_overlap(candidate.title, result_name),
        matching.token_overlap(candidate.title, result_original),
    )
    base = max(similarity, overlap)

    reasons: list[str] = []
    year_delta = 0.0

    effective_year = candidate.year
    if effective_year is not None and effective_year > max_year:
        effective_year = None

    if effective_year is not None and result_year is not None:
        diff = abs(result_year - effective_year)
        if diff == 0:
            year_delta = FIRST_AIR_BONUS
        elif diff <= FIRST_AIR_SLACK:
            year_delta = 0.0
        else:
            year_delta = -FIRST_AIR_PENALTY

    discriminator_reason = matching.validate_discriminators(
        candidate.title, result_name
    )
    if discriminator_reason:
        reasons.append(discriminator_reason)

    if not (similarity >= MIN_NAME_SIMILARITY or overlap >= MIN_NAME_OVERLAP):
        reasons.append(
            f"weak title match: similarity={similarity:.2f} overlap={overlap:.2f}"
        )

    bonus = (
        min(vote_count, matching.VOTE_BONUS_CAP)
        / matching.VOTE_BONUS_CAP
        * matching.VOTE_BONUS_WEIGHT
    )
    score = max(0.0, min(1.0, base + year_delta + bonus))

    return ScoredMatch(
        candidate=candidate,
        result=tv_result,
        tmdb_id=tv_result.get("id"),
        title=result_name,
        year=result_year,
        score=score,
        verified=not reasons,
        reason="; ".join(reasons),
    )


def evaluate_series(
    candidates: list[Candidate],
    search: Callable[[str, int | None], list[dict]],
    *,
    max_year: int,
    max_searches: int = MAX_SEARCHES,
) -> ScoredMatch | None:
    """Drive the lookup and return the best verified match, or ``None``.

    Same shape/semantics as :func:`matching.evaluate` (loop copied, scorer
    swapped): candidates tried in order, queries deduped on the normalised
    ``(name, year)`` actually sent, at most ``max_searches`` distinct ``search``
    calls, every ``(candidate, result)`` pair scored. Winner tie-break:
    ``(score desc, vote_count desc, candidate.rank asc, tmdb_id asc)``. A
    ``search`` exception propagates.
    """
    cache: dict[tuple[str, int | None], list[dict]] = {}
    calls = 0
    matches: list[ScoredMatch] = []

    for candidate in candidates:
        key = (matching.normalize_title(candidate.title), candidate.year)
        if key not in cache:
            if calls >= max_searches:
                continue
            cache[key] = list(search(candidate.title, candidate.year) or [])
            calls += 1
        for result in cache[key]:
            matches.append(
                score_series_result(candidate, result, max_year=max_year)
            )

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
