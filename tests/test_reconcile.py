from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from PIL import Image

from origenerator import favorite_reconcile, gallery, inflight
from origenerator.db import Database, NewGeneration
from origenerator.favorite_reconcile import (
    reconcile_custom_collections,
    reconcile_favorites,
    reconcile_folder_meta,
    stamp_custom_collection_orientations,
)
from origenerator.gallery.orientations import LANDSCAPE, PORTRAIT
from origenerator.inflight import in_flight_at, reconcile_in_flight
from origenerator.library_filing import saving_into_its_run_folder
from origenerator.output_places import OutputFolders, OutputPlaces
from origenerator.workflows import WORKFLOW_REGISTRY

SDXL_HISTORY = {"outputs": {"7": {"images": [{"filename": "a.png", "subfolder": ""}]}}}


class FakeComfy:
    def __init__(self, queue=(), histories=None, queue_error=False):
        self._queue = set(queue)
        self._histories = histories or {}
        self._queue_error = queue_error

    def fetch_queue(self):
        if self._queue_error:
            raise ConnectionError("comfyui down")
        return set(self._queue)

    def fetch_history(self, prompt_id):
        return self._histories.get(prompt_id, {})


def _recording(ran, name, real):
    def recorded(*args, **kwargs):
        ran.append(name)
        return real(*args, **kwargs)
    return recorded


def _insert_in_flight(db, prompt_id, *, workflow="sdxl_t2i", status="running"):
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name=workflow, workflow_version="v",
        params_json="{}", workflow_json="{}",
    ))
    db.update_generation(prompt_id, status=status)


def test_finished_row_is_finalized_from_history(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "p1")
    out = tmp_path / "out"
    out.mkdir()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(out / "a.png")

    summary = reconcile_in_flight(db, FakeComfy(histories={"p1": SDXL_HISTORY}),
                                  OutputFolders(OutputPlaces.in_one_folder(out), tmp_path / "thumbs"))

    row = db.get_generation("p1")
    assert row["status"] == "completed"
    assert "a.png" in row["output_files"]
    assert row["thumbnail_path"]
    assert summary["finalized"] == 1


def test_an_enhancement_that_finished_while_the_app_was_closed_is_filed_among_the_enhanced_of_its_image(tmp_path):
    db = Database(tmp_path / "t.db")
    filed_as = "images/2D/landscape/AI/origenerator/A_Workflow"
    db.insert_generation(NewGeneration(
        prompt_id="p1", workflow_name="image_enhance", workflow_version="v", workflow_json="{}",
        params_json=json.dumps({"input_image": f"items/originals/{filed_as}/image one.png [output]"})))
    db.update_generation("p1", status="running")
    library = tmp_path / "library"
    places = OutputPlaces(comfyui=tmp_path / "comfyui saves", images=library / "images",
                          videos=library / "videos", scripts=library / "scripts",
                          audio=library / "sounds", reorganized_library=library)
    (places.run("p1") / "image").mkdir(parents=True)
    Image.new("RGB", (16, 8), (1, 2, 3)).save(places.run("p1") / "image" / "a.png")
    saved = {"outputs": {"12": {"images": [
        {"filename": "a.png", "subfolder": "origenerator/p1/image", "type": "output"}]}}}

    reconcile_in_flight(db, FakeComfy(histories={"p1": saved}),
                        OutputFolders(places, tmp_path / "records" / "thumbs"))

    assert (library / "items/enhanced" / filed_as / "a.png").is_file()


def test_still_queued_row_is_left_running(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "p1")

    summary = reconcile_in_flight(db, FakeComfy(queue={"p1"}), OutputFolders(OutputPlaces.in_one_folder(tmp_path), tmp_path / "thumbs"))

    assert db.get_generation("p1")["status"] == "running"
    assert summary["running"] == 1


