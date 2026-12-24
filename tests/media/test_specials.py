from __future__ import annotations

from pathlib import Path

from zelforge.module.media import service, series_naming
from zelforge.module.media.tmdb import ApiKeyInfo, ApiKeyStatus


class SpecialsClient:
    def search_tv(self, query, first_air_year=None):
        return [{"id": 37430, "name": "That Time I Got Reincarnated as a Slime", "original_name": "That Time I Got Reincarnated as a Slime", "first_air_date": "2018-10-02", "vote_count": 1000}]

    def tv_details(self, tv_id):
        return {"id": tv_id, "name": "That Time I Got Reincarnated as a Slime", "original_name": "That Time I Got Reincarnated as a Slime", "first_air_date": "2018-10-02", "genres": [], "networks": [], "created_by": []}

    def tv_season(self, tv_id, season_number):
        if season_number == 0:
            return {"season_number": 0, "episodes": [{"episode_number": 3, "name": "Rimuru's Glamorous Life as a Teacher, Part 1"}]}
        return {"season_number": season_number, "episodes": []}


def test_ova_with_matching_tmdb_special_routes_to_s00e_in_sibling_specials(tmp_path, monkeypatch):
    root = tmp_path / "Anime"
    source = root / "That Time I Got Reincarnated as a Slime" / "Season 1" / "Slime.S01.OVA.03.mkv"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"x")
    client = SpecialsClient()
    monkeypatch.setattr(service.tmdb.TmdbClient, "from_config", classmethod(lambda cls, **k: client))
    monkeypatch.setattr(service.tmdb, "check_api_key", lambda *a, **k: ApiKeyInfo(ApiKeyStatus.VALID, "env", "•••• 0000"))

    outcome = service.rename_series_library(root, library_kind="anime", confirm=None)

    target = root / "That_Time_I_Got_Reincarnated_as_a_Slime" / "Specials" / "That_Time_I_Got_Reincarnated_as_a_Slime_S00E03.mkv"
    assert target.exists()
    assert not source.exists()
    assert any(action.target == target and action.status == "done" for action in outcome.actions)


def test_ova_without_matching_tmdb_special_stays_in_its_original_season(tmp_path, monkeypatch):
    root = tmp_path / "Anime"
    source = root / "That Time I Got Reincarnated as a Slime" / "Season 1" / "Slime.S01.OVA.09.mkv"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"x")
    client = SpecialsClient()
    monkeypatch.setattr(service.tmdb.TmdbClient, "from_config", classmethod(lambda cls, **k: client))
    monkeypatch.setattr(service.tmdb, "check_api_key", lambda *a, **k: ApiKeyInfo(ApiKeyStatus.VALID, "env", "•••• 0000"))

    service.rename_series_library(root, library_kind="anime", confirm=None)

    assert (root / "That_Time_I_Got_Reincarnated_as_a_Slime" / "Season_01" / "Slime.S01.OVA.09.mkv").exists()
    assert not (root / "That_Time_I_Got_Reincarnated_as_a_Slime" / "Specials").exists()


def test_quality_token_after_ova_is_not_an_episode_number():
    special = series_naming.special_from_filename(Path("Show.OVA.1080p.mkv"), 1)

    assert special is not None
    assert special.number_hint is None


def test_unverified_stored_tmdb_id_does_not_authorize_special_routing(tmp_path):
    folder = tmp_path / "Show"
    source = folder / "Season_01" / "Show.OVA.03.mkv"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"x")
    analysis = series_naming.analyze(folder)

    class Client:
        def tv_season(self, tv_id, season):
            return {"season_number": 0, "episodes": [{"episode_number": 3}]}

    numbers = service._confirmed_special_numbers(
        analysis, None, {"tmdb_id": 1, "match": {"verified": False}}, Client()
    )

    assert numbers == {}


def test_special_word_in_a_normal_sxxexx_episode_is_not_reclassified(tmp_path):
    folder = tmp_path / "Show"
    episode = folder / "Season_01" / "Show.S01E03.A.Special.Episode.mkv"
    episode.parent.mkdir(parents=True)
    episode.write_bytes(b"x")

    analysis = series_naming.analyze(folder)

    assert analysis.special_files == []
    assert analysis.season_episode_files[1][0].episode == 3


def test_underscore_delimited_ova_is_detected_with_its_number():
    special = series_naming.special_from_filename(Path("Show_OVA_03.mkv"), 1)

    assert special is not None
    assert special.number_hint == 3
