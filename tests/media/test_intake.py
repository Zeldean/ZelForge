from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from zelforge.core import config
from zelforge.module.media import service, storage
from zelforge.module.media.cli import cli


runner = CliRunner()


class FakeTmdb:
    def search_movie(self, query, year=None):
        if "Arrival" in query:
            return [{"id": 329865, "title": "Arrival", "release_date": "2016-11-11", "vote_count": 1000}]
        return []

    def search_tv(self, query, year=None):
        if "Cowboy" in query:
            return [{"id": 30991, "name": "Cowboy Bebop", "first_air_date": "1998-04-03", "vote_count": 1000}]
        return []

    def tv_details(self, tmdb_id):
        return {"id": tmdb_id, "name": "Cowboy Bebop", "original_language": "ja", "genres": [{"name": "Animation"}]}


def test_init_configures_separate_intake_anime_and_review_paths(tmp_path):
    root = tmp_path / "Media"

    service.init_media(str(root))

    assert config.get_path("media.input") == str(root / "vid" / "Input")
    assert config.get_path("media.movies") == str(root / "vid" / "Movies")
    assert config.get_path("media.shows") == str(root / "vid" / "Shows")
    assert config.get_path("media.anime") == str(root / "vid" / "Anime")
    assert config.get_path("media.needs_review") == str(root / "vid" / "Needs_Review")


def test_intake_plan_is_durable_dry_run_and_routes_verified_items(tmp_path, monkeypatch):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    movie = incoming / "Arrival.2016.mkv"
    episode = incoming / "Cowboy.Bebop.S01E01.mkv"
    movie.write_bytes(b"movie")
    episode.write_bytes(b"episode")
    service.init_media(str(tmp_path / "Media"))
    monkeypatch.setattr(service.tmdb.TmdbClient, "from_config", classmethod(lambda cls: FakeTmdb()))

    plan = service.plan_intake(incoming)

    assert movie.exists() and episode.exists()
    assert plan["input_root"] == str(incoming)
    assert {item["library_kind"] for item in plan["items"]} == {"movies", "anime"}
    assert all(item["selected"] for item in plan["items"])
    movie_item = next(item for item in plan["items"] if item["library_kind"] == "movies")
    assert movie_item["destination"].endswith("Movies/Arrival_(2016).mkv")
    anime_item = next(item for item in plan["items"] if item["library_kind"] == "anime")
    assert anime_item["destination"].endswith("Anime/Cowboy_Bebop/Season_01/Cowboy_Bebop_S01E01.mkv")

    plan_path = tmp_path / "intake-plan.json"
    service.save_intake_plan(plan, plan_path)
    saved = json.loads(plan_path.read_text())
    assert saved["items"] == plan["items"]
    assert not storage.load_media_records_data()["media_records"]


def test_existing_verified_tmdb_placement_overrides_anime_heuristic(tmp_path, monkeypatch):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    episode = incoming / "Cowboy.Bebop.S01E01.mkv"
    episode.write_bytes(b"episode")
    service.init_media(str(tmp_path / "Media"))
    storage.upsert_media_record({
        "media_type": "episodic",
        "library_kind": "shows",
        "tmdb_id": 30991,
        "canonical_title": "Cowboy Bebop",
        "installed_path": "/library/Shows/Cowboy_Bebop",
        "match_confidence": 0.99,
        "verified": True,
    })
    monkeypatch.setattr(service.tmdb.TmdbClient, "from_config", classmethod(lambda cls: FakeTmdb()))

    plan = service.plan_intake(incoming)

    assert plan["items"][0]["library_kind"] == "shows"
    assert plan["items"][0]["classification_reason"] == "existing verified local placement"


def test_apply_revalidates_and_only_moves_selected_verified_items(tmp_path, monkeypatch):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    source = incoming / "Arrival.2016.mkv"
    source.write_bytes(b"movie")
    service.init_media(str(tmp_path / "Media"))
    monkeypatch.setattr(service.tmdb.TmdbClient, "from_config", classmethod(lambda cls: FakeTmdb()))
    plan = service.plan_intake(incoming)
    plan_path = tmp_path / "plan.json"
    service.save_intake_plan(plan, plan_path)

    service.skip_intake_plan_items(plan_path, ["0"])
    skipped = service.apply_intake_plan(plan_path)
    assert skipped[0]["status"] == "skipped"
    assert source.exists()

    service.skip_intake_plan_items(plan_path, [])
    plan_data = service.load_intake_plan(plan_path)
    plan_data["items"][0]["selected"] = True
    service.save_intake_plan(plan_data, plan_path, overwrite=True)
    actions = service.apply_intake_plan(plan_path)

    destination = Path(plan_data["items"][0]["destination"])
    assert actions[0]["status"] == "done"
    assert destination.exists() and not source.exists()
    record = storage.load_media_records_data()["media_records"][0]
    assert record["library_kind"] == "movies"
    assert record["installed_path"] == str(destination)


def test_intake_cli_plan_skip_and_apply(tmp_path, monkeypatch):
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    (incoming / "Arrival.2016.mkv").write_bytes(b"movie")
    out = tmp_path / "plan.json"
    service.init_media(str(tmp_path / "Media"))
    monkeypatch.setattr(service.tmdb.TmdbClient, "from_config", classmethod(lambda cls: FakeTmdb()))

    planned = runner.invoke(cli, ["intake", "plan", "--path", str(incoming), "--dry-run", "--out", str(out)])
    assert planned.exit_code == 0, planned.output
    assert out.exists()
    assert runner.invoke(cli, ["intake", "plan", "skip", str(out), "0"]).exit_code == 0
    assert runner.invoke(cli, ["intake", "apply", str(out)]).exit_code == 0
