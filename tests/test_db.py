from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from origenerator import db_trash
from origenerator.box_breaks import BOX_BREAK
from origenerator.db import Database, NewGeneration, NewRequest
from origenerator.db_requests import Turn
from origenerator.db_schema import STORED_NAMES
from origenerator.item_actions import ItemActions, actions_of, has_actions
from origenerator.media import MediaType
from origenerator.provenance import WORKFLOW, WORKFLOW_VERSION


def test_schema_creates_generations_table(tmp_path):
    db = Database(tmp_path / "test.db")
    conn = sqlite3.connect(db.path)
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='generations'"
    )
    assert cursor.fetchone() is not None
    conn.close()


def test_insert_and_get_generation(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="test-uuid-001",
        workflow_name="sdxl_t2i",
        workflow_version="v002",
        positive_prompt="a cat",
        negative_prompt="ugly",
        seed=12345,
        params_json=json.dumps({"steps": 50}),
        workflow_json=json.dumps({"1": {}}),
    ))
    row = db.get_generation("test-uuid-001")
    assert row is not None
    assert row["prompt_id"] == "test-uuid-001"
    assert row["workflow_name"] == "sdxl_t2i"
    assert row["positive_prompt"] == "a cat"
    assert row["seed"] == 12345
    assert row["status"] == "pending"
    assert row["source"] == "generated"


def test_a_boxed_prompts_columns_hold_it_read_whole_and_its_settings_keep_its_boxes(tmp_path):
    db = Database(tmp_path / "test.db")
    params = {"positive_prompt": f"a cat,{BOX_BREAK}on a mat", "negative_prompt": f"ugly{BOX_BREAK}dim"}
    db.insert_generation(NewGeneration(prompt_id="boxed", workflow_name="sdxl_t2i", workflow_version="v002",
                         positive_prompt=params["positive_prompt"],
                         negative_prompt=params["negative_prompt"], seed=1,
                         params_json=json.dumps(params), workflow_json="{}"))

    row = db.get_generation("boxed")

    assert (row["positive_prompt"], row["negative_prompt"]) == ("a cat, on a mat", "ugly dim")
    assert json.loads(row["params_json"]) == params


def test_a_generation_goes_in_with_the_provenance_its_launch_stamped(tmp_path):
    db = Database(tmp_path / "test.db")
    block = json.dumps({WORKFLOW: "sdxl_t2i", WORKFLOW_VERSION: "v002"})

    db.insert_generation(NewGeneration(prompt_id="prov-001", workflow_name="sdxl_t2i",
                         workflow_version="v002", params_json="{}", workflow_json="{}",
                         provenance=block))

    assert db.get_generation("prov-001")["provenance"] == block


def test_settings_source_records_where_a_combine_got_its_settings(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="rec-001", workflow_name="wan22_i2v", workflow_version="v001",
        params_json="{}", workflow_json="{}",
    ))
    assert db.get_generation("rec-001")["action"] is None

    db.set_settings_source("rec-001", category="dancing", video_prompt_id="vid-9")

    row = db.get_generation("rec-001")
    assert row["action"] == "dancing"
    assert row["source_video"] == "vid-9", (
        "the run's settings hold the values, never which video they came from")


def test_enhance_target_names_the_image_a_run_is_of(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="enh-001", workflow_name="image_enhance", workflow_version="v001",
        params_json="{}", workflow_json="{}",
    ))
    assert db.get_generation("enh-001")["enhance_of"] is None

    db.set_enhance_target("enh-001", "img-007")
    assert db.get_generation("enh-001")["enhance_of"] == "img-007", (
        "the run's settings name a file, and a file's name can belong to more than one row")

    db.set_enhance_target("enh-001", None)
    assert db.get_generation("enh-001")["enhance_of"] is None


def test_each_half_of_a_settings_source_can_stand_alone(tmp_path):
    db = Database(tmp_path / "test.db")
    for pid in ("dropped", "curated"):
        db.insert_generation(NewGeneration(prompt_id=pid, workflow_name="wan22_i2v",
                             workflow_version="v001", params_json="{}", workflow_json="{}"))
    db.set_settings_source("dropped", video_prompt_id="vid-9")
    db.set_settings_source("curated", category="dancing")

    assert db.get_generation("dropped")["action"] is None, "a dropped video names no action"
    assert db.get_generation("dropped")["source_video"] == "vid-9"
    assert db.get_generation("curated")["action"] == "dancing"
    assert db.get_generation("curated")["source_video"] is None, (
        "settings the overlay pins for an action come from no past video")


def test_an_image_keeps_the_state_it_was_sorted_as_until_that_is_taken_back(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="pic-001", workflow_name="sdxl_t2i",
                         workflow_version="v002", params_json="{}", workflow_json="{}"))
    assert db.get_generation("pic-001")["image_state"] is None

    db.set_image_state("pic-001", "state two")
    assert db.get_generation("pic-001")["image_state"] == "state two"

    db.set_image_state("pic-001", None)
    assert db.get_generation("pic-001")["image_state"] is None


def _an_image(db, prompt_id="pic-001"):
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="sdxl_t2i",
                         workflow_version="v002", params_json="{}", workflow_json="{}"))


def test_an_item_keeps_the_actions_set_on_each_side_until_they_are_taken_back(tmp_path):
    db = Database(tmp_path / "test.db")
    _an_image(db)

    db.set_actions("pic-001", MediaType.IMAGE, ItemActions(("alpha", "beta"), ("first box",)))
    db.set_actions("pic-001", MediaType.VIDEO, ItemActions((), ("second box",)))
    actions_by_id = db.get_generation("pic-001")
    db.set_actions("pic-001", MediaType.IMAGE, None)
    without_actions = db.get_generation("pic-001")

    assert (actions_of(actions_by_id, MediaType.IMAGE), actions_of(actions_by_id, MediaType.VIDEO)) == (
        ItemActions(("alpha", "beta"), ("first box",)), ItemActions((), ("second box",)))
    assert (has_actions(without_actions, MediaType.IMAGE), has_actions(without_actions, MediaType.VIDEO)) == (
        False, True)


