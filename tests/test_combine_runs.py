from __future__ import annotations

import json
from pathlib import Path

from origenerator import animation_settings, combine_runs
from origenerator.action_settings import GENAU, VIDEO


def test_offering_every_action_reads_the_accepted_settings_once(tmp_path, monkeypatch):
    held = tmp_path / "animation_recipes.json"
    held.write_text(json.dumps({VIDEO: {}}), encoding="utf-8")
    monkeypatch.setattr(animation_settings, "SETTINGS_PATH", held)
    read = []
    read_text = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda path, *a, **k: (
        read.append(path) if path == held else None) or read_text(path, *a, **k))

    combine_runs.offered_actions([], VIDEO, (), "state one")

    assert len(read) == 1


def test_one_finished_video_stands_for_every_video_of_its_animation_in_its_lane():
    def video(prompt_id, action, workflow="wan22_i2v"):
        return {"prompt_id": prompt_id, "workflow_name": workflow, "status": "completed",
                "video_actions": json.dumps([action]), "video_checked": None,
                "output_files": json.dumps([{"filename": f"{prompt_id}.mp4"}])}
    videos = [video("a", "alpha"), video("b", "alpha"), video("c", "beta"),
              video("d", "alpha", "wan22_flf2v_loop")]

    kept = combine_runs.one_of_each_animation(videos)

    assert len(kept) == 3
    for lane in (VIDEO, GENAU):
        assert (combine_runs.offered_actions(kept, lane, (), "")
                == combine_runs.offered_actions(videos, lane, (), ""))
