from __future__ import annotations

from zelforge.module.media import service


def _touch(path, content=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def test_prune_deletes_non_video_files_and_keeps_videos(tmp_path):
    root = tmp_path / "Input"
    _touch(root / "Movie.Title.2024.mkv")
    _touch(root / "WWW.YTS.AG.jpg")
    _touch(root / "Movie.Title.2024.nfo")

    actions = service.prune_input(str(root))

    assert (root / "Movie.Title.2024.mkv").exists()
    assert not (root / "WWW.YTS.AG.jpg").exists()
    assert not (root / "Movie.Title.2024.nfo").exists()

    deleted = {a.source.name for a in actions if a.action == "delete"}
    assert deleted == {"WWW.YTS.AG.jpg", "Movie.Title.2024.nfo"}


def test_prune_preserves_subfolder_structure_for_folders_with_videos(tmp_path):
    root = tmp_path / "Input"
    show = root / "Some Show S01"
    _touch(show / "Some.Show.S01E01.mkv")
    _touch(show / "Some.Show.S01E01.srt")
    _touch(show / "poster.jpg")

    service.prune_input(str(root))

    assert show.is_dir()
    assert (show / "Some.Show.S01E01.mkv").exists()
    assert not (show / "Some.Show.S01E01.srt").exists()
    assert not (show / "poster.jpg").exists()


def test_prune_removes_folders_left_empty_after_pruning(tmp_path):
    root = tmp_path / "Input"
    empty_after = root / "JustAPoster"
    _touch(empty_after / "poster.jpg")
    nested_empty = root / "Outer" / "Inner"
    _touch(nested_empty / "readme.txt")

    service.prune_input(str(root))

    assert not empty_after.exists()
    assert not (root / "Outer").exists()
    assert root.exists()


def test_prune_does_not_remove_folders_that_still_have_a_video(tmp_path):
    root = tmp_path / "Input"
    show = root / "Some Show S01"
    _touch(show / "Some.Show.S01E01.mkv")
    _touch(show / "poster.jpg")

    service.prune_input(str(root))

    assert show.is_dir()
    assert (show / "Some.Show.S01E01.mkv").exists()


def test_prune_dry_run_touches_nothing(tmp_path):
    root = tmp_path / "Input"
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


def test_prune_defaults_to_media_input_path(tmp_path, monkeypatch):
    root = tmp_path / "Input"
    _touch(root / "WWW.YTS.AG.jpg")
    monkeypatch.setattr(service, "get_media_path", lambda key, override=None: root)

    actions = service.prune_input()

    assert not (root / "WWW.YTS.AG.jpg").exists()
    assert len(actions) == 1


def test_prune_missing_folder_raises_value_error(tmp_path):
    missing = tmp_path / "does-not-exist"
    try:
        service.prune_input(str(missing))
    except ValueError as error:
        assert "does not exist" in str(error).lower()
    else:
        raise AssertionError("expected ValueError for a missing input folder")
