from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from origenerator import audio_for_videos, gallery
from origenerator.audio_for_videos import AudioInTheQueue, Places
from origenerator.db import Database, NewGeneration
from origenerator.generation_state import GenerationSource
from origenerator.output_places import OutputPlaces
from origenerator.video_audio import DidNotRun, Look, Shown, Wording

_WORDING = Wording(description="The wind is heard.", soundscape="Wind.")
_SILENT = Look(seconds=5.0, width=480, height=832, has_audio=False)


def _places(tmp_path, *, lanes=()) -> Places:
    output = OutputPlaces.in_one_folder(tmp_path / "out", down_the_lanes=tuple(lanes))
    return Places(output, tmp_path / "temp", tmp_path / "work")


def _video(db, tmp_path, prompt_id, *, seconds=5.0, source=GenerationSource.GENERATED,
           workflow="wan22_i2v", favorite=False, sent=False, prompt="A red kite flies.",
           on_disk=True, kept_as=".mp4") -> Path:
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name=workflow, workflow_version="v", positive_prompt=prompt,
        params_json="{}", workflow_json="{}", source=source))
    files = [{"filename": f"{prompt_id}_00001_{kept_as}", "subfolder": "", "type": "output"}]
    db.update_generation(prompt_id, status="completed", output_files=json.dumps(files))
    if seconds is not None:
        db.fill_in("video_seconds", {prompt_id: seconds})
    if favorite:
        db.set_generation_favorite(prompt_id, True)
    if sent:
        db.mark_evolver_exported(prompt_id)
    path = gallery.output_file_path(files[0], _places(tmp_path).output)
    if on_disk:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"silent video")
    return path


def _owed(db) -> list[str]:
    return [row["prompt_id"] for row in audio_for_videos.owed(db.list_generations())]


def test_videos_made_here_and_sent_to_kino_come_first_and_favorites_lead_each_group(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "from a site", source=GenerationSource.OUTSIDE, workflow="outside:example_site:i2v")
    _video(db, tmp_path, "from a site, favorite", source=GenerationSource.OUTSIDE,
           workflow="outside:example_site:i2v", favorite=True)
    _video(db, tmp_path, "made here")
    _video(db, tmp_path, "sent")
    db.mark_evolver_exported("sent")
    _video(db, tmp_path, "sent, favorite", favorite=True, sent=True)

    assert _owed(db) == ["sent, favorite", "sent", "from a site, favorite", "made here",
                         "from a site"]


@pytest.mark.parametrize("left_out", [
    {"seconds": 2.9}, {"seconds": 15.1}, {"source": GenerationSource.NON_AI},
    {"source": GenerationSource.STARTING_FRAME}, {"workflow": "sdxl_t2i", "kept_as": ".png"},
    {"workflow": "wan22_flf2v_loop"},
])
def test_audio_is_owed_only_to_a_video_a_model_made_that_runs_three_to_fifteen_seconds(
        tmp_path, left_out):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "owed")
    _video(db, tmp_path, "left out", **left_out)

    assert _owed(db) == ["owed"]


@pytest.mark.parametrize(("recorded", "owed"), [
    ("made", []), ("its own", []), ("failed", []), ("failed once", ["a video"])])
def test_a_video_whose_audio_is_settled_is_owed_none_and_one_failure_earns_one_more_try(
        tmp_path, recorded, owed):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "a video")
    db.fill_in("audio", {"a video": recorded})

    assert _owed(db) == owed


def test_a_video_that_failed_once_waits_behind_every_video_never_tried(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "never tried", source=GenerationSource.OUTSIDE,
           workflow="outside:example_site:i2v")
    _video(db, tmp_path, "failed once", favorite=True, sent=True)
    db.fill_in("audio", {"failed once": "failed once"})

    assert _owed(db) == ["never tried", "failed once"]


class _Looks:
    def __init__(self, seen=None, **by_name):
        self.seen, self.by_name, self.looked_at = seen or _SILENT, by_name, []

    def __call__(self, video: Path):
        self.looked_at.append(video.name)
        seen = next((look for name, look in self.by_name.items() if video.name.startswith(name)),
                    self.seen)
        if isinstance(seen, Exception):
            raise seen
        return seen


def _shown(_video, _look, written: Path) -> Shown:
    return Shown(written, frames=141, width=576, height=1024)


