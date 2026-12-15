from __future__ import annotations

import json
from pathlib import Path

import pytest
from app_support.video_probe import NoAnswer

from origenerator import comfyui_api, gallery, giving_videos_audio, library_filing
from origenerator.db import Database, NewGeneration
from origenerator.giving_videos_audio import AskedOfComfyUI, Cleared, CouldNotMake, Places, Tools
from origenerator.video_audio import DidNotRun, Look, Shown, Wording
from origenerator.workflows.audio_for_video import AUDIO_FOR_VIDEO
from tests.library_items import file_an_item, library_places

WORDING = Wording(description="The wind is heard.", soundscape="Wind.")
SILENT = b"silent video"
WITH_AUDIO = b"has audio: "


def _places(tmp_path, *, old_audio=None) -> Places:
    return Places(output=library_places(tmp_path),
                  temp=tmp_path / "temp", work=tmp_path / "work", old_audio=old_audio)


def _video(db, tmp_path, prompt_id, *, holds=SILENT, sent=False, prompt="A red kite flies.") -> Path:
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name="wan22_i2v", workflow_version="v", positive_prompt=prompt,
        params_json="{}", workflow_json="{}"))
    files = [{"filename": f"{prompt_id}_00001_.mp4", "subfolder": "", "type": "output"}]
    db.update_generation(prompt_id, status="completed", output_files=json.dumps(files))
    db.fill_in("video_seconds", {prompt_id: 5.0})
    if sent:
        db.mark_evolver_exported(prompt_id)
    path = gallery.output_file_path(files[0], _places(tmp_path).output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(holds)
    return path


class _Made:
    def __init__(self, tmp_path, *, raises: Exception | None = None):
        self.asked: list[dict] = []
        self._runs, self._raises = tmp_path / "runs", raises

    def __call__(self, params: dict) -> Path:
        self.asked.append(params)
        if self._raises:
            raise self._raises
        audio = self._runs / str(len(self.asked)) / "audio_00001_.flac"
        audio.parent.mkdir(parents=True)
        audio.write_bytes(f"audio {len(self.asked)}".encode())
        return audio


def _look(seconds=5.0):
    def look(video: Path) -> Look:
        return Look(seconds=seconds, width=1280, height=720,
                    has_audio=video.read_bytes().startswith(WITH_AUDIO))
    return look


def _show(video: Path, look: Look, written: Path) -> Shown:
    written.parent.mkdir(parents=True, exist_ok=True)
    written.write_bytes(b"frames")
    return Shown(written, frames=141, width=1024, height=576)


def _put_on(video: Path, audio: Path, *, seconds: float, work: Path) -> None:
    video.write_bytes(WITH_AUDIO + audio.read_bytes() + b" on " + video.read_bytes())


def _keep_audio(video: Path, kept: Path) -> None:
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(b"the audio of " + video.read_bytes())


def _tools(**changed) -> Tools:
    return Tools(**{"look": _look(), "show": _show, "put_on": _put_on, "keep_audio": _keep_audio,
                    **changed})


def _give(db, places, made, **kwargs):
    return giving_videos_audio.give_audio(
        db, places, made, **{"wording": WORDING, "tools": _tools(), "say": lambda _line: None,
                             **kwargs})


def _recorded(db, prompt_id):
    return db.get_generation(prompt_id)["audio"]


def test_each_owed_video_is_given_audio_made_from_its_own_frames_and_prompt(tmp_path):
    db = Database(tmp_path / "t.db")
    video = _video(db, tmp_path, "a video", prompt="A red kite flies.")
    made = _Made(tmp_path)

    done = _give(db, _places(tmp_path), made)

    assert made.asked == [{
        **AUDIO_FOR_VIDEO.default_params(),
        "positive_prompt": ("integrated_multimodal_description: A red kite flies. The wind is "
                            "heard.\n\noverall_soundscape: Wind.\n\nnon_diegetic_music: N/A"),
        "frames_shown": "origenerator/audio/a video.mp4 [temp]",
        "frame_count": 141, "width": 1024, "height": 576}]
    assert video.read_bytes() == WITH_AUDIO + b"audio 1 on " + SILENT
    assert _recorded(db, "a video") == "made"
    assert done == {giving_videos_audio.GIVEN: 1}


def test_what_the_work_left_behind_is_cleared_away(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "a video")
    places = _places(tmp_path)

    _give(db, places, _Made(tmp_path))

    assert not places.frames_shown("a video").exists()
    assert list((tmp_path / "runs").iterdir()) == []


def test_videos_sent_to_kino_are_given_audio_first(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "kept here", prompt="A boat drifts.")
    _video(db, tmp_path, "sent", sent=True, prompt="A red kite flies.")
    made = _Made(tmp_path)

    _give(db, _places(tmp_path), made)

    assert ["kite" in asked["positive_prompt"] for asked in made.asked] == [True, False]


def test_a_video_finished_while_others_are_given_audio_is_given_audio_in_the_same_run(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "there at the start")
    made = _Made(tmp_path)

    def made_while_another_video_finishes(params: dict) -> Path:
        if not made.asked:
            _video(db, tmp_path, "finished meanwhile")
        return made(params)

    done = _give(db, _places(tmp_path), made_while_another_video_finishes)

    assert _recorded(db, "finished meanwhile") == "made"
    assert done == {giving_videos_audio.GIVEN: 2}


def test_it_stops_after_as_many_videos_as_it_was_told(tmp_path):
    db = Database(tmp_path / "t.db")
    for name in ("one", "two", "three"):
        _video(db, tmp_path, name)

    done = _give(db, _places(tmp_path), _Made(tmp_path), at_most=2)

    assert done == {giving_videos_audio.GIVEN: 2}


def test_a_video_that_has_audio_keeps_it_while_no_folder_is_named_for_the_old_audio(tmp_path):
    db = Database(tmp_path / "t.db")
    video = _video(db, tmp_path, "a video", holds=WITH_AUDIO + b"old")
    made = _Made(tmp_path)

    done = _give(db, _places(tmp_path), made)

    assert made.asked == []
    assert video.read_bytes() == WITH_AUDIO + b"old"
    assert _recorded(db, "a video") is None
    assert done == {giving_videos_audio.KEEPS_ITS_OWN: 1}


def test_a_video_that_has_audio_gets_new_audio_and_its_old_audio_is_kept_in_the_folder_named(
        tmp_path):
    db = Database(tmp_path / "t.db")
    video = _video(db, tmp_path, "a video", holds=WITH_AUDIO + b"old")
    places = _places(tmp_path, old_audio=tmp_path / "archive")

    done = _give(db, places, _Made(tmp_path))

    assert ((tmp_path / "archive" / "a video_00001_ a video.mka").read_bytes()
            == b"the audio of " + WITH_AUDIO + b"old")
    assert video.read_bytes() == WITH_AUDIO + b"audio 1 on " + WITH_AUDIO + b"old"
    assert _recorded(db, "a video") == "made"
    assert done == {giving_videos_audio.GIVEN_AGAIN: 1}


def test_old_audio_already_kept_is_never_written_over(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "a video", holds=WITH_AUDIO + b"newer")
    places = _places(tmp_path, old_audio=tmp_path / "archive")
    kept = places.old_audio_of(tmp_path / "a video_00001_.mp4", "a video")
    kept.parent.mkdir()
    kept.write_bytes(b"the first audio")

    _give(db, places, _Made(tmp_path))

    assert kept.read_bytes() == b"the first audio"


def test_an_identical_copy_elsewhere_in_the_library_takes_the_finished_file_and_a_different_one_its_own_audio(
        tmp_path):
    db = Database(tmp_path / "t.db")
    video = _video(db, tmp_path, "a video", sent=True)
    identical, enhanced, in_trash = (
        file_an_item(tmp_path / "library", stage, name, holding=holds)
        for stage, name, holds in (("inbox", video.name, SILENT),
                                   ("enhanced", f"{video.stem}_topaz.mp4", b"enhanced"), ("trash", video.name, SILENT)))

    _give(db, _places(tmp_path), _Made(tmp_path))

    assert identical.read_bytes() == video.read_bytes() == WITH_AUDIO + b"audio 1 on " + SILENT
    assert enhanced.read_bytes() == WITH_AUDIO + b"audio 1 on enhanced"
    assert in_trash.read_bytes() == SILENT


def test_the_library_is_walked_once_however_many_videos_are_given_audio(tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    for name in ("one", "two", "three"):
        _video(db, tmp_path, name)
    walked = []
    walk = library_filing.made_as_among
    monkeypatch.setattr(library_filing, "made_as_among",
                        lambda folder: walked.append(folder) or walk(folder))

    _give(db, _places(tmp_path), _Made(tmp_path))

    assert walked == [tmp_path / "library" / "items"]


def test_a_video_whose_audio_could_not_be_made_is_left_as_it_was_and_tried_once_more(tmp_path):
    db = Database(tmp_path / "t.db")
    video = _video(db, tmp_path, "a video")
    places = _places(tmp_path)

    first = _give(db, places, _Made(tmp_path, raises=CouldNotMake("no audio")))
    recorded_first = _recorded(db, "a video")
    _give(db, places, _Made(tmp_path, raises=CouldNotMake("no audio")))

    assert first == {giving_videos_audio.COULD_NOT: 1}
    assert (recorded_first, _recorded(db, "a video")) == ("failed once", "failed")
    assert video.read_bytes() == SILENT
    assert not places.frames_shown("a video").exists()


def test_a_video_whose_run_he_cleared_from_the_job_queue_stays_owed_however_often_he_clears_it(tmp_path):
    db = Database(tmp_path / "t.db")
    video = _video(db, tmp_path, "a video")
    places = _places(tmp_path)

    cleared = [_give(db, places, _Made(tmp_path, raises=Cleared("he cleared the run")))
               for _each_of_three_runs in range(3)]
    given = _give(db, places, _Made(tmp_path))

    assert cleared == [{giving_videos_audio.CLEARED: 1}] * 3
    assert given == {giving_videos_audio.GIVEN: 1}
    assert _recorded(db, "a video") == "made"
    assert video.read_bytes().startswith(WITH_AUDIO)


def _counting(shown: list[Path]):
    def show(video: Path, look: Look, written: Path) -> Shown:
        shown.append(written)
        return _show(video, look, written)
    return show


def test_a_video_whose_frames_comfyui_refuses_has_them_shown_again_and_is_asked_once_more(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "a video")
    made, shown = _Made(tmp_path), []

    def refused_the_first_time(params: dict) -> Path:
        if len(shown) == 1:
            raise comfyui_api.Refused("LoadVideo: file - Invalid video file")
        return made(params)

    done = _give(db, _places(tmp_path), refused_the_first_time, tools=_tools(show=_counting(shown)))

    assert len(shown) == 2
    assert done == {giving_videos_audio.GIVEN: 1}


def test_a_video_comfyui_refuses_twice_counts_as_a_failure(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "a video")
    shown: list[Path] = []

    def refused(params: dict) -> Path:
        raise comfyui_api.Refused("LoadVideo: file - Invalid video file")

    done = _give(db, _places(tmp_path), refused, tools=_tools(show=_counting(shown)))

    assert len(shown) == 2
    assert done == {giving_videos_audio.COULD_NOT: 1}
    assert _recorded(db, "a video") == "failed once"


@pytest.mark.parametrize("error", [DidNotRun("ffmpeg"), NoAnswer("a video")])
def test_a_video_ffmpeg_cannot_read_counts_as_a_failure(tmp_path, error):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "a video")

    def look(_video):
        raise error

    done = _give(db, _places(tmp_path), _Made(tmp_path), tools=_tools(look=look))

    assert done == {giving_videos_audio.COULD_NOT: 1}
    assert _recorded(db, "a video") == "failed once"


def test_a_video_found_too_long_when_looked_at_has_its_length_written_down_and_is_passed_over(
        tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "a video")
    db.fill_in("video_seconds", {"a video": None})
    made = _Made(tmp_path)

    done = _give(db, _places(tmp_path), made, tools=_tools(look=_look(seconds=30.0)))

    assert made.asked == []
    assert db.get_generation("a video")["video_seconds"] == 30.0
    assert done == {giving_videos_audio.WRONG_LENGTH: 1}


def test_a_video_whose_file_is_not_found_stays_owed(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "a video").unlink()

    done = _give(db, _places(tmp_path), _Made(tmp_path))

    assert done == {giving_videos_audio.NOT_FOUND: 1}
    assert _recorded(db, "a video") is None


_NO_ANSWER = ConnectionRefusedError("ComfyUI gives no answer")
_INTERRUPTED = {"status_str": "error", "completed": False,
                "messages": [["execution_start", {}], ["execution_interrupted", {}]]}


class _ComfyUI:
    def __init__(self, runs: Path, says: list[str | dict | None], *, saves=True, gives_no_answer_for=0,
                 forgets_its_first_run=False,
                 no_answer: Exception = _NO_ANSWER):
        self.calls: list[tuple] = []
        self.submitted: list[dict] = []
        self._runs, self._says, self._saves = runs, list(says), saves
        self._gives_no_answer_for, self._forgets_its_first_run = gives_no_answer_for, forgets_its_first_run
        self._no_answer = no_answer

    def submit_job(self, payload, run):
        if self._gives_no_answer_for:
            self._gives_no_answer_for -= 1
            raise self._no_answer
        self.calls.append(("submit", run))
        self.submitted.append(payload)
        if self._saves:
            (self._runs / run).mkdir(parents=True)
            (self._runs / run / "audio_00001_.flac").write_bytes(b"audio")

    def fetch_history(self, run):
        said = self._says.pop(0)
        if said is None:
            return {}
        return {"status": said if isinstance(said, dict) else {"status_str": said}}

    def fetch_queue(self):
        submitted = [run for did, run in self.calls if did == "submit"]
        return set(submitted[1:] if self._forgets_its_first_run else submitted)

    def forget_history(self, run):
        self.calls.append(("forget", run))


class _Machine:
    def __init__(self, card_free_on_try: int = 1):
        self.released = self.tries = 0
        self._card_free_on_try = card_free_on_try

    def claim_graphics_card(self):
        self.tries += 1
        return self.tries >= self._card_free_on_try

    def release_graphics_card(self):
        self.released += 1


def _asked(tmp_path, comfyui, machine):
    return AskedOfComfyUI(comfyui, machine, lambda run: tmp_path / "runs" / run, sleep=lambda _s: None)


def test_comfyui_is_asked_once_the_graphics_card_is_claimed_and_answers_with_the_audio_it_saved(tmp_path):
    comfyui, machine = _ComfyUI(tmp_path / "runs", [None, "success"]), _Machine(card_free_on_try=3)
    params = {**AUDIO_FOR_VIDEO.default_params(), "frames_shown": "shown.mp4 [temp]"}

    audio = _asked(tmp_path, comfyui, machine)(params)

    run = comfyui.calls[0][1]
    assert audio == tmp_path / "runs" / run / "audio_00001_.flac"
    assert comfyui.submitted == [AUDIO_FOR_VIDEO.build_api_payload(
        {**params, "filename_prefix": f"origenerator/{run}/audio"})]
    assert comfyui.calls == [("submit", run), ("forget", run)]
    assert (machine.tries, machine.released) == (3, 1)


def test_a_run_comfyui_ends_with_an_error_could_not_be_made_and_leaves_nothing(tmp_path):
    comfyui, machine = _ComfyUI(tmp_path / "runs", ["error"]), _Machine()

    with pytest.raises(CouldNotMake):
        _asked(tmp_path, comfyui, machine)(AUDIO_FOR_VIDEO.default_params())

    assert list((tmp_path / "runs").iterdir()) == []
    assert machine.released == 1


def test_a_run_interrupted_while_comfyui_made_it_was_cleared_and_leaves_nothing(tmp_path):
    comfyui, machine = _ComfyUI(tmp_path / "runs", [_INTERRUPTED]), _Machine()

    with pytest.raises(Cleared):
        _asked(tmp_path, comfyui, machine)(AUDIO_FOR_VIDEO.default_params())

    assert list((tmp_path / "runs").iterdir()) == []
    assert [call[0] for call in comfyui.calls] == ["submit", "forget"]
    assert machine.released == 1


def test_a_run_that_saved_no_audio_could_not_be_made(tmp_path):
    comfyui = _ComfyUI(tmp_path / "runs", ["success"], saves=False)

    with pytest.raises(CouldNotMake):
        _asked(tmp_path, comfyui, _Machine())(AUDIO_FOR_VIDEO.default_params())


def test_the_run_takes_its_turn_among_the_other_jobs_in_comfyuis_queue(tmp_path):
    comfyui = _ComfyUI(tmp_path / "runs", [None, None, None, "success"])

    audio = _asked(tmp_path, comfyui, _Machine())(AUDIO_FOR_VIDEO.default_params())

    assert comfyui.calls == [("submit", audio.parent.name), ("forget", audio.parent.name)]


def test_a_comfyui_that_gives_no_answer_is_waited_for_and_then_asked(tmp_path):
    comfyui, machine = _ComfyUI(tmp_path / "runs", ["success"], gives_no_answer_for=2), _Machine()

    audio = _asked(tmp_path, comfyui, machine)(AUDIO_FOR_VIDEO.default_params())

    assert [call for call in comfyui.calls if call[0] == "submit"] == [("submit", audio.parent.name)]
    assert machine.released == 3


def test_a_run_comfyui_no_longer_knows_after_starting_again_is_asked_for_again(tmp_path):
    comfyui = _ComfyUI(tmp_path / "runs", [None, None, "success"], forgets_its_first_run=True)

    audio = _asked(tmp_path, comfyui, _Machine())(AUDIO_FOR_VIDEO.default_params())

    assert [call[0] for call in comfyui.calls] == ["submit", "forget", "submit", "forget"]
    assert comfyui.calls[2][1] == audio.parent.name != comfyui.calls[0][1]


def test_a_submit_comfyui_is_too_slow_to_answer_is_waited_out_and_the_video_asked_for_again(tmp_path):
    comfyui = _ComfyUI(tmp_path / "runs", ["success"], gives_no_answer_for=1,
                       no_answer=comfyui_api.TooSlowToAnswer("ComfyUI took too long"))

    audio = _asked(tmp_path, comfyui, _Machine())(AUDIO_FOR_VIDEO.default_params())

    assert [call for call in comfyui.calls if call[0] == "submit"] == [("submit", audio.parent.name)]