def test_many_items_can_be_given_actions_in_one_write(tmp_path):
    db = Database(tmp_path / "test.db")
    _an_image(db, "pic-001")
    _an_image(db, "pic-002")

    db.set_many_actions(MediaType.IMAGE, {"pic-001": ItemActions(("alpha",)),
                                         "pic-002": ItemActions((), ("first box",))})

    assert [actions_of(db.get_generation(p), MediaType.IMAGE) for p in ("pic-001", "pic-002")] == [
        ItemActions(("alpha",)), ItemActions((), ("first box",))]


def test_a_trashed_item_comes_back_with_its_actions(tmp_path):
    db = Database(tmp_path / "test.db")
    _an_image(db)
    db.set_actions("pic-001", MediaType.IMAGE, ItemActions(("alpha",), ("first box",)))
    db.record_trashed("pic-001", db.get_generation("pic-001"), {})
    db.delete_generation("pic-001")

    db.restore_generation(db.get_trashed("pic-001")["row"])

    assert actions_of(db.get_generation("pic-001"), MediaType.IMAGE) == ItemActions(
        ("alpha",), ("first box",))


def test_update_generation(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="upd-001",
        workflow_name="sdxl_t2i",
        workflow_version="v002",
        params_json="{}",
        workflow_json="{}",
    ))
    db.update_generation(
        "upd-001",
        status="completed",
        output_files=json.dumps([{"filename": "out.png"}]),
        thumbnail_path="thumbs/out.jpg",
    )
    row = db.get_generation("upd-001")
    assert row["status"] == "completed"
    assert row["output_files"] == json.dumps([{"filename": "out.png"}])
    assert row["thumbnail_path"] == "thumbs/out.jpg"


def test_update_generation_refuses_a_column_it_does_not_write(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="upd-002",
        workflow_name="sdxl_t2i",
        workflow_version="v002",
        params_json="{}",
        workflow_json="{}",
    ))

    with pytest.raises(ValueError, match="update_generation does not write workflow_name"):
        db.update_generation("upd-002", workflow_name="wan22_i2v")

    assert db.get_generation("upd-002")["workflow_name"] == "sdxl_t2i"


def test_an_update_whose_caller_found_nothing_to_write_is_an_ordinary_no_op(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="upd-003",
        workflow_name="sdxl_t2i",
        workflow_version="v002",
        params_json="{}",
        workflow_json="{}",
    ))

    db.update_generation("upd-003")

    assert db.get_generation("upd-003")["status"] == "pending"


def test_update_generation_stores_duration_seconds(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="dur-001",
        workflow_name="sdxl_t2i",
        workflow_version="v002",
        params_json="{}",
        workflow_json="{}",
    ))
    db.update_generation("dur-001", status="completed", duration_seconds=15.26)
    row = db.get_generation("dur-001")
    assert row["duration_seconds"] == 15.26


def _database_as_first_written(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE generations ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " prompt_id TEXT NOT NULL UNIQUE,"
        " source TEXT NOT NULL DEFAULT 'generated',"
        " workflow_name TEXT NOT NULL,"
        " workflow_version TEXT NOT NULL,"
        " status TEXT NOT NULL DEFAULT 'pending',"
        " positive_prompt TEXT, negative_prompt TEXT, seed INTEGER,"
        " params_json TEXT NOT NULL,"
        " workflow_json TEXT NOT NULL,"
        " output_files TEXT, thumbnail_path TEXT, error_message TEXT,"
        " created_at TEXT NOT NULL DEFAULT (datetime('now')),"
        " completed_at TEXT)"
    )
    conn.execute(
        "CREATE TABLE folder_meta ("
        " folder_key TEXT PRIMARY KEY,"
        " custom_name TEXT,"
        " starred INTEGER NOT NULL DEFAULT 0)"
    )
    conn.execute(
        "INSERT INTO generations"
        " (prompt_id, workflow_name, workflow_version, params_json, workflow_json)"
        " VALUES ('old-001', 'sdxl_t2i', 'v002', '{}', '{}')"
    )
    conn.commit()
    conn.close()
    return db_path


def _columns(db_path, table):
    # sqlite3's own context manager commits but leaves the connection open, so closing() is used.
    with closing(sqlite3.connect(db_path)) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


@pytest.mark.parametrize("column", [
    "duration_seconds", "evolver_exported_at", "genau_exported_at",
    "genau_requested_at", "progress_json", "favorite", "experiment_verdict",
    "original_files", "enhance_history", *STORED_NAMES.values(),
    "enhance_of",
])
def test_an_early_database_gains_every_generations_column(tmp_path, column):
    Database(_database_as_first_written(tmp_path / "old.db"))

    assert column in _columns(tmp_path / "old.db", "generations")


@pytest.mark.parametrize("column", ["level", "ref_prompt_id", "favorite_after_id",
                                    "enhance_after_id", "enhance_settings"])
def test_an_early_database_gains_every_folder_meta_column(tmp_path, column):
    Database(_database_as_first_written(tmp_path / "old.db"))

    assert column in _columns(tmp_path / "old.db", "folder_meta")


def test_the_generations_already_there_survive_the_migration(tmp_path):
    db = Database(_database_as_first_written(tmp_path / "old.db"))

    db.update_generation("old-001", duration_seconds=9.5)

    assert db.get_generation("old-001")["duration_seconds"] == 9.5


