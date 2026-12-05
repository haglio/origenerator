from __future__ import annotations

from origenerator import generation_state
from origenerator.job_rows import JobRows


def _row(prompt_id, status, workflow="sdxl_t2i", **extra):
    return {"prompt_id": prompt_id, "status": status, "workflow_name": workflow,
            "duration_seconds": None, **extra}


def test_the_jobs_are_the_rows_still_being_made_in_the_order_listed():
    rows = [_row("waiting", "pending"), _row("made", "completed"), _row("going", "running"),
            _row("failed", "error")]

    assert [row["prompt_id"] for row in JobRows(rows).in_progress] == ["waiting", "going"]


def test_a_row_is_found_by_its_id_whether_or_not_it_is_still_being_made():
    made = _row("made", "completed")

    assert JobRows([made]).row_for("made") is made
    assert JobRows([made]).row_for("unheard of") is None
    assert JobRows([made]).row_for(None) is None


def test_a_workflows_typical_time_is_the_middle_of_its_newest_finished_runs():
    rows = [_row(f"r{n}", "completed", id=n, duration_seconds=float(n)) for n in range(1, 13)]
    rows += [_row("still going", "running", id=99, duration_seconds=900.0),
             _row("another", "completed", "wan22_i2v", id=100, duration_seconds=500.0)]

    assert JobRows(rows).typical_seconds("sdxl_t2i") == 7.5
    assert JobRows(rows).typical_seconds("wan22_i2v") == 500.0
    assert JobRows(rows).typical_seconds("never run") is None


def test_rows_read_afresh_stand_in_for_the_ones_listed():
    listed = JobRows([_row("a", "pending"), _row("b", "pending"), _row("c", "completed")])
    going, done = _row("a", "running"), _row("b", "completed", thumbnail_path="b.jpg")
    new = _row("new", "pending")

    fresh = listed.with_fresh({"a": going, "b": done, "new": new})

    assert fresh.in_progress == [going, new]
    assert fresh.row_for("b") is done
    assert fresh.row_for("c") is listed.row_for("c")
    assert fresh.holds_all(["a", "c", "new"])
    assert not listed.holds_all(["a", "new"])
    assert listed.in_progress == [_row("a", "pending"), _row("b", "pending")]


def test_every_workflows_typical_time_is_worked_out_in_one_pass_over_the_rows():
    class CountedPasses(list):
        passes = 0

        def __iter__(self):
            self.passes += 1
            return super().__iter__()

    rows = CountedPasses(_row(f"{workflow}{n}", "completed", workflow, id=n, duration_seconds=1.0)
                         for n in range(3) for workflow in ("sdxl_t2i", "wan22_i2v", "krea2_t2i"))
    listed = JobRows(rows)

    for workflow in ("sdxl_t2i", "wan22_i2v", "krea2_t2i"):
        listed.typical_seconds(workflow)

    assert rows.passes == 1


def test_an_audio_run_is_no_line_of_the_job_queue():
    rows = [_row("his", "running"), _row("audio run", "running", "audio_for_video", source="audio")]

    listed = JobRows(rows)

    assert [row["prompt_id"] for row in listed.in_progress] == ["his"]
    assert [row["prompt_id"] for row in listed.with_fresh({}).in_progress] == ["his"]
    assert listed.row_for("audio run") is rows[1]


def test_one_switch_puts_audio_runs_in_the_job_queue(monkeypatch):
    monkeypatch.setattr(generation_state, "KEPT_OUT_OF_THE_JOB_QUEUE", ())
    rows = [_row("his", "running"), _row("audio run", "running", "audio_for_video", source="audio")]

    assert [row["prompt_id"] for row in JobRows(rows).in_progress] == ["his", "audio run"]
