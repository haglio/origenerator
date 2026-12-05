from __future__ import annotations

import json

from origenerator import audio_for_videos
from origenerator.db import Database, NewGeneration
from tools import count_videos_owed_audio


def _video(db, prompt_id, *, seconds=5.0, audio=None, sent=False):
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name="wan22_i2v", workflow_version="v",
        positive_prompt="A red kite flies.", params_json="{}", workflow_json="{}"))
    db.update_generation(prompt_id, status="completed", output_files=json.dumps(
        [{"filename": f"{prompt_id}_00001_.mp4", "subfolder": "", "type": "output"}]))
    db.fill_in("video_seconds", {prompt_id: seconds})
    if audio is not None:
        db.fill_in(audio_for_videos.COLUMN, {prompt_id: audio})
    if sent:
        db.mark_evolver_exported(prompt_id)


def test_the_count_says_how_many_videos_are_owed_audio_and_changes_nothing(tmp_path, capsys):
    db_path = tmp_path / "t.db"
    db = Database(db_path)
    _video(db, "sent", sent=True)
    _video(db, "kept here")
    _video(db, "tried once", audio=audio_for_videos.FAILED_ONCE)
    _video(db, "given audio", audio=audio_for_videos.MADE)
    _video(db, "came with audio", audio=audio_for_videos.ITS_OWN)
    _video(db, "tried twice", audio=audio_for_videos.FAILED)
    _video(db, "too long", seconds=30.0)
    _video(db, "too short", seconds=2.0)
    before = db_path.read_bytes()

    assert count_videos_owed_audio.main([], db_path=db_path) == 0

    assert capsys.readouterr().out.splitlines() == [
        "3 video(s) are owed audio, 1 of them made here and sent to Kino",
        "1 video(s) have audio this app made, 1 had audio of their own and 1 could not be given any",
        "2 video(s) are shorter than 3 s or longer than 15 s and are given none",
    ]
    assert db_path.read_bytes() == before