def test_mark_evolver_exported_persists_across_reopen(tmp_path):
    db_path = tmp_path / "test.db"
    db = Database(db_path)
    db.insert_generation(NewGeneration(
        prompt_id="vid-001",
        workflow_name="wan22_i2v",
        workflow_version="v1",
        params_json="{}",
        workflow_json="{}",
    ))
    assert db.get_generation("vid-001")["evolver_exported_at"] is None

    db.mark_evolver_exported("vid-001")

    reopened = Database(db_path)
    assert reopened.get_generation("vid-001")["evolver_exported_at"] is not None


def test_taking_a_send_back_clears_it_and_says_so_for_the_other_app(tmp_path):
    db_path = tmp_path / "test.db"
    db = Database(db_path)
    db.insert_generation(NewGeneration(
        prompt_id="vid-002",
        workflow_name="wan22_i2v",
        workflow_version="v1",
        params_json="{}",
        workflow_json="{}",
    ))
    db.mark_evolver_exported("vid-002")

    db.mark_evolver_unsent("vid-002")

    row = Database(db_path).get_generation("vid-002")
    assert row["evolver_exported_at"] is None, (
        "the two stamps change in one write: with one of them written alone, the row would "
        "hide a copy Evolver still holds or condemn one just handed over")
    assert row["evolver_unsent_at"] is not None, (
        "taking a send back only stamps the row: the copies are in Evolver's folders, "
        "moved since, and only Evolver can find and delete them")


def test_sending_again_after_taking_it_back_stands_the_send_up_again(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="vid-003",
        workflow_name="wan22_i2v",
        workflow_version="v1",
        params_json="{}",
        workflow_json="{}",
    ))
    db.mark_evolver_exported("vid-003")
    db.mark_evolver_unsent("vid-003")

    db.mark_evolver_exported("vid-003")

    row = db.get_generation("vid-003")
    assert row["evolver_exported_at"] is not None
    assert row["evolver_unsent_at"] is None


def test_taking_back_one_lane_leaves_the_other_send_standing(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="clip-002",
        workflow_name="wan22_flf2v_loop",
        workflow_version="v006",
        params_json="{}",
        workflow_json="{}",
    ))
    db.mark_evolver_exported("clip-002")
    db.mark_genau_exported("clip-002")

    db.mark_genau_unsent("clip-002")

    row = db.get_generation("clip-002")
    assert row["genau_exported_at"] is None
    assert row["genau_unsent_at"] is not None
    assert row["evolver_exported_at"] is not None
    assert row["evolver_unsent_at"] is None


def test_opening_db_without_evolver_column_migrates_it(tmp_path):
    db_path = tmp_path / "old.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE generations ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " prompt_id TEXT NOT NULL UNIQUE,"
        " source TEXT NOT NULL DEFAULT 'generated',"
        " workflow_name TEXT NOT NULL,"
        " workflow_version TEXT NOT NULL,"
        " status TEXT NOT NULL DEFAULT 'pending',"
        " positive_prompt TEXT, negative_prompt TEXT, seed INTEGER,"
        " params_json TEXT NOT NULL,"
        " workflow_json TEXT NOT NULL,"
        " output_files TEXT, thumbnail_path TEXT, error_message TEXT,"
        " duration_seconds REAL,"
        " created_at TEXT NOT NULL DEFAULT (datetime('now')),"
        " completed_at TEXT)"
    )
    conn.execute(
        "INSERT INTO generations"
        " (prompt_id, workflow_name, workflow_version, params_json, workflow_json)"
        " VALUES ('old-001', 'wan22_i2v', 'v1', '{}', '{}')"
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    assert db.get_generation("old-001")["evolver_exported_at"] is None
    db.mark_evolver_exported("old-001")
    assert db.get_generation("old-001")["evolver_exported_at"] is not None


def test_set_workflow_name_relabels_row(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="relabel-001",
        workflow_name="unknown",
        workflow_version="imported",
        params_json="{}",
        workflow_json="{}",
        source="imported",
    ))
    db.set_workflow_name("relabel-001", "wan22_i2v")
    row = db.get_generation("relabel-001")
    assert row["workflow_name"] == "wan22_i2v"


def test_set_params_json_rewrites_row_params(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="fill-001",
        workflow_name="wan22_i2v",
        workflow_version="imported",
        params_json='{"seed": 1}',
        workflow_json="{}",
        source="imported",
    ))
    db.set_params_json("fill-001", '{"seed": 1, "lora_high": "x.safetensors"}')
    row = db.get_generation("fill-001")
    assert json.loads(row["params_json"])["lora_high"] == "x.safetensors"


def test_favorite_generation_round_trips_across_reopen(tmp_path):
    db_path = tmp_path / "test.db"
    db = Database(db_path)
    db.insert_generation(NewGeneration(
        prompt_id="s-001", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json="{}", workflow_json="{}",
    ))
    assert not db.get_generation("s-001")["favorite"]

    db.set_generation_favorite("s-001", True)
    assert Database(db_path).get_generation("s-001")["favorite"]

    db.set_generation_favorite("s-001", False)
    assert not db.get_generation("s-001")["favorite"]


