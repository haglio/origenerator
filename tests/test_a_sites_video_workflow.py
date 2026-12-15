from __future__ import annotations

import pytest

from origenerator.gallery.signatures import canonical_settings
from origenerator.media import MediaType
from origenerator.setting_advice import files_not_installed
from origenerator.sites import DURATION
from origenerator.workflows.outside import OutsideWorkflow, VideoKind
from tests.site_support import (
    write_a_site,
    write_a_site_that_makes_videos,
    write_a_site_that_makes_videos_from_images,
)

FROM_TEXT = OutsideWorkflow("a-site", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO)
FROM_AN_IMAGE = OutsideWorkflow("a-site", MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO)
RECORDED = {"positive_prompt": "a green pear on a marble counter", "model": "First Video",
            "quality": "Big", "aspect_ratio": "2:3"}


@pytest.fixture(autouse=True)
def a_site_that_makes_videos(monkeypatch, tmp_path):
    write_a_site_that_makes_videos(monkeypatch, tmp_path)


def test_a_video_from_text_is_made_on_its_site():
    assert FROM_TEXT.makes_on_its_site


def test_a_video_from_an_image_is_made_on_a_site_whose_settings_say_how(monkeypatch, tmp_path):
    assert not FROM_AN_IMAGE.makes_on_its_site
    assert FROM_AN_IMAGE.site_options is None

    write_a_site_that_makes_videos_from_images(monkeypatch, tmp_path)

    assert FROM_AN_IMAGE.makes_on_its_site
    assert FROM_AN_IMAGE.site_options.qualities_under("Swift") == ("Rough", "Fine")


def test_no_video_is_made_on_a_site_that_names_no_video_page(monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)

    assert not FROM_TEXT.makes_on_its_site
    assert FROM_TEXT.site_options is None


def test_a_longer_videos_duration_is_read_from_how_long_it_is():
    assert FROM_TEXT.what_only_its_file_says({"video_seconds": 10.04}) == {DURATION: "10 seconds"}


def test_a_video_of_the_shortest_duration_says_nothing_of_it():
    assert FROM_TEXT.what_only_its_file_says({"video_seconds": 5.2}) == {}
    assert FROM_TEXT.what_only_its_file_says({}) == {}


def test_the_shortest_duration_leaves_a_video_in_the_folder_it_had():
    before = canonical_settings(FROM_TEXT.name, RECORDED)

    assert DURATION not in before
    assert canonical_settings(FROM_TEXT.name, {**RECORDED, DURATION: ""}) == before


def test_a_longer_duration_is_a_folder_of_its_own():
    longer = canonical_settings(FROM_TEXT.name, {**RECORDED, DURATION: "10 seconds"})

    assert longer[DURATION] == "10 seconds"


def test_a_model_the_site_has_renamed_is_no_file_that_is_not_installed():
    assert files_not_installed(RECORDED, FROM_TEXT) == []


def test_a_sites_video_from_an_image_has_the_start_image_row_every_video_from_an_image_has(
        monkeypatch, tmp_path):
    write_a_site_that_makes_videos_from_images(monkeypatch, tmp_path)

    from_an_image = OutsideWorkflow("a-site", MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO)
    from_a_prompt = OutsideWorkflow("a-site", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO)

    assert from_an_image.input_params == (("input_image", "Start image"),)
    assert from_a_prompt.input_params == ()


def test_a_videos_site_actions_are_read_from_its_record_one_to_a_row():
    assert FROM_TEXT.what_only_its_file_says({"action": "Spin, Jump"}) == {
        "site_action_1": "Jump", "site_action_2": "Spin"}


def test_a_video_no_site_action_made_stays_in_the_folder_it_had():
    assert not {"site_action_1", "site_action_2"} & canonical_settings(FROM_TEXT.name, RECORDED).keys()


def test_a_site_action_the_site_has_renamed_reads_as_its_name_today():
    assert FROM_TEXT.what_only_its_file_says({"action": "Leap"}) == {"site_action_1": "Jump"}


def test_an_id_the_site_gave_a_video_made_with_no_action_reads_as_no_site_action():
    assert FROM_TEXT.what_only_its_file_says({"action": "Plain"}) == {}
    assert FROM_TEXT.what_only_its_file_says({"action": "Plain, Spin"}) == {"site_action_1": "Spin"}