def test_a_row_the_queue_is_still_holding_is_left_alone(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "p1", status="pending")

    summary = reconcile_in_flight(db, FakeComfy(), OutputFolders(OutputPlaces.in_one_folder(tmp_path), tmp_path / "thumbs"))

    assert db.get_generation("p1") is not None, (
        "ComfyUI has never heard of a job the app's own queue still holds, and the queue takes "
        "it back into its line itself, so asking ComfyUI would delete a run the user is waiting on")
    assert db.get_generation("p1")["status"] == "pending"
    assert summary == {"finalized": 0, "running": 0, "cleared": 0}


def test_gone_row_is_cleared(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "p1")

    summary = reconcile_in_flight(db, FakeComfy(), OutputFolders(OutputPlaces.in_one_folder(tmp_path), tmp_path / "thumbs"))

    assert db.get_generation("p1") is None
    assert summary["cleared"] == 1


def test_a_run_of_a_form_this_copy_lacks_is_left_for_a_copy_that_has_it(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "p1", workflow="a_form_only_a_newer_copy_has")

    summary = reconcile_in_flight(
        db, FakeComfy(histories={"p1": SDXL_HISTORY}),
        OutputFolders(OutputPlaces.in_one_folder(tmp_path), tmp_path / "thumbs"))

    assert db.get_generation("p1")["status"] == "running"
    assert summary == {"finalized": 0, "running": 0, "cleared": 0}


def test_a_run_comfyui_is_still_making_keeps_what_its_folder_holds_so_far(tmp_path):
    db = Database(tmp_path / "t.db")
    places = OutputPlaces.in_one_folder(tmp_path / "saves")
    workflow = WORKFLOW_REGISTRY["sdxl_t2i"]
    payload = saving_into_its_run_folder(workflow.build_api_payload(workflow.default_params()),
                                         places, "p1")
    db.insert_generation(NewGeneration(prompt_id="p1", workflow_name="sdxl_t2i", workflow_version="v",
                         params_json="{}", workflow_json=json.dumps(payload)))
    db.update_generation("p1", status="running")
    so_far = places.run("p1") / "image" / "sdxl_t2i_00001_.png"
    so_far.parent.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(so_far)

    summary = reconcile_in_flight(db, FakeComfy(queue={"p1"}), OutputFolders(places, tmp_path / "thumbs"))

    assert db.get_generation("p1")["status"] == "running"
    assert so_far.is_file()
    assert summary["running"] == 1


def test_completed_rows_are_untouched(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "done", status="completed")
    _insert_in_flight(db, "in-flight")

    reconcile_in_flight(db, FakeComfy(), OutputFolders(OutputPlaces.in_one_folder(tmp_path), tmp_path / "thumbs"))

    assert db.get_generation("done") is not None


def test_server_unreachable_leaves_rows_intact(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "p1")

    summary = reconcile_in_flight(db, FakeComfy(queue_error=True), OutputFolders(OutputPlaces.in_one_folder(tmp_path), tmp_path / "thumbs"))

    assert db.get_generation("p1") is not None, (
        "a server that cannot be read is no evidence the job is gone")
    assert db.get_generation("p1")["status"] == "running"
    assert summary["running"] == 1


def test_a_reconcile_among_the_runs_in_flight_at_launch_leaves_a_later_run_alone(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "from-before")
    at_launch = in_flight_at(db)
    _insert_in_flight(db, "this-session")

    summary = reconcile_in_flight(db, FakeComfy(), OutputFolders(OutputPlaces.in_one_folder(tmp_path), tmp_path / "thumbs"),
                                  among=at_launch)

    assert db.get_generation("from-before") is None
    assert db.get_generation("this-session")["status"] == "running"
    assert summary == {"finalized": 0, "running": 0, "cleared": 1}


def test_no_in_flight_rows_is_a_noop(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "done", status="completed")

    summary = reconcile_in_flight(db, FakeComfy(), OutputFolders(OutputPlaces.in_one_folder(tmp_path), tmp_path / "thumbs"))

    assert summary == {"finalized": 0, "running": 0, "cleared": 0}


