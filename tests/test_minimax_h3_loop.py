from __future__ import annotations

from origenerator.media import ItemType
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.minimax_h3_i2v import (
    FRAMES_PER_STEP,
    H3_FPS,
    LONGEST_IT_WAS_TRAINED_ON,
    frames_on_the_models_steps,
)
from origenerator.workflows.minimax_h3_loop import MiniMaxH3LoopWorkflow


def test_the_looping_form_is_offered_and_makes_flicks():
    workflow = WORKFLOW_REGISTRY["minimax_h3_loop"]
    assert isinstance(workflow, MiniMaxH3LoopWorkflow)
    assert workflow.item_type is ItemType.FLICK
    assert workflow.display_name == "I2V MiniMax H3 (Looping)"


def _segments(**changes) -> tuple[dict, list[dict]]:
    workflow = MiniMaxH3LoopWorkflow()
    payload = workflow.build_api_payload({**workflow.default_params(), "input_image": "start.png",
                                          "positive_prompt": "a woman waves", **changes})
    return payload, [node["inputs"] for node in payload.values()
                     if node["class_type"] == "MiniMaxH3ImageToVideo"]


def test_a_flick_moves_away_from_its_start_image_and_then_back_to_it():
    payload, (out, back) = _segments()
    assert "last_frame" not in out, (
        "a segment that starts and ends on one image comes out as that image held still")
    where_out_stopped = payload[back["first_frame"][0]]
    assert where_out_stopped["class_type"] == "ImageFromBatch"
    assert where_out_stopped["inputs"]["batch_index"] == out["length"] - 1
    assert back["last_frame"] == out["first_frame"]


def test_every_length_up_to_the_models_longest_is_two_halves_it_can_make():
    duration = _duration()
    for frames in range(duration.min_val, 2 * LONGEST_IT_WAS_TRAINED_ON, duration.step):
        out, back = MiniMaxH3LoopWorkflow.segment_lengths(frames)
        assert out + back - 1 == frames
        assert 22 <= back <= out <= back + FRAMES_PER_STEP
        assert out <= LONGEST_IT_WAS_TRAINED_ON
        assert {out, back} <= {frames_on_the_models_steps(out), frames_on_the_models_steps(back)}


def test_a_flick_asked_for_shorter_than_two_halves_still_has_both():
    assert MiniMaxH3LoopWorkflow.segment_lengths(22) == [22, 22]


def test_a_flick_longer_than_two_segments_comes_back_only_in_its_last():
    _payload, segments = _segments(frame_count=_duration().max_val)
    assert len(segments) > 2
    assert all("last_frame" not in segment for segment in segments[:-1]), (
        "an earlier segment ending on the start image would close the loop early and have to leave it again")
    assert segments[-1]["last_frame"] == segments[0]["first_frame"]
    assert segments[-1]["length"] == LONGEST_IT_WAS_TRAINED_ON


def test_the_form_offers_no_duration_shorter_than_two_halves():
    duration = _duration()
    assert duration.options == [5, 10, 15, 30, 60]
    assert min(duration.options) * H3_FPS >= duration.min_val


def test_the_plain_minimax_form_still_ends_wherever_the_model_takes_it():
    payload = WORKFLOW_REGISTRY["minimax_h3_i2v"].build_api_payload(
        {**WORKFLOW_REGISTRY["minimax_h3_i2v"].default_params(), "input_image": "start.png"})
    assert all("last_frame" not in node["inputs"] for node in payload.values()
               if node["class_type"] == "MiniMaxH3ImageToVideo")


def test_its_files_are_named_for_the_looping_form():
    assert MiniMaxH3LoopWorkflow().default_params()["filename_prefix"] == "video/minimax_h3_loop"


def _duration():
    duration, = (pd for pd in MiniMaxH3LoopWorkflow().param_definitions() if pd.key == "frame_count")
    return duration


def test_a_flick_starts_about_as_long_as_one_from_the_looping_wan_form():
    wan = WORKFLOW_REGISTRY["wan22_flf2v_loop"].default_params()
    wan_frames_here = wan["frame_count"] / wan["frame_rate"] * H3_FPS
    assert abs(_duration().default - wan_frames_here) < FRAMES_PER_STEP


def test_a_flick_shows_no_warning_mark_for_being_shorter_than_minimax_h3_was_trained_on():
    assert _duration().good is None
