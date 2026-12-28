from __future__ import annotations

import json

import pytest
from app_support.gallery_records import TITLE_KEY

from origenerator import gallery
from origenerator.db import Database, NewGeneration
from origenerator.item_names import ItemNames, names_shown
from origenerator.row_readings import RowReadings
from origenerator.workflows.non_ai import non_ai_workflow


def _image(prompt_id: str, id_: int, prompt: str = "a red kite", **extra) -> dict:
    return {
        "id": id_, "prompt_id": prompt_id, "workflow_name": "sdxl_t2i",
        "workflow_version": "v1", "status": "completed", "source": "generated",
        "seed": id_, "params_json": json.dumps({"positive_prompt": prompt, "seed": id_}),
        "output_files": json.dumps([{"filename": f"{prompt_id}.png", "subfolder": ""}]),
        **extra,
    }


def _code(row: dict) -> str:
    return gallery.folder_id(gallery.settings_folder_key(row))


def test_each_item_is_named_by_its_folder_and_the_order_it_was_made_in_there(db):
    first, second = _image("gen-one", 1), _image("gen-two", 2)
    elsewhere = _image("gen-three", 3, prompt="a blue kite")
    names = ItemNames(db)

    names.take([elsewhere, second, first], [], {})

    assert [names.of(row["prompt_id"]) for row in (first, second, elsewhere)] == [
        f"{_code(first)} 000", f"{_code(first)} 001", f"{_code(elsewhere)} 000"]


def test_an_item_still_being_made_already_wears_the_name_it_keeps(db):
    finished = _image("gen-one", 1)
    on_its_way = _image("gen-two", 2, status="running", output_files=None)
    names = ItemNames(db)

    names.take([on_its_way, finished], [], {})
    assert names.of("gen-two") == f"{_code(finished)} 001", (
        "a tile being generated shows the item's name, like any other tile (his ruling, 2026-11-19)")

    names.take([{**on_its_way, "status": "completed",
                 "output_files": finished["output_files"].replace("gen-one", "gen-two")},
                finished], [], {})
    assert names.of("gen-two") == f"{_code(finished)} 001"


def test_a_run_canceled_before_it_finished_leaves_its_number_to_the_next_item(db):
    finished = _image("gen-one", 1)
    canceled = _image("gen-two", 2, status="pending", output_files=None)
    db.insert_rows([{**canceled, "workflow_json": "{}"}])
    names = ItemNames(db)
    names.take([canceled, finished], [], {})

    db.delete_generation("gen-two")
    names.take([_image("gen-three", 3), finished], [], {})

    assert names.of("gen-three") == f"{_code(finished)} 001", (
        "a seed Populate throws away is no item, so it leaves no gap in the count")


def test_items_brought_in_after_they_were_made_are_numbered_by_when_they_were_made(db):
    made_last = _image("gen-one", 1, created_at="2025-06-01 00:00:00")
    made_first = _image("gen-two", 2, created_at="2025-01-01 00:00:00")
    names = ItemNames(db)

    names.take([made_first, made_last], [], {})

    assert (names.of("gen-two"), names.of("gen-one")) == (
        f"{_code(made_first)} 000", f"{_code(made_first)} 001")


def test_an_item_keeps_its_name_after_an_older_one_is_deleted_for_good(db):
    first, second = _image("gen-one", 1), _image("gen-two", 2)
    ItemNames(db).take([second, first], [], {})
    after_a_restart = ItemNames(db)

    after_a_restart.take([second], [], {})

    assert after_a_restart.of("gen-two") == f"{_code(second)} 001"


def test_an_item_in_the_trash_keeps_its_place_in_the_count(db):
    trashed, kept = _image("gen-one", 1), _image("gen-two", 2)
    names = ItemNames(db)

    names.take([kept], [trashed], {})

    assert (names.of("gen-one"), names.of("gen-two")) == (
        f"{_code(trashed)} 000", f"{_code(kept)} 001")


