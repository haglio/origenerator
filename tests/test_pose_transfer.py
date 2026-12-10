from __future__ import annotations

import json

import pytest
from PIL import Image
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox
from shared_ui.colors import TEXT_MUTED

import origenerator.workflows.derived_size as ds
from origenerator.gallery.item_numbers import ItemNumber, item_name
from origenerator.gallery.signatures import canonical_settings
from origenerator.gui import param_sections
from origenerator.gui.drop_zone import DropZone
from origenerator.gui.param_form import POSE_TRANSFER_OFF_HELP, ParamForm
from origenerator.gui.stylesheet import build_stylesheet
from origenerator.item_names import ItemNames
from origenerator.setting_advice import structure_shape_advice
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.derived_size import scale_to_total_pixels
from origenerator.workflows.pose_transfer import SWITCHED_ROWS
from tests.real_db import database_of


def _find_node(payload: dict, class_type: str) -> dict | None:
    return next((node for node in payload.values() if node["class_type"] == class_type), None)


def _node_id(payload: dict, class_type: str) -> str | None:
    return next((nid for nid, node in payload.items() if node["class_type"] == class_type), None)


def _nodes_of(payload: dict, class_type: str) -> list[dict]:
    return [node for node in payload.values() if node["class_type"] == class_type]


UNION = "xinsir_controlnet_union_sdxl_promax.safetensors"


def _sdxl_posed(**changed) -> tuple[dict, dict]:
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    params = {**wf.default_params(), "positive_prompt": "a figure in a sunlit atrium",
              "negative_prompt": "grainy", "seed": 77, "pose_transfer": True,
              "structure_image": "pose_source.png", "control_mode": "depth", "controlnet": UNION,
              "controlnet_strength": 0.65,
              "controlnet_end": 0.9, **changed}
    return params, wf.build_api_payload(params)


def test_t2i_sdxl_starts_on_depth_read_by_union_promax_at_the_low_end_of_its_ranges():
    defaults = WORKFLOW_REGISTRY["sdxl_t2i"].default_params()

    assert {key: defaults[key] for key in ("control_mode", "controlnet", "controlnet_strength",
                                           "controlnet_end")} == {
        "control_mode": "depth", "controlnet": UNION, "controlnet_strength": 0.5,
        "controlnet_end": 0.6}


def test_t2i_sdxl_with_pose_transfer_reads_depth_off_its_structure_image_and_controls_with_it():
    params, payload = _sdxl_posed()

    load_id = _node_id(payload, "LoadImage")
    assert payload[load_id]["inputs"]["image"] == "pose_source.png"
    da_loader_id = _node_id(payload, "DownloadAndLoadDepthAnythingV2Model")
    assert payload[da_loader_id]["inputs"]["model"] == params["depth_model"]
    depth_id = _node_id(payload, "DepthAnything_V2")
    assert payload[depth_id]["inputs"]["da_model"] == [da_loader_id, 0]
    union = _find_node(payload, "SetUnionControlNetType")
    assert union["inputs"]["type"] == "depth"
    cn_loader_id = _node_id(payload, "ControlNetLoader")
    assert payload[cn_loader_id]["inputs"]["control_net_name"] == params["controlnet"]
    apply_id = _node_id(payload, "ControlNetApplyAdvanced")
    apply = payload[apply_id]["inputs"]
    assert (apply["strength"], apply["start_percent"], apply["end_percent"]) == (0.65, 0.0, 0.9)
    sampler = _find_node(payload, "KSampler")["inputs"]
    assert (sampler["positive"], sampler["negative"]) == ([apply_id, 0], [apply_id, 1])


def test_t2i_sdxl_with_pose_transfer_from_pose_reads_a_dwpose_skeleton_with_sticks_for_xinsir():
    params, payload = _sdxl_posed(control_mode="pose")

    pose = _find_node(payload, "DWPreprocessor")["inputs"]
    assert (pose["bbox_detector"], pose["pose_estimator"]) == (
        params["pose_bbox_detector"], params["pose_estimator"])
    assert pose["scale_stick_for_xinsr_cn"] == "enable", (
        "xinsir's pose ControlNets were trained on thicker skeleton sticks than the OpenPose standard")
    assert _find_node(payload, "DepthAnything_V2") is None
    assert _find_node(payload, "SetUnionControlNetType")["inputs"]["type"] == "openpose"

    _, plain = _sdxl_posed(control_mode="pose", controlnet="OpenPoseXL2.safetensors")
    assert _find_node(plain, "DWPreprocessor")["inputs"]["scale_stick_for_xinsr_cn"] == "disable"
    assert _find_node(plain, "SetUnionControlNetType") is None, (
        "ComfyUI's plain single-purpose ControlNet crashes on SetUnionControlNetType's extra argument")


