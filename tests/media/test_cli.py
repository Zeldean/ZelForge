from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from zelforge.module.media import service
from zelforge.module.media.cli import cli
from zelforge.module.media.tmdb import ApiKeyInfo, ApiKeyStatus


runner = CliRunner()


@pytest.fixture
def fake_tmdb(monkeypatch):
    class FakeClient:
        def __init__(self):
            self.searches: list[tuple[str, int | None]] = []

        def search_movie(self, query, year=None):
            self.searches.append((query, year))
            return []

        def movie_details(self, tmdb_id):
            return {"id": tmdb_id}

    client = FakeClient()
    monkeypatch.setattr(
        service.tmdb.TmdbClient, "from_config", classmethod(lambda cls, **k: client)
    )
    monkeypatch.setattr(
        service.tmdb,
        "check_api_key",
        lambda *a, **k: ApiKeyInfo(ApiKeyStatus.VALID, "env", "•••• 0000"),
    )
    return client


def test_bare_command_prints_status():
    result = runner.invoke(cli, [])
    assert result.exit_code == 0
    assert "TMDB API key" in result.output
    assert "Missing" in result.output


def test_status_command():
    result = runner.invoke(cli, ["status"])
    assert result.exit_code == 0
    assert "zelmedia" in result.output
    assert "Missing" in result.output


def test_init_creates_folders_and_prints_status(tmp_path):
    target = tmp_path / "Media"
    result = runner.invoke(cli, ["init", str(target), "--yes"])

    assert result.exit_code == 0, result.output
    assert (target / "vid" / "Movies").is_dir()
    assert "not set" in result.output
    assert "zelmedia" in result.output


def test_movies_rename_dry_run_previews_without_touching_disk(tmp_path, fake_tmdb):
    folder = tmp_path / "flicks"
    folder.mkdir()
    (folder / "The Matrix 1999.mkv").write_bytes(b"x")
    (folder / "Arrival.2016.mkv").write_bytes(b"x")

    result = runner.invoke(
        cli, ["movies", "rename", "--path", str(folder), "--dry-run"]
    )

    assert result.exit_code == 0, result.output
    assert "The_Matrix_(1999).mkv" in result.output
    assert "Arrival_(2016).mkv" in result.output
    assert (folder / "The Matrix 1999.mkv").exists()


def test_movies_rename_dry_run_hides_unchanged_and_summarises(tmp_path, fake_tmdb):
    folder = tmp_path / "flicks"
    folder.mkdir()
    (folder / "The Matrix 1999.mkv").write_bytes(b"x")
    (folder / "Blade_Runner_2049_(2017).mkv").write_bytes(b"x")

    result = runner.invoke(
        cli, ["movies", "rename", "--path", str(folder), "--dry-run"]
    )

    assert result.exit_code == 0, result.output
    # the already-canonical file is not listed line-by-line...
    assert "would rename: Blade_Runner_2049_(2017).mkv" not in result.output
    # ...but it is counted in the summary
    assert "To rename: 1" in result.output
    assert "Unchanged: 1" in result.output


def test_movies_show_unknown_ref_errors():
    result = runner.invoke(cli, ["movies", "show", "definitely-not-a-movie"])
    assert result.exit_code != 0


def test_movies_help_lists_new_commands():
    result = runner.invoke(cli, ["movies", "--help"])
    assert result.exit_code == 0
    assert "rename" in result.output
    assert "show" in result.output
    assert "enrich" in result.output


def test_series_rename_dry_run_previews_without_touching_disk(tmp_path):
    tree = tmp_path / "Shows"
    episode = tree / "Breaking Bad (2008)" / "Season 1" / "Breaking.Bad.S01E01.mkv"
    episode.parent.mkdir(parents=True)
    episode.write_bytes(b"x")

    result = runner.invoke(
        cli, ["series", "rename", "--path", str(tree), "--dry-run"]
    )

    assert result.exit_code == 0, result.output
    assert "Breaking_Bad" in result.output
    assert "would rename:" in result.output
    assert "To rename:" in result.output
    assert episode.exists()


def test_series_show_unknown_ref_errors():
    result = runner.invoke(cli, ["series", "show", "definitely-not-a-series"])
    assert result.exit_code != 0


