from __future__ import annotations

from origenerator.media import ItemType
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.minimax_h3_i2v import frames_on_the_models_steps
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


def test_a_flick_ends_on_the_image_it_starts_on():
    _payload, (segment,) = _segments()
    assert segment["last_frame"] == segment["first_frame"]


def test_a_flick_longer_than_one_segment_closes_only_in_its_last_segment():
    _payload, segments = _segments(frame_count=frames_on_the_models_steps(30 * 24))
    assert len(segments) > 1
    assert all("last_frame" not in segment for segment in segments[:-1]), (
        "an earlier segment ending on the start image would close the loop early and have to leave it again")
    assert segments[-1]["last_frame"] == segments[0]["first_frame"]


def test_the_plain_minimax_form_still_ends_wherever_the_model_takes_it():
    payload = WORKFLOW_REGISTRY["minimax_h3_i2v"].build_api_payload(
        {**WORKFLOW_REGISTRY["minimax_h3_i2v"].default_params(), "input_image": "start.png"})
    assert all("last_frame" not in node["inputs"] for node in payload.values()
               if node["class_type"] == "MiniMaxH3ImageToVideo")


def test_its_files_are_named_for_the_looping_form():
    assert MiniMaxH3LoopWorkflow().default_params()["filename_prefix"] == "video/minimax_h3_loop"


def test_a_flick_starts_at_the_shortest_length_minimax_h3_was_trained_on():
    duration, = (pd for pd in MiniMaxH3LoopWorkflow().param_definitions() if pd.key == "frame_count")
    assert duration.default == duration.good[0]
