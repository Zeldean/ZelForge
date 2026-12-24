from __future__ import annotations

import pytest

from zelforge.module.media import matching, service, storage
from zelforge.module.media.tmdb import ApiKeyInfo, ApiKeyStatus


MATRIX_HIT = {
    "id": 603,
    "title": "The Matrix",
    "original_title": "The Matrix",
    "release_date": "1999-03-31",
    "popularity": 50.0,
    "vote_count": 20000,
}

MATRIX_DETAILS = {
    "id": 603,
    "title": "The Matrix",
    "original_title": "The Matrix",
    "release_date": "1999-03-31",
    "runtime": 136,
    "genres": [{"name": "Action"}, {"name": "Science Fiction"}],
    "overview": "A hacker learns his world is a simulation and joins a rebellion.",
    "imdb_id": "tt0133093",
    "credits": {
        "cast": [{"name": "Keanu Reeves", "character": "Neo", "order": 0}],
        "crew": [{"name": "Lana Wachowski", "job": "Director"}],
    },
    "external_ids": {"imdb_id": "tt0133093"},
    "recommendations": {"results": []},
}


class FakeClient:
    def __init__(self):
        self.table = {"the matrix": [MATRIX_HIT]}
        self.details = {603: MATRIX_DETAILS}
        self.search_calls: list[tuple[str, int | None]] = []
        self.details_calls: list[int] = []

    def search_movie(self, query, year=None):
        self.search_calls.append((query, year))
        return list(self.table.get(matching.normalize_title(query), []))

    def movie_details(self, tmdb_id):
        self.details_calls.append(tmdb_id)
        return self.details.get(tmdb_id, {"id": tmdb_id, "title": "Unknown"})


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
        service.tmdb.TmdbClient, "from_config", classmethod(lambda cls, **kwargs: None)
    )
    monkeypatch.setattr(
        service.tmdb,
        "check_api_key",
        lambda *a, **k: ApiKeyInfo(ApiKeyStatus.MISSING, "none", ""),
    )


def _movies():
    return storage.load_movies_data()["movies"]


def _folder(tmp_path, *names):
    folder = tmp_path / "Movies"
    folder.mkdir(exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"data")
    return folder


def test_ready_file_is_untouched(tmp_path, fake):
    folder = _folder(tmp_path, "Blade_Runner_2049_(2017).mkv")
    outcome = service.rename_movies(folder, confirm=None)

    assert (folder / "Blade_Runner_2049_(2017).mkv").exists()
    assert outcome.actions[0].status == "unchanged"
    assert fake.search_calls == []
    assert _movies() == []


def test_close_enough_is_reformatted_offline(tmp_path, fake):
    folder = _folder(tmp_path, "The Matrix 1999.mkv")
    service.rename_movies(folder, confirm=None)

    assert (folder / "The_Matrix_(1999).mkv").exists()
    assert fake.search_calls == []
    record = _movies()[0]
    assert record["match"]["method"] == "offline"
    assert record["match"]["verified"] is False
    assert record["renamed_from"] == "The Matrix 1999.mkv"


def test_noisy_name_verified_via_tmdb(tmp_path, fake):
    folder = _folder(tmp_path, "The.Matrix.1999.1080p.BluRay.x264-YIFY.mkv")
    outcome = service.rename_movies(folder, confirm=None)

    assert (folder / "The_Matrix_(1999).mkv").exists()
    assert outcome.used_tmdb is True
    record = _movies()[0]
    assert record["match"]["method"] == "tmdb"
    assert record["match"]["verified"] is True
    assert record["overview"]
    assert record["tmdb_id"] == 603
    assert fake.details_calls == [603]


def test_offline_flag_makes_no_network_calls(tmp_path, fake):
    folder = _folder(tmp_path, "The.Matrix.1999.1080p.BluRay.x264-YIFY.mkv")
    outcome = service.rename_movies(folder, offline=True, confirm=None)

    assert fake.search_calls == []
    assert fake.details_calls == []
    assert outcome.used_tmdb is False
    assert outcome.api_key.status is ApiKeyStatus.MISSING
    assert (folder / "The_Matrix_(1999).mkv").exists()


