from __future__ import annotations

import pytest
from PIL import Image

import origenerator.workflows.derived_size as ds
from origenerator.gallery.enhance import enhance_params_for
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.model_files import NO_LORA

ADD_PERSON = WORKFLOW_REGISTRY["krea2_add_person"]


def _payload(**params) -> dict:
    return ADD_PERSON.build_api_payload(dict(
        ADD_PERSON.default_params(), input_image="a_bench.png",
        positive_prompt="a man in a green raincoat on the bench", seed=7, **params))


def _only(payload: dict, class_type: str) -> tuple[str, dict]:
    [(node_id, node)] = [(node_id, node) for node_id, node in payload.items()
                         if node["class_type"] == class_type]
    return node_id, node["inputs"]


def _sampler(payload: dict) -> dict:
    return payload["8"]["inputs"]


def test_the_prompt_describes_the_person_and_the_model_is_told_to_add_them():
    payload = _payload()

    encoded = payload[_sampler(payload)["positive"][0]]

    assert encoded["class_type"] == "Krea2EditGroundedEncode"
    assert encoded["inputs"]["prompt"] == (
        "Add this person to the image and keep everything else in it the same: "
        "a man in a green raincoat on the bench")


def test_the_image_is_what_the_model_edits_and_what_its_prompt_is_read_beside():
    payload = _payload()
    load_id, loaded = _only(payload, "LoadImage")
    scale_id, scaled = _only(payload, "ImageScaleToTotalPixels")
    _patch_id, patched = _only(payload, "Krea2EditModelPatch")

    assert loaded["image"] == "a_bench.png"
    assert scaled["image"] == [load_id, 0]
    assert patched["source_image"] == [scale_id, 0]
    assert payload[_sampler(payload)["positive"][0]]["inputs"]["image"] == [scale_id, 0]


def test_the_result_is_sampled_afresh_at_the_images_own_shape():
    payload = _payload()
    size_id, _ = _only(payload, "GetImageSize")
    latent_id, latent = _only(payload, "EmptySD3LatentImage")
    _patch_id, patched = _only(payload, "Krea2EditModelPatch")

    assert (latent["width"], latent["height"]) == ([size_id, 0], [size_id, 1])
    assert _sampler(payload)["latent_image"] == patched["target_latent"] == [latent_id, 0]


def test_the_edit_lora_goes_on_the_model_after_the_loras_picked_on_the_form():
    payload = _payload(lora="a_look.safetensors", lora_strength=0.7)
    patch_id, patched = _only(payload, "Krea2EditModelPatch")
    edit = payload[patched["model"][0]]
    look = payload[edit["inputs"]["model"][0]]

    assert _sampler(payload)["model"] == [patch_id, 0]
    assert edit["inputs"]["lora_name"] == ADD_PERSON.default_params()["edit_lora"]
    assert (look["inputs"]["lora_name"], look["inputs"]["strength_model"]) == ("a_look.safetensors", 0.7)


def test_what_to_avoid_is_read_beside_the_image_too():
    payload = _payload(negative_prompt="blurry")
    avoided = payload[_sampler(payload)["negative"][0]]

    assert avoided["class_type"] == "Krea2EditGroundedEncode"
    assert avoided["inputs"]["prompt"] == "blurry"
    assert avoided["inputs"]["image"] == payload[_sampler(payload)["positive"][0]]["inputs"]["image"]


def test_an_enhance_redraws_with_the_model_as_it_was_before_the_edit():
    payload = _payload(enhance=True)
    redraw = payload["enh_sampler"]["inputs"]

    assert payload[redraw["model"][0]]["class_type"] == "UNETLoader"
    assert payload[redraw["positive"][0]] == {"class_type": "CLIPTextEncode", "inputs": {
        "clip": ["2", 0], "text": "a man in a green raincoat on the bench"}}


def test_a_later_enhancement_can_match_the_model_that_added_the_person():
    row = {"workflow_name": "krea2_add_person", "status": "completed",
           "positive_prompt": "a man in a green raincoat", "negative_prompt": "",
           "output_files": '[{"filename": "made_up_00001_.png", "subfolder": "", "type": "output"}]',
           "params_json": '{"positive_prompt": "a man in a green raincoat", "unet": "made_up.safetensors"}'}

    graph = WORKFLOW_REGISTRY["image_enhance"].build_api_payload(enhance_params_for(row))

    assert graph["source_1"]["inputs"]["unet_name"] == "made_up.safetensors"


@pytest.mark.parametrize(("source", "made"), [((720, 1280), (768, 1360)), ((2560, 1440), (1360, 768))])
def test_the_size_it_says_it_will_make_is_about_a_megapixel_in_the_images_shape(
        tmp_path, monkeypatch, source, made):
    monkeypatch.setattr(ds, "COMFYUI_INPUT_DIR", tmp_path)
    Image.new("RGB", source).save(tmp_path / "a_bench.png")

    assert ADD_PERSON.derived_display_size({"input_image": "a_bench.png"}) == made
    assert _only(_payload(), "ImageScaleToTotalPixels")[1]["megapixels"] == 1.0


def test_the_edit_lora_is_offered_in_no_lora_dropdown(installed_models):
    installed_models.add("loras", "image_edit/an_edit.safetensors", arch="krea2", lora=True)
    installed_models.add("loras", "a_look.safetensors", arch="krea2", lora=True)

    for name in ("krea2_t2i", "krea2_add_person"):
        offered = {pd.key: pd.options for pd in WORKFLOW_REGISTRY[name].param_definitions()}
        assert offered["lora"] == [NO_LORA, "a_look.safetensors"], name
