from __future__ import annotations

import json
from collections import Counter

from origenerator import config, giving_videos_audio, live_session_mark
from origenerator.db import Database, NewGeneration
from tools import give_videos_audio


def _video(db, prompt_id, *, seconds=5.0, audio=None, sent=False, prompt="A red kite flies."):
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name="wan22_i2v", workflow_version="v",
        positive_prompt=prompt, params_json="{}", workflow_json="{}"))
    db.update_generation(prompt_id, status="completed", output_files=json.dumps(
        [{"filename": f"{prompt_id}_00001_.mp4", "subfolder": "", "type": "output"}]))
    db.fill_in("video_seconds", {prompt_id: seconds})
    if audio is not None:
        db.fill_in("audio", {prompt_id: audio})
    if sent:
        db.mark_evolver_exported(prompt_id)


def _a_library(tmp_path):
    db_path = tmp_path / "t.db"
    db = Database(db_path)
    _video(db, "sent", sent=True)
    _video(db, "kept here")
    _video(db, "tried once", audio="failed once")
    _video(db, "given audio", audio="made")
    _video(db, "tried twice", audio="failed")
    _video(db, "too long", seconds=30.0)
    _video(db, "too short", seconds=2.0)
    _video(db, "no prompt", prompt="")
    return db_path


def test_without_apply_it_counts_the_videos_owed_audio_and_changes_nothing(tmp_path, capsys):
    db_path = _a_library(tmp_path)
    before = db_path.read_bytes()

    assert give_videos_audio.main([], db_path=db_path, give=None) == 0

    assert capsys.readouterr().out.splitlines() == [
        "3 video(s) are owed audio, 1 of them made here and sent to Kino",
        "1 video(s) have been given audio and 1 could not be given any",
        "2 video(s) are shorter than 3 s or longer than 15 s and are given none",
        "1 video(s) have no prompt and are given none",
    ]
    assert db_path.read_bytes() == before


def test_with_apply_it_gives_the_videos_audio_and_says_what_each_came_to(tmp_path, capsys):
    db_path = _a_library(tmp_path)
    asked = []

    def give(db, old_audio, at_most):
        asked.append((db.path, old_audio, at_most))
        return Counter({giving_videos_audio.GIVEN: 2, giving_videos_audio.COULD_NOT: 1})

    assert give_videos_audio.main(["--apply", "--archive", str(tmp_path / "archive"),
                                   "--at-most", "3"], db_path=db_path, give=give) == 0

    assert asked == [(db_path, tmp_path / "archive", 3)]
    assert capsys.readouterr().out.splitlines() == ["2: given audio", "1: could not be given audio"]


def test_on_this_computer_the_audio_is_asked_of_comfyui_and_worked_on_outside_the_library(tmp_path):
    places = give_videos_audio.places_on_this_computer(tmp_path / "archive")
    asked = give_videos_audio.asked_of_comfyui(places)

    assert places == giving_videos_audio.Places(
        output=config.OUTPUT_PLACES, temp=config.COMFYUI_TEMP_DIR, work=config.STATE_DIR / "audio",
        old_audio=tmp_path / "archive")
    assert isinstance(asked, giving_videos_audio.AskedOfComfyUI)


def test_the_audio_goes_on_being_made_while_fun_time_is_open(monkeypatch):
    monkeypatch.setattr(live_session_mark, "is_live", lambda: True)

    assert not give_videos_audio.machine_on_this_computer("http://comfyui").session_is_live()
