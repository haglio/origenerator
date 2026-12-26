from __future__ import annotations

import gc
import json
import logging
import threading
import time
import urllib.error
import weakref
from io import BytesIO
from pathlib import Path
from types import MappingProxyType
from unittest.mock import MagicMock

import pytest
from PIL import Image
from PySide6.QtCore import QObject, Signal
from shared_ui.testing import appending_to

from origenerator import config, gallery, queue_line
from origenerator.comfyui_client import ComfyUIClient
from origenerator.db import Database, NewGeneration
from origenerator.generation_state import GenerationSource
from origenerator.gui import generation_job as generation_job_module
from origenerator.gui import job_queue as job_queue_module
from origenerator.gui.job_queue import (
    COMFYUI_DID_NOT_START,
    CanMove,
    JobQueue,
    _parse_progress_state,
)
from origenerator.media import MediaType
from origenerator.queue_line import VIDEOS_WAIT_AFTER_AN_IMAGE_S
from origenerator.run_toast import RunOutcome
from origenerator.workflows import WORKFLOW_REGISTRY
from tests.comfyui_folders import SUITE_FOLDERS
from tests.never_answered import NeverAnswered
from tests.story_voices import voices_asked_for
from tests.waiting import until

_I2V = WORKFLOW_REGISTRY["wan22_i2v"]
_IMAGE_WF = "flux_t2i_upscaled"


def _client():
    client = ComfyUIClient(folders=SUITE_FOLDERS)
    client.submit_job = MagicMock(return_value="comfy-X")
    client.interrupt = MagicMock()
    client.cancel_prompt = MagicMock()
    client.fetch_history = MagicMock(return_value={})
    client.forget_history = MagicMock()
    client.executing_prompts = MagicMock(return_value=set())
    return client


def _params(**over):
    params = dict(_I2V.default_params())
    params.update(over)
    return params


def _image_row(prompt_id="img-1", filename="frame_001.png", seed=100):
    image_wf = WORKFLOW_REGISTRY[_IMAGE_WF]
    return {
        "prompt_id": prompt_id,
        "workflow_name": _IMAGE_WF,
        "workflow_version": image_wf.version,
        "status": "completed",
        "source": "generated",
        "params_json": json.dumps({**image_wf.default_params(), "seed": seed}),
        "workflow_json": "{}",
        "output_files": json.dumps([{"filename": filename, "subfolder": "", "type": "output"}]),
    }


def _video_row(prompt_id="vid-1", input_image="frame_001.png [output]", noise_seed=11, seed=22):
    return {
        "prompt_id": prompt_id,
        "workflow_name": "wan22_i2v",
        "status": "completed",
        "source": "generated",
        "params_json": json.dumps(_params(input_image=input_image, noise_seed=noise_seed, seed=seed)),
    }


def _launched_params(db, workflow_name):
    row = next(r for r in db.list_generations() if r["workflow_name"] == workflow_name)
    return json.loads(row["params_json"])


def test_start_prepared_launches_and_tracks_the_job(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)

    started = queue.start_prepared("video/wf/deadbeef", _I2V, _params(seed=3, noise_seed=9))

    assert started == queue.jobs["video/wf/deadbeef"].prompt_id
    assert "video/wf/deadbeef" in queue.jobs
    client.submit_job.assert_called_once()
    rows = db.list_generations()
    assert len(rows) == 1
    assert rows[0]["status"] == "running"
    assert json.loads(rows[0]["params_json"])["seed"] == 3