def test_dry_run_changes_nothing(tmp_path, fake):
    folder = _folder(tmp_path, "The.Matrix.1999.1080p.BluRay.x264-YIFY.mkv")
    outcome = service.rename_movies(folder, dry_run=True, confirm=None)

    assert (folder / "The.Matrix.1999.1080p.BluRay.x264-YIFY.mkv").exists()
    assert _movies() == []
    assert any(action.status == "planned" for action in outcome.actions)


def test_confirm_false_cancels_all(tmp_path, fake):
    folder = _folder(tmp_path, "The.Matrix.1999.1080p.BluRay.x264-YIFY.mkv")
    outcome = service.rename_movies(folder, confirm=lambda actions: False)

    assert (folder / "The.Matrix.1999.1080p.BluRay.x264-YIFY.mkv").exists()
    assert any(action.status == "cancelled" for action in outcome.actions)
    assert _movies() == []


def test_target_exists_gets_deduped_suffix(tmp_path, fake):
    folder = _folder(tmp_path, "The Matrix 1999.mkv", "The_Matrix_(1999).mkv")
    outcome = service.rename_movies(folder, confirm=None)

    planned = [a for a in outcome.actions if a.source.name == "The Matrix 1999.mkv"]
    assert planned[0].status == "done"
    assert planned[0].target.name == "The_Matrix_(1999)-2.mkv"
    assert (folder / "The_Matrix_(1999).mkv").exists()
    assert (folder / "The_Matrix_(1999)-2.mkv").exists()


def test_multiple_duplicates_get_incrementing_suffixes(tmp_path, fake):
    folder = _folder(
        tmp_path,
        "The Matrix 1999.mkv",
        "The.Matrix.1999.720p.mkv",
        "The_Matrix_(1999).mkv",
    )
    outcome = service.rename_movies(folder, confirm=None)

    assert all(a.status in ("done", "unchanged") for a in outcome.actions)
    assert (folder / "The_Matrix_(1999).mkv").exists()
    assert (folder / "The_Matrix_(1999)-2.mkv").exists()
    assert (folder / "The_Matrix_(1999)-3.mkv").exists()


def test_no_key_skips_files_that_need_tmdb(tmp_path, no_key):
    folder = _folder(tmp_path, "1080p.x264-YIFY.mkv")
    outcome = service.rename_movies(folder, confirm=None)

    action = outcome.actions[0]
    assert action.status == "skipped"
    assert "TMDB" in action.reason
    assert outcome.api_key.status is ApiKeyStatus.MISSING
    assert (folder / "1080p.x264-YIFY.mkv").exists()


def test_refresh_bypasses_the_stored_match(tmp_path, fake):
    folder = _folder(tmp_path, "The.Matrix.1999.720p.mkv")
    storage.upsert_movie(
        {
            "path": str(folder / "The.Matrix.1999.720p.mkv"),
            "title": "The Matrix",
            "year": 1999,
            "tmdb_id": 603,
            "match": {"verified": True, "method": "tmdb"},
        }
    )

    service.rename_movies(folder, dry_run=True, confirm=None)
    assert fake.search_calls == []  # cached: rebuilt from the store

    service.rename_movies(folder, dry_run=True, refresh=True, confirm=None)
    assert fake.search_calls != []  # refresh forces a fresh Layer 2 lookup


def test_second_run_leaves_verified_rename_alone(tmp_path, fake):
    folder = _folder(tmp_path, "The.Matrix.1999.1080p.BluRay.x264-YIFY.mkv")
    service.rename_movies(folder, confirm=None)
    fake.search_calls.clear()

    outcome = service.rename_movies(folder, confirm=None)
    assert outcome.actions[0].status == "unchanged"
    assert fake.search_calls == []
    assert len(_movies()) == 1
