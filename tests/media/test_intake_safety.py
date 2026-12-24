from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from zelforge.module.media import service, storage
from zelforge.module.media.cli import cli


runner = CliRunner()


def _verified_item(source: Path, destination: Path, *, media_type: str = "movie", tmdb_id: int = 1) -> dict:
    return {
        "source": str(source),
        "source_relative": source.name,
        "destination": str(destination),
        "media_type": media_type,
        "library_kind": "movies" if media_type == "movie" else "shows",
        "tmdb_id": tmdb_id,
        "canonical_title": "Example",
        "confidence": 0.99,
        "validation_state": "verified",
        "classification_reason": "test",
        "selected": True,
    }


def _plan(input_root: Path, *items: dict) -> dict:
    return {"schema_version": 1, "kind": "zelmedia-intake-plan", "created_at": "now", "input_root": str(input_root), "items": list(items)}


def test_apply_rejects_source_path_traversal_without_moving_file(tmp_path):
    service.init_media(str(tmp_path / "Media"))
    input_root = tmp_path / "input"
    input_root.mkdir()
    victim = tmp_path / "victim.mkv"
    victim.write_bytes(b"x")
    target = service.get_media_path("movies") / "Example_(2020).mkv"
    plan_path = tmp_path / "plan.json"
    item = _verified_item(input_root / ".." / "victim.mkv", target)
    service.save_intake_plan(_plan(input_root, item), plan_path)

    with pytest.raises(ValueError, match="outside plan input root"):
        service.apply_intake_plan(plan_path)

    assert victim.exists() and not target.exists()


def test_apply_rejects_destination_path_traversal_without_moving_file(tmp_path):
    service.init_media(str(tmp_path / "Media"))
    input_root = tmp_path / "input"
    input_root.mkdir()
    source = input_root / "Example.mkv"
    source.write_bytes(b"x")
    escape = service.get_media_path("movies") / ".." / "escaped.mkv"
    plan_path = tmp_path / "plan.json"
    service.save_intake_plan(_plan(input_root, _verified_item(source, escape)), plan_path)

    with pytest.raises(ValueError, match="destination outside configured library"):
        service.apply_intake_plan(plan_path)

    assert source.exists() and not escape.exists()


def test_apply_rejects_source_symlink_escape_without_moving_file(tmp_path):
    service.init_media(str(tmp_path / "Media"))
    input_root = tmp_path / "input"
    input_root.mkdir()
    victim = tmp_path / "victim.mkv"
    victim.write_bytes(b"x")
    source = input_root / "linked.mkv"
    source.symlink_to(victim)
    target = service.get_media_path("movies") / "Example_(2020).mkv"
    plan_path = tmp_path / "plan.json"
    service.save_intake_plan(_plan(input_root, _verified_item(source, target)), plan_path)

    with pytest.raises(ValueError, match="outside plan input root"):
        service.apply_intake_plan(plan_path)

    assert victim.exists() and not target.exists()


def test_flag_preflights_all_selectors_before_any_move(tmp_path):
    service.init_media(str(tmp_path / "Media"))
    input_root = tmp_path / "input"
    input_root.mkdir()
    source = input_root / "Unknown.mkv"
    source.write_bytes(b"x")
    plan_path = tmp_path / "plan.json"
    item = _verified_item(source, service.get_media_path("movies") / "Example_(2020).mkv")
    service.save_intake_plan(_plan(input_root, item), plan_path)

    with pytest.raises(ValueError, match="No plan item matches"):
        service.flag_intake_plan_items(plan_path, ["0", "does-not-exist"])

    assert source.exists()
    assert service.load_intake_plan(plan_path)["items"][0]["source"] == str(source)


