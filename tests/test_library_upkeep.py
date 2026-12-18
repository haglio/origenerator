from __future__ import annotations

import ast
import inspect
import json
import logging
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import pytest
from app_support import library_changes
from PIL import Image

from origenerator import config, gallery, library_upkeep
from origenerator.db import Database, NewGeneration
from origenerator.deleter import Deleter
from origenerator.hashed_videos import HashedVideos
from origenerator.library_upkeep import (
    LONG_ENOUGH_TO_HAVE_LANDED_S,
    UPKEEP,
    KeptLibrary,
    UpkeepPass,
    keep_up,
)
from origenerator.trash import Trash
from tests.inbox_support import InboxThatKeepsAList
from tests.places_support import places_in


def _kept(tmp_path, db=None, places=None, inbox=None) -> KeptLibrary:
    return KeptLibrary(
        db=db or Database(tmp_path / "t.db"),
        places=places or places_in(tmp_path / "output", trash=tmp_path / "trash"),
        thumb_dir=tmp_path / "thumbs", log_dir=tmp_path / "logs", inbox=inbox, root=tmp_path / "library",
        videos=HashedVideos(tmp_path / "frame hashes", lambda: False))


def _pass(run) -> UpkeepPass:
    return UpkeepPass(run, "%d put right", failure="It failed: %s")


def _the_pass(name: str) -> UpkeepPass:
    return next(upkeep for upkeep in UPKEEP if upkeep.run.__name__ == name)


def _closed() -> bool:
    return False


def _unheard(_message: str) -> None:
    pass


_PASS_NAMES = [upkeep.run.__name__ for upkeep in UPKEEP]


@pytest.mark.parametrize(("first", "then"), [
    ("_follow_moved_files", "_import_new_files"),
    ("_import_new_files", "_fold_enhancements"),
    ("_fold_enhancements", "_disown_foreign_runs"),
    ("_join_versions_by_footage", "_find_full_videos"),
])
def test_a_pass_runs_before_the_one_that_reads_what_it_leaves(first, then):
    assert _PASS_NAMES.index(first) < _PASS_NAMES.index(then)


def test_the_folder_reconcile_runs_last_because_every_backfill_can_move_a_folder():
    assert _PASS_NAMES[-1] == "_reconcile_favorites"


def test_every_pass_written_here_is_one_the_upkeep_runs():
    written = {node.name for node in ast.parse(inspect.getsource(library_upkeep)).body
               if isinstance(node, ast.FunctionDef) and node.name.startswith("_")} - {
                   "_scrap", "_every_pass"}

    assert written == set(_PASS_NAMES)


def test_every_pass_says_what_it_changed_and_what_went_wrong():
    assert [upkeep.run.__name__ for upkeep in UPKEEP
            if "%d" not in upkeep.counted or not upkeep.failure.endswith("%s")] == []


def test_the_whole_upkeep_runs_over_an_empty_library_without_a_warning(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        keep_up(_kept(tmp_path), app_open=_closed, tell_of_changes=_unheard)

    assert [record.getMessage() for record in caplog.records] == []


def test_a_pass_that_fails_is_named_in_the_log_and_never_costs_the_ones_after_it(tmp_path, caplog):
    def fails(_library):
        raise OSError("no output dir")

    with caplog.at_level(logging.WARNING):
        changed = keep_up(_kept(tmp_path), app_open=_closed, tell_of_changes=_unheard,
                          passes=(_pass(fails), _pass(lambda _library: 2)))

    assert (changed, caplog.messages) == (2, ["It failed: no output dir"])


def test_a_file_in_the_library_the_upkeep_changed_is_reported_when_it_is_done(tmp_path):
    video = tmp_path / "library/items/originals/videos/2D/portrait/non_AI/full/a_studio/video one.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"made up")
    os.utime(video, (1_700_000_000, 1_700_000_000))
    told = []

    keep_up(_kept(tmp_path), app_open=_closed, tell_of_changes=told.append,
            passes=(_pass(lambda _library: os.utime(video, (1_700_000_060, 1_700_000_060)) or 1),))

    assert told == [library_changes.report(library_upkeep.UPKEEP_JOB, [library_changes.Change(
        library_changes.DATED_LATER, video.relative_to(tmp_path / "library"))])]


def test_emptying_what_waited_a_day_in_the_libraries_trash_is_never_reported_as_unmeant(tmp_path):
    db = Database(tmp_path / "t.db")
    trash = tmp_path / "library/items/trash/videos"
    video = tmp_path / "output/made_up_00001_.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"made up")
    db.record_trashed("p1", {"prompt_id": "p1"}, Trash(trash).store([video]).record())
    with closing(sqlite3.connect(db.path)) as conn:
        conn.execute("UPDATE deletions SET deleted_at = ?", ("2024-01-01 00:00:00",))
        conn.commit()
    told = []

    keep_up(_kept(tmp_path, db, places=places_in(tmp_path / "output", trash=trash)), app_open=_closed,
            tell_of_changes=told.append, passes=(_the_pass("_tend_the_trash"),))

    assert told == []
    assert db.get_trashed("p1")["batch"]["emptied"]


def test_a_folder_no_record_names_reclaimed_from_the_libraries_trash_is_never_reported_as_unmeant(tmp_path):
    trash = tmp_path / "library/items/trash/videos"
    video = tmp_path / "output/made_up_00002_.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"made up")
    orphan = Trash(trash).store([video])
    told = []

    keep_up(_kept(tmp_path, places=places_in(tmp_path / "output", trash=trash)), app_open=_closed,
            tell_of_changes=told.append, passes=(_the_pass("_tend_the_trash"),))

    assert told == []
    assert not orphan.subdir.exists()


def test_the_upkeep_stops_at_the_pass_in_hand_when_origenerator_opens(tmp_path):
    ran = []

    changed = keep_up(_kept(tmp_path), app_open=lambda: bool(ran), tell_of_changes=_unheard, passes=(
        _pass(lambda _library: ran.append("first") or 1),
        _pass(lambda _library: ran.append("second") or 1)))

    assert (ran, changed) == (["first"], 1)


def _completed_image(db, prompt_id, **params):
    values = {"positive_prompt": "a paper boat", "steps": 30, "seed": 1, **params}
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="sdxl_t2i",
                         workflow_version="v002", params_json=json.dumps(values),
                         workflow_json="{}"))
    db.update_generation(
        prompt_id, status="completed",
        output_files=json.dumps([{"filename": f"sdxl_t2i_{prompt_id}.png",
                                  "subfolder": "image"}]),
    )
    return db.get_generation(prompt_id)


