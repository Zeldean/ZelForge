"""Agent G -- edge-case coverage for the layered series renamer.

Focus: invariants the D/E/F suites did not pin down --
* flat (season-less) folders, with and without ``--fix-structure``
* ``Specials`` / ``Extras`` and unparseable files are left alone
* offline idempotency (a second run is all ``unchanged``)
* TMDB may change ONLY the series name -- it never renumbers or drops an
  episode file, even when the fetched season payload disagrees with the disk
* ``series enrich`` upgrades a thin offline record to a verified one
"""

from __future__ import annotations

from pathlib import Path

import pytest

from zelforge.module.media import matching, series_naming, service, storage
from zelforge.module.media.tmdb import ApiKeyInfo, ApiKeyStatus


BB_HIT = {
    "id": 1396,
    "name": "Breaking Bad",
    "original_name": "Breaking Bad",
    "first_air_date": "2008-01-20",
    "overview": "A chemistry teacher turns to crime.",
    "popularity": 300.0,
    "vote_count": 13000,
}

BB_DETAILS = {
    "id": 1396,
    "name": "Breaking Bad",
    "original_name": "Breaking Bad",
    "first_air_date": "2008-01-20",
    "last_air_date": "2013-09-29",
    "status": "Ended",
    "overview": "Walter White cooks meth.",
    "genres": [{"name": "Drama"}, {"name": "Crime"}],
    "networks": [{"name": "AMC"}],
    "created_by": [{"name": "Vince Gilligan"}],
    "number_of_seasons": 5,
    "number_of_episodes": 62,
    "external_ids": {"imdb_id": "tt0903747", "tvdb_id": 81189},
}

# Deliberately disagrees with the disk: only three episodes.
BB_SEASON_SHORT = {
    "season_number": 1,
    "name": "Season 1",
    "air_date": "2008-01-20",
    "episodes": [
        {"episode_number": 1, "name": "Xyz", "air_date": "2008-01-20", "runtime": 58},
        {"episode_number": 2, "name": "Abc", "air_date": "2008-01-27", "runtime": 48},
        {"episode_number": 3, "name": "Def", "air_date": "2008-02-10", "runtime": 48},
    ],
}


class FakeClient:
    def __init__(self):
        self.search_calls: list[tuple[str, int | None]] = []
        self.details_calls: list[int] = []
        self.season_calls: list[tuple[int, int]] = []

    def search_tv(self, query, first_air_year=None):
        self.search_calls.append((query, first_air_year))
        if "breaking bad" in matching.normalize_title(query):
            return [BB_HIT]
        return []

    def tv_details(self, tv_id):
        self.details_calls.append(tv_id)
        return BB_DETAILS if tv_id == 1396 else {"id": tv_id}

    def tv_season(self, tv_id, season_number):
        self.season_calls.append((tv_id, season_number))
        return {**BB_SEASON_SHORT, "season_number": season_number}


