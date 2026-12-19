from __future__ import annotations

import json
from pathlib import Path

import pytest

from origenerator import audio_for_videos, gallery
from origenerator.db import Database, NewGeneration
from origenerator.generation_state import GenerationSource
from origenerator.output_places import OutputPlaces
from tests.places_support import places_in


def _output(tmp_path) -> OutputPlaces:
    return places_in(tmp_path / "out")


def _video(db, tmp_path, prompt_id, *, seconds=5.0, source=GenerationSource.GENERATED,
           workflow="wan22_i2v", favorite=False, prompt="A red kite flies.",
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
    path = gallery.output_file_path(files[0], _output(tmp_path))
    if on_disk:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"silent video")
    return path


def _owed(db, enhanced=()) -> list[str]:
    return [row["prompt_id"] for row in audio_for_videos.owed(
        [{**row, "evolver_upscale": f"{row['prompt_id']}_topaz.mp4"}
         if row["prompt_id"] in enhanced else row for row in db.list_generations()])]


def test_enhanced_videos_come_first_and_favorites_lead_each_group(tmp_path):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "from a site", source=GenerationSource.OUTSIDE, workflow="outside:example_site:i2v")
    _video(db, tmp_path, "from a site, favorite", source=GenerationSource.OUTSIDE,
           workflow="outside:example_site:i2v", favorite=True)
    _video(db, tmp_path, "made here")
    _video(db, tmp_path, "enhanced from a site", source=GenerationSource.OUTSIDE,
           workflow="outside:example_site:i2v")
    _video(db, tmp_path, "enhanced, favorite", favorite=True)

    assert _owed(db, enhanced={"enhanced from a site", "enhanced, favorite"}) == [
        "enhanced, favorite", "enhanced from a site", "from a site, favorite", "made here",
        "from a site"]


@pytest.mark.parametrize("left_out", [
    {"seconds": 2.9}, {"seconds": 15.1}, {"source": GenerationSource.NON_AI},
    {"source": GenerationSource.STARTING_FRAME}, {"workflow": "sdxl_t2i", "kept_as": ".png"},
    {"workflow": "wan22_flf2v_loop"}, {"prompt": ""}, {"prompt": "  "},
])
def test_audio_is_owed_only_to_a_video_with_a_prompt_that_a_model_made_three_to_fifteen_seconds_long(
        tmp_path, left_out):
    db = Database(tmp_path / "t.db")
    _video(db, tmp_path, "owed")
    _video(db, tmp_path, "left out", **left_out)

    assert _owed(db) == ["owed"]


@pytest.mark.parametrize(("recorded", "owed"), [
    ("made", []), ("failed", []), ("failed once", ["a video"])])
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
    _video(db, tmp_path, "failed once", favorite=True)
    db.fill_in("audio", {"failed once": "failed once"})

    assert _owed(db, enhanced={"failed once"}) == ["never tried", "failed once"]
