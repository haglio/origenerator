from __future__ import annotations

import json
from urllib.parse import unquote

import pytest

from origenerator import sites
from origenerator.media import MediaType
from tests.site_support import (
    VIDEO_PAGE,
    write_a_site,
    write_a_site_that_makes_videos,
    write_a_site_that_makes_videos_from_images,
)


@pytest.fixture
def options(monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)
    return sites.options_for("a-site", MediaType.IMAGE)


def _asked(address: str) -> dict:
    return json.loads(unquote(address.split("#ft=", 1)[1]))


def test_a_site_nobody_named_options_for_has_none(monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)

    assert sites.options_for("another-site", MediaType.IMAGE) is None


def test_a_sites_options_list_its_models_qualities_and_creativities(options):
    assert options.models == ("Alpha", "Beta", "Gamma")
    assert options.qualities == ("Low", "Top")
    assert options.creativities == ("Tight", "Loose")


def test_the_sizes_follow_the_model_and_the_quality(options):
    assert options.sizes_under("Alpha", "Top") == {"7:9": "700x900", "1:1": "800x800", "9:7": "900x700"}
    assert options.sizes_under("Gamma", "Low") == {"2:3": "20x30", "1:1": "25x25", "16:9": "48x27"}
    assert options.sizes_under("a model nobody listed", "Low") == {}


def test_the_styles_follow_the_model_and_a_model_can_have_none(options):
    assert options.styles_under("Gamma") == ("Default", "Sepia")
    assert options.styles_under("Beta") == ()


def test_a_record_from_before_a_model_was_renamed_asks_for_the_model_that_made_it(options):
    asked = _asked(sites.address_asking_for("a-site", MediaType.IMAGE, {"model": "Alpha"}))

    assert ["Model", "Gamma"] in asked["settings"]


def test_a_record_named_as_the_site_names_models_today_asks_for_that_model(options):
    asked = _asked(sites.address_asking_for(
        "a-site", MediaType.IMAGE, {"model": "Alpha", sites.NAMED_AS_TODAY: True}))

    assert ["Model", "Alpha"] in asked["settings"]


def test_no_style_is_asked_for_under_a_model_that_has_none(options):
    asked = _asked(sites.address_asking_for(
        "a-site", MediaType.IMAGE, {"model": "Beta", "style": "Default", sites.NAMED_AS_TODAY: True}))

    assert [label for label, _value in asked["settings"]] == ["Model"]


@pytest.fixture
def video_options(monkeypatch, tmp_path):
    write_a_site_that_makes_videos(monkeypatch, tmp_path)
    return sites.options_for("a-site", MediaType.VIDEO)


VIDEO = {"positive_prompt": "a pear rolls over a counter", "model": "Grand", "quality": "Big",
         "aspect_ratio": "16:9", "resolution": "640x360", "seed": "7", sites.NAMED_AS_TODAY: True}


def test_a_site_makes_videos_when_the_shared_settings_name_its_video_page(monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)
    assert not sites.makes("a-site", MediaType.VIDEO)

    write_a_site_that_makes_videos(monkeypatch, tmp_path)

    assert sites.makes("a-site", MediaType.VIDEO)


def test_a_video_is_asked_for_on_the_video_page_with_its_prompt_and_settings(video_options):
    address = sites.address_asking_for("a-site", MediaType.VIDEO, VIDEO)

    asked = _asked(address)
    assert address.startswith(VIDEO_PAGE + "#ft=")
    assert (asked["kind"], asked["positive"], asked["submit"]) == (
        "video", "a pear rolls over a counter", True)
    taken = [pair for pair in asked["settings"] if pair[0] in ("Model", "Aspect ratio", "Quality")]
    assert taken == [["Model", "Grand"], ["Aspect ratio", "16:9"], ["Quality", "Big"]]


def test_a_price_is_read_on_a_page_filled_with_only_the_model_the_quality_and_the_length(video_options):
    address = sites.address_pricing("a-site", MediaType.VIDEO, "Grand", "Big", "10 seconds")

    asked = _asked(address)
    assert address.startswith(VIDEO_PAGE + "#ft=")
    assert ("submit" in asked, asked["positive"], asked["negative"]) == (False, "", "")
    assert [pair for pair in asked["settings"] if pair[0] != "Created"] == [
        ["Model", "Grand"], ["Quality", "Big"], ["Duration", "10 seconds"]]


def test_the_qualities_and_the_lengths_follow_the_model(video_options):
    assert video_options.qualities_under("Swift") == ("Small", "Mid")
    assert video_options.qualities_under("Grand") == ("Mid", "Big")
    assert video_options.durations_under("Swift") == ("5 seconds",)
    assert video_options.durations_under("Grand") == ("5 seconds", "10 seconds")


