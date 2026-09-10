from __future__ import annotations

from pathlib import Path

from zelforge.module.media import candidates, naming
from zelforge.module.media.models import FilenameAnalysis


def _analysis(**overrides) -> FilenameAnalysis:
    base = dict(
        original=Path("movie.mkv"),
        suffix=".mkv",
        is_ready=False,
        is_close_enough=False,
        title_tokens=[],
        offline_title="",
        offline_year=None,
        year_tokens=[],
        year_in_parens=None,
        low_confidence=False,
        notes=[],
    )
    base.update(overrides)
    base["offline_title"] = base["offline_title"] or " ".join(base["title_tokens"])
    return FilenameAnalysis(**base)


def test_year_candidates_order_for_double_year():
    analysis = naming.analyze(
        Path("Blade.Runner.2049.2017.1080p.BluRay.x265-GROUP.mkv")
    )
    assert candidates.year_candidates(analysis) == [2017, 2049, None]


def test_title_candidates_full_then_trimmed():
    analysis = _analysis(title_tokens=["Blade", "Runner", "2049"])
    titles = candidates.title_candidates(analysis)
    assert titles[0] == "Blade Runner 2049"
    assert "Blade Runner" in titles


def test_title_candidates_keep_article_for_two_tokens():
    analysis = _analysis(title_tokens=["The", "Thing"])
    titles = candidates.title_candidates(analysis)
    assert "The Thing" in titles
    assert "Thing" not in titles


def test_title_candidates_drop_article_for_more_than_two_tokens():
    analysis = _analysis(title_tokens=["The", "Blade", "Runner"])
    titles = candidates.title_candidates(analysis)
    assert "The Blade Runner" in titles
    assert "Blade Runner" in titles


def test_title_candidates_the_movie_trim():
    analysis = _analysis(title_tokens=["Pokemon", "the", "Movie"])
    titles = candidates.title_candidates(analysis)
    assert "Pokemon" in titles


def test_build_candidates_prefers_most_complete_interpretation():
    analysis = naming.analyze(
        Path("Blade.Runner.2049.2017.1080p.BluRay.x265-GROUP.mkv")
    )
    built = candidates.build_candidates(analysis, cap=8)

    assert (built[0].title, built[0].year) == ("Blade Runner 2049", 2017)
    assert len(built) <= 8
    pairs = [(c.title, c.year) for c in built]
    assert len(pairs) == len(set(pairs))
    assert any(c.year is None for c in built)
    assert [c.rank for c in built] == list(range(len(built)))
    assert ("Blade Runner 2049", 2049) in pairs
    assert ("Blade Runner", 2017) in pairs
