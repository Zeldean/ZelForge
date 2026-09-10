from __future__ import annotations

from pathlib import Path

from zelforge.module.media import series_naming


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")


def test_clean_tree_is_structure_ready(tmp_path):
    root = tmp_path / "Breaking_Bad"
    _touch(root / "Season_01" / "Breaking_Bad_S01E01.mkv")
    _touch(root / "Season_01" / "Breaking_Bad_S01E02.mkv")

    analysis = series_naming.analyze(root)

    assert analysis.is_structure_ready is True
    assert set(analysis.season_folders) == {1}
    assert analysis.season_folders[1].name == "Season_01"
    assert len(analysis.season_episode_files[1]) == 2
    assert not analysis.root_episode_files
    assert analysis.offline_name == "Breaking Bad"
    assert series_naming.clean_offline_name(analysis) == "Breaking_Bad"


def test_messy_tree_has_year_hint_and_is_not_ready(tmp_path):
    root = tmp_path / "Breaking Bad (2008)"
    _touch(root / "Season 1" / "Breaking.Bad.S01E01.1080p.mkv")

    analysis = series_naming.analyze(root)

    assert analysis.year_hint == 2008
    assert analysis.offline_name.startswith("Breaking Bad")
    assert set(analysis.season_folders) == {1}
    assert analysis.is_structure_ready is False


def test_multi_episode_range(tmp_path):
    root = tmp_path / "Breaking_Bad"
    _touch(root / "Season_01" / "Breaking.Bad.S01E05-E06.mkv")

    analysis = series_naming.analyze(root)
    episode = analysis.season_episode_files[1][0]

    assert episode.is_range is True
    assert episode.end_episode == 6
    assert (
        series_naming.episode_target_name("Breaking Bad", episode, ".mkv")
        == "Breaking_Bad_S01E05-E06.mkv"
    )


def test_flat_tree_populates_root_episode_files(tmp_path):
    root = tmp_path / "Firefly"
    _touch(root / "Firefly.S01E01.mkv")
    _touch(root / "Firefly.S01E02.mkv")

    analysis = series_naming.analyze(root)

    assert len(analysis.root_episode_files) == 2
    assert analysis.season_episode_files == {}
    assert analysis.is_structure_ready is False
    assert any("loose episode" in note for note in analysis.notes)


def test_specials_and_extras_are_not_season_folders(tmp_path):
    root = tmp_path / "The_Wire"
    _touch(root / "Season_01" / "The_Wire_S01E01.mkv")
    (root / "Specials").mkdir()
    (root / "Extras").mkdir()

    analysis = series_naming.analyze(root)

    assert set(analysis.season_folders) == {1}


def test_year_hint_from_trailing_bare_token(tmp_path):
    root = tmp_path / "Fargo 2014"
    _touch(root / "Season_01" / "Fargo_S01E01.mkv")

    analysis = series_naming.analyze(root)

    assert analysis.year_hint == 2014
    assert analysis.offline_name == "Fargo"


def test_no_year_hint(tmp_path):
    root = tmp_path / "Seinfeld"
    _touch(root / "Season_01" / "Seinfeld_S01E01.mkv")

    assert series_naming.analyze(root).year_hint is None


def test_moved_season_and_episode_helpers():
    assert series_naming.season_from_folder("Season 3") == 3
    assert series_naming.season_from_folder("S03") == 3
    assert series_naming.season_from_folder("Specials") is None
    assert series_naming.season_from_folder("Season 0") is None

    assert series_naming.season_from_filename("Show.S02E07.mkv") == 2

    parsed = series_naming.episode_from_filename("Show.S02E07.mkv")
    assert parsed == {
        "season": 2,
        "episode": 7,
        "end_episode": None,
        "is_range": False,
    }

    ranged = series_naming.episode_from_filename("Show.S02E07-E08.mkv")
    assert ranged["is_range"] is True
    assert ranged["end_episode"] == 8

    from_folder = series_naming.episode_from_filename("Show - 04.mkv", folder_season=1)
    assert from_folder["season"] == 1
    assert from_folder["episode"] == 4


def test_build_episode_name_moved():
    name = series_naming.build_episode_name(
        Path("whatever.mkv"),
        "Breaking Bad",
        {"season": 1, "episode": 5, "end_episode": 6, "is_range": True},
    )
    assert name == "Breaking_Bad_S01E05-E06.mkv"