def test_flag_rejects_blank_and_duplicate_selectors(tmp_path):
    service.init_media(str(tmp_path / "Media"))
    input_root = tmp_path / "input"
    input_root.mkdir()
    source = input_root / "Unknown.mkv"
    source.write_bytes(b"x")
    plan_path = tmp_path / "plan.json"
    service.save_intake_plan(_plan(input_root, _verified_item(source, service.get_media_path("movies") / "Example_(2020).mkv")), plan_path)

    with pytest.raises(ValueError, match="Selector cannot be blank"):
        service.flag_intake_plan_items(plan_path, [""])
    with pytest.raises(ValueError, match="more than once"):
        service.flag_intake_plan_items(plan_path, ["0", "0"])
    assert source.exists()


def test_apply_preflights_duplicate_destinations_before_any_move(tmp_path):
    service.init_media(str(tmp_path / "Media"))
    input_root = tmp_path / "input"
    input_root.mkdir()
    left = input_root / "left.mkv"
    right = input_root / "right.mkv"
    left.write_bytes(b"x")
    right.write_bytes(b"x")
    target = service.get_media_path("movies") / "Example_(2020).mkv"
    plan_path = tmp_path / "plan.json"
    service.save_intake_plan(_plan(input_root, _verified_item(left, target), _verified_item(right, target, tmdb_id=2)), plan_path)

    with pytest.raises(ValueError, match="same destination"):
        service.apply_intake_plan(plan_path)

    assert left.exists() and right.exists() and not target.exists()


def test_apply_rolls_back_if_later_revalidation_fails(tmp_path, monkeypatch):
    service.init_media(str(tmp_path / "Media"))
    input_root = tmp_path / "input"
    input_root.mkdir()
    first = input_root / "first.mkv"
    second = input_root / "second.mkv"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    plan_path = tmp_path / "plan.json"
    first_target = service.get_media_path("movies") / "First_(2020).mkv"
    second_target = service.get_media_path("movies") / "Second_(2020).mkv"
    service.save_intake_plan(_plan(input_root, _verified_item(first, first_target), _verified_item(second, second_target, tmdb_id=2)), plan_path)

    original_validate = service._validate_intake_item
    calls = 0

    def fail_second_apply(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 4:  # two preflight calls, first direct-before-move, then second
            return "destination exists"
        return original_validate(*args, **kwargs)

    monkeypatch.setattr(service, "_validate_intake_item", fail_second_apply)
    with pytest.raises(ValueError, match="Plan changed before apply"):
        service.apply_intake_plan(plan_path)

    assert first.exists() and second.exists()
    assert not first_target.exists() and not second_target.exists()
    assert storage.load_media_records_data()["media_records"] == []


def test_movie_and_episodic_records_with_same_tmdb_id_do_not_collide():
    storage.upsert_media_record({"media_type": "movie", "library_kind": "movies", "tmdb_id": 42, "canonical_title": "Movie", "installed_path": "/movies/Movie.mkv", "match_confidence": 0.9, "verified": True})
    storage.upsert_media_record({"media_type": "episodic", "library_kind": "anime", "tmdb_id": 42, "canonical_title": "Series", "installed_path": "/anime/Series", "match_confidence": 0.9, "verified": True})

    assert storage.find_verified_media_record("movie", 42)["library_kind"] == "movies"
    assert storage.find_verified_media_record("episodic", 42)["library_kind"] == "anime"
    assert len(storage.load_media_records_data()["media_records"]) == 2


def test_plan_refuses_to_overwrite_existing_output_without_flag(tmp_path):
    target = tmp_path / "plan.json"
    target.write_text('{"keep": true}\n')

    with pytest.raises(ValueError, match="already exists"):
        service.save_intake_plan(_plan(tmp_path), target)

    service.save_intake_plan(_plan(tmp_path), target, overwrite=True)
    assert json.loads(target.read_text())["kind"] == "zelmedia-intake-plan"


def test_plan_cli_requires_overwrite_for_existing_output(tmp_path):
    incoming = tmp_path / "input"
    incoming.mkdir()
    out = tmp_path / "plan.json"
    out.write_text("old")

    result = runner.invoke(cli, ["intake", "plan", "--path", str(incoming), "--out", str(out)])

    assert result.exit_code != 0
    assert out.read_text() == "old"
