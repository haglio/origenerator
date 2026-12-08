from __future__ import annotations

import pytest

from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.ltx25_i2v import LTX_FPS, Ltx25I2vWorkflow, frames_on_the_models_steps
from origenerator.workflows.model_arch import LTX
from origenerator.workflows.video_writer import VIDEO_WRITER


def _payload(**changes) -> dict:
    workflow = Ltx25I2vWorkflow()
    return workflow.build_api_payload({**workflow.default_params(), "input_image": "start.png",
                                       "positive_prompt": "a woman waves", **changes})


def _all(payload: dict, class_type: str) -> list[tuple[str, dict]]:
    return [(node_id, node) for node_id, node in payload.items()
            if node["class_type"] == class_type]


def _only(payload: dict, class_type: str) -> tuple[str, dict]:
    (found,) = _all(payload, class_type)
    return found


def _definition(key: str):
    return next(pd for pd in Ltx25I2vWorkflow().param_definitions() if pd.key == key)


def test_the_form_is_offered_among_the_video_forms():
    assert isinstance(WORKFLOW_REGISTRY["ltx25_i2v"], Ltx25I2vWorkflow)
    assert Ltx25I2vWorkflow().display_name == "I2V LTX-2.5"


@pytest.mark.parametrize(("asked", "made"), [(1, 1), (2, 9), (120, 121), (121, 121), (122, 129)])
def test_a_length_is_rounded_up_onto_the_eight_frame_steps_the_model_makes(asked, made):
    assert frames_on_the_models_steps(asked) == made


def test_the_model_and_every_lora_row_offer_only_what_was_made_for_ltx(installed_models):
    families = (LTX, "wan", "krea2")
    for family in families:
        installed_models.add("diffusion_models", f"fam_{family}.safetensors", arch=family)
        installed_models.add("loras", f"fam_{family}.safetensors", arch=family, lora=True)
    planted = {f"fam_{family}.safetensors" for family in families}
    workflow = Ltx25I2vWorkflow()

    offered = {pd.key: planted.intersection(pd.options) for pd in workflow.param_definitions()
               if pd.key in (*workflow.model_keys, *workflow.lora_keys)}

    assert offered == {key: {"fam_ltx.safetensors"}
                       for key in (*workflow.model_keys, *workflow.lora_keys)}


def test_a_picked_lora_steers_the_model_both_passes_sample_with():
    payload = _payload(lora="a_lora.safetensors", lora_strength=0.8)
    lora_id, lora = _only(payload, "LoraLoaderModelOnly")
    unet_id, _ = _only(payload, "UNETLoader")
    _, guide = _only(payload, "LTXVDualCFGGuider")

    assert (lora["inputs"]["lora_name"], lora["inputs"]["strength_model"]) == ("a_lora.safetensors", 0.8)
    assert lora["inputs"]["model"] == [unet_id, 0]
    assert guide["inputs"]["model"] == [lora_id, 0]


def test_the_start_image_is_sized_to_a_multiple_of_64_and_holds_the_first_frame_of_both_passes():
    payload = _payload()
    load_id, load = _only(payload, "LoadImage")
    scale_id, scale = _only(payload, "ImageScaleToTotalPixels")
    start_id, start = _only(payload, "LTXVPreprocess")

    assert load["inputs"]["image"] == "start.png"
    assert (scale["inputs"]["image"], scale["inputs"]["resolution_steps"]) == ([load_id, 0], 64)
    assert start["inputs"]["image"] == [scale_id, 0]
    assert [node["inputs"]["image"] for _, node in _all(payload, "LTXVImgToVideoInplace")] == [
        [start_id, 0], [start_id, 0]]


def test_the_small_pass_runs_at_half_the_videos_size_and_the_full_size_pass_starts_from_it_doubled():
    payload = _payload()
    half_id, half = _only(payload, "ImageScaleBy")
    small_id, small = _only(payload, "EmptyLTXVLatentVideo")
    size_id = small["inputs"]["width"][0]
    size = payload[size_id]
    doubled_id, _ = _only(payload, "LTXVLatentUpsampler")
    held = {node["inputs"]["latent"][0]: node["inputs"]["strength"]
            for _, node in _all(payload, "LTXVImgToVideoInplace")}

    assert half["inputs"]["scale_by"] == 0.5
    assert (size["class_type"], size["inputs"]["image"]) == ("GetImageSize", [half_id, 0])
    assert (small["inputs"]["width"], small["inputs"]["height"]) == ([size_id, 0], [size_id, 1])
    assert held == {small_id: 0.7, doubled_id: 1.0}


def test_the_seed_draws_the_small_pass_and_the_duration_is_its_length():
    payload = _payload(noise_seed=7, frame_count=49)
    _, small = _only(payload, "EmptyLTXVLatentVideo")
    _, silence = _only(payload, "LTXVEmptyLatentAudio")
    seeds = {node["inputs"]["noise_seed"] for _, node in _all(payload, "RandomNoise")}

    assert small["inputs"]["length"] == silence["inputs"]["frames_number"] == 49
    assert 7 in seeds


def test_the_duration_has_no_usual_range_since_none_is_known_for_this_model():
    assert _definition("frame_count").good is None


def test_a_video_longer_than_one_segment_carries_on_from_the_last_frame_of_the_segment_before():
    payload = _payload(frame_count=241)
    lengths = [node["inputs"]["length"] for _, node in _all(payload, "EmptyLTXVLatentVideo")]
    starts = [node["inputs"]["image"] for _, node in _all(payload, "LTXVPreprocess")]
    seeds = sorted(node["inputs"]["noise_seed"] for node_id, node in _all(payload, "RandomNoise")
                   if node_id.endswith("noise") and not node_id.endswith("full_noise"))

    assert lengths == [121, 121]
    assert starts[1] == ["s1_last", 0]
    assert seeds == [0, 1]


def test_with_audio_off_the_file_has_no_sound():
    payload = _payload()

    assert not _all(payload, "LTXVAudioVAEDecode")
    assert "audio" not in _only(payload, VIDEO_WRITER)[1]["inputs"]


def test_with_audio_on_the_sound_the_model_made_with_the_video_is_saved_with_it():
    payload = _payload(enable_audio=True)
    sound_id, sound = _only(payload, "LTXVAudioVAEDecode")
    apart = dict(_all(payload, "LTXVSeparateAVLatent"))

    assert sound["inputs"]["samples"][1] == 1
    assert sound["inputs"]["samples"][0] in apart
    assert _only(payload, VIDEO_WRITER)[1]["inputs"]["audio"] == [sound_id, 0]


def test_the_sound_of_a_video_made_in_segments_is_joined_in_their_order():
    payload = _payload(enable_audio=True, frame_count=241)
    join_id, join = _only(payload, "AudioConcat")

    assert (join["inputs"]["audio1"], join["inputs"]["audio2"]) == (["sound", 0], ["s1_sound", 0])
    assert _only(payload, VIDEO_WRITER)[1]["inputs"]["audio"] == [join_id, 0]


def test_a_faster_frame_rate_fills_in_frames_between_the_models_own():
    plain = _payload()
    smoothed = _payload(frame_rate=2 * LTX_FPS)

    assert not _all(plain, "RIFE VFI")
    assert _only(smoothed, "RIFE VFI")[1]["inputs"]["multiplier"] == 2
    assert _only(smoothed, VIDEO_WRITER)[1]["inputs"]["frame_rate"] == 2 * LTX_FPS