def test_the_structure_map_is_fitted_inside_width_and_height_never_stretched():
    _, payload = _sdxl_posed(width=1280, height=720)

    depth_id = _node_id(payload, "DepthAnything_V2")
    fitted_id = _node_id(payload, "ResizeAndPadImage")
    assert payload[fitted_id]["inputs"] == {
        "image": [depth_id, 0], "target_width": 1280, "target_height": 720,
        "padding_color": "black", "interpolation": "lanczos"}
    assert _find_node(payload, "ControlNetApplyAdvanced")["inputs"]["image"] == [fitted_id, 0]
    latent = _find_node(payload, "EmptyLatentImage")["inputs"]
    assert (latent["width"], latent["height"]) == (1280, 720)
    read = _find_node(payload, "ImageScaleToTotalPixels")["inputs"]
    assert read["image"] == [_node_id(payload, "LoadImage"), 0]
    assert _find_node(payload, "DepthAnything_V2")["inputs"]["images"] == [
        _node_id(payload, "ImageScaleToTotalPixels"), 0]


def test_an_enhance_resamples_under_the_same_control():
    _, payload = _sdxl_posed(enhance=True)
    apply_id = _node_id(payload, "ControlNetApplyAdvanced")

    samplers = _nodes_of(payload, "KSampler")
    assert len(samplers) == 2
    assert all(sampler["inputs"]["positive"] == [apply_id, 0] for sampler in samplers), (
        "an enhance re-sampled off the control could drift from the structure map")
    assert payload[WORKFLOW_REGISTRY["sdxl_t2i"].base_output_node_id]["class_type"] == "SaveImage"


def test_with_pose_transfer_off_t2i_sdxl_builds_no_structure_nodes():
    _, payload = _sdxl_posed(pose_transfer=False)

    assert _find_node(payload, "ControlNetApplyAdvanced") is None
    assert _find_node(payload, "LoadImage") is None
    sampler = _find_node(payload, "KSampler")["inputs"]
    assert sampler["positive"] == ["2", 0]


def test_an_item_made_with_pose_transfer_off_keeps_the_folder_it_had_before():
    before = canonical_settings("sdxl_t2i", {"steps": 30})
    assert not set(before) & {"pose_transfer", "structure_image", "control_mode", "controlnet",
                              "controlnet_strength", "controlnet_end", "depth_model",
                              "pose_bbox_detector", "pose_estimator"}, (
        "a folder's key holds its settings, so a key added to every T2I SDXL item would part"
        " every folder from its name and its star")
    on = canonical_settings("sdxl_t2i", {"steps": 30, "pose_transfer": True,
                                         "structure_image": "a.png"})
    assert on["structure_image"] == "a.png"
    assert on["pose_transfer"] is True


def test_pose_transfer_is_a_section_of_its_own_right_after_the_models_and_loras():
    titles = [section.title for section in param_sections.SECTIONS]
    assert titles[titles.index(param_sections.WORKFLOW_TITLE) + 1] == "Pose transfer"
    for key in ("pose_transfer", "structure_image", "control_mode", "controlnet",
                "controlnet_strength", "controlnet_end"):
        assert param_sections.section_title(key) == "Pose transfer"
    switch = WORKFLOW_REGISTRY["sdxl_t2i"].param_definitions()
    first = next(pd for pd in switch if pd.key == "pose_transfer")
    assert (first.label, first.switch) == ("Enable pose transfer", True)


def _form(qtbot, name):
    form = ParamForm(WORKFLOW_REGISTRY[name].param_definitions())
    qtbot.addWidget(form)
    return form


def test_with_pose_transfer_off_its_other_rows_are_grayed_and_say_why(qtbot):
    form = _form(qtbot, "sdxl_t2i")

    for key in ("structure_image", "control_mode", "controlnet", "controlnet_strength",
                "controlnet_end"):
        assert not form._widgets[key].isEnabled()
        assert form._labels[key].property("inert") is True
        assert form._widgets[key].toolTip() == POSE_TRANSFER_OFF_HELP
    form._widgets["pose_transfer"].setChecked(True)
    assert all(form._widgets[key].isEnabled() for key in ("structure_image", "controlnet_end"))


