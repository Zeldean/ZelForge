from __future__ import annotations

from zelforge.module.media import service, storage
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

BB_DETAILS = {**BB_HIT, "genres": [{"name": "Drama"}], "created_by": [], "networks": []}


class FakeTvClient:
    def search_tv(self, query, first_air_year=None):
        if "breaking bad" in query.lower():
            return [BB_HIT]
        return []

    def tv_details(self, tv_id):
        return BB_DETAILS

    def tv_season(self, tv_id, season_number):
        return {"season_number": season_number, "episodes": []}


def _fake(monkeypatch):
    monkeypatch.setattr(service.tmdb.TmdbClient, "from_config", classmethod(lambda cls, **k: FakeTvClient()))
    monkeypatch.setattr(service.tmdb, "check_api_key", lambda *a, **k: ApiKeyInfo(ApiKeyStatus.VALID, "env", "•••• 0000"))


def test_anime_rename_cmd_targets_anime_library_not_shows(tmp_path, monkeypatch):
    """A direct `shows rename`/`anime rename` divergence regression guard."""
    from typer.testing import CliRunner

    from zelforge.module.media.cli import cli

    runner = CliRunner()
    service.init_media(str(tmp_path / "Media"))
    anime_root = service.get_media_path("anime")
    episode = anime_root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv"
    episode.parent.mkdir(parents=True)
    episode.write_bytes(b"x")
    _fake(monkeypatch)

    result = runner.invoke(cli, ["anime", "rename", "--yes"])

    assert result.exit_code == 0, result.output
    assert (anime_root / "Breaking_Bad" / "Season_01" / "Breaking_Bad_S01E01.mkv").exists()
    record = storage.load_series_data()["series"][0]
    assert record["library_kind"] == "anime"
    assert str(service.get_media_path("shows")) not in record["path"]


def test_legacy_series_record_bridges_into_intake_precedence(tmp_path, monkeypatch):
    """A title placed via the old `shows rename` pipeline must still win precedence."""
    service.init_media(str(tmp_path / "Media"))
    shows_root = service.get_media_path("shows")
    episode = shows_root / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv"
    episode.parent.mkdir(parents=True)
    episode.write_bytes(b"x")
    _fake(monkeypatch)
    service.rename_series_library(shows_root, library_kind="shows", confirm=None)
    assert storage.load_media_records_data()["media_records"] == []  # no backfill needed

    found = storage.find_verified_media_record("episodic", 1396)

    assert found is not None
    assert found["library_kind"] == "shows"
    assert found["canonical_title"] == "Breaking Bad"
    assert found["verified"] is True


def test_legacy_movie_record_bridges_into_find_verified_media_record(tmp_path, monkeypatch):
    service.init_media(str(tmp_path / "Media"))
    storage.upsert_movie({
        "path": str(tmp_path / "Media" / "vid" / "Movies" / "Arrival_(2016).mkv"),
        "title": "Arrival",
        "year": 2016,
        "tmdb_id": 329865,
        "match": {"method": "tmdb", "verified": True, "score": 0.97},
    })

    found = storage.find_verified_media_record("movie", 329865)

    assert found is not None
    assert found["library_kind"] == "movies"
    assert found["media_type"] == "movie"
    assert found["canonical_title"] == "Arrival"


def test_flag_moves_item_into_needs_review_and_deselects_it(tmp_path, monkeypatch):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    source = incoming / "Unknown.Thing.mkv"
    source.write_bytes(b"x")
    service.init_media(str(tmp_path / "Media"))

    class NoMatchClient:
        def search_movie(self, query, year=None):
            return []

        def search_tv(self, query, year=None):
            return []

    monkeypatch.setattr(service.tmdb.TmdbClient, "from_config", classmethod(lambda cls, **k: NoMatchClient()))
    plan = service.plan_intake(incoming)
    plan_path = tmp_path / "plan.json"
    service.save_intake_plan(plan, plan_path)
    assert plan["items"][0]["validation_state"] == "needs_review"

    changed = service.flag_intake_plan_items(plan_path, ["0"])

    review_root = service.get_media_path("needs_review")
    assert len(changed) == 1
    assert not source.exists()
    assert (review_root / "Unknown.Thing.mkv").exists()
    saved = service.load_intake_plan(plan_path)
    assert saved["items"][0]["source"] == str(review_root / "Unknown.Thing.mkv")
    assert saved["items"][0]["validation_state"] == "flagged_for_review"
    assert saved["items"][0]["selected"] is False
