from __future__ import annotations

import json

from app_support import library_layout

from origenerator import library_homes
from origenerator.library_homes import WorkflowFolders


def _home_of(tmp_path, **given):
    given = {"workflow_name": "alpha_i2v", "shown_as": "Alpha I2V", "videos_are_kept_among": "videos",
             "geometry_of": lambda saved: "portrait", **given}
    return library_homes.home_of_what_a_workflow_makes(
        folders=WorkflowFolders(tmp_path / "workflow_folders.json"), **given)


def test_a_video_is_kept_among_the_originals_under_its_geometry_and_its_workflows_folder(tmp_path):
    home_of = _home_of(tmp_path)

    assert home_of("video", tmp_path / "video one.mp4") == (
        "items/originals/videos/2D/portrait/AI/origenerator/Alpha_I2V")


def test_an_image_is_kept_among_the_images_whatever_the_workflows_videos_are(tmp_path):
    home_of = _home_of(tmp_path, videos_are_kept_among="flicks", geometry_of=lambda saved: "landscape")

    assert home_of("image", tmp_path / "image one.png") == (
        "items/originals/images/2D/landscape/AI/origenerator/Alpha_I2V")
    assert home_of("video", tmp_path / "flick one.mp4") == (
        "items/originals/flicks/2D/landscape/AI/origenerator/Alpha_I2V")


def test_an_enhanced_image_is_kept_among_the_enhanced_in_the_folders_of_the_image_it_was_enhanced_from(tmp_path):
    enhanced_from = tmp_path / "items/originals/images/2D/landscape/AI/external_site/a_site/image one.png"
    home_of = _home_of(tmp_path, workflow_name="image_enhance", shown_as="Enhance", enhanced_from=enhanced_from)

    assert home_of("image", tmp_path / "enhanced one.png") == (
        "items/enhanced/images/2D/landscape/AI/external_site/a_site")


def test_an_enhancement_of_an_image_outside_the_library_is_kept_among_the_enhanced_under_its_own_workflow(tmp_path):
    home_of = _home_of(tmp_path, workflow_name="image_enhance", shown_as="Enhance",
                       stage="enhanced", enhanced_from=tmp_path / "dropped in" / "image one.png")

    assert home_of("image", tmp_path / "enhanced one.png") == (
        "items/enhanced/images/2D/portrait/AI/origenerator/Enhance")


def test_a_file_whose_geometry_cannot_be_measured_is_kept_as_landscape(tmp_path):
    assert "/landscape/" in _home_of(tmp_path, geometry_of=lambda saved: None)("video", tmp_path / "video one.mp4")


def test_a_sound_or_a_funscript_stays_in_the_folder_its_kind_names(tmp_path):
    home_of = _home_of(tmp_path)

    assert [home_of(kind, tmp_path / "saved") for kind in ("audio", "funscript")] == ["audio", "funscript"]


def test_a_workflow_keeps_its_first_folder_when_the_app_shows_it_under_a_new_name(tmp_path):
    folders = WorkflowFolders(tmp_path / "workflow_folders.json")

    assert folders.of("alpha_i2v", shown_as="Alpha I2V: fast") == "Alpha_I2V__fast"
    assert folders.of("alpha_i2v", shown_as="Renamed") == "Alpha_I2V__fast"
    assert json.loads((tmp_path / "workflow_folders.json").read_text(encoding="utf-8")) == {
        "alpha_i2v": "Alpha_I2V__fast"}


def test_a_saved_video_is_measured_by_its_frame_and_a_file_that_cannot_be_read_has_no_geometry(tmp_path, monkeypatch):
    monkeypatch.setattr(library_homes, "video_frame_size", lambda saved: (9, 16))
    not_an_image = tmp_path / "image one.png"
    not_an_image.write_bytes(b"no image")

    assert library_homes.geometry_of_a_saved_file(tmp_path / "video one.mp4") == "portrait"
    assert library_homes.geometry_of_a_saved_file(not_an_image) is None


def test_a_sites_image_is_kept_among_the_originals_under_that_site_and_nothing_else_of_its_is_moved(tmp_path):
    home_of = library_homes.home_of_a_sites_items("a-site", geometry_of=lambda saved: "portrait")

    assert (home_of("image", tmp_path / "a.webp"), home_of("audio", tmp_path / "a.mp3")) == (
        "items/originals/images/2D/portrait/AI/external_site/a-site", "audio")


def test_a_sites_video_is_kept_among_the_original_videos_under_that_site(tmp_path):
    home_of = library_homes.home_of_a_sites_items("a-site", geometry_of=lambda saved: "landscape")

    assert home_of("video", tmp_path / "a.mp4") == (
        "items/originals/videos/2D/landscape/AI/external_site/a-site")


def test_only_a_video_filed_under_enhanced_is_an_enhanced_version(tmp_path):
    items = tmp_path / library_layout.ITEMS
    enhanced = items / library_layout.ENHANCED / "videos" / "2D" / "portrait" / "AI" / "origenerator" / "W" / "a__topaz.mp4"
    original = items / library_layout.ORIGINALS / "videos" / "2D" / "portrait" / "AI" / "origenerator" / "W" / "a_.mp4"
    assert [library_homes.is_an_enhanced_version(video) for video in (enhanced, original, tmp_path / "elsewhere.mp4")] \
        == [True, False, False]