def _drawn_text_color(widget):
    widget.ensurePolished()
    role = QPalette.ColorRole.Text if isinstance(widget, QAbstractSpinBox | QComboBox) \
        else QPalette.ColorRole.WindowText
    return widget.palette().color(QPalette.ColorGroup.Disabled, role)


@pytest.mark.parametrize("name", ["sdxl_t2i", "krea2_t2i", "wan22_t2i"])
def test_with_pose_transfer_off_its_rows_draw_their_text_in_the_muted_gray(qtbot, name):
    app = QApplication.instance()
    prior = app.styleSheet()
    app.setStyleSheet(build_stylesheet())
    try:
        form = _form(qtbot, name)
        rows = [form._widgets[key] for key in SWITCHED_ROWS if key in form._widgets]
        texts = [zone._caption if isinstance(zone, DropZone) else zone for zone in rows]

        assert {_drawn_text_color(text).name() for text in texts} == {TEXT_MUTED.name()}
    finally:
        app.setStyleSheet(prior)


def _structure_image_of(tmp_path, monkeypatch, size):
    monkeypatch.setattr(ds, "COMFYUI_INPUT_DIR", tmp_path)
    Image.new("RGB", size).save(tmp_path / "pose.png")
    return "pose.png"


def _shape_advice(params):
    return structure_shape_advice(params, WORKFLOW_REGISTRY["sdxl_t2i"].param_definitions())


def test_a_structure_image_of_another_shape_warns_and_its_click_takes_the_images_shape(
        tmp_path, monkeypatch):
    image = _structure_image_of(tmp_path, monkeypatch, (1080, 1920))
    params = {"pose_transfer": True, "structure_image": image, "width": 1280, "height": 720}

    found = _shape_advice(params)["structure_image"]

    assert found.writes == "width"
    width = found.fixed(1280)
    height = found.follow_up.fixed(720)
    assert (found.follow_up.writes, width % 64, height % 64) == ("height", 0, 0)
    assert abs(width / height - 1080 / 1920) < 0.05, "the click gives Width and Height the image's shape"
    assert 0.85 < width * height / (1280 * 720) < 1.15, "at about the same size"
    assert found.said.endswith(
        f"Click to make the image {width} × {height}, the same shape as the Structure image.")


def test_a_click_that_makes_the_structure_images_own_size_says_it_is_that_size(
        tmp_path, monkeypatch):
    image = _structure_image_of(tmp_path, monkeypatch, (768, 1344))
    params = {"pose_transfer": True, "structure_image": image, "width": 1344, "height": 768}

    found = _shape_advice(params)["structure_image"]

    assert found.said.endswith("Click to make the image 768 × 1344, the Structure image's own size.")


def test_the_warning_names_the_structure_images_size_and_the_images(tmp_path, monkeypatch):
    image = _structure_image_of(tmp_path, monkeypatch, (1024, 1024))
    params = {"pose_transfer": True, "structure_image": image, "width": 1280, "height": 720}

    found = _shape_advice(params)["structure_image"]

    assert found.said.startswith(
        "The Structure image is 1024 × 1024, taller than the image you are making, which is "
        "1280 × 720, so the pose will only fill part of it.")


def test_the_warning_says_when_the_two_sizes_have_width_and_height_switched(tmp_path, monkeypatch):
    image = _structure_image_of(tmp_path, monkeypatch, (768, 1344))
    params = {"pose_transfer": True, "structure_image": image, "width": 1344, "height": 768}

    found = _shape_advice(params)["structure_image"]

    assert found.said.startswith(
        "The Structure image is 768 × 1344 and the image you are making is 1344 × 768, the same "
        "size with its width and height switched, so the pose will only fill part of it.")


def test_a_structure_image_of_about_the_same_shape_raises_no_warning(tmp_path, monkeypatch):
    image = _structure_image_of(tmp_path, monkeypatch, (1200, 720))

    assert _shape_advice({"pose_transfer": True, "structure_image": image,
                          "width": 1280, "height": 720}) == {}
    tall = _structure_image_of(tmp_path, monkeypatch, (1080, 1920))
    assert _shape_advice({"pose_transfer": False, "structure_image": tall,
                          "width": 1280, "height": 720}) == {}, "an image that is not used warns of nothing"


