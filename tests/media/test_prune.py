from __future__ import annotations

import pytest

from zelforge.module.media import service


def _touch(path, content=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def test_prune_deletes_non_video_files_and_keeps_videos(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)
    _touch(root / "Movie.Title.2024.mkv")
    _touch(root / "WWW.YTS.AG.jpg")
    _touch(root / "Movie.Title.2024.nfo")

    actions = service.prune_input(str(root), dry_run=False)

    assert (root / "Movie.Title.2024.mkv").exists()
    assert not (root / "WWW.YTS.AG.jpg").exists()
    assert not (root / "Movie.Title.2024.nfo").exists()

    deleted = {a.source.name for a in actions if a.action == "delete"}
    assert deleted == {"WWW.YTS.AG.jpg", "Movie.Title.2024.nfo"}


def test_prune_preserves_subfolder_structure_for_folders_with_videos(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)
    show = root / "Some Show S01"
    _touch(show / "Some.Show.S01E01.mkv")
    _touch(show / "Some.Show.S01E01.srt")
    _touch(show / "poster.jpg")

    service.prune_input(str(root), dry_run=False)

    assert show.is_dir()
    assert (show / "Some.Show.S01E01.mkv").exists()
    assert not (show / "Some.Show.S01E01.srt").exists()
    assert not (show / "poster.jpg").exists()


def test_prune_removes_folders_left_empty_after_pruning(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)
    empty_after = root / "JustAPoster"
    _touch(empty_after / "poster.jpg")
    nested_empty = root / "Outer" / "Inner"
    _touch(nested_empty / "notes.txt")

    service.prune_input(str(root), dry_run=False)

    assert not empty_after.exists()
    assert not (root / "Outer").exists()
    assert root.exists()


def test_prune_does_not_remove_folders_that_still_have_a_video(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)
    show = root / "Some Show S01"
    _touch(show / "Some.Show.S01E01.mkv")
    _touch(show / "poster.jpg")

    service.prune_input(str(root), dry_run=False)

    assert show.is_dir()
    assert (show / "Some.Show.S01E01.mkv").exists()


def test_prune_never_deletes_a_readme_any_extension_or_case(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)
    _touch(root / "README.md")
    _touch(root / "readme.txt")
    _touch(root / "ReadMe")
    _touch(root / "junk.nfo")

    service.prune_input(str(root), dry_run=False)

    assert (root / "README.md").exists()
    assert (root / "readme.txt").exists()
    assert (root / "ReadMe").exists()
    assert not (root / "junk.nfo").exists()
    assert root.exists()


def test_prune_readme_keeps_its_folder_from_being_removed(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)
    keep = root / "KeepMe"
    _touch(keep / "README.md")
    _touch(keep / "junk.nfo")

    service.prune_input(str(root), dry_run=False)

    assert keep.is_dir()
    assert (keep / "README.md").exists()
    assert not (keep / "junk.nfo").exists()


def test_prune_dry_run_touches_nothing(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)
    _touch(root / "WWW.YTS.AG.jpg")
    empty_after = root / "JustAPoster"
    _touch(empty_after / "poster.jpg")

    actions = service.prune_input(str(root), dry_run=True)

    assert (root / "WWW.YTS.AG.jpg").exists()
    assert (empty_after / "poster.jpg").exists()
    assert all(a.status == "planned" for a in actions)
    deleted = {a.source.name for a in actions if a.action == "delete"}
    assert "WWW.YTS.AG.jpg" in deleted
    rmdir = {a.source.name for a in actions if a.action == "rmdir"}
    assert "JustAPoster" in rmdir


def test_prune_dry_run_cascades_nested_empty_folders_without_touching_disk(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)
    nested = root / "Outer" / "Inner"
    _touch(nested / "poster.jpg")

    actions = service.prune_input(str(root), dry_run=True)

    assert (nested / "poster.jpg").exists()
    assert nested.is_dir()
    assert (root / "Outer").is_dir()
    rmdir = {a.source for a in actions if a.action == "rmdir"}
    assert nested in rmdir
    assert (root / "Outer") in rmdir


def test_prune_defaults_to_media_input_path(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    _touch(root / "WWW.YTS.AG.jpg")
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)

    actions = service.prune_input(dry_run=False)

    assert not (root / "WWW.YTS.AG.jpg").exists()
    assert len(actions) == 1


def test_prune_missing_folder_raises_value_error(tmp_path, monkeypatch):
    configured = tmp_path / "Input"
    configured.mkdir()
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: configured)
    missing = configured / "does-not-exist"

    with pytest.raises(ValueError, match="(?i)does not exist"):
        service.prune_input(str(missing))


