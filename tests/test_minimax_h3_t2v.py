from __future__ import annotations

from origenerator.importer import _workflow_from_nodes
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.minimax_h3_i2v import MiniMaxH3I2vWorkflow, frames_on_the_models_steps
from origenerator.workflows.minimax_h3_t2v import MiniMaxH3T2vWorkflow


def _payload(**changes) -> dict:
    workflow = MiniMaxH3T2vWorkflow()
    return workflow.build_api_payload({**workflow.default_params(),
                                       "positive_prompt": "a woman waves", **changes})


def _only(payload: dict, class_type: str) -> tuple[str, dict]:
    (found,) = [(node_id, node) for node_id, node in payload.items()
                if node["class_type"] == class_type]
    return found


def test_the_form_is_offered_among_the_video_forms():
    assert isinstance(WORKFLOW_REGISTRY["minimax_h3_t2v"], MiniMaxH3T2vWorkflow)
    assert MiniMaxH3T2vWorkflow().display_name == "T2V MiniMax H3"


def test_the_video_is_made_from_the_prompt_alone_at_the_width_and_height_picked():
    payload = _payload(width=640, height=1152)
    _, video = _only(payload, "MiniMaxH3ImageToVideo")
    assert "first_frame" not in video["inputs"]
    assert (video["inputs"]["width"], video["inputs"]["height"]) == (640, 1152)
    assert video["inputs"]["prompt"] == "a woman waves"
    assert not [node for node in payload.values() if node["class_type"] == "LoadImage"]


def test_a_longer_video_carries_on_from_the_last_frame_of_each_part():
    payload = _payload(frame_count=frames_on_the_models_steps(30 * 24))
    assert "first_frame" not in payload["h3"]["inputs"]
    second = payload["s1_h3"]["inputs"]["first_frame"]
    assert payload[second[0]]["class_type"] == "ImageFromBatch"


def test_the_form_asks_for_a_width_and_height_on_the_models_size_steps_in_place_of_a_start_image():
    keys = [pd.key for pd in MiniMaxH3T2vWorkflow().param_definitions()]
    assert "input_image" not in keys
    assert keys[keys.index("noise_seed") + 1:keys.index("noise_seed") + 3] == ["width", "height"]
    rows = {pd.key: pd for pd in MiniMaxH3T2vWorkflow().param_definitions()}
    assert rows["width"].step == rows["height"].step == 32
    assert MiniMaxH3T2vWorkflow().starts_from_an_image() is False


def test_a_saved_video_of_the_form_is_read_back_as_made_by_it_and_not_by_the_image_form():
    assert _workflow_from_nodes(_payload()) == "minimax_h3_t2v"
    i2v = MiniMaxH3I2vWorkflow()
    assert _workflow_from_nodes(i2v.build_api_payload(
        {**i2v.default_params(), "input_image": "start.png"})) == "minimax_h3_i2v"