def _next(db, tmp_path, look=None):
    return audio_for_videos.next_to_make(db, _places(tmp_path), wording=_WORDING,
                                         look=look or _Looks(), show=_shown)


def test_the_next_video_is_asked_for_with_its_own_prompt_and_the_frames_the_model_is_shown(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kite")

    asked = _next(db, tmp_path)

    assert asked.video == "kite"
    assert {key: asked.params[key] for key in ("positive_prompt", "frames_shown", "frame_count",
                                               "width", "height", "noise_seed", "steps")} == {
        "positive_prompt": ("integrated_multimodal_description: A red kite flies. The wind is heard."
                            "\n\noverall_soundscape: Wind.\n\nnon_diegetic_music: N/A"),
        "frames_shown": "origenerator/audio/kite.mp4 [temp]", "frame_count": 141,
        "width": 576, "height": 1024, "noise_seed": 1, "steps": 20}


def test_a_video_that_already_carries_audio_is_written_down_and_passed_over(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "older")
    _video(db, tmp_path, "newer")

    asked = _next(db, tmp_path, _Looks(newer=replace(_SILENT, has_audio=True)))

    assert asked.video == "older"
    assert db.get_generation("newer")["audio"] == "its own"


def test_a_video_found_too_long_has_its_length_written_down_and_is_passed_over(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "unmeasured", seconds=None)

    assert _next(db, tmp_path, _Looks(replace(_SILENT, seconds=21.0))) is None
    assert db.get_generation("unmeasured")["video_seconds"] == 21.0
    assert _owed(db) == []


def test_a_video_whose_file_is_gone_is_passed_over_and_stays_owed(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "gone", on_disk=False)
    looks = _Looks()

    assert _next(db, tmp_path, looks) is None
    assert looks.looked_at == []
    assert _owed(db) == ["gone"]


def test_a_video_that_cannot_be_read_twice_is_given_up_on(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "broken")
    unreadable = _Looks(DidNotRun("ffprobe ended with 1"))

    assert _next(db, tmp_path, unreadable) is None
    assert db.get_generation("broken")["audio"] == "failed once"
    assert _next(db, tmp_path, unreadable) is None
    assert db.get_generation("broken")["audio"] == "failed"
    assert _owed(db) == []


class _Comfy:
    def __init__(self, queue=(), histories=None):
        self.queue, self.histories, self.stopped = set(queue), histories or {}, []

    def fetch_queue(self):
        return set(self.queue)

    def fetch_history(self, prompt_id):
        return self.histories.get(prompt_id, {})

    def cancel_prompt(self, prompt_id):
        self.stopped.append(prompt_id)

    def interrupt(self, prompt_id):
        self.queue.discard(prompt_id)


def _run(db, tmp_path, run_id, *, of, status="completed", audio=True):
    db.insert_generation(NewGeneration(
        prompt_id=run_id, workflow_name="audio_for_video", workflow_version="v001",
        params_json="{}", workflow_json="{}", source=GenerationSource.AUDIO))
    db.set_backfill_of(run_id, of)
    db.update_generation(run_id, status=status)
    places = _places(tmp_path)
    if audio:
        made = places.output.run(run_id) / "audio_00001_.flac"
        made.parent.mkdir(parents=True, exist_ok=True)
        made.write_bytes(b"audio")
    frames = places.frames_shown(of)
    frames.parent.mkdir(parents=True, exist_ok=True)
    frames.write_bytes(b"frames")


class _PutOn:
    def __init__(self, fails_with=None):
        self.put_on, self._fails_with = [], fails_with

    def __call__(self, video: Path, audio: Path, *, seconds, work):
        if self._fails_with is not None:
            raise self._fails_with
        self.put_on.append((video, audio.name, seconds, work))


def _settle(db, tmp_path, *, comfy=None, put_on=None, look=None, lanes=(), live=frozenset()):
    return audio_for_videos.settle(db, comfy or _Comfy(), _places(tmp_path, lanes=lanes), live=live,
                                   look=look or _Looks(), put_on=put_on or _PutOn())


def test_the_audio_a_run_made_is_put_on_its_video_and_the_run_leaves_nothing_behind(tmp_path):
    db = Database(tmp_path / "t.db")
    video = _video(db, tmp_path, "kite")
    _run(db, tmp_path, "run", of="kite")
    put_on = _PutOn()

    assert _settle(db, tmp_path, put_on=put_on) == 1

    places = _places(tmp_path)
    assert put_on.put_on == [(video, "audio_00001_.flac", 5.0, places.work)]
    assert db.get_generation("kite")["audio"] == "made"
    assert db.get_generation("run") is None
    assert not places.output.run("run").exists()
    assert not places.frames_shown("kite").exists()


def test_the_video_given_audio_stays_the_item_it_was(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kite", favorite=True)
    before = db.get_generation("kite")
    _run(db, tmp_path, "run", of="kite")

    _settle(db, tmp_path)

    after = db.get_generation("kite")
    assert {key: after[key] for key in after if key != "audio"} == {
        key: before[key] for key in before if key != "audio"}
    assert [row["prompt_id"] for row in db.list_generations()] == ["kite"]


def test_every_copy_of_a_video_sent_to_kino_gets_the_audio_and_a_copy_in_trash_gets_none(tmp_path):
    db = Database(tmp_path / "t.db")
    video = _video(db, tmp_path, "kite", sent=True)
    lane = tmp_path / "kino"
    copies = [lane / "0_inbox" / "origenerator" / video.name,
              lane / "landscape" / "origenerator" / f"{video.stem}_topaz.mp4",
              lane / "trash" / video.name,
              lane / "landscape" / "origenerator" / f"{video.stem}_topaz.funscript"]
    for copy in copies:
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(b"a copy")
    _run(db, tmp_path, "run", of="kite")
    put_on = _PutOn()

    _settle(db, tmp_path, put_on=put_on, lanes=[lane])

    assert [target for target, *_rest in put_on.put_on] == [copies[0], copies[1], video]


def test_a_copy_that_already_carries_audio_is_left_as_it_is(tmp_path):
    db = Database(tmp_path / "t.db")
    video = _video(db, tmp_path, "kite", sent=True)
    lane = tmp_path / "kino"
    enhanced = lane / "landscape" / "origenerator" / f"{video.stem}_topaz.mp4"
    enhanced.parent.mkdir(parents=True)
    enhanced.write_bytes(b"a copy")
    _run(db, tmp_path, "run", of="kite")
    put_on = _PutOn()

    _settle(db, tmp_path, put_on=put_on, lanes=[lane],
            look=_Looks(**{enhanced.stem: replace(_SILENT, has_audio=True)}))

    assert [target for target, *_rest in put_on.put_on] == [video]


def test_a_video_never_sent_has_no_copies_looked_for(tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kite")
    _run(db, tmp_path, "run", of="kite")
    monkeypatch.setattr(audio_for_videos, "copies_in_use_of",
                        lambda *_asked: pytest.fail("the lanes were walked for a video never sent"))

    assert _settle(db, tmp_path) == 1


def test_a_file_in_use_keeps_the_run_and_its_audio_for_a_later_try(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kite")
    _run(db, tmp_path, "run", of="kite")

    assert _settle(db, tmp_path, put_on=_PutOn(PermissionError("in use"))) == 0

    assert db.get_generation("kite")["audio"] is None
    assert _places(tmp_path).audio_made_by("run") is not None
    assert _settle(db, tmp_path) == 1


def test_a_run_comfyui_still_has_or_the_job_queue_still_holds_is_left_alone(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kite")
    _video(db, tmp_path, "boat")
    _run(db, tmp_path, "with comfyui", of="kite", status="running", audio=False)
    _run(db, tmp_path, "in the job queue", of="boat", status="pending", audio=False)

    assert _settle(db, tmp_path, comfy=_Comfy(queue=["with comfyui"]),
                   live=frozenset({"in the job queue"})) == 0

    assert {row["prompt_id"] for row in audio_for_videos.runs(db)} == {"with comfyui",
                                                                      "in the job queue"}


@pytest.mark.parametrize(("status", "history"), [
    ("error", {}), ("running", {"status": {"status_str": "error"}})])
def test_a_run_that_failed_twice_ends_the_tries_for_its_video(tmp_path, status, history):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kite")
    comfy = _Comfy(histories={"first": history, "second": history})

    _run(db, tmp_path, "first", of="kite", status=status, audio=False)
    _settle(db, tmp_path, comfy=comfy)
    assert (db.get_generation("kite")["audio"], audio_for_videos.runs(db)) == ("failed once", [])

    _run(db, tmp_path, "second", of="kite", status=status, audio=False)
    _settle(db, tmp_path, comfy=comfy)
    assert (db.get_generation("kite")["audio"], _owed(db)) == ("failed", [])


def test_a_run_comfyui_forgot_is_dropped_and_its_video_stays_owed(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kite")
    _run(db, tmp_path, "forgotten", of="kite", status="running", audio=False)

    _settle(db, tmp_path)

    assert (audio_for_videos.runs(db), _owed(db)) == ([], ["kite"])


def test_a_run_whose_video_was_deleted_meanwhile_is_dropped(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kite")
    _run(db, tmp_path, "run", of="kite")
    db.delete_generation("kite")
    put_on = _PutOn()

    assert _settle(db, tmp_path, put_on=put_on) == 0
    assert (put_on.put_on, audio_for_videos.runs(db)) == ([], [])


def test_the_runs_a_closed_app_left_are_put_on_or_taken_back_as_it_opens(tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kite")
    _video(db, tmp_path, "boat")
    _run(db, tmp_path, "finished", of="kite", status="running")
    _run(db, tmp_path, "still running", of="boat", status="running", audio=False)
    comfy = _Comfy(queue=["still running"])
    monkeypatch.setattr(audio_for_videos.video_audio, "look_at", _Looks())
    monkeypatch.setattr(audio_for_videos.video_audio, "put_on", _PutOn())

    audio_for_videos.drop_what_the_app_left_running(db, comfy, _places(tmp_path))

    assert comfy.stopped == ["still running"]
    assert audio_for_videos.runs(db) == []
    assert (db.get_generation("kite")["audio"], db.get_generation("boat")["audio"]) == ("made", None)


class _Signal:
    def __init__(self):
        self._slots = []

    def connect(self, slot):
        self._slots.append(slot)

    def emit(self, *said):
        for slot in self._slots:
            slot(*said)


class _Job:
    def __init__(self, prompt_id, source):
        self.prompt_id, self.source = prompt_id, source


class _Jobs:
    def __init__(self, db):
        self._db, self.finished, self.all_jobs, self.training = db, _Signal(), [], None
        self.started, self.canceled = [], []

    def start_prepared(self, key, workflow, params, *, source):
        run_id = f"run {len(self.started) + 1}"
        self.started.append((key, workflow.name, source))
        self._db.insert_generation(NewGeneration(
            prompt_id=run_id, workflow_name=workflow.name, workflow_version=workflow.version,
            params_json=json.dumps(params), workflow_json="{}", source=source))
        self.all_jobs.append(_Job(run_id, source))
        return run_id

    def cancel_job(self, prompt_id):
        self.canceled.append(prompt_id)
        self.all_jobs = [job for job in self.all_jobs if job.prompt_id != prompt_id]
        self._db.delete_generation(prompt_id)


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def at_work(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_for_videos.video_audio, "the_wording", lambda: _WORDING)
    monkeypatch.setattr(audio_for_videos.video_audio, "look_at", _Looks())
    monkeypatch.setattr(audio_for_videos.video_audio, "frames_to_show", _shown)
    monkeypatch.setattr(audio_for_videos.video_audio, "put_on", _PutOn())
    db = Database(tmp_path / "t.db")
    jobs, comfy, clock = _Jobs(db), _Comfy(), _Clock()
    audio = AudioInTheQueue(db, jobs, client=comfy, places=_places(tmp_path), clock=clock, environ={})
    return db, jobs, comfy, clock, audio


def _quiet_long_enough(clock) -> None:
    clock.now += audio_for_videos.QUIET_BEFORE_STARTING_S


def test_one_audio_job_starts_once_the_job_queue_has_been_empty_a_while(tmp_path, at_work):
    db, jobs, _comfy, clock, audio = at_work
    _video(db, tmp_path, "kite")
    _video(db, tmp_path, "boat")

    audio.look()
    assert jobs.started == []

    _quiet_long_enough(clock)
    audio.look()
    audio.look()

    assert jobs.started == [("audio/boat", "audio_for_video", GenerationSource.AUDIO)]
    assert db.get_generation("run 1")["backfill_of"] == "boat"


def test_no_audio_job_starts_while_a_job_of_his_is_in_the_job_queue_or_a_lora_is_training(
        tmp_path, at_work):
    db, jobs, _comfy, clock, audio = at_work
    _video(db, tmp_path, "kite")
    _quiet_long_enough(clock)

    jobs.all_jobs = [_Job("his", GenerationSource.GENERATED)]
    audio.look()
    jobs.all_jobs, jobs.training = [], object()
    _quiet_long_enough(clock)
    audio.look()
    jobs.training = None
    audio.look()

    assert jobs.started == []


def test_no_audio_job_starts_while_comfyui_has_another_programs_job(tmp_path, at_work):
    db, jobs, comfy, clock, audio = at_work
    _video(db, tmp_path, "kite")
    comfy.queue = {"another program's"}
    _quiet_long_enough(clock)

    audio.look()

    assert jobs.started == []


def test_the_audio_job_gives_way_when_another_job_reaches_comfyui(tmp_path, at_work):
    db, jobs, comfy, clock, audio = at_work
    _video(db, tmp_path, "kite")
    _quiet_long_enough(clock)
    audio.look()
    comfy.queue = {"run 1", "another program's"}

    audio.look()

    assert jobs.canceled == ["run 1"]
    assert _owed(db) == ["kite"]


def test_a_finished_audio_job_is_put_on_and_the_next_starts_without_another_wait(tmp_path, at_work):
    db, jobs, _comfy, clock, audio = at_work
    _video(db, tmp_path, "kite")
    _video(db, tmp_path, "boat")
    _quiet_long_enough(clock)
    audio.look()
    places = _places(tmp_path)
    (places.output.run("run 1")).mkdir(parents=True)
    (places.output.run("run 1") / "audio_00001_.flac").write_bytes(b"audio")
    db.update_generation("run 1", status="completed")
    jobs.all_jobs = []

    jobs.finished.emit("audio/boat", "run 1", "")

    assert db.get_generation("boat")["audio"] == "made"
    assert [key for key, *_rest in jobs.started] == ["audio/boat", "audio/kite"]


def test_a_job_of_his_that_finishes_starts_the_wait_over(tmp_path, at_work):
    db, jobs, _comfy, clock, audio = at_work
    _video(db, tmp_path, "kite")
    _quiet_long_enough(clock)

    jobs.finished.emit("his folder", "kite", "")
    audio.look()

    assert jobs.started == []


def test_with_nothing_owed_the_library_is_not_read_again_for_ten_minutes(at_work):
    _db, _jobs, comfy, clock, audio = at_work
    _quiet_long_enough(clock)
    audio.look()
    asked = []
    comfy.fetch_queue = lambda: asked.append("queue") or set()

    audio.look()
    clock.now += 600
    audio.look()

    assert asked == ["queue"]


def test_a_preview_leaves_audio_to_production(tmp_path, at_work):
    db, jobs, comfy, clock, _audio = at_work
    _video(db, tmp_path, "kite")
    preview = AudioInTheQueue(db, jobs, client=comfy, places=_places(tmp_path), clock=clock,
                              environ={"ORIGENERATOR_BRANCH_SESSION": "1"})
    _quiet_long_enough(clock)

    preview.look()

    assert jobs.started == []


def test_while_the_app_is_closed_one_video_is_handed_to_comfyui_a_turn(tmp_path, at_work):
    db, jobs, comfy, _clock, _audio = at_work
    _video(db, tmp_path, "kite")
    _video(db, tmp_path, "boat")

    def hand_over(_db, _client, queue):
        return queue(jobs)

    assert audio_for_videos.make_one_while_closed(db, comfy, _places(tmp_path), hand_over) is True
    comfy.queue = {"run 1"}
    assert audio_for_videos.make_one_while_closed(db, comfy, _places(tmp_path), hand_over) is False

    assert [key for key, *_rest in jobs.started] == ["audio/boat"]


def test_while_the_app_is_closed_nothing_is_asked_of_a_comfyui_that_does_not_answer(tmp_path, at_work):
    db, jobs, comfy, _clock, _audio = at_work
    _video(db, tmp_path, "kite")

    def unreachable():
        raise ConnectionError("ComfyUI is not running")

    comfy.fetch_queue = unreachable

    assert audio_for_videos.make_one_while_closed(
        db, comfy, _places(tmp_path), lambda *_asked: pytest.fail("a job was handed over")) is False
    assert jobs.started == []
