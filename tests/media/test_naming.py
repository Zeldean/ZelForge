from __future__ import annotations

from pathlib import Path

import pytest

from zelforge.module.media import naming
from zelforge.module.media.models import build_movie_filename


def test_ready_is_left_alone():
    path = Path("Blade_Runner_2049_(2017).mkv")
    analysis = naming.analyze(path)

    assert analysis.is_ready is True
    assert analysis.is_close_enough is False
    assert analysis.offline_title == "Blade Runner 2049"
    assert analysis.offline_year == 2017
    assert naming.clean_offline(path) is None


@pytest.mark.parametrize(
    "name",
    [
        "Johnny_English_(2003).mp4",
        "Johnny_English_Reborn_(2011).mp4",
        "Johnny_English_Strikes_Again_(2018).mp4",
        "Movie_Name_Extended_(2015).mp4",
    ],
)
def test_canonical_name_with_soft_words_is_ready(name):
    # A real title can contain a word ("English", "Extended") that also shows up
    # as a release tag. Only hard scene noise (resolution/codec/source) makes a
    # canonical name "not ready".
    path = Path(name)
    analysis = naming.analyze(path)

    assert analysis.is_ready is True
    assert naming.clean_offline(path) is None


def test_hard_noise_in_canonical_shape_is_not_ready():
    path = Path("Johnny_English_1080p_(2003).mkv")
    assert naming.analyze(path).is_ready is False


def test_language_tags_after_year_do_not_touch_the_title():
    target = naming.clean_offline(
        Path("Johnny.English.2003.DUBBED.HINDI.1080p.BluRay.x264-GRP.mkv")
    )
    assert target is not None
    assert target.name == "Johnny_English_(2003).mkv"


@pytest.mark.parametrize(
    "name, title, year",
    [
        ("Blade Runner 2049 (2017).mkv", "Blade Runner 2049", 2017),
        ("The Matrix 1999.mp4", "The Matrix", 1999),
        ("Arrival.2016.mkv", "Arrival", 2016),
    ],
)
def test_close_enough_reformats_to_canonical(name, title, year):
    path = Path(name)
    analysis = naming.analyze(path)

    assert analysis.is_ready is False
    assert analysis.is_close_enough is True
    assert analysis.offline_title == title
    assert analysis.offline_year == year

    reformatted = naming.reformat_close_enough(path, analysis)
    assert reformatted.name == build_movie_filename(title, year, path.suffix)


@pytest.mark.parametrize(
    "name, expected",
    [
        ("The.Matrix.1999.1080p.BluRay.x264-YIFY.mp4", "The_Matrix_(1999).mp4"),
        (
            "Blade.Runner.2049.2017.1080p.BluRay.x265-GROUP.mkv",
            "Blade_Runner_2049_(2017).mkv",
        ),
        ("[YTS.MX] Dune Part Two (2024) [1080p] [WEBRip].mkv", "Dune_Part_Two_(2024).mkv"),
        ("Inception (2010) [2160p] [4K] [BluRay] [5.1].mkv", "Inception_(2010).mkv"),
        (
            "Spider-Man.Into.the.Spider-Verse.2018.1080p.mkv",
            "Spider-Man_Into_the_Spider-Verse_(2018).mkv",
        ),
    ],
)
def test_noisy_names_clean_offline(name, expected):
    target = naming.clean_offline(Path(name))
    assert target is not None
    assert target.name == expected


def test_double_year_marks_low_confidence():
    analysis = naming.analyze(
        Path("Blade.Runner.2049.2017.1080p.BluRay.x265-GROUP.mkv")
    )
    assert analysis.year_tokens == [2049, 2017]
    assert analysis.offline_year == 2017
    assert analysis.low_confidence is True
    assert analysis.notes


def test_noisy_name_without_year_is_cleaned_not_dropped():
    path = Path("Some.Random.Clip.720p.x264.mkv")
    analysis = naming.analyze(path)
    assert analysis.offline_year is None
    assert analysis.low_confidence is True

    target = naming.clean_offline(path, analysis)
    assert target is not None
    assert target.name == "Some_Random_Clip.mkv"


def test_clean_offline_returns_none_when_name_unchanged():
    assert naming.clean_offline(Path("Some_Random_Clip.mkv")) is None


def test_illegal_chars_are_stripped():
    target = naming.clean_offline(Path("Face:Off (1997).mkv"))
    assert target is not None
    assert ":" not in target.name
    assert target.name == "FaceOff_(1997).mkv"