def test_opening_db_without_its_favorite_column_migrates_it(tmp_path):
    db_path = tmp_path / "old.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE generations ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " prompt_id TEXT NOT NULL UNIQUE,"
        " source TEXT NOT NULL DEFAULT 'generated',"
        " workflow_name TEXT NOT NULL,"
        " workflow_version TEXT NOT NULL,"
        " status TEXT NOT NULL DEFAULT 'pending',"
        " positive_prompt TEXT, negative_prompt TEXT, seed INTEGER,"
        " params_json TEXT NOT NULL,"
        " workflow_json TEXT NOT NULL,"
        " output_files TEXT, thumbnail_path TEXT, error_message TEXT,"
        " duration_seconds REAL,"
        " created_at TEXT NOT NULL DEFAULT (datetime('now')),"
        " completed_at TEXT)"
    )
    conn.execute(
        "INSERT INTO generations"
        " (prompt_id, workflow_name, workflow_version, params_json, workflow_json)"
        " VALUES ('old-001', 'sdxl_t2i', 'v002', '{}', '{}')"
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    assert not db.get_generation("old-001")["favorite"]
    db.set_generation_favorite("old-001", True)
    assert db.get_generation("old-001")["favorite"]


def _add_completed(db, prompt_id, workflow_name, duration):
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id,
        workflow_name=workflow_name,
        workflow_version="v002",
        params_json="{}",
        workflow_json="{}",
    ))
    db.update_generation(prompt_id, status="completed", duration_seconds=duration)


def test_recent_durations_filters_by_workflow_newest_first(tmp_path):
    db = Database(tmp_path / "test.db")
    _add_completed(db, "a", "sdxl_t2i", 10.0)
    _add_completed(db, "b", "wan22_i2v", 900.0)
    _add_completed(db, "c", "sdxl_t2i", 12.0)
    db.insert_generation(NewGeneration(
        prompt_id="d", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json="{}", workflow_json="{}",
    ))

    assert db.recent_durations("sdxl_t2i") == [12.0, 10.0]


def test_recent_durations_respects_limit(tmp_path):
    db = Database(tmp_path / "test.db")
    for i in range(5):
        _add_completed(db, f"r{i}", "sdxl_t2i", float(i))
    assert db.recent_durations("sdxl_t2i", limit=2) == [4.0, 3.0]


def test_completed_without_duration_selects_backfill_candidates(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="needs", workflow_name="sdxl_t2i",
                         workflow_version="imported", params_json="{}",
                         workflow_json="{}", source="imported"))
    db.update_generation("needs", status="completed", completed_at="2026-06-29T12:00:00+00:00")
    _add_completed(db, "timed", "sdxl_t2i", 5.0)
    db.insert_generation(NewGeneration(prompt_id="running", workflow_name="sdxl_t2i",
                         workflow_version="v002", params_json="{}", workflow_json="{}"))

    rows = db.completed_without_duration()
    assert [r["prompt_id"] for r in rows] == ["needs"]
    assert rows[0]["completed_at"] == "2026-06-29T12:00:00+00:00"


def test_folder_meta_starts_empty(tmp_path):
    db = Database(tmp_path / "test.db")
    assert db.folder_meta_map() == {}


def test_favorite_folder_round_trips_and_preserves_custom_name(tmp_path):
    db = Database(tmp_path / "test.db")
    db.upsert_folder_meta("image/sdxl_t2i", custom_name="Portraits", favorite=False,
                          level=None, ref_prompt_id=None)
    db.set_folder_favorite("image/sdxl_t2i", True)

    meta = db.folder_meta_map()["image/sdxl_t2i"]
    assert meta["favorite"] is True
    assert meta["custom_name"] == "Portraits"

    db.set_folder_favorite("image/sdxl_t2i", False)
    assert db.folder_meta_map()["image/sdxl_t2i"]["favorite"] is False


def test_a_folder_favorited_from_an_item_on_remembers_the_item_and_forgets_it_when_unfavorited(
        tmp_path):
    db = Database(tmp_path / "test.db")

    db.set_folder_favorite("k", True, after_id=41)
    assert db.folder_meta_map()["k"]["favorite_after_id"] == 41

    db.set_folder_favorite("k", False)
    assert db.folder_meta_map()["k"]["favorite_after_id"] is None


def test_a_folders_enhance_is_on_from_an_item_until_it_is_turned_off(tmp_path):
    db = Database(tmp_path / "test.db")
    db.set_folder_favorite("k", True, after_id=3)

    db.set_folder_enhance("k", after_id=7)
    assert db.folder_meta_map()["k"]["enhance_after_id"] == 7
    assert db.folder_meta_map()["k"]["favorite_after_id"] == 3

    db.set_folder_enhance("k", after_id=None)
    assert db.folder_meta_map()["k"]["enhance_after_id"] is None
    assert db.folder_meta_map()["k"]["favorite"] is True


def test_a_folders_enhance_keeps_the_settings_it_was_turned_on_with_until_turned_off(tmp_path):
    db = Database(tmp_path / "test.db")

    db.set_folder_enhance("k", after_id=7, settings='{"params": {"enhance_steps": 11}}')
    assert db.folder_meta_map()["k"]["enhance_settings"] == '{"params": {"enhance_steps": 11}}'

    db.set_folder_enhance("k", after_id=None)
    assert db.folder_meta_map()["k"]["enhance_settings"] is None


def test_a_folders_arrivals_move_on_without_touching_its_switches(tmp_path):
    db = Database(tmp_path / "test.db")
    db.set_folder_favorite("k", True, after_id=3)
    db.set_folder_enhance("k", after_id=3)

    db.move_folder_arrivals_on("k", favorite_after_id=9, enhance_after_id=8)

    meta = db.folder_meta_map()["k"]
    assert (meta["favorite"], meta["favorite_after_id"], meta["enhance_after_id"]) == (True, 9, 8)


def test_folder_meta_full_reports_identity_columns(tmp_path):
    db = Database(tmp_path / "test.db")
    db.upsert_folder_meta("image/sdxl_t2i/abc123", custom_name="Cats", favorite=True,
                          level="settings", ref_prompt_id="p1")
    assert db.folder_meta_full() == [{
        "folder_key": "image/sdxl_t2i/abc123", "custom_name": "Cats",
        "favorite": True, "level": "settings", "ref_prompt_id": "p1",
        "favorite_after_id": None, "enhance_after_id": None, "enhance_settings": None,
    }]