def _stored(db: Database, row: dict) -> dict:
    db.insert_generation(NewGeneration(prompt_id=row["prompt_id"], workflow_name=row["workflow_name"],
                         workflow_version=row["workflow_version"], seed=row["seed"],
                         params_json=row["params_json"], workflow_json="{}"))
    db.update_generation(row["prompt_id"], status="completed", output_files=row["output_files"])
    return db.get_generation(row["prompt_id"])


def test_read_straight_from_the_database_the_trash_keeps_its_place_too(db):
    trashed = _stored(db, _image("gen-one", 1))
    kept = _stored(db, _image("gen-two", 2))
    db.record_trashed("gen-one", trashed, {"moves": [], "subdir": None})
    db.delete_generation("gen-one")

    names = ItemNames.from_rows(db, db.list_generations())

    assert names.of("gen-two") == f"{_code(kept)} 001"


def test_names_every_one_of_which_is_recorded_are_read_without_working_out_the_whole_gallery(
        db, monkeypatch):
    item, titled = _stored(db, _image("gen-one", 1)), _stored(db, _image("gen-two", 2))
    db.set_workflow_name("gen-two", non_ai_workflow("sample"))
    db.set_params_json("gen-two", json.dumps({TITLE_KEY: "Jane Doe in video one"}))
    rows = db.list_generations()
    shown = ItemNames.from_rows(db, rows)
    monkeypatch.setattr(ItemNames, "from_rows", lambda *_asked: pytest.fail("worked out again"))

    names = names_shown(db, rows, rows)

    assert names == {row["prompt_id"]: shown.of(row["prompt_id"]) for row in (item, titled)}
    assert names["gen-two"] == "Jane Doe in video one"


def test_an_item_with_no_name_recorded_yet_is_given_the_one_it_keeps(db):
    item = _stored(db, _image("gen-one", 1))

    names = names_shown(db, db.list_generations(), [item])

    assert names == {"gen-one": f"{_code(item)} 000"}
    assert list(db.list_item_numbers()) == ["gen-one"]


@pytest.mark.parametrize("not_an_item", [
    {"status": "error", "output_files": None},
    {"source": "base_render"},
], ids=["failed", "a base render repairing an image"])
def test_neither_a_failed_run_nor_a_repair_takes_a_number(db, not_an_item):
    other, item = _image("gen-one", 1, **not_an_item), _image("gen-two", 2)
    names = ItemNames(db)

    names.take([item, other], [], {})

    assert (names.of("gen-one"), names.of("gen-two")) == ("", f"{_code(item)} 000")


def test_a_name_leads_back_to_the_item_wearing_it(db):
    first, second = _image("gen-one", 1), _image("gen-two", 2)
    names = ItemNames(db)
    names.take([second, first], [], {})

    assert names.prompt_id_of(f"{_code(second)} 001") == "gen-two"
    assert names.prompt_id_of(f"{_code(second)} 002") is None


def test_the_names_are_a_new_version_only_when_one_of_them_changes(db):
    first, second = _image("gen-one", 1), _image("gen-two", 2)
    names = ItemNames(db)
    names.take([first], [], {})
    before = names.version

    names.take([first], [], {})
    unchanged = names.version
    names.take([second, first], [], {})

    assert unchanged == before
    assert names.version != before


def test_names_taken_again_work_out_the_folder_of_only_the_rows_that_changed(db, monkeypatch):
    first, second = _image("gen-one", 1), _image("gen-two", 2)
    asked = []
    real = gallery.settings_folder_key
    monkeypatch.setattr(gallery, "settings_folder_key",
                        lambda row, *index: asked.append(row["prompt_id"]) or real(row, *index))
    names, index = ItemNames(db), {}
    readings = RowReadings()
    names.take([second, first], [], index, readings)
    asked.clear()
    changed = _image("gen-two", 2, prompt="a blue kite")

    names.take([changed, first], [], index, RowReadings(readings))

    assert asked == ["gen-two"]


