from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from urllib.parse import unquote

import pytest
from app_support import haglio_settings
from PIL import Image

from origenerator import site_items, sites
from origenerator.db import Database
from origenerator.gallery.output import is_in_progress, output_file_path, parse_file_list
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.media import MediaType
from origenerator.output_places import OutputFolders
from origenerator.site_generation import Made
from origenerator.workflows.outside import VideoKind, outside_workflow
from tests.library_items import library_places
from tests.media_files import write_mp4

A_SITES_IMAGES = outside_workflow("madeup", MediaType.IMAGE)
ASKED = {"positive_prompt": "a red apple", "negative_prompt": "blurry", "model": "Made Up",
         "quality": "Base"}
WHEN_ASKED = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
WHEN_MADE = datetime(2026, 3, 1, 12, 1, tzinfo=UTC)


def _webp() -> bytes:
    held = io.BytesIO()
    Image.new("RGB", (90, 120), (200, 30, 30)).save(held, "WEBP")
    return held.getvalue()


@pytest.fixture
def library(tmp_path):
    folders = OutputFolders(library_places(tmp_path), tmp_path / "thumbs")
    return Database(tmp_path / "test.db"), folders


def test_an_image_asked_of_a_site_is_in_flight_as_that_sites_image(library):
    db, _folders = library

    prompt_id = site_items.begin(db, A_SITES_IMAGES, ASKED, now=WHEN_ASKED)

    row = db.get_generation(prompt_id)
    assert is_in_progress(row)
    assert row["status"] == GenerationStatus.RUNNING
    assert (row["source"], row["workflow_name"]) == (GenerationSource.OUTSIDE, A_SITES_IMAGES)
    assert json.loads(row["params_json"]) == ASKED
    assert row["created_at"] == "2026-03-01 12:00:00"
    assert row["completed_at"] is None


def test_what_the_site_made_is_filed_with_the_images_under_the_seed_the_site_used(library):
    db, folders = library
    prompt_id = site_items.begin(db, A_SITES_IMAGES, ASKED, now=WHEN_ASKED)

    took = site_items.take_in(db, prompt_id, Made("https://example.com/made/a.webp", seed="4242"),
                              _webp(), folders, now=WHEN_MADE)

    row = db.get_generation(prompt_id)
    assert took
    assert row["status"] == GenerationStatus.COMPLETED
    assert (row["seed"], json.loads(row["params_json"])["seed"]) == (4242, "4242")
    assert row["created_at"] == "2026-03-01 12:00:00"
    (filed,) = parse_file_list(row["output_files"])
    kept = output_file_path(filed, folders.places)
    assert kept.name == "madeup_image_00001_.webp"
    assert kept.read_bytes() == _webp()
    assert Image.open(row["thumbnail_path"]).size[0] > 0
    assert not folders.places.run(prompt_id).exists()


def test_a_sites_image_is_filed_among_the_originals_under_that_site(library, tmp_path):
    db, folders = library
    prompt_id = site_items.begin(db, A_SITES_IMAGES, ASKED, now=WHEN_ASKED)

    site_items.take_in(db, prompt_id, Made("https://example.com/made/a.webp"), _webp(), folders, now=WHEN_MADE)

    (filed,) = parse_file_list(db.get_generation(prompt_id)["output_files"])
    assert output_file_path(filed, folders.places) == (
        tmp_path / "library/items/originals/images/2D/portrait/AI/external_site/madeup/madeup_image_00001_.webp")


def test_a_video_the_site_made_is_filed_among_the_original_videos_under_that_site_with_its_length_and_thumbnails(
        library, tmp_path):
    db, folders = library
    its_videos = outside_workflow("madeup", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO)
    prompt_id = site_items.begin(db, its_videos, ASKED, now=WHEN_ASKED)
    sent = write_mp4(tmp_path / "sent.mp4", width=32, height=16, seconds=0.5).read_bytes()

    took = site_items.take_in(db, prompt_id, Made("https://example.com/made/a.mp4", seed="77"),
                              sent, folders, now=WHEN_MADE)

    row = db.get_generation(prompt_id)
    (filed,) = parse_file_list(row["output_files"])
    kept = output_file_path(filed, folders.places)
    assert (took, row["status"]) == (True, GenerationStatus.COMPLETED)
    assert kept == (
        tmp_path / "library/items/originals/videos/2D/landscape/AI/external_site/madeup/madeup_video_00001_.mp4")
    assert kept.read_bytes() == sent
    assert row["video_seconds"] == pytest.approx(0.5)
    assert Image.open(row["thumbnail_path"]).size[0] > 0
    assert (folders.thumb_dir / f"{prompt_id}_anim.webp").is_file()