def test_a_favorite_set_through_the_plain_api_has_null_identity(tmp_path):
    db = Database(tmp_path / "test.db")
    db.set_folder_favorite("image/sdxl_t2i", True)
    (row,) = db.folder_meta_full()
    assert row["favorite"] is True
    assert row["level"] is None
    assert row["ref_prompt_id"] is None


def test_upsert_folder_meta_overwrites_every_field(tmp_path):
    db = Database(tmp_path / "test.db")
    db.set_folder_favorite("k", True)
    db.upsert_folder_meta("k", custom_name="N", favorite=False,
                          level="model", ref_prompt_id="p2")
    (row,) = db.folder_meta_full()
    assert row["custom_name"] == "N"
    assert row["favorite"] is False
    assert row["level"] == "model"
    assert row["ref_prompt_id"] == "p2"


def test_delete_folder_meta_removes_the_row(tmp_path):
    db = Database(tmp_path / "test.db")
    db.set_folder_favorite("k", True)
    db.delete_folder_meta("k")
    assert db.folder_meta_full() == []


def test_list_generations_ordered_newest_first(tmp_path):
    db = Database(tmp_path / "test.db")
    for i in range(3):
        db.insert_generation(NewGeneration(
            prompt_id=f"list-{i:03d}",
            workflow_name="sdxl_t2i",
            workflow_version="v002",
            params_json="{}",
            workflow_json="{}",
        ))
    rows = db.list_generations()
    assert len(rows) == 3
    assert rows[0]["prompt_id"] == "list-002"
    assert rows[2]["prompt_id"] == "list-000"


def test_the_rows_one_workflow_made_are_read_newest_first_without_the_rest(tmp_path):
    db = Database(tmp_path / "test.db")
    for prompt_id, workflow_name in (("made-1", "image_enhance"), ("other", "sdxl_t2i"),
                                     ("made-2", "image_enhance")):
        db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name=workflow_name,
                             workflow_version="v002", params_json="{}", workflow_json="{}"))

    assert [row["prompt_id"] for row in db.rows_made_by("image_enhance")] == [
        "made-2", "made-1"]


def _add_listed(db, prompt_id):
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="sdxl_t2i",
                         workflow_version="v002", params_json="{}", workflow_json="{}"))


def test_a_generation_another_copy_of_the_app_adds_is_listed_at_once(tmp_path):
    db = Database(tmp_path / "test.db")
    _add_listed(db, "listed-1")
    db.list_generations()

    _add_listed(Database(tmp_path / "test.db"), "listed-2")

    assert [r["prompt_id"] for r in db.list_generations()] == ["listed-2", "listed-1"]


def test_a_change_to_a_listed_row_is_listed_at_once(tmp_path):
    db = Database(tmp_path / "test.db")
    _add_listed(db, "listed-1")
    db.list_generations()

    Database(tmp_path / "test.db").set_generation_favorite("listed-1", True)

    assert db.list_generations()[0]["favorite"] == 1


def _traced_statements(monkeypatch) -> list[str]:
    statements: list[str] = []
    connect = sqlite3.connect

    def traced(*args, **kwargs):
        conn = connect(*args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(sqlite3, "connect", traced)
    return statements


def _whole_listings(statements) -> int:
    return sum(s.startswith("SELECT * FROM generations WHERE source") and "prompt_id IN" not in s
               for s in statements)


def test_the_library_is_read_once_while_nothing_changes(tmp_path, monkeypatch):
    statements = _traced_statements(monkeypatch)
    db = Database(tmp_path / "test.db")
    _add_listed(db, "listed-1")
    db.list_generations()
    db.list_generations()

    assert sum(s.startswith("SELECT * FROM generations") for s in statements) == 1


def test_after_a_change_made_here_only_the_changed_rows_are_read_again(tmp_path, monkeypatch):
    statements = _traced_statements(monkeypatch)
    db = Database(tmp_path / "test.db")
    for prompt_id in ("listed-1", "listed-2", "listed-3"):
        _add_listed(db, prompt_id)
    db.list_generations()

    db.set_generation_favorite("listed-2", True)
    db.delete_generation("listed-3")
    _add_listed(db, "listed-4")
    listed = db.list_generations()

    assert _whole_listings(statements) == 1
    monkeypatch.undo()
    assert listed == Database(tmp_path / "test.db").list_generations()
    assert [(r["prompt_id"], r["favorite"]) for r in listed] == [
        ("listed-4", 0), ("listed-2", 1), ("listed-1", 0)]


def test_a_change_another_copy_of_the_app_makes_has_the_whole_library_read_again(
        tmp_path, monkeypatch):
    statements = _traced_statements(monkeypatch)
    db = Database(tmp_path / "test.db")
    _add_listed(db, "listed-1")
    db.list_generations()

    Database(tmp_path / "test.db").set_generation_favorite("listed-1", True)

    assert db.list_generations()[0]["favorite"] == 1
    assert _whole_listings(statements) == 2


def test_each_listing_hands_out_rows_of_its_own(tmp_path):
    db = Database(tmp_path / "test.db")
    _add_listed(db, "listed-1")
    db.list_generations()[0]["workflow_name"] = "changed by a caller"

    assert db.list_generations()[0]["workflow_name"] == "sdxl_t2i"


def test_opening_db_without_experiment_verdict_column_migrates_it(tmp_path):
    db_path = tmp_path / "old.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE generations ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " prompt_id TEXT NOT NULL UNIQUE,"
        " source TEXT NOT NULL DEFAULT 'generated',"
        " workflow_name TEXT NOT NULL,"
        " workflow_version TEXT NOT NULL,"
        " status TEXT NOT NULL DEFAULT 'pending',"
        " positive_prompt TEXT, negative_prompt TEXT, seed INTEGER,"
        " params_json TEXT NOT NULL,"
        " workflow_json TEXT NOT NULL,"
        " output_files TEXT, thumbnail_path TEXT, error_message TEXT,"
        " favorite INTEGER NOT NULL DEFAULT 0,"
        " progress_json TEXT,"
        " duration_seconds REAL,"
        " created_at TEXT NOT NULL DEFAULT (datetime('now')),"
        " completed_at TEXT, evolver_exported_at TEXT)"
    )
    conn.execute(
        "INSERT INTO generations"
        " (prompt_id, workflow_name, workflow_version, params_json, workflow_json)"
        " VALUES ('old-001', 'sdxl_t2i', 'v002', '{}', '{}')"
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    db.set_experiment_verdict("old-001", "up")
    assert db.get_generation("old-001")["experiment_verdict"] == "up"


def test_experiment_verdict_round_trips(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="exp-001", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json="{}", workflow_json="{}", source="experiment",
    ))
    assert db.get_generation("exp-001")["experiment_verdict"] is None
    db.set_experiment_verdict("exp-001", "up")
    assert db.get_generation("exp-001")["experiment_verdict"] == "up"
    db.set_experiment_verdict("exp-001", "down")
    assert db.get_generation("exp-001")["experiment_verdict"] == "down"