def test_a_favorite_whose_folder_key_drifted_is_healed(tmp_path):
    db = Database(tmp_path / "t.db")
    row = _completed_image(db, "p1")
    legacy = gallery.legacy_settings_folder_key(row)
    db.set_folder_favorite(legacy, True)

    keep_up(_kept(tmp_path, db), app_open=_closed, tell_of_changes=_unheard)

    meta = db.folder_meta_map()
    assert meta.get(gallery.settings_folder_key(row), {}).get("favorite") is True
    assert legacy not in meta


def test_generation_times_are_recovered_from_comfyuis_logs(tmp_path):
    db = Database(tmp_path / "t.db")
    library = _kept(tmp_path, db)
    db.insert_generation(NewGeneration(prompt_id="p1", workflow_name="sdxl_t2i",
                         workflow_version="imported", params_json="{}",
                         workflow_json="{}", source="imported"))
    finished = datetime(2026, 6, 29, 12, 20, 53).astimezone().timestamp()
    image = library.places.folder("image") / "sdxl_t2i_00001_.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"")
    db.update_generation(
        "p1", status="completed",
        output_files=json.dumps([{"filename": image.name, "subfolder": "image"}]),
        completed_at=datetime.fromtimestamp(finished, tz=UTC).isoformat())
    library.log_dir.mkdir()
    (library.log_dir / "comfyui.log").write_text(
        "[2026-06-29 12:20:53.244] Prompt executed in 15.26 seconds\n",
        encoding="utf-8")

    keep_up(library, app_open=_closed, tell_of_changes=_unheard)

    assert db.get_generation("p1")["duration_seconds"] == 15.26, (
        "so estimates have history to draw on before any new run is timed live")


def _trashed_years_ago(db, prompt_id):
    row = _completed_image(db, prompt_id)
    db.delete_generation(prompt_id)
    db.record_trashed(prompt_id, row, {"moves": [], "subdir": None})
    with closing(sqlite3.connect(db.path)) as conn:
        conn.execute("UPDATE deletions SET deleted_at = ?", ("2024-01-01 00:00:00",))
        conn.commit()


def test_a_trashed_item_is_kept_however_long_it_has_been_held(tmp_path):
    db = Database(tmp_path / "t.db")
    _trashed_years_ago(db, "p1")

    keep_up(_kept(tmp_path, db), app_open=_closed, tell_of_changes=_unheard)

    assert [record["prompt_id"] for record in db.list_trashed()] == ["p1"]


def test_a_soundless_copy_sent_down_a_lane_has_its_video_sent_there_as_it_folds(tmp_path):
    output = tmp_path / "output"
    (output / "video").mkdir(parents=True)
    (output / "video" / "flf2v_loop_00001-audio.mp4").write_bytes(b"with its sound")
    (output / "video" / "flf2v_loop_00001.mp4").write_bytes(b"without")
    db = Database(tmp_path / "t.db")
    for prompt_id, filename, source in (("video", "flf2v_loop_00001-audio.mp4", "generated"),
                                        ("copy", "flf2v_loop_00001.mp4", "imported")):
        db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="wan22_flf2v_loop",
                             workflow_version="v009", params_json="{}", workflow_json="{}",
                             source=source))
        db.update_generation(prompt_id, status="completed", output_files=json.dumps(
            [{"filename": filename, "subfolder": "video", "type": "output"}]))
    db.mark_genau_exported("copy")
    inbox = InboxThatKeepsAList()
    library = _kept(tmp_path, db, inbox=inbox)

    assert _the_pass("_merge_silent_copies").run(library) == 1

    assert inbox.handed == [output / "video" / "flf2v_loop_00001-audio.mp4"]
    assert db.get_generation("video")["genau_exported_at"]


