from __future__ import annotations

from pathlib import Path

import pytest

from zelforge.module.media import matching, service, storage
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

# Deliberately disagrees with the disk: only three episodes, renamed titles.
BB_SEASON = {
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
        return {**BB_SEASON, "season_number": season_number}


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


@pytest.fixture
def no_key(monkeypatch):
    monkeypatch.setattr(
        service.tmdb.TmdbClient, "from_config", classmethod(lambda cls, **k: None)
    )
    monkeypatch.setattr(
        service.tmdb,
        "check_api_key",
        lambda *a, **k: ApiKeyInfo(ApiKeyStatus.MISSING, "none", ""),
    )


def _series():
    return storage.load_series_data()["series"]


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")


def _shows(tmp_path) -> Path:
    root = tmp_path / "Shows"
    root.mkdir(exist_ok=True)
    return root


def test_clean_tree_verified_via_tmdb_is_untouched(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "Breaking_Bad" / "Season_01" / "Breaking_Bad_S01E01.mkv")

    outcome = service.rename_series_library(root, confirm=None)

    assert (root / "Breaking_Bad" / "Season_01" / "Breaking_Bad_S01E01.mkv").exists()
    assert outcome.used_tmdb is True
    assert all(a.status in ("unchanged",) for a in outcome.actions)

    record = _series()[0]
    assert record["match"]["method"] == "tmdb"
    assert record["match"]["verified"] is True
    assert record["tmdb_id"] == 1396
    assert record["local"]["seasons_on_disk"] == [1]
    assert len(record["seasons"]) == 1
    assert fake.details_calls == [1396]


def test_messy_tree_renamed_to_canonical_base(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(
        root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.HDTV.mkv"
    )

    service.rename_series_library(root, confirm=None)

    assert (
        root / "Breaking_Bad" / "Season_01" / "Breaking_Bad_S01E01.mkv"
    ).exists()
    assert not (root / "Breaking Bad (2008)").exists()


def test_offline_flag_makes_no_network_calls(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv")

    outcome = service.rename_series_library(root, offline=True, confirm=None)

    assert fake.search_calls == []
    assert outcome.used_tmdb is False
    assert outcome.api_key.status is ApiKeyStatus.MISSING
    assert (root / "Breaking_Bad" / "Season_01" / "Breaking_Bad_S01E01.mkv").exists()
    assert _series()[0]["match"]["method"] == "offline"
    assert _series()[0]["match"]["verified"] is False


def test_no_key_falls_back_to_offline(tmp_path, no_key):
    root = _shows(tmp_path)
    _touch(root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv")

    outcome = service.rename_series_library(root, confirm=None)

    assert outcome.used_tmdb is False
    assert outcome.api_key.status is ApiKeyStatus.MISSING
    assert (root / "Breaking_Bad" / "Season_01" / "Breaking_Bad_S01E01.mkv").exists()


def test_dry_run_touches_nothing(tmp_path, fake):
    root = _shows(tmp_path)
    original = root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv"
    _touch(original)

    outcome = service.rename_series_library(root, dry_run=True, confirm=None)

    assert original.exists()
    assert _series() == []
    assert any(a.status == "planned" for a in outcome.actions)


def test_confirm_false_cancels_everything(tmp_path, fake):
    root = _shows(tmp_path)
    original = root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv"
    _touch(original)

    outcome = service.rename_series_library(root, confirm=lambda actions: False)

    assert original.exists()
    assert _series() == []
    assert any(a.status == "cancelled" for a in outcome.actions)
    assert all(a.status != "done" for a in outcome.actions)


def test_multi_episode_file_keeps_range(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(
        root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E05-E06.mkv"
    )

    service.rename_series_library(root, confirm=None)

    assert (
        root / "Breaking_Bad" / "Season_01" / "Breaking_Bad_S01E05-E06.mkv"
    ).exists()


def test_sxxexx_from_filename_never_rewritten_by_tmdb(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E09.mkv")

    service.rename_series_library(root, confirm=None)

    season_dir = root / "Breaking_Bad" / "Season_01"
    assert (season_dir / "Breaking_Bad_S01E09.mkv").exists()
    assert [p.name for p in season_dir.iterdir()] == ["Breaking_Bad_S01E09.mkv"]
    # TMDB season payload only had 3 episodes; the file is still there.
    record = _series()[0]
    assert len(record["seasons"][0]["episodes"]) == 3


def test_folder_target_exists_is_skipped(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv")
    (root / "Breaking_Bad").mkdir()

    outcome = service.rename_series_library(root, confirm=None)

    skipped = [
        a
        for a in outcome.actions
        if a.status == "skipped" and a.reason == "target exists"
    ]
    assert skipped
    assert (root / "Breaking Bad (2008)").exists()


def test_fix_structure_moves_root_episode_into_season_folder(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(root / "Show" / "Show.S02E01.mkv")

    service.rename_series_library(root, fix_structure=True, confirm=None)

    assert (root / "Show" / "Season_02" / "Show_S02E01.mkv").exists()
    assert not (root / "Show" / "Show.S02E01.mkv").exists()


def test_second_run_reuses_stored_verified_match(tmp_path, fake):
    root = _shows(tmp_path)
    _touch(
        root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.HDTV.mkv"
    )

    service.rename_series_library(root, confirm=None)
    fake.search_calls.clear()

    outcome = service.rename_series_library(root, confirm=None)

    assert fake.search_calls == []
    assert all(a.status == "unchanged" for a in outcome.actions)
    assert len(_series()) == 1
    assert _series()[0]["match"]["verified"] is True