def _add_completed(db, pid, *, params, filename, workflow="sdxl_t2i"):
    db.insert_generation(NewGeneration(prompt_id=pid, workflow_name=workflow, workflow_version="v",
                         params_json=json.dumps(params), workflow_json="{}"))
    db.update_generation(
        pid, status="completed",
        output_files=json.dumps([{"filename": filename, "subfolder": ""}]),
    )
    return db.get_generation(pid)


def test_reconcile_repoints_a_favorite_orphaned_by_the_settings_formula_change(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    legacy_key = gallery.legacy_settings_folder_key(row)
    current_key = gallery.settings_folder_key(row)
    assert legacy_key != current_key
    db.set_folder_favorite(legacy_key, True)

    summary = reconcile_folder_meta(db)

    meta = db.folder_meta_map()
    assert meta.get(current_key, {}).get("favorite") is True
    assert legacy_key not in meta
    assert summary["repointed"] == 1


def test_a_repointed_favorite_keeps_making_favorites_of_and_enhancing_what_arrives(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    legacy_key = gallery.legacy_settings_folder_key(row)
    db.set_folder_favorite(legacy_key, True, after_id=5)
    db.set_folder_enhance(legacy_key, after_id=4, settings="kept")

    reconcile_folder_meta(db)

    meta = db.folder_meta_map()[gallery.settings_folder_key(row)]
    assert (meta["favorite_after_id"], meta["enhance_after_id"],
            meta["enhance_settings"]) == (5, 4, "kept")


def test_a_refreshed_favorite_keeps_making_favorites_of_and_enhancing_what_arrives(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    key = gallery.settings_folder_key(row)
    db.set_folder_favorite(key, True, after_id=5)
    db.set_folder_enhance(key, after_id=4, settings="kept")

    reconcile_folder_meta(db)

    meta = db.folder_meta_map()[key]
    assert (meta["favorite_after_id"], meta["enhance_after_id"],
            meta["enhance_settings"]) == (5, 4, "kept")


def test_a_launch_whose_favorites_all_still_match_works_out_no_old_keys(tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a quay", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    db.set_folder_favorite(gallery.settings_folder_key(row), True)
    worked_out = []
    real = gallery.legacy_settings_folder_key
    monkeypatch.setattr(favorite_reconcile.gallery, "legacy_settings_folder_key",
                        lambda folder_row: worked_out.append(folder_row["prompt_id"])
                        or real(folder_row))

    reconcile_favorites(db)

    assert worked_out == []


def test_reconcile_backfills_identity_onto_a_matching_favorite(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    key = gallery.settings_folder_key(row)
    db.set_folder_favorite(key, True)

    summary = reconcile_folder_meta(db)

    (meta,) = [m for m in db.folder_meta_full() if m["folder_key"] == key]
    assert meta["level"] == "settings"
    assert meta["ref_prompt_id"] == "p1"
    assert summary["refreshed"] == 1


def test_reconcile_remaps_a_future_key_change_via_stored_identity(tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    key = gallery.settings_folder_key(row)
    db.upsert_folder_meta(key, custom_name=None, favorite=True,
                          level="settings", ref_prompt_id="p1")

    original = gallery.folder_signature
    monkeypatch.setattr(gallery.tree, "folder_signature",
                        lambda *a, **kw: original(*a, **kw) + "X")
    new_key = gallery.settings_folder_key(row)
    assert new_key != key

    summary = reconcile_folder_meta(db)

    meta = db.folder_meta_map()
    assert meta.get(new_key, {}).get("favorite") is True
    assert key not in meta
    assert summary["repointed"] == 1


def test_reconcile_repoints_an_i2v_favorite_across_the_frame_config_change(tmp_path):
    db = Database(tmp_path / "t.db")
    _add_completed(db, "img", params={"positive_prompt": "a face", "steps": 30, "seed": 1},
                   filename="sdxl_t2i_img.png")
    video = _add_completed(
        db, "vid", workflow="wan22_i2v",
        params={"positive_prompt": "", "input_image": "sdxl_t2i_img.png", "seed": 2},
        filename="wan22_i2v_vid.mp4",
    )
    index = gallery.build_image_config_index([db.get_generation("img")])
    legacy_key = gallery.legacy_preframe_settings_folder_key(video)
    current_key = gallery.settings_folder_key(video, index)
    assert legacy_key != current_key
    db.set_folder_favorite(legacy_key, True)

    summary = reconcile_folder_meta(db)

    meta = db.folder_meta_map()
    assert meta.get(current_key, {}).get("favorite") is True
    assert legacy_key not in meta
    assert summary["repointed"] == 1


@pytest.mark.parametrize("level", ["lora", "source_image"])
def test_reconcile_repoints_a_favorite_made_before_a_folder_was_keyed_by_its_place(
        tmp_path, level):
    db = Database(tmp_path / "t.db")
    _add_completed(db, "img", params={"positive_prompt": "a face", "steps": 30, "seed": 1},
                   filename="sdxl_t2i_img.png")
    video = _add_completed(
        db, "vid", workflow="wan22_i2v",
        params={"input_image": "sdxl_t2i_img.png", "seed": 2,
                "lora_high": "styleA_high.safetensors", "lora_low": "styleA_low.safetensors"},
        filename="wan22_i2v_vid.mp4",
    )
    index = gallery.build_image_config_index([db.get_generation("img")])
    legacy_key = gallery.legacy_parentless_folder_key(video, level, index)
    current_key = gallery.folder_key_at_level(video, level, index)
    assert legacy_key != current_key
    db.set_folder_favorite(legacy_key, True)

    summary = reconcile_folder_meta(db)

    meta = db.folder_meta_map()
    assert meta.get(current_key, {}).get("favorite") is True
    assert legacy_key not in meta
    assert summary["repointed"] == 1


def test_reconcile_repoints_a_favorite_across_the_version_fold(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    legacy_key = gallery.legacy_preversion_settings_folder_key(row)
    current_key = gallery.settings_folder_key(row)
    assert legacy_key != current_key
    db.set_folder_favorite(legacy_key, True)

    summary = reconcile_folder_meta(db)

    meta = db.folder_meta_map()
    assert meta.get(current_key, {}).get("favorite") is True
    assert legacy_key not in meta
    assert summary["repointed"] == 1


def test_reconcile_repoints_both_favorites_across_the_enhancement_merge(tmp_path):
    db = Database(tmp_path / "t.db")
    plain = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30,
                                             "seed": 1, "enhance": False},
                           filename="sdxl_t2i_p1.png")
    enhanced = _add_completed(db, "p2", params={"positive_prompt": "a cat", "steps": 30,
                                                "seed": 2, "enhance": True},
                              filename="sdxl_t2i_p2.png")
    current_key = gallery.settings_folder_key(plain)
    assert gallery.settings_folder_key(enhanced) == current_key
    plain_key, enhanced_key = (
        gallery.legacy_preenhance_settings_folder_keys([row]).pop()
        for row in (plain, enhanced)
    )
    assert plain_key != enhanced_key != current_key
    db.set_folder_favorite(plain_key, True)
    db.upsert_folder_meta(enhanced_key, custom_name="Cats", favorite=False,
                          level=None, ref_prompt_id=None)

    summary = reconcile_folder_meta(db)

    meta = db.folder_meta_map()
    assert meta.get(current_key, {}).get("favorite") is True
    assert meta[current_key]["custom_name"] == "Cats"
    assert plain_key not in meta
    assert enhanced_key not in meta
    assert summary["repointed"] == 2


def test_reconcile_leaves_a_truly_orphaned_favorite_untouched(tmp_path):
    db = Database(tmp_path / "t.db")
    _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                   filename="sdxl_t2i_p1.png")
    dead = "image/sdxl_t2i/000000000000"
    db.set_folder_favorite(dead, True)

    summary = reconcile_folder_meta(db)

    assert db.folder_meta_map()[dead]["favorite"] is True
    assert summary["orphaned"] == 1


def test_a_favorite_folder_of_images_stays_on_the_folder_the_images_are_in(tmp_path):
    db = Database(tmp_path / "t.db")
    _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                   filename="sdxl_t2i_p1.png")
    db.set_folder_favorite("image", True)

    summary = reconcile_folder_meta(db)

    assert summary == {"refreshed": 1, "repointed": 0, "orphaned": 0}
    assert db.folder_meta_map()["image"]["favorite"] is True


def test_reconcile_merges_when_the_target_folder_is_already_favorited(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    legacy_key = gallery.legacy_settings_folder_key(row)
    current_key = gallery.settings_folder_key(row)
    db.upsert_folder_meta(current_key, custom_name="Cats", favorite=False,
                          level=None, ref_prompt_id=None)
    db.set_folder_favorite(legacy_key, True)

    reconcile_folder_meta(db)

    meta = db.folder_meta_map()[current_key]
    assert meta["favorite"] is True
    assert meta["custom_name"] == "Cats"
    assert legacy_key not in db.folder_meta_map()


def test_reconcile_with_no_favorites_is_a_noop(tmp_path):
    db = Database(tmp_path / "t.db")
    _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                   filename="sdxl_t2i_p1.png")
    assert reconcile_folder_meta(db) == {"refreshed": 0, "repointed": 0, "orphaned": 0}


def _folder_holding(db, *folders):
    folder_id = db.create_custom_collection("Favorites")
    db.add_folders_to_custom_collection(folder_id, list(folders))
    return folder_id


def test_reconcile_repoints_a_gathered_folder_orphaned_by_a_formula_change(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    legacy_key = gallery.legacy_settings_folder_key(row)
    current_key = gallery.settings_folder_key(row)
    folder_id = _folder_holding(db, (legacy_key, None, None))

    summary = reconcile_custom_collections(db)

    (record,) = db.list_custom_collections()
    assert record["folders"] == [current_key]
    assert record["id"] == folder_id
    assert summary["repointed"] == 1


def test_reconcile_backfills_identity_onto_a_live_gathered_folder(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    _folder_holding(db, (gallery.settings_folder_key(row), None, None))

    summary = reconcile_custom_collections(db)

    (held,) = db.folders_in_custom_collections()
    assert (held["level"], held["ref_prompt_id"]) == ("settings", "p1")
    assert summary["refreshed"] == 1


def test_reconcile_remaps_a_gathered_folder_through_its_stored_identity(tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    key = gallery.settings_folder_key(row)
    _folder_holding(db, (key, "settings", "p1"))

    original = gallery.folder_signature
    monkeypatch.setattr(gallery.tree, "folder_signature",
                        lambda *a, **kw: original(*a, **kw) + "X")
    new_key = gallery.settings_folder_key(row)
    assert new_key != key

    summary = reconcile_custom_collections(db)

    assert db.list_custom_collections()[0]["folders"] == [new_key]
    assert summary["repointed"] == 1


def test_reconcile_keeps_a_gathered_folder_that_is_simply_gone(tmp_path):
    db = Database(tmp_path / "t.db")
    _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                   filename="sdxl_t2i_p1.png")
    dead = "image/sdxl_t2i/000000000000"
    _folder_holding(db, (dead, None, None))

    summary = reconcile_custom_collections(db)

    assert db.list_custom_collections()[0]["folders"] == [dead], (
        "its generations may come back, as after an undone delete")
    assert summary["orphaned"] == 1


def test_reconcile_leaves_a_custom_folder_inside_another_as_it_is(tmp_path):
    db = Database(tmp_path / "t.db")
    _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                   filename="sdxl_t2i_p1.png")
    inner = gallery.custom_collection_key(db.create_custom_collection("Inner"))
    _folder_holding(db, (inner, "custom", "p1"))

    summary = reconcile_custom_collections(db)

    assert db.list_custom_collections()[1]["folders"] == [inner]
    assert summary == {"refreshed": 0, "repointed": 0, "orphaned": 0}


def test_reconcile_with_no_custom_folders_is_a_noop(tmp_path):
    db = Database(tmp_path / "t.db")
    _add_completed(db, "p1", params={"positive_prompt": "a cat", "steps": 30, "seed": 1},
                   filename="sdxl_t2i_p1.png")
    assert reconcile_custom_collections(db) == {"refreshed": 0, "repointed": 0, "orphaned": 0}


def _of_size(db, pid, width, height):
    return _add_completed(db, pid, params={"positive_prompt": "a cat", "steps": 30, "seed": 1,
                                           "width": width, "height": height},
                          filename=f"sdxl_t2i_{pid}.png")


def test_a_folder_saved_before_folders_had_a_side_is_put_where_most_of_what_it_gathers_is(
        tmp_path):
    db = Database(tmp_path / "t.db")
    rows = [_of_size(db, "t1", 100, 200), _of_size(db, "t2", 100, 200), _of_size(db, "w1", 200, 100)]
    gathering = _folder_holding(db, *{(gallery.settings_folder_key(row), None, None)
                                      for row in rows})
    empty = db.create_custom_collection("Later")

    reconcile_favorites(db)

    assert {record["id"]: record["side"] for record in db.list_custom_collections()} == {
        gathering: PORTRAIT, empty: LANDSCAPE}


def test_a_folder_saved_before_folders_had_a_side_is_put_where_its_moved_items_are(tmp_path):
    db = Database(tmp_path / "t.db")
    tall = _of_size(db, "t1", 100, 200)
    assert gallery.legacy_settings_folder_key(tall) != gallery.settings_folder_key(tall)
    _folder_holding(db, (gallery.legacy_settings_folder_key(tall), None, None))

    reconcile_favorites(db)

    assert db.list_custom_collections()[0]["side"] == PORTRAIT


def test_a_folder_that_has_a_side_keeps_it_whatever_it_gathers(tmp_path):
    db = Database(tmp_path / "t.db")
    tall = _of_size(db, "t1", 100, 200)
    folder_id = db.create_custom_collection("Mine", orientation=LANDSCAPE)
    db.add_folders_to_custom_collection(folder_id, [(gallery.settings_folder_key(tall), None, None)])

    reconcile_favorites(db)

    assert db.list_custom_collections()[0]["side"] == LANDSCAPE



def _a_library_with_both_kinds_of_favorite(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _add_completed(db, "p1", params={"positive_prompt": "a harbor", "steps": 30, "seed": 1},
                         filename="sdxl_t2i_p1.png")
    legacy_key = gallery.legacy_settings_folder_key(row)
    db.set_folder_favorite(legacy_key, True)
    folder_id = db.create_custom_collection("Scene One")
    db.add_folders_to_custom_collection(folder_id, [(legacy_key, None, None)])
    return db, row, legacy_key


def test_reconciling_both_reads_the_gallery_tree_once(tmp_path, monkeypatch):
    db, _row, _legacy = _a_library_with_both_kinds_of_favorite(tmp_path)
    builds = []
    build = gallery.build_gallery_tree
    monkeypatch.setattr(favorite_reconcile.gallery, "build_gallery_tree",
                        lambda rows, meta: (builds.append(len(rows)), build(rows, meta))[1])

    favorite_reconcile.reconcile_favorites(db)

    assert len(builds) == 1


def test_reconciling_both_together_lands_where_reconciling_each_alone_does(tmp_path):
    shared_db, _row, _legacy = _a_library_with_both_kinds_of_favorite(tmp_path)
    apart_db, _, _ = _a_library_with_both_kinds_of_favorite(tmp_path / "apart")

    together = favorite_reconcile.reconcile_favorites(shared_db)
    apart = {"folder_meta": reconcile_folder_meta(apart_db),
             "custom_folders": reconcile_custom_collections(apart_db),
             "custom_collection_orientations": stamp_custom_collection_orientations(apart_db)}

    assert together == apart
    assert shared_db.folder_meta_map() == apart_db.folder_meta_map()
    assert shared_db.list_custom_collections() == apart_db.list_custom_collections()


def test_neither_favorite_pass_touches_a_generation(tmp_path):
    db, _row, _legacy = _a_library_with_both_kinds_of_favorite(tmp_path)
    before = db.list_generations()

    reconcile_favorites(db)

    assert db.list_generations() == before


def test_the_favorites_are_reconciled_before_the_hand_composed_folders(tmp_path, monkeypatch):
    db, _row, _legacy = _a_library_with_both_kinds_of_favorite(tmp_path)
    ran = []
    for name in ("reconcile_folder_meta", "reconcile_custom_collections"):
        monkeypatch.setattr(favorite_reconcile, name,
                            _recording(ran, name, getattr(favorite_reconcile, name)))

    favorite_reconcile.reconcile_favorites(db)

    assert ran == ["reconcile_folder_meta", "reconcile_custom_collections"], (
        "a custom collection gathers the same keys a favorite sits on, so the favorite's move is settled first")


def test_an_empty_library_builds_no_tree_at_all(tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    _add_completed(db, "p1", params={"positive_prompt": "a harbor"}, filename="a.png")
    builds = []
    monkeypatch.setattr(favorite_reconcile.gallery, "build_gallery_tree",
                        lambda rows, meta: builds.append(len(rows)) or [])

    summaries = favorite_reconcile.reconcile_favorites(db)

    assert builds == []
    assert summaries == {"folder_meta": {"refreshed": 0, "repointed": 0, "orphaned": 0},
                         "custom_folders": {"refreshed": 0, "repointed": 0, "orphaned": 0},
                         "custom_collection_orientations": 0}


def _landed_while_closed(db, tmp_path, prompt_id, history):
    places = OutputPlaces.in_one_folder(tmp_path / "out")
    reconcile_in_flight(db, FakeComfy(histories={prompt_id: history}),
                        OutputFolders(places, tmp_path / "thumbs"))


def test_an_enhancement_that_finished_while_the_app_was_closed_is_folded_into_its_image(tmp_path):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "image one", status="completed")
    db.update_generation("image one", output_files=json.dumps(
        [{"filename": "one.png", "subfolder": "image", "type": "output"}]))
    db.insert_generation(NewGeneration(
        prompt_id="enhancement", workflow_name="image_enhance", workflow_version="v",
        workflow_json="{}", params_json=json.dumps({"input_image": "image/one.png [output]"})))
    db.update_generation("enhancement", status="running")
    (tmp_path / "out").mkdir()
    Image.new("RGB", (8, 8)).save(tmp_path / "out" / "a.png")

    _landed_while_closed(db, tmp_path, "enhancement", {"outputs": {"12": {"images": [
        {"filename": "a.png", "subfolder": "", "type": "output"}]}}})

    [image] = db.list_generations()
    assert (image["prompt_id"], [file["filename"] for file in json.loads(image["output_files"])]) == (
        "image one", ["a.png", "one.png"])


def test_a_video_made_from_words_that_finished_while_the_app_was_closed_gets_its_starting_frame(
        tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "video", workflow="wan22_t2v")
    given = []
    monkeypatch.setattr(inflight, "give_starting_frame",
                        lambda db, video_id, *_where: given.append(video_id))
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "v.mp4").write_bytes(b"video")

    _landed_while_closed(db, tmp_path, "video", {"outputs": {"19": {"images": [
        {"filename": "v.mp4", "subfolder": "", "type": "output"}]}}})

    assert given == ["video"]


def test_a_landed_run_that_cannot_be_finished_is_left_to_the_upkeep_and_stays_landed(
        tmp_path, monkeypatch, caplog):
    db = Database(tmp_path / "t.db")
    _insert_in_flight(db, "p1")
    monkeypatch.setattr(inflight, "give_starting_frame", MagicMock(side_effect=OSError("no frame")))
    (tmp_path / "out").mkdir()
    Image.new("RGB", (8, 8)).save(tmp_path / "out" / "a.png")

    _landed_while_closed(db, tmp_path, "p1", SDXL_HISTORY)

    assert db.get_generation("p1")["status"] == "completed"
    assert "left to the library's upkeep" in caplog.text
