import sqlite3
import threading

import pytest
from app_support.threading_utils import wait_until

from origenerator.db import Database, NewGeneration
from origenerator.db_generations import _ASKED_WHEN_FINISHED
from origenerator.generation_state import GenerationSource


def _video(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="vid-001", workflow_name="wan22_i2v", workflow_version="v1",
        params_json="{}", workflow_json="{}"))
    return db


class _SaysWhenAsked:
    def __init__(self, changes):
        self._changes = changes
        self.asked = threading.Event()

    def changed_since_last_asked(self):
        self.asked.set()
        return self._changes.changed_since_last_asked()


class _CountsWhoWaits:
    def __init__(self, lock):
        self._lock = lock
        self.waited = 0

    def __enter__(self):
        self.waited += 1
        return self._lock.__enter__()

    def __exit__(self, *exc):
        return self._lock.__exit__(*exc)


def test_a_listing_asked_for_during_one_go_waits_for_it_instead_of_freezing_the_window(tmp_path):
    db = _video(tmp_path)
    store = db.generations
    store._own_changes = said = _SaysWhenAsked(store._own_changes)
    store._file._owning = owning = _CountsWhoWaits(store._file._owning)
    listed_off_the_window = threading.Thread(target=db.list_generations, daemon=True)

    with db.in_one_go():
        waited_before = owning.waited
        listed_off_the_window.start()
        wait_until(lambda: said.asked.is_set() or owning.waited > waited_before)
        listed = db.list_generations()
    listed_off_the_window.join()

    assert [row["prompt_id"] for row in listed] == ["vid-001"]


def test_sending_down_the_genau_lane_again_after_taking_it_back_retracts_the_withdrawal(tmp_path):
    db = _video(tmp_path)
    db.mark_genau_exported("vid-001")
    db.mark_genau_unsent("vid-001")

    row = db.get_generation("vid-001")
    assert row["genau_exported_at"] is None
    assert row["genau_unsent_at"] is not None

    db.mark_genau_exported("vid-001")

    row = db.get_generation("vid-001")
    assert row["genau_exported_at"] is not None
    assert row["genau_unsent_at"] is None


def test_the_two_lanes_keep_their_own_stamps(tmp_path):
    db = _video(tmp_path)
    db.mark_evolver_exported("vid-001")
    db.mark_genau_exported("vid-001")
    db.mark_genau_unsent("vid-001")

    row = db.get_generation("vid-001")
    assert row["evolver_exported_at"] is not None
    assert row["evolver_unsent_at"] is None


def test_a_videos_watch_counts_are_kept_on_its_row(tmp_path):
    db = _video(tmp_path)

    db.set_watch_counts("vid-001", {"completions": 3, "skips": 1, "locks": 2})

    row = db.get_generation("vid-001")
    assert (row["watch_completions"], row["watch_skips"], row["watch_locks"]) == (3, 1, 2)


def test_what_the_library_records_of_a_video_is_kept_on_its_row(tmp_path):
    db = _video(tmp_path)

    db.set_library_record("vid-001", web_url="https://example.com/watch/101",
                          library_id="made-up-id", upscale_provenance='{"tool": "Example Upscaler"}')

    row = db.get_generation("vid-001")
    assert (row["web_url"], row["library_id"], row["upscale_provenance"]) == (
        "https://example.com/watch/101", "made-up-id", '{"tool": "Example Upscaler"}')


def test_the_library_record_writes_only_its_own_columns(tmp_path):
    db = _video(tmp_path)

    db.set_library_record("vid-001", video_seconds=4.5)
    assert db.get_generation("vid-001")["video_seconds"] == 4.5
    with pytest.raises(ValueError, match="favorite"):
        db.set_library_record("vid-001", favorite=1)


def test_a_write_to_the_gallery_tells_whoever_asked_and_a_read_tells_no_one(tmp_path):
    db, told = _video(tmp_path), []
    db.when_changed(lambda: told.append("changed"))

    db.get_generation("vid-001")
    db.list_generations()
    reads = list(told)
    db.set_watch_counts("vid-001", {"completions": 1})

    assert (reads, told) == ([], ["changed"])


@pytest.mark.parametrize("source", [GenerationSource.REPLACED, GenerationSource.LEFT_OUT])
def test_a_replaced_or_left_out_row_is_left_out_of_the_listing_yet_found_by_its_id(
        tmp_path, source):
    db = _video(tmp_path)
    db.insert_generation(NewGeneration(
        prompt_id="vid-002", workflow_name="wan22_i2v", workflow_version="v1",
        params_json="{}", workflow_json="{}", source=source))

    assert ([row["prompt_id"] for row in db.list_generations()],
            db.get_generation("vid-002")["source"]) == (["vid-001"], source)


def test_a_row_read_out_of_the_gallery_is_a_copy_so_changing_it_writes_nothing(tmp_path):
    db = _video(tmp_path)

    db.get_generation("vid-001")["status"] = "completed"
    db.list_generations()[0]["status"] = "completed"

    assert db.get_generation("vid-001")["status"] == "pending"


def test_a_file_is_traced_to_its_generation_and_a_generation_made_since_is_found_too(tmp_path):
    db = _video(tmp_path)
    db.update_generation("vid-001", output_files='[{"filename": "wan22_i2v_00001_.mp4"}]')
    first = db.generation_of_file("C:/library/videos/wan22_i2v_00001__topaz.mp4")
    db.insert_generation(NewGeneration(
        prompt_id="vid-002", workflow_name="wan22_i2v", workflow_version="v1",
        params_json="{}", workflow_json="{}"))
    db.update_generation("vid-002", output_files='[{"filename": "wan22_i2v_00002_.mp4"}]')

    assert (first, db.generation_of_file("C:/library/videos/wan22_i2v_00002_.mp4"),
            db.generation_of_file("C:/library/videos/no_such_00009_.mp4")) == (
        "vid-001", "vid-002", None)


def test_rows_read_together_are_the_rows_read_one_by_one(tmp_path):
    db = _video(tmp_path)

    assert db.get_generations(["vid-001", "never-made"]) == {"vid-001": db.get_generation("vid-001")}


def test_asking_what_waits_for_a_finish_reads_only_the_items_that_asked(tmp_path):
    Database(tmp_path / "test.db")
    with sqlite3.connect(tmp_path / "test.db") as conn:
        plan = conn.execute(f"EXPLAIN QUERY PLAN {_ASKED_WHEN_FINISHED}", ("completed",)).fetchall()

    assert [step[-1] for step in plan] == [
        "SEARCH generations USING INDEX idx_generations_asked_when_finished (status=?)"], (
        "a walk of every finished item reads the whole of each item's row to reach the two "
        "columns, settings and all, on the window's thread as Origenerator opens and as "
        "each job finishes")