def test_each_name_is_found_by_the_name_of_the_file_its_item_was_made_as(db):
    made = _image("gen-one", 1, output_files=json.dumps([{"filename": "Wan_Loop_00042_-audio.mp4"}]))
    brought_in = _image("gen-two", 2, output_files=json.dumps(
        [{"filename": "", "library_path": "C:/library/videos/an example clip (2).mp4"}]))
    names = ItemNames(db)
    naming = names.work_out([made, brought_in], [], {})

    assert naming.by_file == {
        "wan_loop_00042_": naming.of("gen-one"), "an example clip": naming.of("gen-two")}


def test_a_word_saved_in_an_items_record_changing_renames_no_item(db):
    saved = [_image("gen-one", 1), _image("gen-two", 2, prompt="a blue kite"), _image("gen-three", 3)]
    names_before = ItemNames(db)
    names_before.take(list(reversed(saved)), [], {})
    reworded = [{**row, "workflow_name": "sdxl_t2i_renamed"} for row in saved]

    after_a_restart = ItemNames(db)
    after_a_restart.take(list(reversed(reworded)), [], {})

    assert [after_a_restart.of(row["prompt_id"]) for row in saved] == [
        names_before.of(row["prompt_id"]) for row in saved]


def test_an_item_made_after_a_saved_word_changed_is_named_by_its_folder_as_it_reads_now(db):
    first = _image("gen-one", 1)
    ItemNames(db).take([first], [], {})
    reworded = {**first, "workflow_name": "sdxl_t2i_renamed"}
    newcomer = _image("gen-two", 2, workflow_name="sdxl_t2i_renamed")
    names = ItemNames(db)

    names.take([newcomer, reworded], [], {})

    assert names.of("gen-two") == f"{_code(newcomer)} 000"


def _video_from(prompt_id: str, id_: int, start_image: str) -> dict:
    return {
        "id": id_, "prompt_id": prompt_id, "workflow_name": "wan22_i2v",
        "workflow_version": "v1", "status": "completed", "source": "generated", "seed": id_,
        "params_json": json.dumps({"positive_prompt": "made up dance", "seed": id_,
                                   "input_image": start_image}),
        "output_files": json.dumps([{"filename": f"{prompt_id}.mp4", "subfolder": ""}]),
    }


def test_a_video_named_before_its_start_image_landed_keeps_that_name(db):
    image_on_its_way = _image("gen-image", 1, status="running", output_files=None)
    video = _video_from("gen-video", 2, "gen-image.png")
    waiting = [video, image_on_its_way]
    names = ItemNames(db)
    names.take(waiting, [], gallery.start_frame_index(waiting))
    first_name = names.of("gen-video")

    landed = [video, _image("gen-image", 1)]
    names.take(landed, [], gallery.start_frame_index(landed))

    assert first_name
    assert names.of("gen-video") == first_name, (
        "once an item receives a name, it never changes names (his ruling, 2026-12-10)")


def test_pointing_a_video_at_another_start_image_keeps_its_name(db):
    video = _video_from("gen-video", 2, "missing in downloads.jpg")
    names = ItemNames(db)
    names.take([video], [], {})
    first_name = names.of("gen-video")

    pointed = {**video, "params_json": video["params_json"].replace(
        "missing in downloads.jpg", "found in the library.jpg")}
    after_a_restart = ItemNames(db)
    after_a_restart.take([pointed], [], {})

    assert _code(pointed) != _code(video), "pointing it elsewhere moves the video to another folder"
    assert after_a_restart.of("gen-video") == first_name


def test_a_frame_picked_from_a_video_wears_the_videos_name_and_takes_no_number_of_its_own(db):
    video = _video_from("gen-video", 1, "gen-image.png")
    frame = {**_image("gen-frame", 2), "source": "starting_frame", "workflow_name": "starting frame",
             "output_files": json.dumps([{"filename": "gen-video frame 30.jpg"}])}
    names = ItemNames(db)

    names.take([frame, video], [], gallery.start_frame_index([frame, video]))

    assert names.of("gen-frame") == names.of("gen-video")
    assert names.prompt_id_of(names.of("gen-video")) == "gen-video"
    assert "gen-frame" not in db.list_item_numbers()