def test_delete_generation_removes_row(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="del-001", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json="{}", workflow_json="{}",
    ))
    db.insert_generation(NewGeneration(
        prompt_id="del-002", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json="{}", workflow_json="{}",
    ))
    db.delete_generation("del-001")
    assert db.get_generation("del-001") is None
    assert db.get_generation("del-002") is not None


def test_the_highest_id_issued_counts_the_rows_that_have_been_and_gone(tmp_path):
    db = Database(tmp_path / "test.db")
    assert db.highest_id_issued() == 0
    for i in range(3):
        db.insert_generation(NewGeneration(
            prompt_id=f"h-{i}", workflow_name="sdxl_t2i", workflow_version="v002",
            params_json="{}", workflow_json="{}",
        ))
    newest = db.get_generation("h-2")["id"]
    db.delete_generation("h-2")

    assert db.highest_id_issued() == newest


def test_restore_generation_brings_back_a_deleted_row_intact(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="r-001", workflow_name="sdxl_t2i", workflow_version="v002",
        positive_prompt="a cat", negative_prompt="ugly", seed=7,
        params_json=json.dumps({"steps": 20}), workflow_json="{}",
    ))
    db.update_generation(
        "r-001", status="completed",
        output_files=json.dumps([{"filename": "out.png", "subfolder": ""}]),
        thumbnail_path="thumbs/out.jpg", duration_seconds=12.5,
    )
    original = db.get_generation("r-001")
    db.delete_generation("r-001")
    assert db.get_generation("r-001") is None

    db.restore_generation(original)

    restored = db.get_generation("r-001")
    assert restored == original


def test_restore_generation_preserves_newest_first_order(tmp_path):
    db = Database(tmp_path / "test.db")
    for i in range(3):
        db.insert_generation(NewGeneration(
            prompt_id=f"o-{i}", workflow_name="sdxl_t2i", workflow_version="v002",
            params_json="{}", workflow_json="{}",
        ))
    middle = db.get_generation("o-1")
    db.delete_generation("o-1")
    db.restore_generation(middle)

    assert [r["prompt_id"] for r in db.list_generations()] == ["o-2", "o-1", "o-0"]


def test_a_combine_deleted_and_restored_keeps_where_its_settings_came_from(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="c-001", workflow_name="wan22_i2v", workflow_version="v001",
                         params_json="{}", workflow_json="{}"))
    db.set_settings_source("c-001", category="dancing", video_prompt_id="vid-9")
    original = db.get_generation("c-001")
    db.delete_generation("c-001")

    db.restore_generation(original)

    assert db.get_generation("c-001") == original


def _as_read_before_the_rename(row: dict) -> dict:
    return {STORED_NAMES.get(key, key): value for key, value in row.items()}


def test_a_trashed_item_held_since_before_two_columns_were_renamed_comes_back_under_the_new_names(
        tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="c-001", workflow_name="wan22_i2v", workflow_version="v001",
                         params_json="{}", workflow_json="{}"))
    db.set_settings_source("c-001", category="dancing", video_prompt_id="vid-9")
    db.record_trashed("c-001", _as_read_before_the_rename(db.get_generation("c-001")), {})
    db.delete_generation("c-001")

    held = db.get_trashed("c-001")["row"]
    assert (held["action"], held["source_video"]) == ("dancing", "vid-9")
    db.restore_generation(held)
    assert db.get_generation("c-001")["source_video"] == "vid-9"


def test_a_trashed_item_held_since_before_the_image_state_was_renamed_comes_back_with_its_state(
        tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="pic-001", workflow_name="sdxl_t2i", workflow_version="v001",
                         params_json="{}", workflow_json="{}"))
    db.set_image_state("pic-001", "state two")
    db.record_trashed("pic-001", _as_read_before_the_rename(db.get_generation("pic-001")), {})
    db.delete_generation("pic-001")

    held = db.get_trashed("pic-001")["row"]
    assert held["image_state"] == "state two"
    db.restore_generation(held)
    assert db.get_generation("pic-001")["image_state"] == "state two"



def test_a_recorded_trashed_item_comes_back_as_data(tmp_path):
    db = Database(tmp_path / "test.db")
    row = {"prompt_id": "d-1", "seed": 7}
    batch = {"moves": [["out/a.png", "trash/abc/0_a.png"]], "subdir": "trash/abc"}

    db.record_trashed("d-1", row, batch)

    held = db.get_trashed("d-1")
    assert held["prompt_id"] == "d-1"
    assert held["row"] == row
    assert held["batch"] == batch
    assert held["deleted_at"]


