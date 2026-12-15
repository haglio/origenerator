from __future__ import annotations

import json
from pathlib import Path

import pytest

from origenerator.db import Database, NewGeneration
from origenerator.gui.zone_items import FilesOnly, ZoneFolders, ZoneItems
from origenerator.item_names import ItemNames
from origenerator.library_views import LibraryViews
from origenerator.media import MediaType
from tests.media_files import write_mp4
from tests.places_support import places_in
from tests.thumbnail_rows import square


@pytest.fixture
def library(tmp_path):
    output_dir = tmp_path / "output"
    (output_dir / "image").mkdir(parents=True)
    (output_dir / "video").mkdir(parents=True)
    square(output_dir / "image", "red")
    Path(output_dir / "image" / "made-red.png").rename(output_dir / "image" / "pic_00001_.png")
    write_mp4(output_dir / "video" / "run_00002_.mp4")
    thumb = square(tmp_path, "blue")
    db = Database(tmp_path / "t.db")
    _row(db, "gen-pic", "image/pic_00001_.png", thumb)
    _row(db, "gen-run", "video/run_00002_.mp4", thumb)
    db.fill_in("video_seconds", {"gen-run": 65.4})
    _row(db, "gen-made", "video/made_00003_.mp4", thumb,
         params={"input_image": "image/pic_00001_.png [output]"})
    names = ItemNames.from_rows(db, db.list_generations())
    items = ZoneItems(
        db, names, LibraryViews(db),
        ZoneFolders(places=places_in(output_dir),
                    input_dir=tmp_path / "input", thumb_dir=tmp_path / "thumbs"),
        moving_preview=lambda row: None)
    return items, names, output_dir, thumb


def _row(db, prompt_id, file, thumb, params=None):
    subfolder, name = file.split("/")
    workflow = {"image": "sdxl_t2i", "video": "wan22_i2v"}[subfolder]
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name=workflow, workflow_version="v1",
                         params_json=json.dumps(params or {}), workflow_json="{}"))
    db.update_generation(prompt_id, status="completed", thumbnail_path=thumb,
                         output_files=json.dumps([{"filename": name, "subfolder": subfolder,
                                                   "type": "output"}]))


def test_a_dragged_image_lends_an_image_zone_its_file_reference(library):
    items, _names, _output_dir, _thumb = library

    assert items.lends("gen-pic", MediaType.IMAGE) == "image/pic_00001_.png [output]"
    assert items.lends("gen-pic", MediaType.VIDEO) is None


def test_a_dragged_video_lends_a_video_zone_its_own_path(library):
    items, _names, output_dir, _thumb = library

    assert items.lends("gen-run", MediaType.VIDEO) == str(output_dir / "video" / "run_00002_.mp4")
    assert items.lends("gen-run", MediaType.IMAGE) is None


def test_a_dragged_video_lends_an_image_zone_the_image_it_was_made_from(library):
    items, _names, _output_dir, _thumb = library

    assert items.lends("gen-made", MediaType.IMAGE) == "image/pic_00001_.png [output]"


def test_a_held_item_is_known_by_its_file_and_shows_its_own_thumbnails(library):
    items, names, output_dir, thumb = library

    assert items.item_of("image/pic_00001_.png [output]") == "gen-pic"
    assert items.name_of("image/pic_00001_.png [output]") == names.of("gen-pic")
    assert items.preview("image/pic_00001_.png [output]") == (thumb, None)
    assert items.item_of(str(output_dir / "video" / "run_00002_.mp4")) == "gen-run"


def test_an_image_handed_to_comfyui_as_a_copy_is_still_the_gallerys_item(library):
    items, names, _output_dir, thumb = library
    copy = "origenerator/0123456789ab/pic_00001_.png [temp]"

    assert items.item_of(copy) == "gen-pic"
    assert items.name_of(copy) == names.of("gen-pic")
    assert items.preview(copy) == (thumb, None)


def test_a_file_from_outside_is_named_by_its_file_and_shown_as_itself(library, tmp_path):
    items, _names, _output_dir, _thumb = library
    image = square(tmp_path, "green")

    assert items.item_of(image) is None
    assert items.name_of(image) == "made-green.png"
    assert items.preview(image) == (image, None)


def test_a_video_from_outside_shows_a_still_made_from_it(library, tmp_path):
    items, _names, _output_dir, _thumb = library
    video = str(write_mp4(tmp_path / "scene one.mp4"))

    still, movie = items.preview(video)

    assert movie is None
    assert Path(still).parent == tmp_path / "thumbs"
    assert Path(still).is_file()
    assert items.name_of(video) == "scene one.mp4"


def test_a_held_video_says_its_length_from_the_gallery_and_one_from_outside_from_its_file(
        library, tmp_path):
    items, _names, output_dir, _thumb = library
    outside = str(write_mp4(tmp_path / "scene one.mp4", seconds=2))

    said = [items.length_of(held) for held in (
        str(output_dir / "video" / "run_00002_.mp4"), outside,
        "image/pic_00001_.png [output]", square(tmp_path, "green"), "nowhere.mp4")]

    assert said == ["1:05", "0:02", "", "", ""]


def test_a_pasted_name_means_the_item_wearing_it(library):
    items, names, _output_dir, _thumb = library

    assert items.named(names.of("gen-run")) == "gen-run"
    assert items.named("no such name") is None


def test_with_no_gallery_a_zone_holds_files_alone(tmp_path):
    items = FilesOnly(places=places_in(tmp_path / "output"),
                      input_dir=tmp_path / "input")
    image = square(tmp_path, "red")

    assert items.lends("gen-pic", MediaType.IMAGE) is None
    assert items.named("anything") is None
    assert items.preview(image) == (image, None)
    assert items.name_of(image) == "made-red.png"
    assert items.preview("nowhere.png") == (None, None)


def test_a_video_is_the_video_behind_itself_and_an_image_from_no_video_has_none(library):
    items, _names, _output_dir, _thumb = library

    assert items.video_of("gen-run") == "gen-run"
    assert items.video_of("image/pic_00001_.png [output]") is None


def test_a_frame_picked_from_a_video_is_held_by_its_file_reference(library, monkeypatch):
    items, names, _output_dir, _thumb = library
    asked = []

    def pick_a_frame(_parent, _db, video, name, *, at, places):
        asked.append((video, name, at))
        return {"prompt_id": "frame", "output_files": json.dumps(
            [{"filename": "gen-run frame 9.jpg", "path": "C:/frames/gen-run frame 9.jpg"}])}

    monkeypatch.setattr("origenerator.gui.frame_picking.pick_a_frame", pick_a_frame)

    held = items.pick_frame("gen-run", "image/pic_00001_.png [output]")

    assert asked == [("gen-run", names.of("gen-run"), 0)]
    assert "gen-run frame 9.jpg" in (held or "")


def test_files_alone_offer_no_frames(tmp_path):
    files = FilesOnly(places=places_in(tmp_path), input_dir=tmp_path)

    assert (files.video_of("video/run.mp4"), files.pick_frame("vid", "held")) == (None, None)