@pytest.fixture
def fake(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(
        service.tmdb.TmdbClient,
        "from_config",
        classmethod(lambda cls, **kwargs: client),
    )
    monkeypatch.setattr(
        service.tmdb,
        "check_api_key",
        lambda *a, **k: ApiKeyInfo(ApiKeyStatus.VALID, "env", "•••• 0000"),
    )
    return client


def _series():
    return storage.load_series_data()["series"]


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


def _shows(tmp_path) -> Path:
    root = tmp_path / "Shows"
    root.mkdir(exist_ok=True)
    return root


# --------------------------------------------------------------------------
# scene-style folder names: a year in the MIDDLE must be detected + stripped
# --------------------------------------------------------------------------


def test_mid_name_year_token_is_detected_and_dropped(tmp_path):
    root = tmp_path / "Breaking.Bad.2008.COMPLETE.1080p.BluRay.x265"
    _touch(root / "Season 1" / "Breaking.Bad.S01E01.mkv")

    analysis = series_naming.analyze(root)

    assert analysis.year_hint == 2008
    assert analysis.offline_name == "Breaking Bad"


# --------------------------------------------------------------------------
# flat / season-less folders
# --------------------------------------------------------------------------


def test_flat_folder_without_fix_structure_renames_folder_only(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "Show Name (2019)" / "Show.Name.S01E01.mkv")
    _touch(root / "Show Name (2019)" / "Show.Name.S01E02.mkv")

    service.rename_series_library(root, offline=True, confirm=None)

    # folder is normalised, but loose episodes are left where they are
    assert (root / "Show_Name" / "Show.Name.S01E01.mkv").exists()
    assert (root / "Show_Name" / "Show.Name.S01E02.mkv").exists()
    assert not (root / "Show_Name" / "Season_01").exists()


def test_flat_folder_with_fix_structure_moves_and_renames(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "Show Name (2019)" / "Show.Name.S01E01.mkv")
    _touch(root / "Show Name (2019)" / "Show.Name.S01E02.mkv")

    service.rename_series_library(
        root, offline=True, fix_structure=True, confirm=None
    )

    assert (root / "Show_Name" / "Season_01" / "Show_Name_S01E01.mkv").exists()
    assert (root / "Show_Name" / "Season_01" / "Show_Name_S01E02.mkv").exists()
    assert not (root / "Show_Name" / "Show.Name.S01E01.mkv").exists()


# --------------------------------------------------------------------------
# Specials / Extras / unparseable files are inert
# --------------------------------------------------------------------------


def test_specials_and_extras_folders_are_untouched(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "The Wire" / "Season 1" / "The.Wire.S01E01.mkv")
    _touch(root / "The Wire" / "Specials" / "behind-the-scenes.mkv")
    _touch(root / "The Wire" / "Extras" / "bloopers.mkv")

    service.rename_series_library(
        root, offline=True, fix_structure=True, confirm=None
    )

    assert (root / "The_Wire" / "Specials" / "behind-the-scenes.mkv").exists()
    assert (root / "The_Wire" / "Extras" / "bloopers.mkv").exists()
    assert (root / "The_Wire" / "Season_01" / "The_Wire_S01E01.mkv").exists()


def test_unparseable_video_file_is_left_alone_and_does_not_crash(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "The Wire" / "Season 1" / "The.Wire.S01E01.mkv")
    _touch(root / "The Wire" / "Season 1" / "trailer.mkv")

    outcome = service.rename_series_library(root, offline=True, confirm=None)

    assert (root / "The_Wire" / "Season_01" / "trailer.mkv").exists()
    assert (root / "The_Wire" / "Season_01" / "The_Wire_S01E01.mkv").exists()
    assert all(a.status != "done" or a.target is not None for a in outcome.actions)


# --------------------------------------------------------------------------
# idempotency
# --------------------------------------------------------------------------


def test_offline_second_run_is_all_unchanged(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.HDTV.mkv")

    service.rename_series_library(root, offline=True, confirm=None)
    outcome = service.rename_series_library(root, offline=True, confirm=None)

    assert [a.status for a in outcome.actions] == ["unchanged"] * len(outcome.actions)
    assert outcome.actions  # there is something to report as unchanged


# --------------------------------------------------------------------------
# the core invariant: TMDB never renumbers or drops an episode file
# --------------------------------------------------------------------------


def test_tmdb_disagreement_never_drops_or_renumbers_episodes(tmp_path, fake):
    root = _shows(tmp_path)
    for episode in range(1, 13):  # 12 files on disk
        _touch(
            root
            / "Breaking Bad (2008)"
            / "Season 1"
            / f"Breaking.Bad.S01E{episode:02d}.HDTV.mkv"
        )

    service.rename_series_library(root, confirm=None)

    season_dir = root / "Breaking_Bad" / "Season_01"
    got = sorted(p.name for p in season_dir.iterdir())
    assert got == [f"Breaking_Bad_S01E{e:02d}.mkv" for e in range(1, 13)]

    record = _series()[0]
    assert record["match"]["verified"] is True
    # the fetched season payload only had 3 episodes -- stored as metadata,
    # never used to prune the 12 real files
    assert len(record["seasons"][0]["episodes"]) == 3
    assert record["local"]["episode_files"] == 12


# --------------------------------------------------------------------------
# enrich upgrades a thin offline record
# --------------------------------------------------------------------------


def test_missing_season_on_tmdb_does_not_wipe_series_details(tmp_path, fake, monkeypatch):
    root = _shows(tmp_path)
    _touch(root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv")
    _touch(root / "Breaking Bad (2008)" / "Season 99" / "Breaking.Bad.S99E01.mkv")

    real_tv_season = fake.tv_season

    def flaky_tv_season(tv_id, season_number):
        if season_number != 1:
            raise service.tmdb.TmdbError("TMDB HTTP 404 for tv/1396/season/99")
        return real_tv_season(tv_id, season_number)

    monkeypatch.setattr(fake, "tv_season", flaky_tv_season)

    service.rename_series_library(root, confirm=None)

    record = _series()[0]
    assert record["match"]["verified"] is True
    assert record["tmdb_id"] == 1396  # details survived the bad season fetch
    assert record["imdb_id"] == "tt0903747"
    assert [s["season_number"] for s in record["seasons"]] == [1]


def test_enrich_upgrades_thin_offline_record_to_verified(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv")

    # first pass offline -> thin unverified record
    service.rename_series_library(root, offline=True, confirm=None)
    thin = _series()[0]
    assert thin["match"]["verified"] is False
    assert "seasons" not in thin

    actions = service.enrich_series()

    assert any(a.status == "done" for a in actions)
    upgraded = _series()[0]
    assert upgraded["match"]["verified"] is True
    assert upgraded["tmdb_id"] == 1396
    assert upgraded["seasons"][0]["season_number"] == 1