def test_series_help_lists_new_commands():
    result = runner.invoke(cli, ["series", "--help"])
    assert result.exit_code == 0
    assert "list" in result.output
    assert "show" in result.output
    assert "enrich" in result.output


def test_prune_dry_run_previews_without_touching_disk(tmp_path, monkeypatch):
    folder = tmp_path / "Input"
    folder.mkdir()
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: folder)
    (folder / "WWW.YTS.AG.jpg").write_bytes(b"x")
    (folder / "Movie.mkv").write_bytes(b"x")

    result = runner.invoke(cli, ["intake", "prune", "--path", str(folder), "--dry-run"])

    assert result.exit_code == 0, result.output
    assert "would delete" in result.output
    assert (folder / "WWW.YTS.AG.jpg").exists()
    assert (folder / "Movie.mkv").exists()


def test_prune_bare_invocation_defaults_to_dry_run(tmp_path, monkeypatch):
    folder = tmp_path / "Input"
    folder.mkdir()
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: folder)
    (folder / "WWW.YTS.AG.jpg").write_bytes(b"x")

    result = runner.invoke(cli, ["intake", "prune", "--path", str(folder)])

    assert result.exit_code == 0, result.output
    assert "would delete" in result.output
    assert (folder / "WWW.YTS.AG.jpg").exists()


def test_prune_requires_yes_to_actually_delete(tmp_path, monkeypatch):
    folder = tmp_path / "Input"
    poster_only = folder / "JustAPoster"
    poster_only.mkdir(parents=True)
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: folder)
    (poster_only / "poster.jpg").write_bytes(b"x")

    result = runner.invoke(cli, ["intake", "prune", "--path", str(folder), "--yes"])

    assert result.exit_code == 0, result.output
    assert "deleted:" in result.output
    assert "removed:" in result.output
    assert not poster_only.exists()
    assert folder.exists()


def test_prune_yes_and_dry_run_together_still_previews(tmp_path, monkeypatch):
    folder = tmp_path / "Input"
    folder.mkdir()
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: folder)
    (folder / "junk.nfo").write_bytes(b"x")

    result = runner.invoke(cli, ["intake", "prune", "--path", str(folder), "--dry-run", "--yes"])

    assert result.exit_code == 0, result.output
    assert "would delete" in result.output
    assert (folder / "junk.nfo").exists()


def test_prune_never_deletes_readme(tmp_path, monkeypatch):
    folder = tmp_path / "Input"
    folder.mkdir()
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: folder)
    (folder / "README.md").write_bytes(b"x")
    (folder / "junk.nfo").write_bytes(b"x")

    result = runner.invoke(cli, ["intake", "prune", "--path", str(folder), "--yes"])

    assert result.exit_code == 0, result.output
    assert (folder / "README.md").exists()
    assert not (folder / "junk.nfo").exists()


def test_prune_refuses_path_outside_configured_input(tmp_path, monkeypatch):
    configured = tmp_path / "Media" / "Input"
    configured.mkdir(parents=True)
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: configured)
    outside = tmp_path / "Elsewhere"
    outside.mkdir()

    result = runner.invoke(cli, ["intake", "prune", "--path", str(outside), "--yes"])

    assert result.exit_code != 0
    assert "outside configured media.input" in result.output.lower()


def test_prune_include_libraries_removes_empty_folders_there_too(tmp_path, monkeypatch):
    input_root = tmp_path / "Input"
    input_root.mkdir()
    movies_root = tmp_path / "Movies"
    shows_root = tmp_path / "Shows"
    anime_root = tmp_path / "Anime"
    empty_season = shows_root / "Some_Show" / "Season_02"
    empty_season.mkdir(parents=True)
    movies_root.mkdir()
    anime_root.mkdir()

    def fake_get_media_path(key, override=None):
        paths = {
            "input": input_root,
            "movies": movies_root,
            "shows": shows_root,
            "anime": anime_root,
        }
        return Path(override).expanduser() if override else paths[key]

    monkeypatch.setattr(service, "get_media_path", fake_get_media_path)

    result = runner.invoke(cli, ["intake", "prune", "--yes", "--include-libraries"])

    assert result.exit_code == 0, result.output
    assert not empty_season.exists()
    assert "shows" in result.output


def test_prune_missing_folder_errors():
    result = runner.invoke(cli, ["intake", "prune", "--path", "/no/such/input/folder", "--yes"])
    assert result.exit_code != 0