def test_trashed_items_list_newest_first(tmp_path):
    db = Database(tmp_path / "test.db")
    for prompt_id in ("d-1", "d-2", "d-3"):
        db.record_trashed(prompt_id, {"prompt_id": prompt_id}, {})

    assert [r["prompt_id"] for r in db.list_trashed()] == ["d-3", "d-2", "d-1"], (
        "stamped within one second they tie, and the order they were recorded in settles it")


def test_re_deleting_an_item_restarts_its_window(tmp_path):
    db = Database(tmp_path / "test.db")
    db.record_trashed("d-1", {"prompt_id": "d-1"}, {"moves": [], "subdir": "first"})
    db.record_trashed("d-1", {"prompt_id": "d-1"}, {"moves": [], "subdir": "second"})

    (held,) = db.list_trashed()
    assert held["batch"]["subdir"] == "second"


def test_forgetting_a_trashed_item_drops_it_from_the_trash(tmp_path):
    db = Database(tmp_path / "test.db")
    db.record_trashed("d-1", {"prompt_id": "d-1"}, {})

    db.forget_trashed("d-1")

    assert db.get_trashed("d-1") is None
    assert db.list_trashed() == []


def test_an_unheld_trashed_item_is_simply_absent(tmp_path):
    db = Database(tmp_path / "test.db")
    assert db.get_trashed("never") is None
    db.forget_trashed("never")


def _held_in_the_trash(db, tmp_path, prompt_id: str, original: Path) -> Path:
    held = tmp_path / "trash" / prompt_id / f"1_{original.name}"
    held.parent.mkdir(parents=True)
    held.write_bytes(b"fabricated image bytes")
    db.record_trashed(prompt_id, {"prompt_id": prompt_id},
                       {"moves": [[str(original), str(held)]], "subdir": str(held.parent)})
    return held


def test_a_file_the_newest_delete_took_is_found_where_the_trash_holds_it(tmp_path):
    db = Database(tmp_path / "test.db")
    original = tmp_path / "images" / "alpha_t2i_00007_.png"
    _held_in_the_trash(db, tmp_path, "d-1", original)
    newest = _held_in_the_trash(db, tmp_path, "d-2", original)

    assert db.trashed_file(original) == newest


def test_a_file_gone_from_the_trash_is_not_found_there(tmp_path):
    db = Database(tmp_path / "test.db")
    original = tmp_path / "images" / "alpha_t2i_00007_.png"
    _held_in_the_trash(db, tmp_path, "d-1", original).unlink()

    assert db.trashed_file(original) is None



def _record(db, prompt_id, source="src-1", heard="Request, no hat, over."):
    db.record_request(NewRequest(
        prompt_id=prompt_id, source_prompt_id=source, heard=heard,
        term="hat", polarity="remove", action="dropped",
        old_positive="a woman, a hat", old_negative="blurry",
        new_positive="a woman", new_negative="blurry",
    ))


def test_a_recorded_request_comes_back_whole(tmp_path):
    db = Database(tmp_path / "test.db")
    _record(db, "gen-1")

    record = db.get_request("gen-1")

    assert record["source_prompt_id"] == "src-1"
    assert record["heard"] == "Request, no hat, over."
    assert record["term"] == "hat"
    assert record["old_positive"] == "a woman, a hat"
    assert record["new_positive"] == "a woman"


def test_a_request_keeps_its_own_words_beside_what_was_heard(tmp_path):
    db = Database(tmp_path / "test.db")
    db.record_request(NewRequest(prompt_id="gen-1", source_prompt_id="src-1", heard="",
                      asked="two women"))

    assert db.get_request("gen-1")["asked"] == "two women"


def test_requests_list_newest_first(tmp_path):
    db = Database(tmp_path / "test.db")
    _record(db, "gen-1")
    _record(db, "gen-2")

    assert [r["prompt_id"] for r in db.list_requests()] == ["gen-2", "gen-1"]


def test_the_requests_about_one_image_list_newest_first(tmp_path):
    db = Database(tmp_path / "test.db")
    _record(db, "gen-1", source="src-1")
    _record(db, "gen-2", source="src-2")
    _record(db, "gen-3", source="src-1")

    assert [r["prompt_id"] for r in db.requests_about("src-1")] == ["gen-3", "gen-1"]


def test_a_generation_nothing_asked_for_has_no_request(tmp_path):
    db = Database(tmp_path / "test.db")
    assert db.get_request("gen-unasked") is None


def test_a_request_outlives_the_generation_it_queued(tmp_path):
    db = Database(tmp_path / "test.db")
    _record(db, "gen-1")

    db.delete_generation("gen-1")

    assert db.get_request("gen-1") is not None, (
        "a delete can be undone, and a restored item comes back with the request that made it")
def test_the_genau_marks_are_independent_of_evolvers(tmp_path):
    db_path = tmp_path / "test.db"
    db = Database(db_path)
    db.insert_generation(NewGeneration(
        prompt_id="clip-001",
        workflow_name="wan22_flf2v_loop",
        workflow_version="v006",
        params_json="{}",
        workflow_json="{}",
    ))
    row = db.get_generation("clip-001")
    assert row["genau_requested_at"] is None
    assert row["genau_exported_at"] is None

    db.mark_genau_requested("clip-001")
    db.mark_genau_exported("clip-001")

    reopened = Database(db_path).get_generation("clip-001")
    assert reopened["genau_requested_at"] is not None
    assert reopened["genau_exported_at"] is not None
    assert reopened["evolver_exported_at"] is None