def test_an_enhancement_of_a_deleted_image_goes_to_the_trash(tmp_path, monkeypatch):
    output = tmp_path / "output"
    (output / "image").mkdir(parents=True)
    (output / "image" / "image_enhance_00001_.png").write_bytes(b"enhanced")
    monkeypatch.setattr(config, "COMFYUI_INPUT_DIR", tmp_path / "input")
    db = Database(tmp_path / "t.db")
    db.insert_generation(NewGeneration(prompt_id="enhancement", workflow_name="image_enhance",
                         workflow_version="v003", workflow_json="{}",
                         params_json=json.dumps({"input_image": "image/deleted.png [output]"})))
    db.update_generation("enhancement", status="completed", output_files=json.dumps(
        [{"filename": "image_enhance_00001_.png", "subfolder": "image", "type": "output"}]))
    library = _kept(tmp_path, db)

    assert _the_pass("_fold_enhancements").run(library) == 1

    assert db.get_generation("enhancement") is None
    assert db.get_trashed("enhancement") is not None
    assert db.get_trashed("enhancement")["deleted_by"] == Deleter.ORIGENERATOR
    assert not (output / "image" / "image_enhance_00001_.png").exists()


def test_a_videos_first_frame_filed_in_another_folder_goes_to_the_trash(
        tmp_path, monkeypatch):
    output = tmp_path / "output"
    for subfolder, filename in (("video", "scene_one_00001.mp4"), ("image", "scene_one_00001.png")):
        (output / subfolder).mkdir(parents=True)
        (output / subfolder / filename).write_bytes(b"one run")
    db = Database(tmp_path / "t.db")
    graph = json.dumps({"1": {"class_type": "WanFirstLastFrameToVideo", "inputs": {}}})
    for prompt_id, subfolder, filename in (("video", "video", "scene_one_00001.mp4"),
                                           ("first-frame", "image", "scene_one_00001.png")):
        db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="wan22_flf2v_loop",
                             workflow_version="imported", params_json="{}",
                             workflow_json=graph, source="imported"))
        db.update_generation(prompt_id, status="completed", output_files=json.dumps(
            [{"filename": filename, "subfolder": subfolder, "type": "output"}]))
    library = _kept(tmp_path, db)

    _the_pass("_tidy_video_previews").run(library)

    assert db.get_generation("first-frame") is None
    assert db.get_trashed("first-frame") is not None
    assert db.get_generation("video") is not None
    assert (output / "video" / "scene_one_00001.mp4").exists()


def _saved_long_enough_ago(file):
    os.utime(file, (file.stat().st_mtime - LONG_ENOUGH_TO_HAVE_LANDED_S - 60,) * 2)


def test_what_a_run_left_in_its_folder_never_becomes_an_item_of_its_own(tmp_path):
    places = places_in(tmp_path / "saves")
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="going", workflow_name="sdxl_t2i", workflow_version="v1",
                         params_json="{}", workflow_json="{}"))
    db.update_generation("going", status="running")
    for prompt_id in ("going", "gone"):
        saved = places.run(prompt_id) / "image" / f"{prompt_id}_t2i_00001_.png"
        saved.parent.mkdir(parents=True)
        saved.write_bytes(b"png")
        _saved_long_enough_ago(saved)
    library = _kept(tmp_path, db, places)

    _the_pass("_import_new_files").run(library)

    assert [row["prompt_id"] for row in db.list_generations()] == ["going"]
    assert (places.run("gone") / "image" / "gone_t2i_00001_.png").is_file()
    assert (places.run("going") / "image" / "going_t2i_00001_.png").is_file()


def test_a_file_saved_in_the_last_minutes_waits_for_the_next_upkeep(tmp_path):
    library = _kept(tmp_path)
    folder = library.places.folder("image")
    folder.mkdir(parents=True)
    for name in ("settled_00001_.png", "landing_00001_.png"):
        Image.new("RGB", (8, 8)).save(folder / name)
    _saved_long_enough_ago(folder / "settled_00001_.png")

    assert _the_pass("_import_new_files").run(library) == 1

    [row] = library.db.list_generations()
    assert json.loads(row["output_files"])[0]["filename"] == "settled_00001_.png", (
        "another program may still be writing the newer one down as the run that made it")