def test_prune_refuses_a_path_outside_configured_media_input(tmp_path, monkeypatch):
    configured = tmp_path / "Media" / "Input"
    configured.mkdir(parents=True)
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: configured)

    outside = tmp_path / "Somewhere" / "Else"
    outside.mkdir(parents=True)
    _touch(outside / "not_yours.txt")

    with pytest.raises(ValueError, match="(?i)outside configured media.input"):
        service.prune_input(str(outside))

    assert (outside / "not_yours.txt").exists()


def test_prune_allows_a_subfolder_of_configured_media_input(tmp_path, monkeypatch):
    configured = tmp_path / "Media" / "Input"
    sub = configured / "batch-1"
    _touch(sub / "junk.nfo")
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: configured)

    actions = service.prune_input(str(sub), dry_run=False)

    assert not (sub / "junk.nfo").exists()
    assert any(a.action == "delete" for a in actions)


def test_prune_library_empty_dirs_removes_only_empty_folders(tmp_path, monkeypatch):
    movies_root = tmp_path / "Movies"
    shows_root = tmp_path / "Shows"
    anime_root = tmp_path / "Anime"
    empty_show_season = shows_root / "Some_Show" / "Season_02"
    empty_show_season.mkdir(parents=True)
    kept_show_season = shows_root / "Some_Show" / "Season_01"
    _touch(kept_show_season / "Some_Show_S01E01.mkv")
    (anime_root / "Empty_Anime").mkdir(parents=True)
    movies_root.mkdir()

    def fake_get_media_path(key, override=None):
        return {"movies": movies_root, "shows": shows_root, "anime": anime_root}[key]

    monkeypatch.setattr(service, "get_media_path", fake_get_media_path)

    results = service.prune_library_empty_dirs(dry_run=False)

    assert not empty_show_season.exists()
    assert not (anime_root / "Empty_Anime").exists()
    assert kept_show_season.is_dir()
    assert (kept_show_season / "Some_Show_S01E01.mkv").exists()
    assert movies_root.is_dir()
    assert set(results) == {"movies", "shows", "anime"}


def test_prune_library_empty_dirs_dry_run_touches_nothing(tmp_path, monkeypatch):
    shows_root = tmp_path / "Shows"
    empty_season = shows_root / "Some_Show" / "Season_02"
    empty_season.mkdir(parents=True)

    def fake_get_media_path(key, override=None):
        return {"movies": tmp_path / "Movies", "shows": shows_root, "anime": tmp_path / "Anime"}[key]

    monkeypatch.setattr(service, "get_media_path", fake_get_media_path)

    results = service.prune_library_empty_dirs(dry_run=True)

    assert empty_season.exists()
    assert any(a.source == empty_season for a in results["shows"])
    assert all(a.status == "planned" for a in results["shows"])


def test_prune_library_empty_dirs_never_deletes_files(tmp_path, monkeypatch):
    movies_root = tmp_path / "Movies"
    _touch(movies_root / "A_Movie_(2020).mkv")

    def fake_get_media_path(key, override=None):
        return {"movies": movies_root, "shows": tmp_path / "Shows", "anime": tmp_path / "Anime"}[key]

    monkeypatch.setattr(service, "get_media_path", fake_get_media_path)

    results = service.prune_library_empty_dirs(dry_run=False)

    assert (movies_root / "A_Movie_(2020).mkv").exists()
    assert results["movies"] == []
