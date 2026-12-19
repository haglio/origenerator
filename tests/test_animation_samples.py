from __future__ import annotations

import json

import pytest

from origenerator import action_vocabulary, animation_paths, animation_samples
from origenerator.action_settings import GENAU, VIDEO

_PATHS = {
    "image_actions": {"buttons": {"state one": ["one"], "state two": ["two"]}},
    "video_actions": {
        "buttons": {"alpha": ["alpha"], "beta": ["beta"]},
        "starts_from": {
            VIDEO: {"alpha": ["state one", "state two"], "beta": ["state two"]},
            GENAU: {"alpha": ["state two"]},
        },
    },
}
_EVERY_ANIMATION_THE_TABLE_HOLDS = sum(
    len(states) for lane in _PATHS["video_actions"]["starts_from"].values()
    for states in lane.values())


def _image(prompt_id, state, filename=None):
    return {
        "prompt_id": prompt_id, "workflow_name": "sdxl_t2i", "status": "completed",
        "positive_prompt": "scene one", "params_json": "{}",
        "image_actions": json.dumps(_PATHS["image_actions"]["buttons"].get(state, [])) if state
        else None,
        "output_files": json.dumps([{"filename": filename or f"{prompt_id}.png"}]),
    }


def _video(prompt_id, *, made_from, action="alpha", workflow="wan22_i2v",
          created="2026-01-01 00:00:00", **marks):
    return {
        "prompt_id": prompt_id, "workflow_name": workflow, "status": "completed",
        "positive_prompt": f"a scene, {action}",
        "video_actions": json.dumps(_PATHS["video_actions"]["buttons"].get(action, [])),
        "params_json": json.dumps({"input_image": f"{made_from}.png [output]"}),
        "output_files": json.dumps([{"filename": f"{prompt_id}.mp4"}]),
        "created_at": created, **marks,
    }


@pytest.fixture
def samples():
    def build(rows, enhanced=()):
        return animation_samples.samples_by_path(
            [{**row, "evolver_upscale": f"{row['prompt_id']}_topaz.mp4"}
             if row["prompt_id"] in enhanced else row for row in rows], content=_PATHS)

    return build


def test_a_kept_clip_stands_as_the_example_for_its_action_and_its_images_state(samples):
    rows = [_image("pic", "state one"), _video("clip", made_from="pic", favorite=1)]

    found = samples(rows)

    assert list(found) == [(VIDEO, "alpha", "state one")]
    assert [row["prompt_id"] for row in found[(VIDEO, "alpha", "state one")]] == ["clip"]


def test_a_favorite_clip_counts_as_kept(samples):
    rows = [_image("pic", "state one"), _video("clip", made_from="pic", favorite=1)]

    assert samples(rows)


def test_an_enhanced_clip_counts_as_kept(samples):
    rows = [_image("pic", "state one"), _video("clip", made_from="pic")]

    assert samples(rows, enhanced={"clip"})


def test_a_clip_nobody_kept_is_no_example(samples):
    rows = [_image("pic", "state one"), _video("clip", made_from="pic")]

    assert samples(rows) == {}


def test_a_clip_whose_image_nobody_sorted_is_no_example_yet(samples):
    rows = [_image("pic", None), _video("clip", made_from="pic", favorite=1)]

    assert samples(rows) == {}


def test_a_flick_is_an_example_for_the_genau_lane_and_a_video_for_the_kino_lane(samples):
    rows = [
        _image("pic", "state two"),
        _video("long", made_from="pic", favorite=1),
        _video("loop", made_from="pic", favorite=1, workflow="wan22_flf2v_loop"),
    ]

    found = samples(rows)

    assert [row["prompt_id"] for row in found[(GENAU, "alpha", "state two")]] == ["loop"]
    assert [row["prompt_id"] for row in found[(VIDEO, "alpha", "state two")]] == ["long"]


def test_an_animation_the_table_rules_out_gets_no_example_however_it_was_made(samples):
    rows = [_image("pic", "state one"), _video("clip", made_from="pic", action="beta",
                                              favorite=1)]

    assert samples(rows) == {}, (
        "such a video was made before its image was sorted, or the image was sorted again since")


def test_the_newest_kept_clip_leads(samples):
    rows = [
        _image("pic", "state one"),
        _video("older", made_from="pic", favorite=1, created="2026-01-01 00:00:00"),
        _video("newest", made_from="pic", favorite=1, created="2026-02-01 00:00:00"),
    ]

    found = samples(rows)[(VIDEO, "alpha", "state one")]

    assert [row["prompt_id"] for row in found] == ["newest", "older"]



def test_the_animations_with_the_most_kept_clips_come_first(samples):
    rows = [
        _image("one", "state one"), _image("two", "state two"),
        _video("a", made_from="two", action="beta", favorite=1),
        _video("b", made_from="two", action="beta", favorite=1),
        _video("c", made_from="one", action="alpha", favorite=1),
    ]

    order = animation_samples.paths_in_order(samples(rows), content=_PATHS)

    assert order[0] == (VIDEO, "beta", "state two")
    assert order[1] == (VIDEO, "alpha", "state one")


def test_the_animations_with_nothing_behind_them_fall_to_the_end(samples):
    rows = [_image("one", "state one"), _video("c", made_from="one", favorite=1)]

    order = animation_samples.paths_in_order(samples(rows), content=_PATHS)

    assert order[0] == (VIDEO, "alpha", "state one")
    assert len(order) == _EVERY_ANIMATION_THE_TABLE_HOLDS


def test_animations_nothing_separates_keep_the_tables_own_order(samples):
    order = animation_samples.paths_in_order(samples([]), content=_PATHS)

    assert order == [
        (VIDEO, "alpha", "state one"),
        (VIDEO, "alpha", "state two"),
        (VIDEO, "beta", "state two"),
        (GENAU, "alpha", "state two"),
    ]


def test_sorting_many_videos_reads_the_content_and_builds_the_words_once(monkeypatch):
    rows = [_image("pic", "state two"),
            *(_video(f"clip {n}", made_from="pic", favorite=1) for n in range(6))]
    read, built = [], []
    for module in (animation_samples, animation_paths, action_vocabulary):
        monkeypatch.setattr(module, "load_content", lambda: read.append(1) or _PATHS,
                            raising=False)
    build = action_vocabulary.vocabulary
    monkeypatch.setattr(animation_paths, "vocabulary",
                        lambda *a, **k: built.append(1) or build(*a, **k))

    found = animation_samples.samples_by_path(rows)

    assert len(found[(VIDEO, "alpha", "state two")]) == 6
    assert len(read) <= 1
    assert len(built) <= 1
