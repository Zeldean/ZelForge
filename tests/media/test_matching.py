from __future__ import annotations

from pathlib import Path

from zelforge.module.media import candidates, matching, naming
from zelforge.module.media.models import Candidate, max_movie_year


MAX_YEAR = max_movie_year()


def _hit(tmdb_id, title, release_date, *, original_title=None, vote_count=1000):
    return {
        "id": tmdb_id,
        "title": title,
        "original_title": original_title or title,
        "release_date": release_date,
        "popularity": 10.0,
        "vote_count": vote_count,
    }


BR2049_HIT = _hit(335984, "Blade Runner 2049", "2017-10-04", vote_count=9500)
BR1982_HIT = _hit(78, "Blade Runner", "1982-06-25", vote_count=8200)


# --- normalize_title ----------------------------------------------------


def test_normalize_title_punctuation():
    assert matching.normalize_title("Blade Runner: 2049") == "blade runner 2049"


def test_normalize_title_middot():
    assert matching.normalize_title("WALL·E") == "wall e"


def test_normalize_title_ampersand_and_apostrophe():
    assert matching.normalize_title("M&M's") == "m and ms"


# --- similarity / overlap --------------------------------------------


def test_title_similarity_bounds():
    assert matching.title_similarity("Blade Runner", "Blade Runner") == 1.0
    assert matching.title_similarity("Blade Runner", "Tokyo Drift") < 0.5


def test_token_overlap_bounds():
    assert matching.token_overlap("a b c", "a b c") == 1.0
    assert matching.token_overlap("a b c d", "a b") == 0.5
    assert matching.token_overlap("", "anything") == 0.0


# --- discriminators -------------------------------------------------


def test_title_discriminators_variants():
    assert matching.title_discriminators("Part II") == {"part:2"}
    assert matching.title_discriminators("Chapter 3") == {"chapter:3"}
    assert matching.title_discriminators("Blade Runner 2049") == {"2049"}
    assert matching.title_discriminators("Ocean's Eleven") == {"11"}
    assert matching.title_discriminators("V for Vendetta") == set()


def test_validate_discriminators():
    assert matching.validate_discriminators("Iron Man 2", "Iron Man") is not None
    assert matching.validate_discriminators("Iron Man 2", "Iron Man Two") is None


# --- score_result -------------------------------------------------


def test_score_result_year_gate_exact_near_far():
    exact = matching.score_result(
        Candidate("Iron Man", 2008, 0, "full"),
        _hit(1, "Iron Man", "2008-05-02"),
        max_year=MAX_YEAR,
    )
    assert exact.verified and exact.reason == ""

    near = matching.score_result(
        Candidate("Iron Man", 2008, 0, "full"),
        _hit(1, "Iron Man", "2009-05-02"),
        max_year=MAX_YEAR,
    )
    assert near.verified
    assert near.score < exact.score  # +/-1 year is penalised

    far = matching.score_result(
        Candidate("Iron Man", 2008, 0, "full"),
        _hit(1, "Iron Man", "2011-05-02"),
        max_year=MAX_YEAR,
    )
    assert not far.verified
    assert "year mismatch" in far.reason


def test_score_result_rejects_wrong_sequel():
    match = matching.score_result(
        Candidate("Iron Man 2", 2010, 0, "full"),
        _hit(1, "Iron Man", "2008-05-02"),
        max_year=MAX_YEAR,
    )
    assert not match.verified


def test_score_result_rejects_weak_match():
    match = matching.score_result(
        Candidate("The Fast and the Furious", None, 0, "full"),
        _hit(1, "Tokyo Drift", "2006-06-04"),
        max_year=MAX_YEAR,
    )
    assert not match.verified
    assert "weak title match" in match.reason


def test_score_result_ignores_implausible_year_as_title_number():
    # "2049" as candidate.year is above max_year -> the year gate is skipped and
    # the hit still verifies on title.
    match = matching.score_result(
        Candidate("Blade Runner 2049", 2049, 0, "full"),
        BR2049_HIT,
        max_year=MAX_YEAR,
    )
    assert match.verified


def test_score_result_matches_on_original_title():
    hit = _hit(9, "Le Fabuleux Destin d'Amélie Poulain", "2001-04-25",
               original_title="Amélie")
    match = matching.score_result(
        Candidate("Amelie", 2001, 0, "full"), hit, max_year=MAX_YEAR
    )
    assert match.verified


# --- Blade Runner 2049 acceptance --------------------------------


def _blade_runner_search():
    table = {
        ("blade runner 2049", 2017): [BR2049_HIT],
        ("blade runner 2049", 2049): [],
        ("blade runner", 2017): [BR1982_HIT],
        ("blade runner", None): [BR1982_HIT, BR2049_HIT],
    }
    calls: list[tuple[str, int | None]] = []

    def search(title, year):
        calls.append((title, year))
        return list(table.get((matching.normalize_title(title), year), []))

    return search, calls


def test_blade_runner_2049_acceptance():
    analysis = naming.analyze(
        Path("Blade.Runner.2049.2017.1080p.BluRay.x265-GROUP.mkv")
    )
    cands = candidates.build_candidates(analysis, cap=8)
    search, _calls = _blade_runner_search()

    match = matching.evaluate(cands, search, max_year=MAX_YEAR)

    assert match is not None
    assert match.tmdb_id == 335984
    assert match.verified
    assert match.score > 0.9


def test_blade_runner_score_result_direct_checks():
    ok = matching.score_result(
        Candidate("Blade Runner", 1982, 0, "full"), BR1982_HIT, max_year=MAX_YEAR
    )
    assert ok.verified

    rejected = matching.score_result(
        Candidate("Blade Runner 2049", 2017, 0, "full"), BR1982_HIT, max_year=MAX_YEAR
    )
    assert not rejected.verified
    assert "2049" in rejected.reason


# --- evaluate ---------------------------------------------------


def test_evaluate_dedupes_equivalent_queries():
    calls: list[tuple[str, int | None]] = []

    def search(title, year):
        calls.append((title, year))
        return [BR1982_HIT]

    cands = [
        Candidate("Blade Runner", 1982, 0, "full"),
        Candidate("blade   runner", 1982, 1, "trim"),  # normalises identically
    ]
    match = matching.evaluate(cands, search, max_year=MAX_YEAR)

    assert len(calls) == 1
    assert match is not None and match.tmdb_id == 78


def test_evaluate_respects_max_searches():
    calls: list[tuple[str, int | None]] = []

    def search(title, year):
        calls.append((title, year))
        return []

    cands = [Candidate(f"Movie {n}", 2000 + n, n, "full") for n in range(10)]
    matching.evaluate(cands, search, max_year=MAX_YEAR, max_searches=3)
    assert len(calls) == 3


def test_evaluate_returns_none_when_nothing_verifies():
    def search(title, year):
        return [_hit(1, "Something Else Entirely", "1999-01-01")]

    cands = [Candidate("Totally Made Up Movie", 1999, 0, "full")]
    assert matching.evaluate(cands, search, max_year=MAX_YEAR) is None