def test_clicking_the_structure_images_warning_sets_width_and_height(qtbot, tmp_path, monkeypatch):
    image = _structure_image_of(tmp_path, monkeypatch, (1080, 1920))
    form = _form(qtbot, "sdxl_t2i")
    form.set_values({"pose_transfer": True, "structure_image": image, "width": 1280, "height": 720})
    advice = _shape_advice(form.get_values())
    form.set_warnings(advice)

    form.resolve_warnings(["structure_image"])

    values = form.get_values()
    assert (values["width"], values["height"]) == advice["structure_image"].fit


def test_an_item_the_retired_pose_transfer_made_reads_as_t2i_sdxl_with_pose_transfer_on(
        tmp_path, monkeypatch):
    image = _structure_image_of(tmp_path, monkeypatch, (1080, 1920))
    db = database_of([{"prompt_id": "old", "workflow_name": "sdxl_pose_transfer",
                       "workflow_version": "v004", "status": "completed",
                       "params_json": json.dumps({"input_image": image, "control_mode": "pose",
                                                  "filename_prefix": "image/sdxl_pose_transfer",
                                                  "steps": 40})}])

    row = db.get_generation("old")
    params = json.loads(row["params_json"])

    assert (row["workflow_name"], row["workflow_version"]) == ("sdxl_t2i", "v004")
    assert (params["pose_transfer"], params["structure_image"], params["control_mode"]) == (
        True, image, "pose")
    assert "input_image" not in params
    assert (params["width"], params["height"]) == scale_to_total_pixels(1080, 1920, megapixels=1.0), (
        "the old workflow drew at its structure image's shape, a megapixel big")
    assert "sdxl_pose_transfer" not in WORKFLOW_REGISTRY


def test_an_item_the_retired_pose_transfer_made_keeps_the_name_it_had(tmp_path, monkeypatch):
    image = _structure_image_of(tmp_path, monkeypatch, (1080, 1920))
    db = database_of([{"prompt_id": "old", "workflow_name": "sdxl_pose_transfer",
                       "workflow_version": "v004", "status": "completed",
                       "output_files": json.dumps([{"filename": "old.png", "subfolder": ""}]),
                       "params_json": json.dumps({"input_image": image, "steps": 40})}])
    its_old_folder = "image/sdxl_pose_transfer/0123456789ab"
    db.record_item_numbers({"old": (its_old_folder, 3)})

    names = ItemNames.from_rows(db, db.list_generations())

    assert names.of("old") == item_name(ItemNumber(its_old_folder, 3))


@pytest.mark.parametrize("name", ["sdxl_t2i", "krea2_t2i", "wan22_t2i"])
def test_an_item_made_with_pose_transfer_on_keeps_the_name_it_had(name):
    db = database_of([{"prompt_id": "posed", "workflow_name": name,
                       "workflow_version": WORKFLOW_REGISTRY[name].version, "status": "completed",
                       "output_files": json.dumps([{"filename": "posed.png", "subfolder": ""}]),
                       "params_json": json.dumps({"pose_transfer": True,
                                                  "structure_image": "pose_source.png"})}])
    the_folder_it_was_named_in = f"image/{name}/0123456789ab"
    db.record_item_numbers({"posed": (the_folder_it_was_named_in, 3)})

    names = ItemNames.from_rows(db, db.list_generations())

    assert names.of("posed") == item_name(ItemNumber(the_folder_it_was_named_in, 3)), (
        "the user asked that items made with pose transfer on keep their names (2026-12-08)")


def test_an_item_made_with_pose_transfer_on_keeps_its_name_while_it_is_in_trash():
    posed = {"prompt_id": "posed", "workflow_name": "sdxl_t2i", "workflow_version": "v004",
             "status": "completed", "source": "generated",
             "output_files": json.dumps([{"filename": "posed.png", "subfolder": ""}]),
             "params_json": json.dumps({"pose_transfer": True, "structure_image": "pose_source.png"})}
    db = database_of([])
    db.record_item_numbers({"posed": ("image/sdxl_t2i/0123456789ab", 3)})
    names = ItemNames(db)

    names.take([], [posed], {})

    assert names.of("posed") == item_name(ItemNumber("image/sdxl_t2i/0123456789ab", 3))


def _krea_posed(**changed) -> tuple[dict, dict]:
    wf = WORKFLOW_REGISTRY["krea2_t2i"]
    params = {**wf.default_params(), "positive_prompt": "a dancer on a rooftop",
              "pose_transfer": True, "structure_image": "pose_source.png",
              "controlnet_strength": 0.85, **changed}
    return params, wf.build_api_payload(params)


