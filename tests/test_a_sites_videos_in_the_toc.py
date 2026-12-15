from __future__ import annotations

import json

import pytest

from origenerator.gallery import build_gallery_tree, recorded_as_filed
from origenerator.gallery.tree import filed
from origenerator.media import MediaType
from origenerator.search import GallerySearch, model_lora_heading
from origenerator.workflows.outside import VideoKind, outside_workflow
from tests.site_support import write_a_site_that_makes_videos

FROM_TEXT = outside_workflow("a-site", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO)


@pytest.fixture(autouse=True)
def a_site_that_makes_videos(monkeypatch, tmp_path):
    write_a_site_that_makes_videos(monkeypatch, tmp_path)


def _video(prompt_id: str, model: str, action: str | None = None, **also_recorded) -> dict:
    return {"prompt_id": prompt_id, "workflow_name": FROM_TEXT, "action": action,
            "params_json": json.dumps({"positive_prompt": "a green pear", "model": model,
                                       "quality": "Mid", **also_recorded}),
            "output_files": json.dumps([{"filename": f"{prompt_id}.mp4"}])}


def _model_folders(rows: list[dict]) -> list:
    (videos,) = build_gallery_tree(rows)
    (site,) = videos.children
    return site.children


def test_a_video_made_under_a_models_old_name_is_filed_under_the_name_the_site_gives_it_today():
    folders = _model_folders([_video("one", "First Video"), _video("two", "Swift")])

    assert [folder.label for folder in folders] == ["Swift"]


def test_under_its_model_a_sites_video_is_filed_by_the_site_actions_that_made_it():
    (model,) = _model_folders([
        _video("one", "Swift"), _video("two", "Swift", "Jump"),
        _video("three", "Swift", "Jump, Spin"), _video("four", "Swift", "Spin, Jump")])

    assert [folder.label for folder in model.children] == [
        "Jump", "Jump / Spin", "(no site action)"]


def test_a_style_an_older_videos_record_holds_is_no_part_of_its_site_action_folder():
    (model,) = _model_folders([
        _video("one", "Swift", "Jump"), _video("two", "Swift", "Jump", style="Plain"),
        _video("three", "Swift", style="Plain")])

    assert [folder.label for folder in model.children] == ["Jump", "(no site action)"]


def test_a_search_result_names_a_sites_video_by_todays_model_and_its_site_actions():
    assert model_lora_heading(_video("one", "First Video", "Spin, Jump")) == "Swift  ·  Jump / Spin"


def test_a_sites_video_is_found_by_the_name_the_site_gives_its_model_today():
    search = GallerySearch()
    search.update([_video("one", "First Video", "Jump"), _video("two", "Grand")],
                  item_name=lambda _prompt_id: "")

    assert [len(search.search(words).results) for words in ("Swift", "Jump", "Grand")] == [1, 1, 1]


def test_a_record_read_a_second_time_is_not_worked_out_again():
    video = _video("one", "First Video", "Jump")
    recorded_as_filed(video)
    worked_out = filed.cache_info().misses

    again = recorded_as_filed(dict(video))

    assert (filed.cache_info().misses, json.loads(again)["model"]) == (worked_out, "Swift")