def test_an_interrupted_job_lands_as_an_error_not_a_completion(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("video/wf/deadbeef", _I2V, _params(seed=3, noise_seed=9))
    prompt_id = queue.jobs["video/wf/deadbeef"].prompt_id

    client.job_completed.emit(prompt_id, {"outputs": {}})

    row = db.get_generation(prompt_id)
    assert row["status"] == "error", (
        "ComfyUI ends an interrupted run like a finished one with no files; recorded as finished "
        "it would be an item with nothing on disk, hidden in the gallery")
    assert not json.loads(row["output_files"] or "[]")
    assert "video/wf/deadbeef" not in queue.jobs


def test_finished_names_the_folder_and_the_generation(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("k", _I2V, _params())
    prompt_id = queue.job_for("k").prompt_id
    finished = []
    queue.finished.connect(lambda key, pid: finished.append((key, pid)))

    queue.job_for("k").finished.emit([{"filename": "out.mp4"}], None, 1.0)

    assert finished == [("k", prompt_id)]


def test_a_video_that_lands_is_handed_on_to_be_given_its_starting_frame(qtbot, tmp_path):
    given = []
    queue = JobQueue(Database(tmp_path / "test.db"), _client(), give_starting_frame=given.append)
    t2v = WORKFLOW_REGISTRY["wan22_t2v"]
    queue.start_prepared("k", t2v, dict(t2v.default_params()))
    prompt_id = queue.job_for("k").prompt_id

    queue.job_for("k").finished.emit([{"filename": "out.mp4"}], None, 1.0)

    assert given == [prompt_id]


def test_start_prepared_records_the_callers_source(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)

    queue.start_prepared("k", _I2V, _params(), source="experiment")

    assert db.list_generations()[0]["source"] == "experiment"


def test_a_second_user_launch_joins_a_folder_already_running(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    queue.start_prepared("k", _I2V, _params(seed=3))

    again = queue.start_prepared("k", _I2V, _params(seed=99))

    assert again
    assert len(queue.all_jobs) == 2
    client.submit_job.assert_called_once()


def test_the_folders_live_tile_follows_the_folders_job_nearest_the_front(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    first = _launch_image(queue, "k", seed=3)
    assert queue.job_for("k") is first
    second = _launch_image(queue, "k", seed=99)

    assert queue.job_for("k") is second
    assert queue.jobs == {"k": second}
    assert queue.queue_order == [second.prompt_id, first.prompt_id]
    assert queue.has("k") is True


def test_the_folders_making_jobs_line_up_the_queue_once_however_many_folders_there_are(
        qtbot, tmp_path, monkeypatch):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    made = [_launch_image(queue, f"k{n}", seed=n) for n in range(6)]
    lined_up = []
    line = JobQueue._line
    monkeypatch.setattr(JobQueue, "_line", lambda self: lined_up.append(1) or line(self))

    jobs = queue.jobs

    assert (jobs, len(lined_up)) == ({f"k{n}": job for n, job in enumerate(made)}, 1), (
        "every Generate tab asks which folders are making one at each redraw, and lining the "
        "queue up again for each folder held the window's thread with forty jobs waiting")

def test_an_experiment_never_stacks_onto_a_busy_folder(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    queue.start_prepared("k", _I2V, _params(seed=3))

    again = queue.start_prepared("k", _I2V, _params(seed=99), source="experiment")

    assert again is None
    client.submit_job.assert_called_once()


def test_a_generation_asked_for_with_no_server_never_starts(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), client=None)

    assert queue.start_prepared("k", _I2V, _params()) is None


def test_reroll_video_seed_keeps_the_frame_and_rerolls_only_the_video_seed(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)

    queue.reroll_video_seed("k", _video_row(noise_seed=11, seed=22))

    client.submit_job.assert_called_once()
    rows = db.list_generations()
    assert len(rows) == 1
    assert rows[0]["workflow_name"] == "wan22_i2v"
    params = _launched_params(db, "wan22_i2v")
    assert params["input_image"] == "frame_001.png [output]"
    assert params["noise_seed"] != 11


def test_reroll_image_seed_regenerates_the_frame_then_keeps_the_video_seed(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    image = _image_row(seed=100)
    db.restore_generation(image)

    queue.reroll_image_seed("k", _video_row(noise_seed=11, seed=22), [image])

    client.submit_job.assert_called_once()
    assert _launched_params(db, _IMAGE_WF)["seed"] != 100

    image_job = queue.job_for("k")
    image_job.finished.emit(
        [{"filename": "newframe.png", "subfolder": "", "type": "output"}], None, 1.0
    )
    assert client.submit_job.call_count == 2
    video_params = _launched_params(db, "wan22_i2v")
    assert video_params["input_image"] == "newframe.png [output]"
    assert video_params["noise_seed"] == 11
    assert video_params["seed"] == 22


def test_reroll_image_seed_is_a_noop_when_the_frame_is_not_rebuildable(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)

    queue.reroll_image_seed("k", _video_row(input_image="uploaded.png [input]"), [])

    client.submit_job.assert_not_called()
    assert not queue.has("k")


def test_start_rerolls_both_the_frame_and_the_video_seed(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    image = _image_row(seed=100)
    db.restore_generation(image)
    group = gallery.SettingsGroup("k", "settings", [_video_row(noise_seed=11, seed=22)])

    queue.start_reroll("k", group, [image])

    client.submit_job.assert_called_once()
    assert _launched_params(db, _IMAGE_WF)["seed"] != 100
    image_job = queue.job_for("k")
    image_job.finished.emit(
        [{"filename": "newframe.png", "subfolder": "", "type": "output"}], None, 1.0
    )
    video_params = _launched_params(db, "wan22_i2v")
    assert video_params["input_image"] == "newframe.png [output]"
    assert video_params["noise_seed"] != 11


def test_a_folder_reroll_launches_nothing_when_no_row_names_its_starting_image(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)

    queue.start_reroll("k", gallery.SettingsGroup("k", "settings", [_video_row(input_image="")]), [])

    client.submit_job.assert_not_called()
    assert not queue.has("k")


def test_a_second_chained_reroll_queues_behind_the_first(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    image = _image_row()
    db.restore_generation(image)
    group = gallery.SettingsGroup("k", "settings", [_video_row()])
    queue.start_reroll("k", group, [image])

    queue.start_reroll("k", group, [image])

    assert len(queue.all_jobs) == 2
    client.submit_job.assert_called_once()


def test_user_launch_preempts_a_running_experiment(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("exp-key", _I2V, _params(), source="experiment")
    experiment = queue.job_for("exp-key")
    client.progress.emit(experiment.prompt_id, "s", 1, 10)

    started = queue.start_prepared("user-key", _I2V, _params(seed=7))

    assert started
    assert client.interrupt.call_count == 1, (
        "an experiment left in front would leave the user's bar standing still, like a hang, "
        "so a launch of the user's takes the machine from it")
    assert not queue.has("exp-key")
    assert db.get_generation(experiment.prompt_id) is None
    assert queue.has("user-key")


def test_user_launch_dequeues_a_still_queued_experiment_by_name(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("exp-key", _I2V, _params(), source="experiment")
    experiment = queue.job_for("exp-key")

    queue.start_prepared("user-key", _I2V, _params(seed=7))

    client.cancel_prompt.assert_called_once_with(experiment.prompt_id)
    client.interrupt.assert_called_once_with(experiment.prompt_id)


def test_per_seed_rerolls_preempt_experiments_too(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("exp-key", _I2V, _params(), source="experiment")

    queue.reroll_video_seed("k", _video_row())

    assert not queue.has("exp-key"), (
        "every launch of the user's goes through the one admission, which clears the experimenter, so no "
        "path of theirs can skip it")
    assert queue.has("k")


def test_an_experiment_launch_never_preempts(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("exp-1", _I2V, _params(), source="experiment")

    queue.start_prepared("exp-2", _I2V, _params(seed=5), source="experiment")

    client.interrupt.assert_not_called()
    client.cancel_prompt.assert_not_called()
    assert queue.has("exp-1")


@pytest.mark.parametrize("source", ["base_render", "backfill"])
def test_other_work_nobody_asked_for_never_preempts_an_experiment_either(qtbot, tmp_path,
                                                                        source):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("exp-1", _I2V, _params(), source="experiment")

    queue.start_prepared("other", _I2V, _params(seed=5), source=source)

    client.interrupt.assert_not_called()
    client.cancel_prompt.assert_not_called()
    assert queue.has("exp-1")


def test_user_launch_claims_the_experiments_own_folder(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("k", _I2V, _params(), source="experiment")

    started = queue.start_prepared("k", _I2V, _params(seed=7))

    assert started
    assert queue.job_for("k").source == "generated"
    assert client.submit_job.call_count == 2


def test_reconnected_experiments_stay_preemptible(qtbot, tmp_path):
    client = _client()
    client.executing_prompts.return_value = {"exp-rr"}
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    db.insert_generation(NewGeneration(prompt_id="exp-rr", workflow_name="sdxl_t2i", workflow_version="v",
                         positive_prompt="x", seed=1,
                         params_json=json.dumps({**wf.default_params(), "seed": 1}),
                         workflow_json="{}", source="experiment"))
    db.update_generation("exp-rr", status="running")
    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    queue.start_prepared("user-key", _I2V, _params(seed=7))

    client.interrupt.assert_called_once()
    assert db.get_generation("exp-rr") is None


def test_progress_tick_persists_the_jobs_progress_to_its_row(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    key = "video/wf/deadbeef"
    queue.start_prepared(key, _I2V, _params(steps=20, seed=3, noise_seed=9))
    job = queue.jobs[key]

    client.progress.emit(job.prompt_id, "s", 5, 10)

    state = json.loads(db.get_generation(job.prompt_id)["progress_json"])
    assert state["last_progress"] == list(job.last_progress)


def test_progress_persistence_is_throttled(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(job_queue_module, "_PROGRESS_PERSIST_INTERVAL_S", 3600)
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    key = "video/wf/deadbeef"
    queue.start_prepared(key, _I2V, _params(steps=20))
    pid = queue.jobs[key].prompt_id

    client.progress.emit(pid, "s", 5, 10)
    first = db.get_generation(pid)["progress_json"]
    client.progress.emit(pid, "s", 6, 10)
    assert db.get_generation(pid)["progress_json"] == first, (
        "the interval is set here, not waited out: a machine that stalls a second between two emits "
        "would otherwise write the second one")

    monkeypatch.setattr(job_queue_module, "_PROGRESS_PERSIST_INTERVAL_S", 0)
    client.progress.emit(pid, "s", 7, 10)
    assert db.get_generation(pid)["progress_json"] != first


def test_taking_the_jobs_back_reads_the_library_once_and_files_them_where_the_gallery_does(
        qtbot, tmp_path, monkeypatch):
    client = _client()
    client.executing_prompts.return_value = {"rr"}
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    for prompt_id, status in (("rr", "running"), ("pp", "pending")):
        db.insert_generation(NewGeneration(
            prompt_id=prompt_id, workflow_name="sdxl_t2i", workflow_version="v",
            positive_prompt="x", seed=1, params_json=json.dumps({**wf.default_params(), "seed": 1}),
            workflow_json="{}"))
        db.update_generation(prompt_id, status=status)
    db.restore_generation(_image_row())
    for prompt_id in ("vid-1", "vid-2"):
        db.restore_generation({**_video_row(prompt_id=prompt_id), "status": "pending",
                               "workflow_version": _I2V.version, "workflow_json": "{}"})
    queue.enhance_images_with(lambda image: None)
    listed = []
    listing = db.list_generations
    monkeypatch.setattr(db, "list_generations", lambda: listed.append(1) or listing())

    queue.reconnect_running(folder_key_of=lambda row: f"folder of {row['prompt_id']}")

    assert len(listed) == 1, "each listing copies every item of the library on the window's thread"
    assert [queue.job_for(f"folder of {prompt_id}").prompt_id
            for prompt_id in ("rr", "pp", "vid-1", "vid-2")] == ["rr", "pp", "vid-1", "vid-2"]


@pytest.mark.parametrize("status", ["running", "pending"])
def test_a_video_enhancement_the_last_copy_left_unfinished_is_not_taken_up(qtbot, tmp_path,
                                                                            status):
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, _client())
    db.insert_generation(NewGeneration(prompt_id="enh", workflow_name=gallery.VIDEO_ENHANCE_WORKFLOW,
                                       workflow_version="v", params_json="{}", workflow_json="{}"))
    db.update_generation("enh", status=status)

    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert (queue.jobs, db.get_generation("enh")) == ({}, None), (
        "an encode never outlives the copy of the app that ran it, and its unfinished file "
        "went with it, so the video simply stays unenhanced")


def test_reconnect_running_seeds_progress_from_the_row(qtbot, tmp_path):
    client = _client()
    client.executing_prompts.return_value = {"rr"}
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    db.insert_generation(NewGeneration(prompt_id="rr", workflow_name="sdxl_t2i", workflow_version="v",
                         positive_prompt="x", seed=1,
                         params_json=json.dumps({**wf.default_params(), "seed": 1}),
                         workflow_json="{}"))
    db.update_generation("rr", status="running", progress_json=json.dumps(
        {"last_progress": [30, 50],
         "tracker": {"total": 50, "banked": 0, "stage_max": 50, "last_value": 30}}))

    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    job = next(j for j in queue.jobs.values() if j.prompt_id == "rr")
    assert job.last_progress == (30, 50), (
        "the value last shown is saved beside the tracker, so even a job with no recognized "
        "sampler, whose raw numbers, a node at a time, give the tracker no ramp to restore, "
        "comes back at what it last showed")


def _image_params(**over):
    params = dict(WORKFLOW_REGISTRY[_IMAGE_WF].default_params())
    params.update(over)
    return params


def _launch_image(queue, key, **over):
    queue.start_prepared(key, WORKFLOW_REGISTRY[_IMAGE_WF], _image_params(**over))
    return queue.newest_job_for(key)


def _launch_video(queue, key, **over):
    queue.start_prepared(key, _I2V, _params(**over))
    return queue.newest_job_for(key)


def test_queue_order_starts_out_empty(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    assert queue.queue_order == []


def test_comfyui_is_handed_one_job_at_a_time(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)

    first = _launch_video(queue, "k1", seed=1)
    second = _launch_video(queue, "k2", seed=2)

    assert client.submit_job.call_count == 1, (
        "the queue hands ComfyUI one prompt at a time so the Job Queue can still be put in "
        "another order by whoever is watching")
    assert db.get_generation(first.prompt_id)["status"] == "running"
    assert db.get_generation(second.prompt_id)["status"] == "pending"
    assert queue.queue_order == [first.prompt_id, second.prompt_id]


def test_the_next_job_goes_the_moment_the_one_before_it_lands(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    first = _launch_video(queue, "k1", seed=1)
    second = _launch_video(queue, "k2", seed=2)

    first.finished.emit([{"filename": "out.mp4"}], None, 1.0)

    assert [call.args[1] for call in client.submit_job.call_args_list] == [
        first.prompt_id, second.prompt_id
    ]


def test_a_cancelled_job_starts_the_next_one_rather_than_stalling(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    first = _launch_video(queue, "k1", seed=1)
    second = _launch_video(queue, "k2", seed=2)

    queue.cancel_job(first.prompt_id)

    assert client.submit_job.call_args_list[-1].args[1] == second.prompt_id


def _frame_png() -> bytes:
    frame = BytesIO()
    Image.new("RGB", (40, 80), "red").save(frame, "PNG")
    return frame.getvalue()


def test_a_canceled_run_keeps_its_seeds_beside_the_last_frame_it_streamed(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    job = _launch_video(queue, "k1", noise_seed=11, audio_seed=33)
    client.preview_image.emit(job.prompt_id, _frame_png())

    queue.cancel_job(job.prompt_id)

    kept = db.list_seed_uses()
    assert {(r["kind"], r["seed_key"], r["seed"], r["media_type"]) for r in kept} == {
        ("canceled", "noise_seed", 11, "video"), ("canceled", "audio_seed", 33, "video")}
    assert all(Path(r["thumbnail_path"]).is_file() for r in kept)


def test_a_run_that_fails_keeps_its_seeds_too(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    job = _launch_video(queue, "k1", noise_seed=11, audio_seed=33)

    job.failed.emit("out of memory")

    assert {(r["kind"], r["seed"]) for r in db.list_seed_uses()} == {
        ("failed", 11), ("failed", 33)}


def test_an_experiment_stopped_for_the_person_keeps_no_seeds(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("k1", _I2V, _params(noise_seed=11), source=GenerationSource.EXPERIMENT)

    queue.cancel_job(queue.newest_job_for("k1").prompt_id)

    assert db.list_seed_uses() == []


def test_a_submit_the_server_refuses_hands_over_the_next_one(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    client.submit_job = MagicMock(side_effect=[RuntimeError("bad prompt"), "ok"])

    _launch_video(queue, "k1", seed=1)
    second = _launch_video(queue, "k2", seed=2)

    statuses = {row["prompt_id"]: row["status"] for row in db.list_generations()}
    assert statuses.pop(second.prompt_id) == "running"
    assert list(statuses.values()) == ["error"]


def test_background_work_the_server_refuses_is_recorded_but_not_announced(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    client.submit_job = MagicMock(side_effect=RuntimeError("bad prompt"))
    said = []
    queue.failed.connect(lambda key, message: said.append(key))

    queue.start_prepared("e1", WORKFLOW_REGISTRY[_IMAGE_WF], _image_params(),
                         source=GenerationSource.EXPERIMENT)

    assert said == []
    assert [row["status"] for row in db.list_generations()] == ["error"]


def _comfyui_down():
    return urllib.error.URLError(ConnectionRefusedError(
        10061, "No connection could be made because the target machine actively refused it"))


class _ComfyUIComingUp:
    def __init__(self, comes_up=True):
        self.comes_up = comes_up
        self.times = 0
        self.finish = threading.Event()

    def __call__(self):
        self.times += 1
        self.finish.wait(5)
        return self.comes_up


def test_a_press_while_comfyui_is_down_waits_as_queued_until_comfyui_answers(qtbot, tmp_path):
    client = _client()
    client.submit_job = MagicMock(side_effect=[_comfyui_down(), "comfy-X"])
    db = Database(tmp_path / "test.db")
    coming_up = _ComfyUIComingUp()
    queue = JobQueue(db, client, bring_up_comfyui=coming_up)
    said = []
    queue.failed.connect(lambda key, message: said.append(message))

    job = _launch_video(queue, "k1", seed=1)

    assert db.get_generation(job.prompt_id)["status"] == "pending"
    assert queue.queue_order == [job.prompt_id]
    coming_up.finish.set()
    qtbot.waitUntil(lambda: db.get_generation(job.prompt_id)["status"] == "running", timeout=5000)
    assert said == []


def test_everything_waiting_on_comfyui_fails_together_saying_origenerator_couldnt_start_it(
        qtbot, tmp_path):
    client = _client()
    client.submit_job = MagicMock(side_effect=_comfyui_down())
    db = Database(tmp_path / "test.db")
    coming_up = _ComfyUIComingUp(comes_up=False)
    queue = JobQueue(db, client, bring_up_comfyui=coming_up)
    said = []
    queue.failed.connect(lambda key, message: said.append((key, message)))
    first = _launch_video(queue, "k1", seed=1)
    second = _launch_video(queue, "k2", seed=2)

    coming_up.finish.set()
    qtbot.waitUntil(lambda: len(said) == 2, timeout=5000)

    assert said == [("k1", "Origenerator couldn't start ComfyUI."),
                    ("k2", "Origenerator couldn't start ComfyUI.")]
    rows = [db.get_generation(job.prompt_id) for job in (first, second)]
    assert [(row["status"], row["error_message"]) for row in rows] == [
        ("error", "Origenerator couldn't start ComfyUI.")] * 2
    assert queue.all_jobs == []
    assert (coming_up.times, client.submit_job.call_count) == (1, 1)


def test_a_bring_up_that_breaks_fails_what_waits_rather_than_holding_it_forever(qtbot, tmp_path):
    def no_comfyuiapp_here():
        raise FileNotFoundError("comfyui_server.py")

    client = _client()
    client.submit_job = MagicMock(side_effect=_comfyui_down())
    queue = JobQueue(Database(tmp_path / "test.db"), client, bring_up_comfyui=no_comfyuiapp_here)
    said = []
    queue.failed.connect(lambda key, message: said.append((key, message)))

    _launch_video(queue, "k1", seed=1)
    qtbot.waitUntil(lambda: bool(said), timeout=5000)

    assert said == [("k1", COMFYUI_DID_NOT_START)]


def _launch_story(queue, key, **over):
    return _launch_video(queue, key, scene_lines=["Come in."], **over)


def test_a_story_whose_lines_were_spoken_while_comfyui_went_down_waits_for_it_too(
        qtbot, tmp_path, monkeypatch):
    voices = voices_asked_for(monkeypatch)
    client = _client()
    db = Database(tmp_path / "test.db")
    coming_up = _ComfyUIComingUp()
    queue = JobQueue(db, client, bring_up_comfyui=coming_up)
    job = _launch_story(queue, "k1", seed=1)
    client.submit_job = MagicMock(side_effect=_comfyui_down())
    said = []
    queue.failed.connect(lambda key, message: said.append(message))

    voices[0].done()

    assert db.get_generation(job.prompt_id)["status"] == "pending"
    assert queue.queue_order == [job.prompt_id]
    assert not queue.making_something()
    coming_up.finish.set()
    qtbot.waitUntil(lambda: len(voices) == 2, timeout=5000)
    assert said == []


def test_with_nothing_to_start_comfyui_a_story_it_never_heard_fails_like_any_refusal(
        qtbot, tmp_path, monkeypatch):
    voices = voices_asked_for(monkeypatch)
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    job = _launch_story(queue, "k1", seed=1)
    client.submit_job = MagicMock(side_effect=_comfyui_down())
    said = []
    queue.failed.connect(lambda key, message: said.append(message))

    voices[0].done()

    assert len(said) == 1
    assert "10061" in said[0]
    assert db.get_generation(job.prompt_id)["status"] == "error"


def test_a_story_speaking_its_lines_holds_the_line_until_it_is_sent(
        qtbot, tmp_path, monkeypatch):
    voices = voices_asked_for(monkeypatch)
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    _launch_story(queue, "k1", seed=1)
    _launch_video(queue, "k2", seed=2)

    assert client.submit_job.call_count == 0, (
        "the machine is busy with the story's voice, which is that job's own work, so the line "
        "takes the job as started and hands ComfyUI nothing else meanwhile")
    voices[0].done()
    assert client.submit_job.call_count == 1


def test_a_storys_row_says_running_only_once_its_voice_is_done_and_comfyui_has_it(
        qtbot, tmp_path, monkeypatch):
    voices = voices_asked_for(monkeypatch)
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, _client())
    story = _launch_story(queue, "k1", seed=1)

    assert db.get_generation(story.prompt_id)["status"] == "pending", (
        "a row marked running that ComfyUI never got is cleared at the next launch, which lost a story")
    voices[0].done()
    assert db.get_generation(story.prompt_id)["status"] == "running"


def test_a_story_flushed_while_comfyui_makes_a_run_of_the_queues_waits_in_the_line(
        qtbot, tmp_path, monkeypatch):
    voices = voices_asked_for(monkeypatch)
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, _client())
    _launch_video(queue, "k1", seed=1)
    story = _launch_story(queue, "k2", seed=2)

    queue.flush_to_server()

    assert voices == []
    assert db.get_generation(story.prompt_id)["status"] == "pending"


def test_a_story_a_closed_queue_hands_over_is_spoken_where_it_is_asked_then_sent(
        qtbot, tmp_path, monkeypatch):
    voices = voices_asked_for(monkeypatch)
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.close()
    story = _launch_story(queue, "k1", seed=1)

    queue.flush_to_server()

    assert [voice.how for voice in voices] == ["here"]
    assert [call.args[1] for call in client.submit_job.call_args_list] == [story.prompt_id]
    assert db.get_generation(story.prompt_id)["status"] == "running"


def test_a_closed_queue_leaves_its_line_to_the_flush_which_asks_a_silent_comfyui_once(
        qtbot, tmp_path):
    client = _client()
    client.submit_job = MagicMock(side_effect=[_comfyui_down(), _comfyui_down(),
                                               RuntimeError("asked again")])
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.close()
    waiting = _launch_video(queue, "k1", seed=1)

    assert queue.flush_to_server() == 0

    assert client.submit_job.call_count == 1
    assert db.get_generation(waiting.prompt_id)["status"] == "pending"


def test_a_queue_given_no_bring_up_brings_up_the_comfyui_this_machine_runs(
        qtbot, tmp_path, monkeypatch):
    brought_up = []
    monkeypatch.setattr(job_queue_module, "BRING_UP_COMFYUI", job_queue_module.bring_up_the_comfyui_here)
    monkeypatch.setattr(job_queue_module.comfyui_launcher, "bring_up",
                        lambda logger, host, port, comfyui_dir: brought_up.append(
                            (host, port, comfyui_dir)) or True)
    client = _client()
    client.submit_job = MagicMock(side_effect=[_comfyui_down(), "comfy-X"])
    queue = JobQueue(Database(tmp_path / "test.db"), client)

    _launch_video(queue, "k1", seed=1)
    qtbot.waitUntil(lambda: client.submit_job.call_count == 2, timeout=5000)

    assert brought_up == [(config.COMFYUI_HOST, config.COMFYUI_PORT, config.COMFYUI_DIR)]


class _UnbuildableWorkflow:
    folder_of_each_file = MappingProxyType({})

    def payload_for_comfyui(self, params):
        raise KeyError("width")


def test_a_run_that_cannot_even_be_built_is_reported_as_failed(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    said = []
    queue.failed.connect(lambda key, message: said.append((key, message)))

    assert queue.start_prepared("k1", _UnbuildableWorkflow(), {}) is None

    (key, message), = said
    assert key == "k1"
    assert "width" in message


def test_a_reroll_made_with_a_lora_no_longer_installed_sends_nothing_and_says_why(
        qtbot, tmp_path, installed_models):
    db = Database(tmp_path / "test.db")
    client = _client()
    queue = JobQueue(db, client)
    said = []
    queue.failed.connect(lambda key, message: said.append((key, message)))
    row = {**_image_row(), "workflow_name": "sdxl_t2i",
           "workflow_version": WORKFLOW_REGISTRY["sdxl_t2i"].version,
           "params_json": json.dumps({"positive_prompt": "a cat", "seed": 1,
                                      "lora": "retired_look.safetensors"})}

    queue.reroll_every_seed("k", row, [])

    client.submit_job.assert_not_called()
    assert db.list_generations() == []
    assert said == [("k", "This was made with retired_look, which isn't installed anymore, so "
                          "no new ones can be made with it until an installed one is picked in "
                          "its place.")]


def test_a_request_with_a_lora_no_longer_installed_sends_nothing_and_says_why(
        qtbot, tmp_path, installed_models):
    db = Database(tmp_path / "test.db")
    client = _client()
    queue = JobQueue(db, client)
    said = []
    queue.failed.connect(lambda key, message: said.append((key, message)))

    workflow = WORKFLOW_REGISTRY["sdxl_t2i"]
    queued = queue.start_prepared("k", workflow, {
        **workflow.default_params(), "positive_prompt": "a cat", "seed": 1,
        "lora": "retired_look.safetensors"})

    assert queued is None
    client.submit_job.assert_not_called()
    assert db.list_generations() == []
    assert said == [("k", "This was made with retired_look, which isn't installed anymore, so "
                          "no new ones can be made with it until an installed one is picked in "
                          "its place.")]


def test_a_folder_rerolls_start_frame_queues_behind_the_images_waiting(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, _client())
    image = _image_row(seed=100)
    db.restore_generation(image)
    first = _launch_image(queue, "i0")
    second = _launch_image(queue, "i1")

    queue.start_reroll("k", gallery.SettingsGroup("k", "settings", [_video_row()]), [image])

    frame = queue.newest_job_for("k")
    assert queue.queue_order == [second.prompt_id, first.prompt_id, frame.prompt_id]


def test_a_background_experiment_never_jumps_the_line_whatever_it_makes(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    _launch_video(queue, "v1", seed=1)
    user_video = _launch_video(queue, "v2", seed=2)
    queue.start_prepared("e1", WORKFLOW_REGISTRY[_IMAGE_WF], _image_params(),
                              source="experiment")

    assert queue.queue_order[1] == user_video.prompt_id


class _Training(QObject):
    ended = Signal(object)

    def __init__(self, running=True):
        super().__init__()
        self.running = running


def test_a_queue_watching_a_training_hands_comfyui_its_jobs_as_ever(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    training = _Training()
    queue.watch_training(training)

    sent = _launch_video(queue, "v1", seed=1)

    assert [call.args[1] for call in client.submit_job.call_args_list] == [sent.prompt_id]
    assert queue.training is training
    assert queue.flush_to_server() == 0


def test_a_training_that_ends_says_what_it_came_to_the_way_a_run_does(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    training = _Training()
    queue.watch_training(training)
    outcome = RunOutcome(kind="Training", display_name="Hands fix", seconds=2952.0, ok=True,
                         source="", generation="")

    with qtbot.waitSignal(queue.run_ended) as said:
        training.ended.emit(outcome)

    assert said.args == [outcome]


def test_a_canceled_training_says_nothing_of_what_it_came_to(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    training = _Training()
    queue.watch_training(training)

    with qtbot.assertNotEmitted(queue.run_ended):
        training.ended.emit(None)


def test_flush_hands_comfyui_everything_still_waiting(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    being_made = _launch_video(queue, "v1", seed=1)
    second = _launch_video(queue, "v2", seed=2)
    third = _launch_video(queue, "v3", seed=3)

    assert queue.flush_to_server() == 2, (
        "every rule of the line is for someone watching it, and once the app closes nobody is")
    assert [call.args[1] for call in client.submit_job.call_args_list] == [
        being_made.prompt_id, second.prompt_id, third.prompt_id
    ]
    assert db.get_generation(third.prompt_id)["status"] == "running"


def test_a_submit_refused_as_the_app_closes_waits_for_the_next_copy_to_send_it(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    _launch_video(queue, "v1", seed=1)
    waiting = _launch_video(queue, "v2", seed=2)
    client.submit_job = MagicMock(side_effect=RuntimeError("bad prompt"))
    said = []
    queue.failed.connect(lambda key, message: said.append(key))

    assert queue.flush_to_server() == 0

    assert said == []
    next_copy = JobQueue(db, _client())
    next_copy.reconnect_running(folder_key_of=gallery.settings_folder_key)
    assert next_copy.queue_order[-1] == waiting.prompt_id


def test_a_waiting_job_of_a_form_this_copy_lacks_waits_for_a_copy_that_has_it(
        qtbot, tmp_path, monkeypatch):
    db = Database(tmp_path / "test.db")
    preview = JobQueue(db, _client())
    _launch_video(preview, "v1", seed=1)
    waiting = _launch_video(preview, "v2", seed=2)
    monkeypatch.delitem(WORKFLOW_REGISTRY, _I2V.name)

    copy_without_the_form = JobQueue(db, _client())
    copy_without_the_form.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert waiting.prompt_id not in copy_without_the_form.queue_order
    assert db.get_generation(waiting.prompt_id)["status"] == "pending"


def test_background_work_refused_as_the_app_closes_is_recorded_not_left_for_the_next_launch(
        qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    _launch_video(queue, "v1", seed=1)
    queue.start_prepared("e1", WORKFLOW_REGISTRY[_IMAGE_WF], _image_params(),
                         source=GenerationSource.EXPERIMENT)
    client.submit_job = MagicMock(side_effect=RuntimeError("bad prompt"))

    queue.flush_to_server()

    assert [row["status"] for row in db.list_generations()
            if row["source"] == GenerationSource.EXPERIMENT] == ["error"]


def test_what_waits_when_comfyui_does_not_answer_as_the_app_closes_stays_for_the_next_launch(
        qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    _launch_video(queue, "v1", seed=1)
    second = _launch_video(queue, "v2", seed=2)
    third = _launch_video(queue, "v3", seed=3)
    client.submit_job = MagicMock(side_effect=_comfyui_down())
    said = []
    queue.failed.connect(lambda key, message: said.append(key))

    assert queue.flush_to_server() == 0
    assert said == []
    assert [db.get_generation(job.prompt_id)["status"] for job in (second, third)] == [
        "pending", "pending"]
    client.submit_job.assert_called_once()


def test_flush_with_nothing_waiting_is_harmless(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)

    assert queue.flush_to_server() == 0
    client.submit_job.assert_not_called()


def _pending_row(db, prompt_id, workflow_name="wan22_i2v", params=None):
    workflow = WORKFLOW_REGISTRY.get(workflow_name)
    if params is None:
        params = dict(workflow.default_params()) if workflow is not None else {}
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name=workflow_name,
                         workflow_version="v", positive_prompt="x", seed=1,
                         params_json=json.dumps(params), workflow_json="{}"))


def test_a_queue_held_when_the_app_closed_comes_back_as_a_queue(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    _pending_row(db, "held-1")
    _pending_row(db, "held-2")

    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert [call.args[1] for call in client.submit_job.call_args_list] == ["held-1"]
    assert queue.queue_order == ["held-1", "held-2"]


def test_what_was_running_is_read_off_the_window_thread_and_taken_up_back_on_it(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    _pending_row(db, "held-1")
    sent = []

    queue.reconnect_running(folder_key_of=gallery.settings_folder_key,
                            run=lambda work, done: sent.append((work, done)))

    assert client.executing_prompts.call_count == 0
    assert queue.queue_order == []
    [(work, done)] = sent
    done(work())
    assert client.executing_prompts.call_count == 1
    assert queue.queue_order == ["held-1"]


def _a_queue_that_cannot_read_comfyui(tmp_path, *, listening):
    client = _client()
    client.executing_prompts = MagicMock(side_effect=urllib.error.URLError("timed out"))
    client.listening = MagicMock(return_value=listening)
    return JobQueue(Database(tmp_path / "test.db"), client)


def _what_the_queue_logged(caplog):
    return [r.levelno for r in caplog.records if r.name == job_queue_module.__name__]


def test_a_comfyui_not_running_yet_at_opening_is_no_warning(qtbot, tmp_path, caplog):
    queue = _a_queue_that_cannot_read_comfyui(tmp_path, listening=False)

    with caplog.at_level(logging.INFO, logger=job_queue_module.__name__):
        queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert _what_the_queue_logged(caplog) == [logging.INFO]


def test_a_job_comfyui_refuses_is_told_to_him_and_logged_as_no_warning(qtbot, tmp_path, caplog):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    client.submit_job = MagicMock(side_effect=RuntimeError("LoraLoader can't find a.safetensors"))
    said = []
    queue.failed.connect(lambda key, message: said.append(message))

    with caplog.at_level(logging.INFO, logger=job_queue_module.__name__):
        _launch_video(queue, "k1", seed=1)

    assert (said, _what_the_queue_logged(caplog)) == (
        ["LoraLoader can't find a.safetensors"], [logging.INFO])


def test_a_running_comfyui_whose_queue_cannot_be_read_is_warned_of(qtbot, tmp_path, caplog):
    queue = _a_queue_that_cannot_read_comfyui(tmp_path, listening=True)

    with caplog.at_level(logging.INFO, logger=job_queue_module.__name__):
        queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert _what_the_queue_logged(caplog) == [logging.WARNING]


def test_a_close_before_the_running_jobs_were_read_still_hands_comfyui_the_waiting_line(
        qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    _pending_row(db, "held-1")
    sent = []
    carried_on = []
    queue.reconnect_running(folder_key_of=gallery.settings_folder_key,
                            run=lambda work, done: sent.append((work, done)),
                            then=lambda: carried_on.append(True))

    queue.close()
    queue.flush_to_server()
    [(work, done)] = sent
    done(work())

    assert [call.args[1] for call in client.submit_job.call_args_list] == ["held-1"]
    assert carried_on == [], "what follows taking up the jobs is no work to start while closing"


def test_a_re_adopted_queue_starts_moving_again_at_once(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    _pending_row(db, "held-1")

    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    client.submit_job.assert_called_once()
    assert db.get_generation("held-1")["status"] == "running"


def test_a_job_moved_in_the_waiting_line_costs_nothing(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    head = _launch_video(queue, "k0", seed=0)
    second = _launch_video(queue, "k1", seed=1)
    third = _launch_video(queue, "k2", seed=2)
    client.submit_job.reset_mock()

    queue.move(third.prompt_id, before=second.prompt_id)

    assert queue.queue_order == [head.prompt_id, third.prompt_id, second.prompt_id]
    client.submit_job.assert_not_called()
    client.cancel_prompt.assert_not_called()


def test_a_job_moved_to_the_top_takes_the_machine_from_the_one_being_made(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    rendering = _launch_video(queue, "k0", seed=0)
    _rendering(client, rendering)
    waiting = _launch_video(queue, "k1", seed=1)

    queue.move(waiting.prompt_id, before=rendering.prompt_id)

    client.interrupt.assert_called_once_with(rendering.prompt_id)
    assert client.submit_job.call_args_list[-1].args[1] == waiting.prompt_id
    assert queue.queue_order == [waiting.prompt_id, rendering.prompt_id]
    assert db.get_generation(rendering.prompt_id)["status"] == "pending"


def test_a_job_moved_to_the_top_waits_behind_a_shielded_one_being_made(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "k0", seed=0)
    _rendering(client, rendering)
    queue.shield(rendering.prompt_id, True)
    second = _launch_video(queue, "k1", seed=1)
    third = _launch_video(queue, "k2", seed=2)

    queue.move(third.prompt_id, before=rendering.prompt_id)

    client.interrupt.assert_not_called()
    assert queue.queue_order == [rendering.prompt_id, third.prompt_id, second.prompt_id]


def test_a_shielded_job_being_made_cannot_be_moved_down(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "k0", seed=0)
    _rendering(client, rendering)
    queue.shield(rendering.prompt_id, True)
    waiting = _launch_video(queue, "k1", seed=1)

    queue.move(rendering.prompt_id, before=None)

    client.interrupt.assert_not_called()
    assert queue.queue_order == [rendering.prompt_id, waiting.prompt_id]


def test_a_video_moved_to_the_top_starts_at_once_however_lately_an_image_was_asked_for(
        qtbot, tmp_path):
    client = _client()
    now = [1000.0]
    queue = JobQueue(Database(tmp_path / "test.db"), client, clock=lambda: now[0])
    image = _launch_image(queue, "i", seed=1)
    _rendering(client, image)
    video = _launch_video(queue, "v", seed=2)

    queue.move(video.prompt_id, before=image.prompt_id)

    assert client.submit_job.call_args_list[-1].args[1] == video.prompt_id, (
        "the minute's wait is for a video nobody moved: one moved to the top took the machine to be made now")


def test_a_move_cannot_put_anything_ahead_of_a_job_put_first(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    waiting = _launch_image(queue, "i1", seed=1)
    rendering = _launch_image(queue, "i2", seed=2)
    queue.put_first({waiting.prompt_id, rendering.prompt_id})
    newer = _launch_image(queue, "i3", seed=3)

    queue.move(newer.prompt_id, before=rendering.prompt_id)

    assert queue.queue_order == [rendering.prompt_id, waiting.prompt_id, newer.prompt_id]


def test_a_job_let_go_over_one_the_line_does_not_hold_goes_to_its_end(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    head = _launch_video(queue, "k0", seed=0)
    second = _launch_video(queue, "k1", seed=1)
    third = _launch_video(queue, "k2", seed=2)

    queue.move(second.prompt_id, before="some-other-apps-prompt")

    assert queue.queue_order == [head.prompt_id, third.prompt_id, second.prompt_id], (
        "another app's prompts share the server, and a row can outlive its job by a poll; neither is a "
        "place in this line")


def test_moving_a_job_the_line_does_not_hold_changes_nothing(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    head = _launch_video(queue, "k0", seed=0)
    second = _launch_video(queue, "k1", seed=1)

    queue.move("some-other-apps-prompt", before=head.prompt_id)

    assert queue.queue_order == [head.prompt_id, second.prompt_id]


def test_a_move_without_a_client_is_harmless(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), None)
    queue.move("anything", before=None)


def test_a_move_says_the_line_was_reordered_and_one_that_changes_nothing_says_nothing(
        qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    head = _launch_video(queue, "k0", seed=0)
    second = _launch_video(queue, "k1", seed=1)
    said = []
    queue.reordered.connect(lambda: said.append(queue.queue_order))

    queue.move_up(head.prompt_id)
    queue.move_down(head.prompt_id)

    assert said == [[second.prompt_id, head.prompt_id]], (
        "a row that sits still after a press reads as a press that was missed")


def test_up_moves_a_job_ahead_of_the_one_above_it(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    head = _launch_video(queue, "k0", seed=0)
    second = _launch_video(queue, "k1", seed=1)
    third = _launch_video(queue, "k2", seed=2)

    queue.move_up(third.prompt_id)

    assert queue.queue_order == [head.prompt_id, third.prompt_id, second.prompt_id]


def test_up_on_a_video_just_behind_its_images_enhancement_takes_both_up(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "r", seed=1)
    _rendering(client, rendering)
    queue.shield(rendering.prompt_id, True)
    enhance = _launch_enhance(queue, "e")
    other = _launch_video(queue, "o", seed=2)
    video = _launch_video(queue, "v", input_image=_IMAGE)
    queue.move(other.prompt_id, before=enhance.prompt_id)

    queue.move_up(video.prompt_id)

    assert queue.queue_order == [rendering.prompt_id, enhance.prompt_id, video.prompt_id,
                                 other.prompt_id]


def test_down_moves_a_job_behind_the_one_below_it(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    head = _launch_video(queue, "k0", seed=0)
    second = _launch_video(queue, "k1", seed=1)
    third = _launch_video(queue, "k2", seed=2)

    queue.move_down(second.prompt_id)

    assert queue.queue_order == [head.prompt_id, third.prompt_id, second.prompt_id]


def test_down_on_an_enhancement_just_ahead_of_its_video_takes_both_down(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "r", seed=1)
    _rendering(client, rendering)
    queue.shield(rendering.prompt_id, True)
    enhance = _launch_enhance(queue, "e")
    video = _launch_video(queue, "v", input_image=_IMAGE)
    other = _launch_video(queue, "o", seed=2)

    queue.move_down(enhance.prompt_id)

    assert queue.queue_order == [rendering.prompt_id, other.prompt_id, enhance.prompt_id,
                                 video.prompt_id]


def test_down_on_the_job_being_made_hands_the_machine_to_the_one_behind_it(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "k0", seed=0)
    _rendering(client, rendering)
    second = _launch_video(queue, "k1", seed=1)
    third = _launch_video(queue, "k2", seed=2)

    queue.move_down(rendering.prompt_id)

    client.interrupt.assert_called_once_with(rendering.prompt_id)
    assert client.submit_job.call_args_list[-1].args[1] == second.prompt_id
    assert queue.queue_order == [second.prompt_id, rendering.prompt_id, third.prompt_id]


def test_the_top_of_the_line_cannot_go_up_nor_its_end_down(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "k0", seed=0)
    _rendering(client, rendering)
    middle = _launch_video(queue, "k1", seed=1)
    last = _launch_video(queue, "k2", seed=2)

    assert queue.can_move() == CanMove(up={middle.prompt_id, last.prompt_id},
                                       down={rendering.prompt_id, middle.prompt_id})


def test_a_shielded_job_being_made_neither_moves_nor_lets_anything_up_past_it(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "k0", seed=0)
    _rendering(client, rendering)
    queue.shield(rendering.prompt_id, True)
    behind = _launch_video(queue, "k1", seed=1)
    last = _launch_video(queue, "k2", seed=2)

    assert queue.can_move() == CanMove(up={last.prompt_id}, down={behind.prompt_id})


def test_which_jobs_can_move_is_worked_out_without_placing_each_of_them_in_turn(
        qtbot, tmp_path, monkeypatch):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    jobs = [_launch_video(queue, f"k{n}", seed=n) for n in range(6)]
    monkeypatch.setattr(queue_line, "moved", lambda *_a: pytest.fail("placed a job"))

    can_move = queue.can_move()

    assert can_move.up == {job.prompt_id for job in jobs[1:]}
    assert can_move.down == {job.prompt_id for job in jobs[:-1]}


def test_parse_progress_state_tolerates_absent_or_corrupt():
    assert _parse_progress_state(None) is None
    assert _parse_progress_state("") is None
    assert _parse_progress_state("not json") is None
    assert _parse_progress_state("[1, 2]") is None
    assert _parse_progress_state('{"total": 20}') == {"total": 20}


class _HandedOverLater:
    def __init__(self):
        self.waiting = []

    def __call__(self, work, done, *, owner):
        self.waiting.append((work, done))

    def answer(self):
        work, done = self.waiting.pop(0)
        done(work())


@pytest.fixture
def sending(monkeypatch):
    later = _HandedOverLater()
    monkeypatch.setattr(job_queue_module, "hand_over_off_the_window_thread", later)
    return later


def test_the_window_stays_alive_while_comfyui_takes_its_time_to_answer(
        qtbot, tmp_path, sending):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    announced = []
    queue.changed.connect(lambda: announced.append(True))

    queue.start_prepared("video/wf/deadbeef", _I2V, _params())

    assert [r["status"] for r in db.list_generations()] == ["pending"]
    assert queue.has("video/wf/deadbeef")
    assert announced, (
        "a launch is in the line the moment its row is written, so it is announced then and its "
        "tile appears at once, not a minute later when ComfyUI answers")
    sending.answer()
    assert db.list_generations()[0]["status"] == "running"


def test_a_batch_put_in_the_line_is_announced_once(qtbot, tmp_path, sending):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    announced = []
    queue.changed.connect(lambda: announced.append(len(queue.all_jobs)))

    queue.start_batch("video/wf/deadbeef", _I2V, [_params(), _params(), _params()])

    assert announced == [3]


def test_a_launch_canceled_while_its_submit_is_out_is_dequeued_when_it_lands(
        qtbot, tmp_path, sending):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("video/wf/deadbeef", _I2V, _params())
    canceled = queue.jobs["video/wf/deadbeef"].prompt_id

    queue.cancel_job(canceled)
    sending.answer()

    assert not queue.has("video/wf/deadbeef")
    assert queue.queue_order == []
    client.cancel_prompt.assert_called_once_with(canceled)
    assert db.list_generations() == []


def test_a_launch_made_while_another_submit_is_out_waits_its_turn(qtbot, tmp_path, sending):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("video/wf/first", _I2V, _params(seed=1))

    queue.start_prepared("video/wf/second", _I2V, _params(seed=2))

    assert len(sending.waiting) == 1, "the queue starts no second hand-over while one is out"
    sending.answer()
    first = queue.jobs["video/wf/first"].prompt_id
    second = queue.jobs["video/wf/second"].prompt_id
    assert queue.queue_order == [first, second]
    assert client.submit_job.call_count == 1


def test_a_finished_run_says_what_it_came_to(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("k", _I2V, _params())
    ended = []
    queue.run_ended.connect(appending_to(ended))

    made = queue.job_for("k").prompt_id

    queue.job_for("k").finished.emit([{"filename": "out.mp4"}], None, 252.0)

    assert ended == [RunOutcome(kind="Video", display_name=_I2V.display_name, seconds=252.0,
                                ok=True, source=GenerationSource.GENERATED,
                                generation=made)]


def test_an_enhance_reports_the_image_it_improved_rather_than_itself(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("k", _I2V, _params())
    job = queue.job_for("k")
    db.set_enhance_target(job.prompt_id, "the-image-it-improved")
    ended = []
    queue.run_ended.connect(appending_to(ended))

    job.finished.emit([{"filename": "out.png"}], None, 252.0)

    assert ended[0].generation == "the-image-it-improved"


def test_an_enhance_whose_row_is_folded_away_as_it_finishes_still_names_its_image(
        qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("k", _I2V, _params())
    job = queue.job_for("k")
    db.set_enhance_target(job.prompt_id, "the-image-it-improved")
    queue.finished.connect(lambda key, prompt_id, origin: db.delete_generation(prompt_id))
    ended = []
    queue.run_ended.connect(appending_to(ended))

    job.finished.emit([{"filename": "out.png"}], None, 252.0)

    assert ended[0].generation == "the-image-it-improved", (
        "the record is read before the finish is announced, because the announcement folds "
        "the enhancement's row away")


def test_a_failed_run_is_timed_by_the_clock_it_ran_under(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("k", _I2V, _params())
    job = queue.job_for("k")
    job._started_at = time.time() - 200
    ended = []
    queue.run_ended.connect(appending_to(ended))

    job.failed.emit("the sampler ran out of memory")

    assert not ended[0].ok
    assert 190 <= ended[0].seconds <= 210


def test_a_job_that_fails_while_still_waiting_in_the_job_queue_is_given_no_time(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("k", _I2V, _params())
    ended = []
    queue.run_ended.connect(appending_to(ended))

    queue.job_for("k").failed.emit("ComfyUI turned it away")

    assert ended[0].seconds is None, (
        "the time a run is given is the run itself, never its wait in the Job Queue before it")


def test_a_background_experiment_reports_itself_as_one(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    queue.start_prepared("k", _I2V, _params(), source=GenerationSource.EXPERIMENT)
    ended = []
    queue.run_ended.connect(appending_to(ended))

    queue.job_for("k").finished.emit([{"filename": "out.mp4"}], None, 252.0)

    assert ended[0].source == GenerationSource.EXPERIMENT


def _rendering(client, job):
    client.progress.emit(job.prompt_id, "s", 1, 10)


def test_an_image_takes_the_machine_from_a_video_being_rendered(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    rendering = _launch_video(queue, "v1", seed=1)
    waiting = _launch_video(queue, "v2", seed=2)
    _rendering(client, rendering)

    image = _launch_image(queue, "i")

    client.interrupt.assert_called_once_with(rendering.prompt_id)
    assert client.submit_job.call_args_list[-1].args[1] == image.prompt_id
    assert queue.queue_order == [image.prompt_id, rendering.prompt_id, waiting.prompt_id]
    assert db.get_generation(image.prompt_id)["status"] == "running"
    assert db.get_generation(rendering.prompt_id)["status"] == "pending"


def test_the_video_set_aside_starts_over_a_minute_after_the_image_was_asked_for(
        qtbot, tmp_path):
    client = _client()
    client.forget_history = MagicMock()
    now = [1000.0]
    queue = JobQueue(Database(tmp_path / "test.db"), client, clock=lambda: now[0])
    video = _launch_video(queue, "v", seed=1)
    _rendering(client, video)
    image = _launch_image(queue, "i")
    now[0] = 1010.0
    image.finished.emit([{"filename": "out.png"}], None, 1.0)

    assert client.submit_job.call_args_list[-1].args[1] == image.prompt_id

    now[0] = 1060.0
    queue._videos_wait.timeout.emit()

    assert [c.args[1] for c in client.submit_job.call_args_list] == [
        video.prompt_id, image.prompt_id, video.prompt_id
    ]
    assert queue.queue_order == [video.prompt_id]


def _a_video_waiting_on_an_image(tmp_path, now):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client, clock=lambda: now[0])
    video = _launch_video(queue, "v", seed=1)
    _rendering(client, video)
    image = _launch_image(queue, "i")
    now[0] += 10
    image.finished.emit([{"filename": "out.png"}], None, 1.0)
    return client, queue, video


def test_the_wait_is_timed_for_what_is_left_of_the_minute(qtbot, tmp_path):
    _client, queue, _video = _a_video_waiting_on_an_image(tmp_path, [1000.0])

    assert queue._videos_wait.isActive()
    assert queue._videos_wait.interval() == 50_000


def test_an_image_asked_for_during_the_wait_starts_at_once_and_the_minute_starts_again(
        qtbot, tmp_path):
    now = [1000.0]
    client, queue, video = _a_video_waiting_on_an_image(tmp_path, now)
    now[0] = 1030.0

    another = _launch_image(queue, "i2")

    assert client.submit_job.call_args_list[-1].args[1] == another.prompt_id
    another.finished.emit([{"filename": "out.png"}], None, 1.0)
    now[0] = 1060.0
    queue._videos_wait.timeout.emit()
    assert client.submit_job.call_args_list[-1].args[1] == another.prompt_id
    assert queue._videos_wait.interval() == 30_000
    now[0] = 1090.0
    queue._videos_wait.timeout.emit()
    assert client.submit_job.call_args_list[-1].args[1] == video.prompt_id


def test_the_video_waiting_out_the_minute_says_when_it_starts(qtbot, tmp_path):
    _client, queue, video = _a_video_waiting_on_an_image(tmp_path, [1000.0])

    assert queue.starts_at(video.prompt_id) == 1060.0


def test_a_video_set_aside_says_no_start_while_the_image_is_being_made(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client, clock=lambda: 1000.0)
    video = _launch_video(queue, "v", seed=1)
    _rendering(client, video)
    _launch_image(queue, "i")

    assert queue.starts_at(video.prompt_id) is None, (
        "the image being made could still break, so no start can be promised")


def test_start_now_starts_the_video_waiting_out_the_minute_at_once(qtbot, tmp_path):
    client, queue, video = _a_video_waiting_on_an_image(tmp_path, [1000.0])

    queue.start_now()

    assert client.submit_job.call_args_list[-1].args[1] == video.prompt_id
    assert not queue._videos_wait.isActive()


def test_only_the_video_at_the_front_says_when_it_starts(qtbot, tmp_path):
    now = [1000.0]
    _client, queue, _video = _a_video_waiting_on_an_image(tmp_path, now)

    behind = _launch_video(queue, "v2", seed=2)

    assert queue.starts_at(behind.prompt_id) is None


def test_a_video_waiting_out_the_minute_goes_to_comfyui_as_the_app_closes(qtbot, tmp_path):
    client, queue, video = _a_video_waiting_on_an_image(tmp_path, [1000.0])

    assert queue.flush_to_server() == 1, (
        "the Job Queue is held back so it can still be put in another order by whoever is "
        "watching, and closing the app ends that reason")
    assert client.submit_job.call_args_list[-1].args[1] == video.prompt_id


def test_a_video_set_aside_shows_as_one_that_has_not_started(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    video = _launch_video(queue, "v", seed=1)
    _rendering(client, video)
    queue._persist_progress(video)
    assert db.get_generation(video.prompt_id)["progress_json"]

    _launch_image(queue, "i")

    row = db.get_generation(video.prompt_id)
    assert row["status"] == "pending"
    assert row["progress_json"] is None
    assert video.state == "idle"
    assert video.started_at is None


def test_a_video_asked_for_leaves_a_video_being_rendered_alone(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "v1", seed=1)
    _rendering(client, rendering)

    later = _launch_video(queue, "v2", seed=2)

    client.interrupt.assert_not_called()
    assert queue.queue_order == [rendering.prompt_id, later.prompt_id]


def test_a_videos_start_frame_being_drawn_is_set_aside_with_the_videos(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    image = _image_row()
    db.restore_generation(image)
    queue.start_reroll("k", gallery.SettingsGroup("k", "settings", [_video_row()]), [image])
    frame = queue.newest_job_for("k")
    waiting = _launch_video(queue, "v", seed=1)
    _rendering(client, frame)

    image = _launch_image(queue, "i")

    client.interrupt.assert_called_once_with(frame.prompt_id)
    assert queue.queue_order == [image.prompt_id, frame.prompt_id, waiting.prompt_id]


def test_an_image_being_rendered_is_set_aside_right_after_the_newer_one(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    oldest = _launch_image(queue, "i1", seed=1)
    middle = _launch_image(queue, "i2", seed=2)
    _rendering(client, middle)

    newest = _launch_image(queue, "i3", seed=3)

    assert [c.args[0] for c in client.interrupt.call_args_list] == [
        oldest.prompt_id, middle.prompt_id
    ]
    assert queue.queue_order == [newest.prompt_id, middle.prompt_id, oldest.prompt_id]


def test_a_batch_of_images_is_made_in_the_order_asked_without_stopping_itself(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)

    launched = queue.start_batch("k", WORKFLOW_REGISTRY[_IMAGE_WF],
                                 [_image_params(seed=seed) for seed in (1, 2, 3)])

    client.interrupt.assert_not_called()
    client.submit_job.assert_called_once()
    assert queue.queue_order == launched
    assert [queue.job_for_prompt(pid).params["seed"] for pid in launched] == [1, 2, 3]


def test_what_a_batch_of_images_takes_the_machine_from_waits_for_the_whole_batch(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_image(queue, "i", seed=9)
    _rendering(client, rendering)

    launched = queue.start_batch("k", WORKFLOW_REGISTRY[_IMAGE_WF],
                                 [_image_params(seed=seed) for seed in (1, 2)])

    client.interrupt.assert_called_once_with(rendering.prompt_id)
    assert queue.queue_order == [*launched, rendering.prompt_id]


def test_a_batch_of_videos_joins_the_back_of_the_line_in_the_order_asked(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "v", seed=9)
    _rendering(client, rendering)

    launched = queue.start_batch("k", _I2V, [_params(seed=seed) for seed in (1, 2)])

    client.interrupt.assert_not_called()
    assert queue.queue_order == [rendering.prompt_id, *launched]


def test_a_batch_names_none_where_an_entry_did_not_go(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    client.submit_job.side_effect = [RuntimeError("refused"), "comfy-X"]

    launched = queue.start_batch("k", WORKFLOW_REGISTRY[_IMAGE_WF],
                                 [_image_params(seed=seed) for seed in (1, 2)])

    assert launched[0] is None
    assert queue.queue_order == [launched[1]]


def test_a_repair_being_rendered_is_set_aside_to_the_back(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    queue.start_prepared("r", WORKFLOW_REGISTRY[_IMAGE_WF], _image_params(),
                              source="base_render")
    repair = queue.newest_job_for("r")
    waiting = _launch_video(queue, "v", seed=1)
    _rendering(client, repair)

    image = _launch_image(queue, "i")

    client.interrupt.assert_called_once_with(repair.prompt_id)
    assert queue.queue_order == [image.prompt_id, waiting.prompt_id, repair.prompt_id]


def test_work_nobody_asked_for_takes_the_machine_from_nothing(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "v", seed=1)
    _rendering(client, rendering)

    queue.start_prepared("e", WORKFLOW_REGISTRY[_IMAGE_WF], _image_params(),
                              source="experiment")

    client.interrupt.assert_not_called()
    assert queue.queue_order[0] == rendering.prompt_id


def test_every_video_the_server_holds_is_pulled_back_for_the_image(qtbot, tmp_path):
    client = _client()
    client.executing_prompts.return_value = {"v-old"}
    db = Database(tmp_path / "test.db")
    for pid in ("v-old", "v-new"):
        db.insert_generation(NewGeneration(prompt_id=pid, workflow_name="wan22_i2v",
                             workflow_version=_I2V.version, positive_prompt="x", seed=1,
                             params_json=json.dumps(_params(seed=1)), workflow_json="{}"))
        db.update_generation(pid, status="running")
    queue = JobQueue(db, client)
    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    image = _launch_image(queue, "i")

    assert sorted(c.args[0] for c in client.cancel_prompt.call_args_list) == ["v-new", "v-old"]
    assert sorted(c.args[0] for c in client.interrupt.call_args_list) == ["v-new", "v-old"]
    assert queue.queue_order == [image.prompt_id, "v-old", "v-new"]


def test_a_restart_takes_back_every_job_comfyui_holds_but_is_not_making(qtbot, tmp_path):
    client = _client()
    client.executing_prompts = MagicMock(return_value={"v-old"})
    db = Database(tmp_path / "test.db")
    for pid in ("v-old", "v-new"):
        db.insert_generation(NewGeneration(prompt_id=pid, workflow_name="wan22_i2v",
                             workflow_version=_I2V.version, positive_prompt="x", seed=1,
                             params_json=json.dumps(_params(seed=1)), workflow_json="{}"))
        db.update_generation(pid, status="running")
    queue = JobQueue(db, client)

    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert queue.queue_order == ["v-old", "v-new"], (
        "every still-in-flight row is taken back, even for a folder the user has not opened "
        "yet: a tab's Generate is itself a re-roll, so no in-flight row is owned elsewhere")
    assert [c.args[0] for c in client.cancel_prompt.call_args_list] == ["v-new"]
    assert db.get_generation("v-new")["status"] == "pending"
    assert db.get_generation("v-old")["status"] == "running"


def test_the_run_comfyui_is_making_is_the_front_of_the_line(qtbot, tmp_path):
    client = _client()
    client.executing_prompts.return_value = {"v-new"}
    db = Database(tmp_path / "test.db")
    for pid in ("v-old", "v-new"):
        db.insert_generation(NewGeneration(prompt_id=pid, workflow_name="wan22_i2v",
                             workflow_version=_I2V.version, positive_prompt="x", seed=1,
                             params_json=json.dumps(_params(seed=1)), workflow_json="{}"))
        db.update_generation(pid, status="running")
    queue = JobQueue(db, client)
    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    client.progress.emit("v-new", "s", 1, 10)

    assert queue.queue_order == ["v-new", "v-old"]


def test_a_video_set_aside_that_had_finished_after_all_lands_instead_of_running_again(
        qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    now = [1000.0]
    queue = JobQueue(db, client, clock=lambda: now[0])
    video = _launch_video(queue, "v", seed=1)
    _rendering(client, video)
    image = _launch_image(queue, "i")
    client.fetch_history = MagicMock(return_value={"outputs": {
        _I2V.output_node_id: {"gifs": [{"filename": "out.mp4", "subfolder": ""}]},
    }})
    client.forget_history = MagicMock()
    image.finished.emit([{"filename": "out.png"}], None, 1.0)

    now[0] = 1060.0
    queue._videos_wait.timeout.emit()

    assert client.submit_job.call_count == 2
    assert db.get_generation(video.prompt_id)["status"] == "completed"
    assert queue.queue_order == []


def test_an_image_asked_for_while_a_videos_hand_over_is_out_takes_the_machine_when_it_lands(
        qtbot, tmp_path, sending):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    video = _launch_video(queue, "v", seed=1)
    image = _launch_image(queue, "i")

    while sending.waiting:
        sending.answer()

    client.interrupt.assert_called_once_with(video.prompt_id)
    assert [c.args[1] for c in client.submit_job.call_args_list] == [
        video.prompt_id, image.prompt_id
    ]
    assert queue.queue_order == [image.prompt_id, video.prompt_id]


def test_a_job_put_first_leads_the_line_and_takes_the_machine(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    oldest = _launch_image(queue, "i1", seed=1)
    middle = _launch_image(queue, "i2", seed=2)
    newest = _launch_image(queue, "i3", seed=3)
    _rendering(client, newest)

    queue.put_first({oldest.prompt_id})

    assert client.interrupt.call_args_list[-1].args[0] == newest.prompt_id
    assert client.submit_job.call_args_list[-1].args[1] == oldest.prompt_id
    assert queue.queue_order == [oldest.prompt_id, newest.prompt_id, middle.prompt_id]


def test_an_image_asked_for_leaves_a_job_put_first_on_the_machine(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    locked = _launch_image(queue, "i1", seed=1)
    _rendering(client, locked)
    queue.put_first({locked.prompt_id})

    newer = _launch_image(queue, "i2", seed=2)

    client.interrupt.assert_not_called()
    assert queue.queue_order == [locked.prompt_id, newer.prompt_id]


def test_an_image_asked_for_joins_behind_every_job_put_first(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    waiting = _launch_image(queue, "i1", seed=1)
    rendering = _launch_image(queue, "i2", seed=2)
    queue.put_first({waiting.prompt_id, rendering.prompt_id})

    newer = _launch_image(queue, "i3", seed=3)

    assert queue.queue_order == [rendering.prompt_id, waiting.prompt_id, newer.prompt_id]


def test_a_job_not_made_yet_is_placed_where_the_line_would_take_it(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    _launch_video(queue, "v1", seed=1)
    waiting = _launch_video(queue, "v2", seed=2)

    assert queue.joins_before(MediaType.IMAGE) == waiting.prompt_id
    assert queue.joins_before(MediaType.VIDEO) is None


def test_a_job_not_made_yet_is_placed_behind_every_job_put_first(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    waiting = _launch_image(queue, "i1", seed=1)
    rendering = _launch_image(queue, "i2", seed=2)
    video = _launch_video(queue, "v1", seed=3)
    queue.put_first({waiting.prompt_id, rendering.prompt_id})

    assert queue.joins_before(MediaType.IMAGE) == video.prompt_id


def test_a_batch_of_images_lines_up_after_a_job_put_first_and_leaves_it_running(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    locked = _launch_image(queue, "i1", seed=1)
    _rendering(client, locked)
    queue.put_first({locked.prompt_id})

    launched = queue.start_batch("k", WORKFLOW_REGISTRY[_IMAGE_WF],
                                 [_image_params(seed=seed) for seed in (2, 3)])

    client.interrupt.assert_not_called()
    assert queue.queue_order == [locked.prompt_id, *launched]


def test_the_image_set_aside_for_a_job_put_first_goes_back_behind_all_of_them(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    oldest = _launch_image(queue, "i1", seed=1)
    middle = _launch_image(queue, "i2", seed=2)
    newest = _launch_image(queue, "i3", seed=3)
    _rendering(client, newest)

    queue.put_first({oldest.prompt_id, middle.prompt_id})

    assert queue.queue_order == [middle.prompt_id, oldest.prompt_id, newest.prompt_id]


def test_a_job_put_first_while_a_hand_over_is_out_takes_the_machine_when_it_lands(
        qtbot, tmp_path, sending):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    launched = []
    for key, seed in (("i1", 1), ("i2", 2), ("i3", 3)):
        launched.append(_launch_image(queue, key, seed=seed))
        while sending.waiting:
            sending.answer()
    locked, handed_over_next, rendering = launched

    rendering.finished.emit([{"filename": "out.png"}], None, 1.0)
    queue.put_first({locked.prompt_id})
    while sending.waiting:
        sending.answer()

    client.interrupt.assert_called_with(handed_over_next.prompt_id)
    assert client.submit_job.call_args_list[-1].args[1] == locked.prompt_id
    assert queue.queue_order == [locked.prompt_id, handed_over_next.prompt_id]


def test_an_image_asked_for_waits_behind_a_shielded_video_being_rendered(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    video = _launch_video(queue, "v", seed=1)
    _rendering(client, video)
    queue.shield(video.prompt_id, True)

    image = _launch_image(queue, "i")

    client.interrupt.assert_not_called()
    assert queue.queue_order == [video.prompt_id, image.prompt_id]


def test_what_a_slideshow_locks_on_waits_behind_a_shielded_run_being_rendered(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    video = _launch_video(queue, "v1", seed=1)
    _rendering(client, video)
    queue.shield(video.prompt_id, True)
    locked = _launch_video(queue, "v2", seed=2)

    queue.put_first({locked.prompt_id})

    client.interrupt.assert_not_called()
    assert queue.queue_order == [video.prompt_id, locked.prompt_id]


def test_a_shield_on_the_run_being_made_survives_a_restart(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, _client())
    video = _launch_video(queue, "v", seed=1)
    queue.shield(video.prompt_id, True)

    restarted = JobQueue(db, _client())
    restarted.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert restarted.job_for_prompt(video.prompt_id).shielded


def test_a_shield_on_a_run_still_waiting_survives_a_restart(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, _client())
    _launch_video(queue, "v1", seed=1)
    waiting = _launch_video(queue, "v2", seed=2)
    queue.shield(waiting.prompt_id, True)

    restarted = JobQueue(db, _client())
    restarted.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert restarted.job_for_prompt(waiting.prompt_id).shielded


def test_a_user_launch_leaves_a_shielded_experiment_running(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    queue.start_prepared("exp-key", _I2V, _params(), source="experiment")
    experiment = queue.job_for("exp-key")
    _rendering(client, experiment)
    queue.shield(experiment.prompt_id, True)

    queue.start_prepared("user-key", _I2V, _params(seed=7))

    client.interrupt.assert_not_called()
    assert queue.has("exp-key")


def test_a_shield_on_a_videos_start_frame_stays_on_the_video_made_from_it(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    image = _image_row()
    db.restore_generation(image)
    queue.start_reroll("k", gallery.SettingsGroup("k", "settings", [_video_row()]), [image])
    frame = queue.newest_job_for("k")
    queue.shield(frame.prompt_id, True)

    frame.finished.emit([{"filename": "frame_002.png", "subfolder": "", "type": "output"}],
                        None, 1.0)

    video = queue.newest_job_for("k")
    assert video is not frame
    assert video.shielded
    assert db.get_generation(video.prompt_id)["shielded"]


def test_taking_the_shield_off_hands_the_machine_to_the_image_waiting_behind_it(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    video = _launch_video(queue, "v", seed=1)
    _rendering(client, video)
    queue.shield(video.prompt_id, True)
    image = _launch_image(queue, "i")

    queue.shield(video.prompt_id, False)

    client.interrupt.assert_called_once_with(video.prompt_id)
    assert client.submit_job.call_args_list[-1].args[1] == image.prompt_id
    assert queue.queue_order == [image.prompt_id, video.prompt_id]


def test_taking_the_shield_off_hands_the_machine_to_what_a_slideshow_is_locked_on(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    video = _launch_video(queue, "v1", seed=1)
    _rendering(client, video)
    queue.shield(video.prompt_id, True)
    locked = _launch_video(queue, "v2", seed=2)
    queue.put_first({locked.prompt_id})

    queue.shield(video.prompt_id, False)

    client.interrupt.assert_called_once_with(video.prompt_id)
    assert client.submit_job.call_args_list[-1].args[1] == locked.prompt_id
    assert queue.queue_order == [locked.prompt_id, video.prompt_id]


def test_taking_the_shield_off_with_only_videos_waiting_leaves_the_run_going(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    video = _launch_video(queue, "v1", seed=1)
    _rendering(client, video)
    queue.shield(video.prompt_id, True)
    later = _launch_video(queue, "v2", seed=2)

    queue.shield(video.prompt_id, False)

    client.interrupt.assert_not_called()
    assert queue.queue_order == [video.prompt_id, later.prompt_id]


_ENHANCE = WORKFLOW_REGISTRY[gallery.ENHANCE_WORKFLOW]
_IMAGE = "image/image_00001_.png [output]"
_ENHANCED = {"filename": "image_enhance_00001_.png", "subfolder": "image", "type": "output"}
_ENHANCED_REF = "image/image_enhance_00001_.png [output]"


def _launch_enhance(queue, key, image=_IMAGE):
    queue.start_prepared(key, _ENHANCE, {**_ENHANCE.default_params(), "input_image": image})
    return queue.newest_job_for(key)


def _a_minute_later(queue, now):
    now[0] += 60
    queue._videos_wait.timeout.emit()


def test_a_video_asked_for_while_its_image_is_enhanced_is_made_from_the_enhancement(
        qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    now = [1000.0]
    queue = JobQueue(db, client, clock=lambda: now[0])
    enhance = _launch_enhance(queue, "e")
    video = _launch_video(queue, "v", input_image=_IMAGE)

    enhance.finished.emit([_ENHANCED], None, 1.0)
    _a_minute_later(queue, now)

    payload, prompt_id = client.submit_job.call_args_list[-1].args
    assert prompt_id == video.prompt_id
    assert _ENHANCED_REF in json.dumps(payload)
    row = db.get_generation(video.prompt_id)
    assert json.loads(row["params_json"])["input_image"] == _ENHANCED_REF
    assert json.loads(row["workflow_json"]) == payload


def test_a_video_waits_out_the_minute_after_an_enhancement_as_after_an_image(qtbot, tmp_path):
    now = [1000.0]
    queue = JobQueue(Database(tmp_path / "test.db"), _client(), clock=lambda: now[0])
    enhance = _launch_enhance(queue, "e")
    video = _launch_video(queue, "v", input_image=_IMAGE)
    now[0] = 1010.0

    enhance.finished.emit([_ENHANCED], None, 1.0)

    assert queue.starts_at(video.prompt_id) == 1060.0, (
        "a video waits out the minute after the last image asked for, and an enhancement "
        "asked for is one")


def test_the_video_waiting_on_an_enhancement_is_sent_after_the_enhancement_is_announced(
        qtbot, tmp_path):
    client = _client()
    now = [1000.0]
    queue = JobQueue(Database(tmp_path / "test.db"), client, clock=lambda: now[0])
    enhance = _launch_enhance(queue, "e")
    video = _launch_video(queue, "v", input_image=_IMAGE)
    now[0] += 2 * VIDEOS_WAIT_AFTER_AN_IMAGE_S
    sent_by_the_announcement = []
    queue.finished.connect(
        lambda *_: sent_by_the_announcement.append(client.submit_job.call_count))

    enhance.finished.emit([_ENHANCED], None, 1.0)

    assert sent_by_the_announcement == [1]
    assert client.submit_job.call_args_list[-1].args[1] == video.prompt_id


def test_a_video_moved_ahead_of_its_images_enhancement_still_comes_after_it(
        qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    locked = _launch_image(queue, "i", seed=1)
    queue.put_first({locked.prompt_id})
    enhance = _launch_enhance(queue, "e")
    video = _launch_video(queue, "v", input_image=_IMAGE)

    queue.move(video.prompt_id, before=enhance.prompt_id)

    assert queue.queue_order == [locked.prompt_id, enhance.prompt_id, video.prompt_id]


def test_a_video_moved_to_the_top_takes_its_images_enhancement_along(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    rendering = _launch_video(queue, "r", seed=1)
    _rendering(client, rendering)
    queue.shield(rendering.prompt_id, True)
    enhance = _launch_enhance(queue, "e")
    other = _launch_video(queue, "o", seed=2)
    video = _launch_video(queue, "v", input_image=_IMAGE)
    queue.move(other.prompt_id, before=enhance.prompt_id)
    queue.shield(rendering.prompt_id, False)

    queue.move(video.prompt_id, before=rendering.prompt_id)

    assert queue.queue_order == [enhance.prompt_id, video.prompt_id, rendering.prompt_id,
                                 other.prompt_id]
    client.interrupt.assert_called_once_with(rendering.prompt_id)
    assert client.submit_job.call_args_list[-1].args[1] == enhance.prompt_id


def test_closing_keeps_back_a_video_waiting_for_its_images_enhancement(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    enhance = _launch_enhance(queue, "e")
    video = _launch_video(queue, "v", input_image=_IMAGE)
    other = _launch_video(queue, "w", input_image="image/another_00002_.png [output]")

    queue.flush_to_server()

    assert [call.args[1] for call in client.submit_job.call_args_list] == [
        enhance.prompt_id, other.prompt_id]
    assert db.get_generation(video.prompt_id)["status"] == "pending"


_PLAIN = {"filename": "image_00001_.png", "subfolder": "image", "type": "output"}


def _image(db, *, enhanced=False):
    db.insert_generation(NewGeneration(prompt_id="image", workflow_name=_IMAGE_WF, workflow_version="v",
                         params_json="{}", workflow_json="{}"))
    db.update_generation(
        "image", status="completed",
        output_files=json.dumps([_ENHANCED, _PLAIN] if enhanced else [_PLAIN]),
        original_files=json.dumps([_PLAIN]) if enhanced else None)


def _enhanced_into(queue, enhanced):
    queue.enhance_images_with(lambda image: enhanced.append(image["prompt_id"]))
    return queue


def test_a_video_from_an_image_never_enhanced_has_the_image_enhanced_first(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    _image(db)
    enhanced = []
    queue = _enhanced_into(JobQueue(db, _client()), enhanced)

    _launch_video(queue, "v", input_image=_IMAGE)

    assert enhanced == ["image"]


def test_the_image_a_video_starts_from_is_found_without_a_copy_of_every_item(
        qtbot, tmp_path, monkeypatch):
    db = Database(tmp_path / "test.db")
    _image(db)
    enhanced = []
    queue = _enhanced_into(JobQueue(db, _client()), enhanced)
    monkeypatch.setattr(db, "list_generations", lambda: pytest.fail(
        "copying every item of the library was half of what Generate took"))

    _launch_video(queue, "v", input_image=_IMAGE)

    assert enhanced == ["image"]


def test_an_image_already_being_enhanced_is_not_enhanced_again_for_a_video(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    _image(db)
    enhanced = []
    queue = _enhanced_into(JobQueue(db, _client()), enhanced)
    _launch_enhance(queue, "e")

    _launch_video(queue, "v", input_image=_IMAGE)

    assert enhanced == []


def test_a_video_from_the_plain_version_of_an_enhanced_image_is_made_from_the_enhancement(
        qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    _image(db, enhanced=True)
    enhanced = []
    queue = _enhanced_into(JobQueue(db, client), enhanced)

    video = _launch_video(queue, "v", input_image=_IMAGE)

    payload, prompt_id = client.submit_job.call_args_list[-1].args
    assert prompt_id == video.prompt_id
    assert _ENHANCED_REF in json.dumps(payload)
    row = db.get_generation(video.prompt_id)
    assert json.loads(row["params_json"])["input_image"] == _ENHANCED_REF
    assert json.loads(row["workflow_json"]) == payload
    assert enhanced == []


def test_a_video_asked_for_on_an_enhancement_is_made_from_it_as_asked(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    _image(db, enhanced=True)
    enhanced = []
    queue = _enhanced_into(JobQueue(db, _client()), enhanced)

    video = _launch_video(queue, "v", input_image=_ENHANCED_REF)

    assert video.params["input_image"] == _ENHANCED_REF
    assert enhanced == []


def test_a_start_image_no_gallery_image_holds_is_made_from_as_it_is(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    _image(db)
    enhanced = []
    queue = _enhanced_into(JobQueue(db, _client()), enhanced)

    video = _launch_video(queue, "v", input_image="from_elsewhere.png")

    assert video.params["input_image"] == "from_elsewhere.png"
    assert enhanced == []


def test_a_video_whose_start_image_is_sent_for_enhancement_waits_and_is_made_from_it(
        qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    _image(db)
    now = [1000.0]
    queue = JobQueue(db, client, clock=lambda: now[0])
    queue.enhance_images_with(lambda image: _launch_enhance(queue, "e"))

    video = _launch_video(queue, "v", input_image=_IMAGE)
    enhance = queue.newest_job_for("e")
    enhance.finished.emit([_ENHANCED], None, 1.0)
    _a_minute_later(queue, now)

    assert [call.args[1] for call in client.submit_job.call_args_list] == [
        enhance.prompt_id, video.prompt_id]
    assert _ENHANCED_REF in json.dumps(client.submit_job.call_args_list[-1].args[0])


def test_taking_back_many_waiting_videos_looks_at_each_item_of_the_library_once(
        qtbot, tmp_path, monkeypatch):
    db = Database(tmp_path / "test.db")
    _image(db)
    for n in range(6):
        _pending_row(db, f"video-{n}", params=_params(input_image=_IMAGE))
    queue = _enhanced_into(JobQueue(db, _client()), [])
    looked_at = []
    kind_of = gallery.media_type_of_row
    monkeypatch.setattr(gallery, "media_type_of_row", lambda row: looked_at.append(1) or kind_of(row))

    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert len(looked_at) <= len(db.list_generations()), (
        "each waiting video looked through the whole library for its start image")


def test_a_video_held_over_a_restart_starts_from_the_enhancement_its_image_gained(
        qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    _pending_row(db, "video", params=_params(input_image=_IMAGE))
    _image(db, enhanced=True)
    queue = _enhanced_into(JobQueue(db, client), [])

    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert _ENHANCED_REF in json.dumps(client.submit_job.call_args_list[-1].args[0])
    assert json.loads(db.get_generation("video")["params_json"])["input_image"] == _ENHANCED_REF


def test_a_video_held_over_a_restart_does_not_ask_again_for_the_enhance_a_newer_row_holds(
        qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    _pending_row(db, "video", params=_params(input_image=_IMAGE))
    _pending_row(db, "enhance", workflow_name=gallery.ENHANCE_WORKFLOW,
                 params={**_ENHANCE.default_params(), "input_image": _IMAGE})
    db.update_generation("enhance", status="running")
    _image(db)
    enhanced = []
    queue = _enhanced_into(JobQueue(db, _client()), enhanced)

    queue.reconnect_running(folder_key_of=gallery.settings_folder_key)

    assert enhanced == []


def test_a_video_waiting_on_an_enhancement_that_fails_fails_with_it(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    failed = []
    queue.failed.connect(lambda key, message: failed.append(key))
    enhance = _launch_enhance(queue, "e")
    video = _launch_video(queue, "v", input_image=_IMAGE)

    enhance.failed.emit("the sampler ran out of memory")

    assert [call.args[1] for call in client.submit_job.call_args_list] == [enhance.prompt_id]
    assert db.get_generation(video.prompt_id)["status"] == "error"
    assert failed == ["e", "v"]


def test_cancelling_the_enhancement_a_video_waits_on_cancels_the_video_too(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    enhance = _launch_enhance(queue, "e")
    video = _launch_video(queue, "v", input_image=_IMAGE)

    queue.cancel_job(enhance.prompt_id)

    assert [call.args[1] for call in client.submit_job.call_args_list] == [enhance.prompt_id]
    assert db.get_generation(video.prompt_id) is None
    assert queue.all_jobs == []


def test_a_queue_held_for_the_model_hands_comfyui_nothing_until_the_model_lets_go(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    queue.model_hold.hold()

    held = _launch_video(queue, "v1", seed=1)
    assert client.submit_job.call_count == 0

    queue.model_hold.let_go()
    assert [call.args[1] for call in client.submit_job.call_args_list] == [held.prompt_id]


def test_two_requests_out_at_once_hold_the_line_until_both_have_let_go(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    queue.model_hold.hold()
    queue.model_hold.hold()
    _launch_video(queue, "v1", seed=1)

    queue.model_hold.let_go()
    assert client.submit_job.call_count == 0

    queue.model_hold.let_go()
    assert client.submit_job.call_count == 1


def test_the_video_of_a_chained_run_shares_its_images_origin(qtbot, tmp_path):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    image = _image_row()
    db.restore_generation(image)
    queue.start_reroll("k", gallery.SettingsGroup("k", "settings", [_video_row()]), [image])
    frame = queue.newest_job_for("k")

    frame.finished.emit([{"filename": "frame_002.png", "subfolder": "", "type": "output"}],
                        None, 1.0)

    video = queue.newest_job_for("k")
    assert video is not frame
    assert video.origin == frame.origin, (
        "the image and the video made on it are two prompts, and one run to whoever asked for it")


def test_a_chained_runs_video_stage_that_cannot_be_built_lets_the_next_job_start(
        qtbot, tmp_path, monkeypatch):
    client = _client()
    db = Database(tmp_path / "test.db")
    now = [1000.0]
    queue = JobQueue(db, client, clock=lambda: now[0])
    image = _image_row()
    db.restore_generation(image)
    queue.start_reroll("k", gallery.SettingsGroup("k", "settings", [_video_row()]), [image])
    frame = queue.newest_job_for("k")
    waiting = _launch_video(queue, "next")
    building = job_queue_module.GenerationJob

    def refusing_the_video_stage(client, spec):
        if spec.workflow is _I2V:
            raise ValueError("the video stage cannot be put together")
        return building(client, spec)

    monkeypatch.setattr(job_queue_module, "GenerationJob", refusing_the_video_stage)
    now[0] += 2 * VIDEOS_WAIT_AFTER_AN_IMAGE_S

    frame.finished.emit([{"filename": "frame_002.png", "subfolder": "", "type": "output"}],
                        None, 1.0)

    assert client.submit_job.call_args_list[-1].args[1] == waiting.prompt_id, (
        "a video stage that failed to build launches nothing, so the line is pumped after it "
        "or the machine sits idle with work waiting")


def test_a_progress_write_that_fails_leaves_the_run_going(qtbot, tmp_path, monkeypatch):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    key = "video/wf/deadbeef"
    queue.start_prepared(key, _I2V, _params(steps=20))
    job = queue.jobs[key]
    def refusing_progress(prompt_id, progress_json):
        raise OSError("the database is locked")

    monkeypatch.setattr(db, "save_running_progress", refusing_progress)

    with qtbot.capture_exceptions() as raised:
        client.progress.emit(job.prompt_id, "s", 5, 10)

    assert raised == [], "a hiccup in saving a run's progress must never disturb the run"
    assert job.state == "running"
    assert queue.jobs[key] is job


def test_a_tiles_cancel_is_silent(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    _launch_video(queue, "k1", seed=1)
    announced = []
    queue.changed.connect(lambda: announced.append(True))

    queue.cancel_job(queue.job_for("k1").prompt_id)

    assert not queue.has("k1")
    assert announced == [], "the tile's own Cancel draws what follows from it, so the queue stays silent"


def test_a_closed_queue_submits_on_the_calling_thread(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    _launch_video(queue, "v1", seed=1)
    _launch_video(queue, "v2", seed=2)
    sent_on = []
    client.submit_job = MagicMock(side_effect=lambda *sent: sent_on.append(threading.current_thread()))

    queue.flush_to_server()

    assert sent_on
    assert set(sent_on) == {threading.current_thread()}, (
        "a closed queue has no window left to keep answering, so it makes the plain blocking call")


def test_a_queue_let_go_of_with_a_job_in_flight_is_freed_with_the_job(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    queue.start_prepared("video/wf/deadbeef", _I2V, _params(seed=3, noise_seed=9))
    job = weakref.ref(queue.jobs["video/wf/deadbeef"])

    del queue
    gc.collect()

    assert job() is None, (
        "a job's own signals hold what is connected to them where the cycle collector cannot "
        "see, so a handler holding the job or its queue keeps both for the rest of the session")


def test_a_job_still_being_filed_as_the_app_closes_is_recorded_once_by_the_flush(
        qtbot, tmp_path, monkeypatch):
    run = NeverAnswered()
    monkeypatch.setattr(generation_job_module, "run_off_thread", run)
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    finished = []
    queue.finished.connect(lambda *told: finished.append(told))
    image = _launch_image(queue, "k1", seed=1)
    client.job_completed.emit(image.prompt_id, {"outputs": {image.workflow.output_node_id: {
        "images": [{"filename": "made_up_00001_.png", "subfolder": "", "type": "output"}]}}})
    queue.close()

    queue.flush_to_server()

    assert db.get_generation(image.prompt_id)["status"] == "completed"
    run.answer_late()
    assert len(finished) == 1


def test_a_canceled_job_leaves_the_job_queue_before_comfyui_hears_it_stopped(
        qtbot, tmp_path, monkeypatch):
    run = NeverAnswered()
    monkeypatch.setattr(generation_job_module, "run_off_thread", lambda work, done, *, owner:
                        run.answers.append(work))
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    job = _launch_video(queue, "k1", seed=1)

    queue.cancel_job(job.prompt_id)

    assert queue.all_jobs == []
    assert db.get_generation(job.prompt_id) is None
    client.cancel_prompt.assert_not_called()
    client.interrupt.assert_not_called()


def test_the_flush_as_the_app_closes_waits_for_every_stop_still_on_its_way(
        qtbot, tmp_path, monkeypatch):
    run = NeverAnswered()
    monkeypatch.setattr(generation_job_module, "run_off_thread", run)
    gate = threading.Event()
    client = _client()
    client.cancel_prompt = MagicMock(side_effect=lambda _id: gate.wait())
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    job = _launch_video(queue, "k1", seed=1)
    queue.cancel_job(job.prompt_id)
    closing = queue.close
    monkeypatch.setattr(queue, "close", lambda: (gate.set(), closing()))

    queue.flush_to_server()

    client.interrupt.assert_called_once_with(job.prompt_id)


def test_a_job_is_handed_to_comfyui_while_the_window_thread_goes_on(qtbot, tmp_path, sending):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)

    job = _launch_video(queue, "k1", seed=1)
    second = _launch_video(queue, "k2", seed=2)

    client.submit_job.assert_not_called()
    assert queue.making_something()
    sending.answer()
    client.submit_job.assert_called_once_with(job.payload, job.prompt_id)
    assert db.get_generation(job.prompt_id)["status"] == "running"
    assert db.get_generation(second.prompt_id)["status"] == "pending"
    assert sending.waiting == []


class _SavedLater:
    def __init__(self):
        self.waiting = []

    def __call__(self, work, done, *, owner):
        self.waiting.append((work, done))

    def save_all(self):
        while self.waiting:
            work, done = self.waiting.pop(0)
            done(work())


@pytest.fixture
def saving(monkeypatch):
    later = _SavedLater()
    monkeypatch.setattr(job_queue_module, "save_off_the_window_thread", later)
    return later


def test_a_runs_progress_is_saved_off_the_window_thread(qtbot, tmp_path, saving):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    video = _launch_video(queue, "v", seed=1)

    client.progress.emit(video.prompt_id, "s", 5, 10)

    assert db.get_generation(video.prompt_id)["progress_json"] is None
    saving.save_all()
    assert json.loads(db.get_generation(video.prompt_id)["progress_json"])["last_progress"] == list(
        video.last_progress)


def test_a_progress_save_that_lands_after_its_run_was_set_aside_writes_nothing(
        qtbot, tmp_path, saving):
    client = _client()
    db = Database(tmp_path / "test.db")
    queue = JobQueue(db, client)
    video = _launch_video(queue, "v", seed=1)
    client.progress.emit(video.prompt_id, "s", 5, 10)

    _launch_image(queue, "i")
    saving.save_all()

    row = db.get_generation(video.prompt_id)
    assert (row["status"], row["progress_json"]) == ("pending", None)


def _a_model_left_loaded(queue, client):
    handed_when_it_left = []
    queue.model_hold.hold()
    queue.model_hold.let_go(lambda: handed_when_it_left.append(client.submit_job.call_count))
    return handed_when_it_left


def test_a_model_left_loaded_is_sent_away_before_comfyui_is_handed_a_job(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    handed_when_it_left = _a_model_left_loaded(queue, client)

    job = _launch_video(queue, "v1", seed=1)

    until(lambda: client.submit_job.call_count == 1)
    assert handed_when_it_left == [0]
    assert [call.args[1] for call in client.submit_job.call_args_list] == [job.prompt_id]


def test_a_model_left_loaded_leaves_after_the_minutes_it_may_stay_with_no_request(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    handed_when_it_left = _a_model_left_loaded(queue, client)

    assert queue._model_stays.isActive()
    assert queue._model_stays.interval() == config.REQUEST_MODEL_STAYS_LOADED_S * 1000
    assert handed_when_it_left == []

    queue._model_stays.timeout.emit()

    until(lambda: handed_when_it_left == [0])
    until(lambda: not queue.model_hold)
    assert not queue._model_stays.isActive()


def test_a_request_that_left_no_model_loaded_starts_no_wait_for_one_to_leave(qtbot, tmp_path):
    queue = JobQueue(Database(tmp_path / "test.db"), _client())
    queue.model_hold.hold()

    queue.model_hold.let_go()

    assert not queue._model_stays.isActive()


def test_closing_sends_a_model_left_loaded_away_at_once(qtbot, tmp_path):
    client = _client()
    queue = JobQueue(Database(tmp_path / "test.db"), client)
    handed_when_it_left = _a_model_left_loaded(queue, client)

    queue.close()

    assert handed_when_it_left == [0]