def test_t2i_krea_2_reads_the_pose_map_from_the_cache_its_pose_lora_was_trained_with():
    _, payload = _krea_posed()

    assert _find_node(payload, "Krea2OstrisEditModelPatch")["inputs"]["kv_cache"] is True, (
        "the pose LoRA's own workflow turns the cache on; without it the pose is ignored")


def test_t2i_krea_2_takes_the_pose_through_its_pose_lora_and_ostris_edit_nodes():
    params, payload = _krea_posed()

    patch_id = _node_id(payload, "Krea2OstrisEditModelPatch")
    assert payload[patch_id]["inputs"]["model"] == ["1", 0]
    pose_lora = next(node["inputs"] for node in _nodes_of(payload, "LoraLoaderModelOnly")
                     if node["inputs"]["lora_name"] == params["controlnet"])
    assert (pose_lora["model"], pose_lora["strength_model"]) == ([patch_id, 0], 0.85)
    skeleton_id = _node_id(payload, "DWPreprocessor")
    fitted_id = _node_id(payload, "ResizeAndPadImage")
    assert payload[fitted_id]["inputs"]["image"] == [skeleton_id, 0]
    encode_id = _node_id(payload, "TextEncodeKrea2OstrisEdit")
    assert payload[encode_id]["inputs"] == {"clip": ["2", 0], "prompt": "a dancer on a rooftop",
                                            "vae": ["3", 0], "image1": [fitted_id, 0]}
    referenced = _find_node(payload, "FluxKontextMultiReferenceLatentMethod")["inputs"]
    assert referenced == {"conditioning": [encode_id, 0],
                          "reference_latents_method": "index_timestep_zero"}
    sampler = _find_node(payload, "KSampler")["inputs"]
    assert sampler["positive"] == [_node_id(payload, "FluxKontextMultiReferenceLatentMethod"), 0]
    assert _find_node(payload, "DepthAnything_V2") is None


def test_t2i_krea_2_reads_only_a_pose_whatever_structure_from_holds():
    _, payload = _krea_posed(control_mode="depth")

    assert _find_node(payload, "DWPreprocessor") is not None
    assert _find_node(payload, "DepthAnything_V2") is None


def test_with_pose_transfer_off_t2i_krea_2_builds_no_pose_nodes():
    _, payload = _krea_posed(pose_transfer=False)

    assert _find_node(payload, "Krea2OstrisEditModelPatch") is None
    assert _find_node(payload, "TextEncodeKrea2OstrisEdit") is None
    assert _find_node(payload, "KSampler")["inputs"]["positive"] == ["5", 0]


def test_on_krea_2_the_rows_its_pose_model_has_no_use_for_are_left_off(qtbot):
    form = _form(qtbot, "krea2_t2i")
    form._widgets["pose_transfer"].setChecked(True)

    assert not {"control_mode", "controlnet_end"} & set(form._widgets)
    assert form._widgets["controlnet_strength"].isEnabled()
    krea = WORKFLOW_REGISTRY["krea2_t2i"]
    payload = krea.build_api_payload(
        {**krea.default_params(), **form.get_values(), "structure_image": "pose_source.png"})
    assert _find_node(payload, "DWPreprocessor") is not None, "it still reads a pose"


def test_the_pose_lora_is_offered_only_as_krea_2s_structure_model(installed_models):
    installed_models.add("loras", "pose_transfer/a_pose_lora.safetensors", lora=True)
    installed_models.add("loras", "a_look_lora.safetensors", lora=True)
    by_key = {pd.key: pd for pd in WORKFLOW_REGISTRY["krea2_t2i"].param_definitions()}

    assert all("a_pose_lora" not in option for option in by_key["lora"].options)
    assert [option for option in by_key["controlnet"].options if "a_pose_lora" in option]
    assert all("a_look_lora" not in option for option in by_key["controlnet"].options)


def test_redrawing_an_image_krea_2_posed_redraws_it_without_the_pose_model():
    wf = WORKFLOW_REGISTRY["krea2_t2i"]
    params, _ = _krea_posed()

    nodes, _refs = wf.redraw_refs(params, ["image", 0], "a dancer", "")

    assert not [node for node in nodes.values()
                if node["class_type"] == "Krea2OstrisEditModelPatch"
                or node["inputs"].get("lora_name") == params["controlnet"]], (
        "a redraw has no structure image to hand the pose model, which needs one")