def test_a_file_that_is_no_image_or_video_is_refused():
    with pytest.raises(OSError, match="no image or video"):
        site_items.kind_of(b"made-up bytes that are neither")


def test_a_second_image_from_the_site_takes_the_next_number(library):
    db, folders = library
    names = []
    for _each in range(2):
        prompt_id = site_items.begin(db, A_SITES_IMAGES, ASKED)
        site_items.take_in(db, prompt_id, Made("https://example.com/a.webp"), _webp(), folders)
        names.append(parse_file_list(db.get_generation(prompt_id)["output_files"])[0]["filename"])

    assert names == ["madeup_image_00001_.webp", "madeup_image_00002_.webp"]


def test_an_image_is_kept_as_the_kind_of_file_it_is_whatever_its_address_says(library):
    db, folders = library
    prompt_id = site_items.begin(db, A_SITES_IMAGES, ASKED)
    as_a_png = io.BytesIO()
    Image.new("RGB", (90, 120)).save(as_a_png, "PNG")

    site_items.take_in(db, prompt_id, Made("https://example.com/made/a"), as_a_png.getvalue(),
                       folders)

    assert parse_file_list(db.get_generation(prompt_id)["output_files"])[0]["filename"].endswith(
        ".png")


def test_an_image_whose_item_was_deleted_meanwhile_is_not_filed(library):
    db, folders = library
    prompt_id = site_items.begin(db, A_SITES_IMAGES, ASKED)
    db.delete_generation(prompt_id)

    assert not site_items.take_in(db, prompt_id, Made("https://example.com/a.webp"), _webp(),
                                  folders)
    assert not folders.places.library.exists()


def test_an_image_the_site_refused_is_marked_failed_with_the_reason(library):
    db, _folders = library
    prompt_id = site_items.begin(db, A_SITES_IMAGES, ASKED)

    site_items.give_up(db, prompt_id, "made-up reason")

    row = db.get_generation(prompt_id)
    assert (row["status"], row["error_message"]) == (GenerationStatus.ERROR, "made-up reason")


def test_giving_up_on_an_item_already_deleted_does_nothing(library):
    db, _folders = library

    site_items.give_up(db, "no-such-item", "made-up reason")

    assert db.get_generation("no-such-item") is None


def _settings_naming(monkeypatch, tmp_path, pages: dict):
    written = tmp_path / "haglio_settings.json"
    written.write_text(json.dumps({**haglio_settings.example_inside(tmp_path),
                                   sites.SETTING: pages}), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(written))


def test_a_site_makes_images_when_the_shared_settings_name_its_image_page(monkeypatch, tmp_path):
    _settings_naming(monkeypatch, tmp_path, {"madeup": {"image": "https://example.com/create"},
                                             "videos-only": {"video": "https://example.com/v"}})

    assert sites.makes("madeup", MediaType.IMAGE)
    assert not sites.makes("videos-only", MediaType.IMAGE)
    assert not sites.makes("another", MediaType.IMAGE)


def test_no_site_makes_images_where_the_shared_settings_name_no_pages():
    assert not sites.makes("madeup", MediaType.IMAGE)


def test_the_address_asks_the_sites_image_page_for_the_forms_settings_and_to_submit(
        monkeypatch, tmp_path):
    _settings_naming(monkeypatch, tmp_path, {"madeup": {"image": "https://example.com/create"}})

    address = sites.address_asking_for("madeup", MediaType.IMAGE, {**ASKED, "seed": 77})

    page, packed = address.split("#ft=", 1)
    asked = json.loads(unquote(packed))
    assert page == "https://example.com/create"
    assert (asked["kind"], asked["positive"], asked["negative"]) == ("image", "a red apple",
                                                                     "blurry")
    assert ["Seed", "77"] in asked["settings"]
    assert ["Quality", "Base"] in asked["settings"]
    assert asked["submit"] is True


def test_a_video_begun_with_site_actions_keeps_them_as_its_site_action_and_out_of_its_settings(library):
    db, _folders = library
    its_videos = outside_workflow("madeup", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO)

    prompt_id = site_items.begin(
        db, its_videos, {**ASKED, "site_action_1": "Spin", "site_action_2": "Bow"}, now=WHEN_ASKED)

    row = db.get_generation(prompt_id)
    assert row["action"] == "Bow, Spin"
    assert not {"site_action_1", "site_action_2"} & json.loads(row["params_json"]).keys()
