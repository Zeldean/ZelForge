from __future__ import annotations

from zelforge.module.media import series_candidates
from zelforge.module.media.series_naming import SeriesFolderAnalysis


def _analysis(tokens: list[str], year_hint: int | None = None) -> SeriesFolderAnalysis:
    return SeriesFolderAnalysis(
        folder=None,
        raw_name=" ".join(tokens),
        name_tokens=list(tokens),
        offline_name=" ".join(tokens),
        year_hint=year_hint,
        season_folders={},
        root_episode_files=[],
        season_episode_files={},
        is_structure_ready=False,
        notes=[],
    )


def test_name_candidates_drop_trailing_year():
    names = series_candidates.name_candidates(
        _analysis(["Breaking", "Bad", "2008"])
    )
    assert names[0] == "Breaking Bad 2008"
    assert "Breaking Bad" in names


def test_name_candidates_drop_leading_article_when_more_than_two_tokens():
    names = series_candidates.name_candidates(_analysis(["The", "Office", "US"]))
    assert "The Office US" in names
    assert "Office US" in names
    assert "The Office" in names  # country qualifier trimmed


def test_name_candidates_keep_article_for_two_tokens():
    names = series_candidates.name_candidates(_analysis(["The", "Wire"]))
    assert names == ["The Wire"]


def test_name_candidates_and_ampersand_variant():
    names = series_candidates.name_candidates(_analysis(["Will", "and", "Grace"]))
    assert "Will and Grace" in names
    assert "Will & Grace" in names


def test_year_candidates():
    assert series_candidates.year_candidates(
        _analysis(["Fargo"], year_hint=2014)
    ) == [2014, None]
    assert series_candidates.year_candidates(_analysis(["Fargo"])) == [None]


def test_build_series_candidates_order_and_cap():
    analysis = _analysis(["Breaking", "Bad", "2008"], year_hint=2008)
    built = series_candidates.build_series_candidates(analysis, cap=6)

    assert (built[0].title, built[0].year) == ("Breaking Bad 2008", 2008)
    assert len(built) <= 6
    pairs = [(c.title, c.year) for c in built]
    assert len(pairs) == len(set(pairs))
    assert any(c.year is None for c in built)
    assert ("Breaking Bad 2008", None) in pairs
    assert [c.rank for c in built] == list(range(len(built)))


def test_build_series_candidates_empty_when_no_name():
    analysis = _analysis([])
    analysis.offline_name = ""
    assert series_candidates.build_series_candidates(analysis) == []