def test_a_structure_image_is_asked_for_only_while_pose_transfer_is_on():
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    params = wf.default_params()

    assert wf.missing_inputs(params) == []
    assert wf.missing_inputs({**params, "pose_transfer": True}) == ["Structure image"]


def _wan_posed(**changed) -> tuple[dict, dict]:
    wf = WORKFLOW_REGISTRY["wan22_t2i"]
    params = {**wf.default_params(), "positive_prompt": "a skater mid-turn",
              "pose_transfer": True, "structure_image": "pose_source.png",
              "pose_unet_high": "a_high_pose_model.safetensors",
              "pose_unet_low": "a_low_pose_model.safetensors", **changed}
    return params, wf.build_api_payload(params)


def test_t2i_wan_with_pose_transfer_runs_its_pose_models_on_the_fitted_structure_map():
    params, payload = _wan_posed(control_mode="pose")

    loaded = {node["inputs"]["unet_name"] for node in _nodes_of(payload, "UNETLoader")}
    assert loaded == {params["pose_unet_high"], params["pose_unet_low"]}
    fitted_id = _node_id(payload, "ResizeAndPadImage")
    assert payload[fitted_id]["inputs"]["image"] == [_node_id(payload, "DWPreprocessor"), 0]
    control_id = _node_id(payload, "Wan22FunControlToVideo")
    control = payload[control_id]["inputs"]
    assert control["control_video"] == [fitted_id, 0]
    assert (control["width"], control["height"]) == (params["width"], params["height"])
    assert _find_node(payload, "EmptyHunyuanLatentVideo") is None
    for sampler in _nodes_of(payload, "KSamplerAdvanced"):
        assert (sampler["inputs"]["positive"], sampler["inputs"]["negative"]) == (
            [control_id, 0], [control_id, 1])


def test_with_pose_transfer_off_t2i_wan_draws_with_its_usual_models_and_no_control():
    params, payload = _wan_posed(pose_transfer=False)

    loaded = {node["inputs"]["unet_name"] for node in _nodes_of(payload, "UNETLoader")}
    assert loaded == {params["unet_high"], params["unet_low"]}
    assert _find_node(payload, "Wan22FunControlToVideo") is None


def test_an_enhance_of_a_posed_wan_image_resamples_with_the_usual_second_pass_model():
    params, payload = _wan_posed(enhance=True)

    enhancing = _find_node(payload, "UltimateSDUpscale") or next(
        node for nid, node in payload.items()
        if node["class_type"] == "KSampler")
    model_id = enhancing["inputs"]["model"][0]
    sampling = payload[model_id]["inputs"]
    assert payload[sampling["model"][0]]["inputs"]["unet_name"] == params["unet_low"]


def test_on_wan_the_rows_its_pose_models_have_no_use_for_are_left_off(qtbot):
    form = _form(qtbot, "wan22_t2i")
    form._widgets["pose_transfer"].setChecked(True)

    assert not {"controlnet_strength", "controlnet_end"} & set(form._widgets)
    for key in ("control_mode", "pose_unet_high", "pose_unet_low"):
        assert form._widgets[key].isEnabled()


def test_t2i_wan_starts_on_the_installed_pose_models_of_each_pass(installed_models):
    installed_models.add("diffusion_models", "a_pose_high_noise.safetensors", arch="wan_fun_control")
    installed_models.add("diffusion_models", "a_pose_low_noise.safetensors", arch="wan_fun_control")

    defaults = WORKFLOW_REGISTRY["wan22_t2i"].default_params()

    assert (defaults["pose_unet_high"], defaults["pose_unet_low"]) == (
        "a_pose_high_noise.safetensors", "a_pose_low_noise.safetensors")


def test_t2i_krea_2_starts_its_pose_model_at_full_strength_held_to_the_end():
    defaults = WORKFLOW_REGISTRY["krea2_t2i"].default_params()

    assert (defaults["controlnet_strength"], defaults["controlnet_end"]) == (1.0, 1.0)


@pytest.mark.parametrize("name", ["krea2_t2i", "wan22_t2i"])
def test_t2i_krea_2_and_wan_2_2_pose_transfer_start_on_the_structure_images_pose(name):
    assert WORKFLOW_REGISTRY[name].default_params()["control_mode"] == "pose"
