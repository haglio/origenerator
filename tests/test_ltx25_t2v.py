from __future__ import annotations

from origenerator.importer import _workflow_from_nodes
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.ltx25_i2v import Ltx25I2vWorkflow, frames_on_the_models_steps
from origenerator.workflows.ltx25_t2v import Ltx25T2vWorkflow


def _payload(**changes) -> dict:
    workflow = Ltx25T2vWorkflow()
    return workflow.build_api_payload({**workflow.default_params(),
                                       "positive_prompt": "a woman waves", **changes})


def _all(payload: dict, class_type: str) -> list[tuple[str, dict]]:
    return [(node_id, node) for node_id, node in payload.items()
            if node["class_type"] == class_type]


def test_the_form_is_offered_among_the_video_forms():
    assert isinstance(WORKFLOW_REGISTRY["ltx25_t2v"], Ltx25T2vWorkflow)
    assert Ltx25T2vWorkflow().display_name == "T2V LTX-2.5"


def test_the_video_is_made_from_the_prompt_alone_its_small_pass_at_half_the_size_picked():
    payload = _payload(width=640, height=1152)
    assert not _all(payload, "LoadImage")
    assert not _all(payload, "LTXVImgToVideoInplace")
    (_, small), = [(i, n) for i, n in _all(payload, "EmptyLTXVLatentVideo")]
    assert (small["inputs"]["width"], small["inputs"]["height"]) == (320, 576)
    both = payload["small_both"]["inputs"]["video_latent"]
    assert both == ["small", 0]
    assert payload["full_both"]["inputs"]["video_latent"] == ["doubled", 0]


def test_a_longer_video_holds_each_later_part_to_the_last_frame_of_the_part_before():
    payload = _payload(frame_count=frames_on_the_models_steps(30 * 24))
    held = payload["s1_small_start"]
    assert held["class_type"] == "LTXVImgToVideoInplace"
    start = payload[held["inputs"]["image"][0]]
    assert payload[start["inputs"]["image"][0]]["class_type"] == "ImageFromBatch"
    assert payload["s1_small"]["inputs"]["width"] == payload["small"]["inputs"]["width"]


def test_the_form_asks_for_a_width_and_height_on_the_models_size_steps_in_place_of_a_start_image():
    keys = [pd.key for pd in Ltx25T2vWorkflow().param_definitions()]
    assert "input_image" not in keys
    assert keys[keys.index("noise_seed") + 1:keys.index("noise_seed") + 3] == ["width", "height"]
    rows = {pd.key: pd for pd in Ltx25T2vWorkflow().param_definitions()}
    assert rows["width"].step == rows["height"].step == 64
    assert Ltx25T2vWorkflow().starts_from_an_image() is False


def test_a_saved_video_of_the_form_is_read_back_as_made_by_it_and_not_by_the_image_form():
    assert _workflow_from_nodes(_payload()) == "ltx25_t2v"
    assert _workflow_from_nodes(_payload(frame_count=frames_on_the_models_steps(30 * 24))) == "ltx25_t2v"
    i2v = Ltx25I2vWorkflow()
    assert _workflow_from_nodes(i2v.build_api_payload(
        {**i2v.default_params(), "input_image": "start.png"})) == "ltx25_i2v"
