from __future__ import annotations

import pytest

from zelforge.module.media import matching, series_matching
from zelforge.module.media.models import Candidate, max_movie_year


MAX_YEAR = max_movie_year()


def _tv_hit(tmdb_id, name, first_air_date, *, original_name=None, vote_count=0):
    return {
        "id": tmdb_id,
        "name": name,
        "original_name": original_name or name,
        "first_air_date": first_air_date,
        "popularity": 10.0,
        "vote_count": vote_count,
    }


BB_HIT = _tv_hit(1396, "Breaking Bad", "2008-01-20", vote_count=13000)


def _fake_search(table):
    calls: list[tuple[str, int | None]] = []

    def search(name, year):
        calls.append((name, year))
        return list(table.get((matching.normalize_title(name), year), []))

    return search, calls


# --- score_series_result --------------------------------------------------


def test_score_exact_name_exact_year_is_verified_and_high():
    match = series_matching.score_series_result(
        Candidate("Breaking Bad", 2008, 0, "full"), BB_HIT, max_year=MAX_YEAR
    )
    assert match.verified
    assert match.reason == ""
    assert match.year == 2008
    assert match.tmdb_id == 1396
    assert match.score > 0.95


def test_soft_year_far_first_air_is_penalised_not_rejected():
    far_hit = _tv_hit(1, "Fargo", "1997-04-09")  # wrong show, name still matches

    with_year = series_matching.score_series_result(
        Candidate("Fargo", 2014, 0, "full"), far_hit, max_year=MAX_YEAR
    )
    year_ignored = series_matching.score_series_result(
        Candidate("Fargo", None, 0, "full"), far_hit, max_year=MAX_YEAR
    )

    assert with_year.verified  # SOFT: a far year never rejects
    assert year_ignored.score - with_year.score == pytest.approx(
        series_matching.FIRST_AIR_PENALTY
    )


def test_soft_year_exact_hit_outranks_far_hit():
    far_hit = _tv_hit(1, "Fargo", "1997-04-09")
    near_hit = _tv_hit(60622, "Fargo", "2014-04-15")
    candidate = Candidate("Fargo", 2014, 0, "full")

    far = series_matching.score_series_result(candidate, far_hit, max_year=MAX_YEAR)
    near = series_matching.score_series_result(candidate, near_hit, max_year=MAX_YEAR)

    assert far.verified and near.verified
    assert near.score > far.score


def test_discriminator_gate_rejects_marker_mismatch():
    match = series_matching.score_series_result(
        Candidate("Star Wars Episode 1", 1999, 0, "full"),
        _tv_hit(4194, "Star Wars", "2008-08-05"),
        max_year=MAX_YEAR,
    )
    assert not match.verified
    assert "marker mismatch" in match.reason


def test_plain_different_title_rejected_on_weak_similarity():
    match = series_matching.score_series_result(
        Candidate("Fargo", None, 0, "full"),
        _tv_hit(60059, "Better Call Saul", "2015-02-08"),
        max_year=MAX_YEAR,
    )
    assert not match.verified
    assert "weak title match" in match.reason


# --- evaluate_series ----------------------------------------------------


def test_evaluate_series_returns_best_verified():
    search, calls = _fake_search({("breaking bad", 2008): [BB_HIT]})
    cands = [
        Candidate("Breaking Bad", 2008, 0, "full"),
        Candidate("Breaking Bad", None, 1, "full-no-year"),
    ]

    match = series_matching.evaluate_series(cands, search, max_year=MAX_YEAR)

    assert match is not None
    assert match.tmdb_id == 1396
    assert match.verified
    assert ("Breaking Bad", 2008) in calls


def test_evaluate_series_returns_none_when_nothing_verifies():
    weak = _tv_hit(7, "Completely Different Show", "2001-01-01")
    search, _calls = _fake_search({("fargo", 2014): [weak], ("fargo", None): [weak]})
    cands = [
        Candidate("Fargo", 2014, 0, "full"),
        Candidate("Fargo", None, 1, "full-no-year"),
    ]

    assert series_matching.evaluate_series(cands, search, max_year=MAX_YEAR) is None


def test_evaluate_series_dedupes_equivalent_queries():
    search, calls = _fake_search({("breaking bad", 2008): [BB_HIT]})
    cands = [
        Candidate("Breaking Bad", 2008, 0, "full"),
        Candidate("breaking   bad", 2008, 1, "trim"),  # normalises identically
    ]

    match = series_matching.evaluate_series(cands, search, max_year=MAX_YEAR)

    assert len(calls) == 1
    assert match is not None and match.tmdb_id == 1396


def test_evaluate_series_respects_max_searches():
    search, calls = _fake_search({})
    cands = [Candidate(f"Show {n}", 2000 + n, n, "full") for n in range(10)]

    series_matching.evaluate_series(
        cands, search, max_year=MAX_YEAR, max_searches=3
    )
    assert len(calls) == 3