def test_opening_db_without_the_genau_columns_migrates_them(tmp_path):
    db_path = tmp_path / "old.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE generations ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " prompt_id TEXT NOT NULL UNIQUE,"
        " source TEXT NOT NULL DEFAULT 'generated',"
        " workflow_name TEXT NOT NULL,"
        " workflow_version TEXT NOT NULL,"
        " status TEXT NOT NULL DEFAULT 'pending',"
        " positive_prompt TEXT, negative_prompt TEXT, seed INTEGER,"
        " params_json TEXT NOT NULL,"
        " workflow_json TEXT NOT NULL,"
        " output_files TEXT, thumbnail_path TEXT, error_message TEXT,"
        " duration_seconds REAL,"
        " created_at TEXT NOT NULL DEFAULT (datetime('now')),"
        " completed_at TEXT, evolver_exported_at TEXT)"
    )
    conn.execute(
        "INSERT INTO generations"
        " (prompt_id, workflow_name, workflow_version, params_json, workflow_json)"
        " VALUES ('old-001', 'wan22_flf2v_loop', 'v006', '{}', '{}')"
    )
    conn.commit()
    conn.close()

    db = Database(db_path)
    assert db.get_generation("old-001")["genau_exported_at"] is None
    db.mark_genau_requested("old-001")
    db.mark_genau_exported("old-001")
    row = db.get_generation("old-001")
    assert row["genau_requested_at"] is not None
    assert row["genau_exported_at"] is not None




def test_the_distinct_prompts_come_once_each_in_the_order_first_written_without_other_sites(
        tmp_path):
    db = Database(tmp_path / "test.db")
    for pid, prompt, source in (("g1", "a baker waving", "generated"), ("g2", "", "generated"),
                                ("g3", "a baker yawning", "experiment"),
                                ("g4", "a baker waving", "generated"), ("g5", None, "generated"),
                                ("g6", "someone else's words", "outside")):
        db.insert_generation(NewGeneration(prompt_id=pid, workflow_name="sdxl_t2i", workflow_version="v002",
                             positive_prompt=prompt, params_json="{}", workflow_json="{}",
                             source=source))

    assert db.requests.distinct_positive_prompts() == ["a baker waving", "a baker yawning"]
    assert db.requests.distinct_prompts() == [("a baker waving", ""), ("a baker yawning", "")]




def test_the_exchange_that_led_to_an_item_is_every_turn_along_the_way_oldest_first(tmp_path):
    db = Database(tmp_path / "test.db")
    _record(db, "gen-1", source="src-1")
    db.requests.record_turns("gen-1", [Turn("a hat", "Gave her a straw hat.", "a woman", "blurry",
                                   "a woman, a straw hat", "blurry")])
    _record(db, "gen-2", source="gen-1")
    db.requests.record_turns("gen-2", [("make it red", "The hat is red now."), ("brighter", "Brighter.")])

    assert [(turn.said, turn.answered) for turn in db.requests.exchange_of("gen-2")] == [
        ("a hat", "Gave her a straw hat."), ("make it red", "The hat is red now."),
        ("brighter", "Brighter.")]
    (first,) = db.requests.exchange_of("gen-1")
    assert first == Turn("a hat", "Gave her a straw hat.", "a woman", "blurry",
                         "a woman, a straw hat", "blurry", made="gen-1")
    assert db.requests.exchange_of("src-1") == []


def test_each_turn_knows_the_item_made_from_it_and_the_exchange_where_it_started(tmp_path):
    db = Database(tmp_path / "test.db")
    _record(db, "gen-1", source="src-1")
    db.requests.record_turns("gen-1", [("a hat", "Gave her a hat."), ("red", "Made it red.")])
    _record(db, "gen-2", source="gen-1")
    db.requests.record_turns("gen-2", [("brighter", "Brighter.")])

    assert [turn.made for turn in db.requests.exchange_of("gen-2")] == ["", "gen-1", "gen-2"]
    assert db.requests.started_on("gen-2") == "src-1"
    assert db.requests.started_on("src-1") is None


def test_an_exchange_whose_records_point_at_each_other_still_ends(tmp_path):
    db = Database(tmp_path / "test.db")
    _record(db, "gen-1", source="gen-2")
    _record(db, "gen-2", source="gen-1")
    db.requests.record_turns("gen-1", [("a hat", "")])

    assert [turn.said for turn in db.requests.exchange_of("gen-1")] == ["a hat"]


def test_a_turns_settings_changes_come_back_with_it(tmp_path):
    db = Database(tmp_path / "t.db")
    db.insert_generation(NewGeneration(prompt_id="made", workflow_name="sdxl_t2i", workflow_version="v002",
                         params_json="{}", workflow_json="{}"))
    settings = json.dumps([["Width", "1024", "1216"]])
    db.requests.record_turns("made", [Turn("wider", "Made it wider.", "a cat", "", "a cat", "", settings)])

    (turn,) = db.requests.exchange_of("made")

    assert turn.settings == settings
    assert turn.changes() == [("Width", "1024", "1216")]


def test_a_turn_outlives_the_item_it_led_to(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="gen-1", workflow_name="sdxl_t2i", workflow_version="v002",
                         params_json="{}", workflow_json="{}"))
    _record(db, "gen-1")
    db.requests.record_turns("gen-1", [("a hat", "Gave her a hat.")])

    db.delete_generation("gen-1")

    assert db.requests.exchange_of("gen-1") == [Turn("a hat", "Gave her a hat.", made="gen-1")]


def test_listing_the_trash_again_reads_no_record_it_has_read(tmp_path, monkeypatch):
    db = Database(tmp_path / "test.db")
    for prompt_id in ("d-1", "d-2"):
        db.record_trashed(prompt_id, {"prompt_id": prompt_id}, {"moves": []})
    listed = db.list_trashed()
    read = []
    loads = json.loads
    monkeypatch.setattr(db_trash.json, "loads", lambda raw: read.append(raw) or loads(raw))

    assert db.list_trashed() == listed
    assert read == []