def test_every_quality_is_offered_under_a_model_nobody_listed(options):
    assert options.qualities_under("a model nobody listed") == ("Low", "Top")


def test_a_video_is_asked_for_at_the_length_picked_and_at_the_shortest_when_none_was(video_options):
    picked = _asked(sites.address_asking_for("a-site", MediaType.VIDEO,
                                             {**VIDEO, sites.DURATION: "10 seconds"}))
    left = _asked(sites.address_asking_for("a-site", MediaType.VIDEO, VIDEO))

    assert ["Duration", "10 seconds"] in picked["settings"]
    assert ["Duration", "5 seconds"] in left["settings"]


def test_a_video_from_before_the_site_changed_its_geometries_is_asked_for_in_the_geometry_lying_the_same_way(
        video_options):
    tall = _asked(sites.address_asking_for("a-site", MediaType.VIDEO, {
        **VIDEO, "aspect_ratio": "7:9", "resolution": "560x720"}))
    wide = _asked(sites.address_asking_for("a-site", MediaType.VIDEO, {
        **VIDEO, "aspect_ratio": "9:7", "resolution": "720x560"}))

    assert ["Aspect ratio", "9:16"] in tall["settings"]
    assert ["Aspect ratio", "16:9"] in wide["settings"]


def test_a_video_from_before_a_model_was_renamed_is_asked_of_the_model_that_made_it(video_options):
    asked = _asked(sites.address_asking_for("a-site", MediaType.VIDEO, {
        "positive_prompt": "a pear", "model": "First Video", "quality": "Mid"}))

    assert ["Model", "Swift"] in asked["settings"]


@pytest.fixture
def from_an_image(monkeypatch, tmp_path):
    write_a_site_that_makes_videos_from_images(monkeypatch, tmp_path)
    return sites.options_for("a-site", MediaType.VIDEO, from_an_image=True)


FROM_AN_IMAGE = {"positive_prompt": "the pear rolls off the counter", "model": "First Video",
                 "quality": "Fine", "aspect_ratio": "7:9", "resolution": "560x720"}
MADE_AT = "https://cdn.example.com/made/0a1b2c3d-1111-2222-3333-444455556666.webp"


def test_a_site_makes_videos_from_images_once_the_settings_name_the_page_and_its_options(
        monkeypatch, tmp_path):
    write_a_site_that_makes_videos(monkeypatch, tmp_path)
    assert not sites.makes_videos_from_images("a-site")

    write_a_site_that_makes_videos_from_images(monkeypatch, tmp_path)

    assert sites.makes_videos_from_images("a-site")


def test_a_video_from_an_image_has_qualities_of_its_own_and_a_size_that_follows_the_image(
        from_an_image, video_options):
    assert from_an_image.qualities_under("Swift") == ("Rough", "Fine")
    assert from_an_image.geometries == ()
    assert video_options.geometries == (sites.PORTRAIT, sites.LANDSCAPE)


def test_a_site_is_asked_for_a_quality_under_the_name_its_form_gives_it_today(from_an_image):
    _address, asked = sites.asking_for_a_video_from(
        "a-site", MADE_AT, {**FROM_AN_IMAGE, "quality": "Big"})

    assert ["Quality", "Fine"] in _asked("#" + asked)["settings"]


def test_a_video_from_an_image_is_asked_for_on_the_page_that_starts_from_the_image_made(from_an_image):
    address, asked = sites.asking_for_a_video_from("a-site", MADE_AT, FROM_AN_IMAGE)

    assert address == "https://example.com/video?from=0a1b2c3d-1111-2222-3333-444455556666"
    said = _asked("#" + asked)
    assert (said["kind"], said["positive"], said["submit"]) == (
        "video", "the pear rolls off the counter", True)
    labels = [label for label, _value in said["settings"]]
    assert ["Model", "Swift"] in said["settings"]
    assert ["Quality", "Fine"] in said["settings"]
    assert "Aspect ratio" not in labels


def test_an_image_whose_address_does_not_name_it_starts_no_video(from_an_image):
    assert sites.asking_for_a_video_from("a-site", "https://cdn.example.com/a.webp", FROM_AN_IMAGE) is None


def test_a_video_is_asked_for_with_the_site_actions_picked_as_one_setting(video_options):
    address = sites.address_asking_for(
        "a-site", MediaType.VIDEO, {**VIDEO, "site_action_1": "Spin", "site_action_2": "Bow"})

    assert ["Action", "Bow, Spin"] in _asked(address)["settings"]


def test_a_video_with_no_site_action_picked_asks_for_none(video_options):
    address = sites.address_asking_for("a-site", MediaType.VIDEO, {**VIDEO, "site_action_1": ""})

    assert "Action" not in [label for label, _setting in _asked(address)["settings"]]
