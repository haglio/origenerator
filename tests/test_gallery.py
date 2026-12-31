from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from app_support import library_layout

from origenerator import display_names, output_files
from origenerator.gallery import (
    ALL_KEY,
    CustomCollection,
    LoraGroup,
    MediaGroup,
    ModelGroup,
    SettingsGroup,
    SourceImageGroup,
    WorkflowGroup,
    all_group,
    animated_preview_if_made,
    build_gallery_tree,
    build_image_config_index,
    child_groups,
    config_folder_name,
    counted,
    enhance_params_for,
    enhanced_copy_of_row,
    enhanced_generations,
    favorite_folders,
    favorite_generations,
    find_source_image_id,
    folder_id,
    folder_key_at_level,
    folder_level,
    generate_tab_title,
    group_level,
    is_enhanceable_row,
    is_enhanced_row,
    job_kind_label,
    legacy_preframe_settings_folder_key,
    legacy_preversion_settings_folder_key,
    legacy_settings_folder_key,
    lora_label,
    lora_signature,
    make_animated_preview,
    media_type_of_row,
    model_label,
    model_signature,
    named_folders,
    output_disk_files,
    output_file_reference,
    recent_generations,
    recently_worked_folders,
    resolve_preview,
    row_output_files,
    rows_awaiting_enhancement,
    rows_under,
    settings_folder_key,
    settings_signature,
    signatures,
    source_image_id_for,
    start_frame_index,
    unreviewed_experiments,
    videos_from_source_image,
)
from origenerator.gallery import output as gallery_output
from origenerator.gallery import signatures as signatures_module
from origenerator.gallery import source_image as source_image_module
from origenerator.gallery.geometries import LANDSCAPE, PORTRAIT
from origenerator.gallery.labels import workflow_label
from origenerator.gallery.signatures import canonical_settings
from origenerator.gallery.tree import folder_chain
from origenerator.generation_config import prepared_params
from origenerator.media import MediaType
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.model_files import NO_LORA
from origenerator.workflows.non_ai import non_ai_workflow
from origenerator.workflows.outside import VideoKind, outside_workflow
from tests.library_items import item_place
from tests.places_support import places_in


def _workflows(tree, kind=None):
    return [workflow for folder in tree if kind in (None, folder.key)
            for workflow in child_groups(folder)]


def test_the_all_group_gathers_images_and_videos_and_walks_to_every_row():
    leaf = SettingsGroup("s", "S", [{"prompt_id": "g1"}])
    images = MediaGroup("image", "Images", [WorkflowGroup(
        "w", "wf", "WF", [ModelGroup("m", "M", [LoraGroup("l", "L", [leaf])])])])
    group = all_group([images])

    assert group.key == ALL_KEY
    assert group.label == "All"
    assert child_groups(group) == [images]
    assert rows_under(group) == [{"prompt_id": "g1"}]
    assert folder_level(group) is None


def test_the_tree_files_each_kind_under_a_folder_of_its_own_images_first():
    video, still = _i2v("v1", "styleA"), _img("i1", "a cat", 50, 1)

    images, videos = build_gallery_tree([video, still])

    assert (images.key, images.label, group_level(images)) == ("image", "Images", "media")
    assert (videos.key, videos.label, group_level(videos)) == ("video", "Videos", "media")
    assert [workflow.key for workflow in child_groups(images)] == ["image/sdxl_t2i"]
    assert [workflow.key for workflow in child_groups(videos)] == ["video/wan22_i2v"]


def test_folder_level_names_the_folder_levels_and_nothing_else():
    assert folder_level(WorkflowGroup("k", "wf", "WF", [])) == "workflow"
    assert folder_level(ModelGroup("k", "M", [])) == "model"
    assert folder_level(LoraGroup("k", "L", [])) == "lora"
    assert folder_level(SourceImageGroup("k", "I", [])) == "source_image"
    assert folder_level(SettingsGroup("k", "S", [])) is None, (
        "a settings folder is where the items themselves are, so it has no level to name")


def test_generate_tab_title_leads_with_model_then_prompt():
    title = generate_tab_title("sdxl_t2i", {"positive_prompt": "a cat in a hat", "seed": 5})
    assert title == "T2I SDXL \u203a a cat in a hat", (
        "the model leads, so tabs of one pipeline sit together")


def test_generate_tab_title_is_just_the_model_without_a_prompt():
    assert generate_tab_title("sdxl_t2i", {"seed": 5}) == "T2I SDXL"


def test_generate_tab_title_handles_unknown_workflow():
    assert generate_tab_title("nope", {}) == "nope"


def test_job_kind_separates_a_video_from_an_image():
    assert job_kind_label("sdxl_t2i") == "Image"
    assert job_kind_label("wan22_i2v") == "Video", \
        "a job's kind is what it costs: an image takes seconds, a video minutes"


def test_a_job_s_kind_is_the_type_of_item_its_workflow_makes():
    assert [job_kind_label(name) for name in ("sdxl_t2i", "wan22_i2v", "wan22_flf2v_loop")] == [
        "Image", "Video", "Flick"]


def test_an_enhancement_is_its_own_kind_of_job():
    assert job_kind_label("image_enhance") == "Enhance"


def test_an_unregistered_workflow_claims_no_kind():
    assert job_kind_label("nope") == "", "a guessed kind would misstate how long the job takes"
    assert job_kind_label(None) == ""


def _row(**kw):
    base = {
        "prompt_id": "p",
        "workflow_name": "sdxl_t2i",
        "params_json": "{}",
        "output_files": None,
    }
    base.update(kw)
    return base


@pytest.mark.parametrize(("workflows", "said"), [
    (["sdxl_t2i"], "1 image"),
    (["sdxl_t2i", "sdxl_t2i"], "2 images"),
    (["wan22_i2v"], "1 video"),
    (["wan22_i2v", "wan22_i2v", "wan22_i2v"], "3 videos"),
    (["sdxl_t2i", "wan22_i2v"], "2 items"),
    ([], "0 items"),
])
def test_a_count_of_items_names_them_images_or_videos_when_they_are_all_one_kind(workflows, said):
    assert counted([_row(workflow_name=name) for name in workflows]) == said


def test_make_animated_preview_generates_a_cached_webp_for_a_video(tmp_path, monkeypatch):
    video = tmp_path / "wan22_i2v_v1.mp4"
    video.write_bytes(b"fake video")
    row = _row(prompt_id="v1", workflow_name="wan22_i2v",
               output_files=json.dumps([{"filename": "wan22_i2v_v1.mp4"}]))
    calls = []

    def fake_generate(source, thumb_dir, *, name, again):
        calls.append((source, thumb_dir, name))
        return thumb_dir / f"{name}_anim.webp"

    monkeypatch.setattr(gallery_output, "generate_animated_thumbnail", fake_generate)

    result = make_animated_preview(row, places_in(tmp_path), tmp_path / "thumbs")

    assert result == str(tmp_path / "thumbs" / "v1_anim.webp")
    assert calls == [(video, tmp_path / "thumbs", "v1")]


def test_make_animated_preview_is_none_for_an_image(tmp_path, monkeypatch):
    image = tmp_path / "sdxl_t2i_i1.png"
    image.write_bytes(b"fake image")
    row = _row(prompt_id="i1", output_files=json.dumps([{"filename": "sdxl_t2i_i1.png"}]))
    generate = MagicMock()
    monkeypatch.setattr(gallery_output, "generate_animated_thumbnail", generate)

    assert make_animated_preview(row, places_in(tmp_path), tmp_path / "thumbs") is None
    generate.assert_not_called()


def test_make_animated_preview_is_none_when_the_video_yields_no_frames(tmp_path, monkeypatch):
    video = tmp_path / "wan22_i2v_v1.mp4"
    video.write_bytes(b"fake video")
    row = _row(prompt_id="v1", workflow_name="wan22_i2v",
               output_files=json.dumps([{"filename": "wan22_i2v_v1.mp4"}]))
    monkeypatch.setattr(gallery_output, "generate_animated_thumbnail",
                        lambda *a, **k: None)

    assert make_animated_preview(row, places_in(tmp_path), tmp_path / "thumbs") is None


def test_a_made_moving_preview_is_found_without_decoding_anything(tmp_path, monkeypatch):
    video = tmp_path / "wan22_i2v_v1.mp4"
    video.write_bytes(b"fake video")
    row = _row(prompt_id="v1", workflow_name="wan22_i2v",
               output_files=json.dumps([{"filename": "wan22_i2v_v1.mp4"}]))
    monkeypatch.setattr(gallery_output, "generate_animated_thumbnail", MagicMock())
    places = places_in(tmp_path)

    assert animated_preview_if_made(row, places, tmp_path / "thumbs") is None
    (tmp_path / "thumbs").mkdir()
    (tmp_path / "thumbs" / "v1_anim.webp").write_bytes(b"made before")
    assert animated_preview_if_made(row, places, tmp_path / "thumbs") == str(
        tmp_path / "thumbs" / "v1_anim.webp")
    gallery_output.generate_animated_thumbnail.assert_not_called()


def test_a_rows_kind_is_read_out_of_its_stored_files_once(monkeypatch):
    parsed = []
    real = gallery_output.parse_file_list
    monkeypatch.setattr(gallery_output, "parse_file_list",
                        lambda value: parsed.append(1) or real(value))
    row = {"output_files": '[{"filename": "kind_read_once_00042_.png"}]',
           "workflow_name": "sdxl_t2i"}

    assert media_type_of_row(row) == "image"
    assert media_type_of_row(dict(row)) == "image"

    assert len(parsed) == 1, "one redraw asks every row its kind several times over"


def test_media_type_of_row_uses_actual_output_file_over_workflow_type():
    mislabeled = _row(workflow_name="wan22_flf2v_loop",
                      output_files=json.dumps([{"filename": "flf2v_loop_00001_.png"}]))
    assert media_type_of_row(mislabeled) == "image", \
        "many imported images are filed under a video workflow's name, and belong in Images"

    real_video = _row(workflow_name="wan22_i2v",
                      output_files=json.dumps([{"filename": "wan22_i2v_00001_.mp4"}]))
    assert media_type_of_row(real_video) == "video"


def test_media_type_of_row_falls_back_to_registry_without_output_files():
    assert media_type_of_row(_row(workflow_name="sdxl_t2i")) == "image", \
        "a row still waiting to run has no file yet, so its workflow answers"
    assert media_type_of_row(_row(workflow_name="wan22_i2v")) == "video"


def test_a_waiting_rows_kind_follows_the_forms_this_copy_has_now(monkeypatch):
    waiting = _row(workflow_name="wan22_i2v", output_files=None)
    with monkeypatch.context() as without_the_form:
        without_the_form.delitem(WORKFLOW_REGISTRY, "wan22_i2v")
        assert media_type_of_row(dict(waiting)) == "image"

    assert media_type_of_row(dict(waiting)) == "video"


def test_media_type_of_row_falls_back_to_output_filename_for_unknown_workflow():
    img = _row(workflow_name="unknown",
               output_files=json.dumps([{"filename": "mystery_00001.png"}]))
    vid = _row(workflow_name="unknown",
               output_files=json.dumps([{"filename": "mystery_00001.mp4"}]))
    assert media_type_of_row(img) == "image"
    assert media_type_of_row(vid) == "video"


def test_a_rows_kind_is_read_off_its_file_list_once_however_often_it_is_asked(monkeypatch):
    reads = []
    real = gallery_output.parse_file_list
    monkeypatch.setattr(gallery_output, "parse_file_list",
                        lambda raw: reads.append(raw) or real(raw))
    files = json.dumps([{"filename": "asked_often_00001_.png"}])

    for _ in range(3):
        assert media_type_of_row(_row(workflow_name="sdxl_t2i", output_files=files)) == "image"

    assert reads == [files]


def test_whether_a_row_produced_a_file_is_read_once_however_often_it_is_asked(monkeypatch):
    reads = []
    real = output_files.parse_file_list
    monkeypatch.setattr(output_files, "parse_file_list",
                        lambda raw: reads.append(raw) or real(raw))
    files = json.dumps([{"filename": "produced_once_00001_.png"}])

    for _ in range(3):
        assert output_files.produced_output(_row(output_files=files))

    assert reads == [files]


def test_the_start_frame_index_reads_each_images_file_list_once_across_rebuilds(monkeypatch):
    reads = []
    real = gallery_output.parse_file_list
    monkeypatch.setattr(gallery_output, "parse_file_list",
                        lambda raw: reads.append(raw) or real(raw))
    image = _img("indexed_once", "an image indexed once", 30, 1)

    for _ in range(3):
        assert "sdxl_t2i_indexed_once.png" in build_image_config_index([dict(image)])

    assert reads.count(image["output_files"]) == 1


def test_a_rows_settings_signature_is_worked_out_once_however_often_it_is_asked(monkeypatch):
    worked_out = []
    real = signatures.canonical_settings
    monkeypatch.setattr(signatures, "canonical_settings",
                        lambda workflow_name, params: worked_out.append(workflow_name)
                        or real(workflow_name, params))
    params = json.dumps({"positive_prompt": "a lantern asked after often", "steps": 30})

    assert len({settings_signature("sdxl_t2i", params) for _ in range(3)}) == 1
    assert worked_out == ["sdxl_t2i"]


def test_a_start_frames_signature_follows_the_index_it_is_given():
    params = json.dumps({"positive_prompt": "", "input_image": "sdxl_t2i_lantern.png"})
    lantern = build_image_config_index([_img("lantern", "a lantern", 30, 1)])

    assert settings_signature("wan22_i2v", params, lantern) != \
        settings_signature("wan22_i2v", params, {})


def test_an_image_answers_as_itself_under_each_of_the_files_it_lists():
    enhanced = _row(
        prompt_id="lantern", workflow_name="sdxl_t2i",
        params_json=json.dumps({"positive_prompt": "a lantern", "steps": 30, "seed": 1}),
        output_files=json.dumps([{"filename": "Lantern_enhanced.png"}, {"filename": "lantern_first.png"}]),
    )
    no_file = _row(prompt_id="nothing-made", workflow_name="sdxl_t2i", output_files=json.dumps([]))

    index = build_image_config_index([enhanced, no_file])

    assert set(index) == {"lantern_enhanced.png", "lantern_first.png"}
    assert index["lantern_enhanced.png"] == index["lantern_first.png"], (
        "every file an image row lists points at the same entry, which is what keeps a video "
        "made from an enhanced frame with one made from the frame before it was enhanced")
    assert index["lantern_first.png"].prompt_id == "lantern"


def test_settings_signature_ignores_seeds_but_keeps_other_params():
    a = json.dumps({"steps": 50, "cfg": 7.5, "seed": 1, "noise_seed": 99})
    b = json.dumps({"cfg": 7.5, "steps": 50, "seed": 2, "noise_seed": 7})
    c = json.dumps({"steps": 40, "cfg": 7.5, "seed": 1})
    assert settings_signature(None, a) == settings_signature(None, b)
    assert settings_signature(None, a) != settings_signature(None, c)


def test_settings_signature_ignores_the_audio_seed_like_the_sampler_seeds():
    a = json.dumps({"positive_prompt": "a wave", "audio_seed": 1})
    b = json.dumps({"positive_prompt": "a wave", "audio_seed": 2})
    assert settings_signature("wan22_i2v", a, {}) == settings_signature("wan22_i2v", b, {})


@pytest.mark.parametrize(("key", "one", "other"), [
    ("audio_seed", 1, 2),
    ("enhance", False, True),
    ("enhance_scale", 2.0, 4.0),
    ("enhance_steps", 20, 40),
    ("enhance_denoise", 0.2, 0.5),
])
def test_an_import_keeps_one_folder_however_this_param_varies(key, one, other):
    def params(value):
        return json.dumps({"positive_prompt": "a lighthouse", key: value})

    assert settings_signature(None, params(one)) == settings_signature(None, params(other)), (
        "only a row with no registered workflow reads the two fixed key lists, "
        "so a key dropped from either shows here or nowhere")


def test_settings_signature_drops_input_image_for_an_unknown_workflow():
    a = json.dumps({"steps": 20, "input_image": "img_a.png", "seed": 1})
    b = json.dumps({"steps": 20, "input_image": "image/img_b.png [output]", "seed": 2})
    c = json.dumps({"steps": 30, "input_image": "img_a.png", "seed": 1})
    assert settings_signature(None, a) == settings_signature(None, b), (
        "nothing says a row of an unknown workflow animates its input image, "
        "so the image is ignored as a seed is")
    assert settings_signature(None, a) != settings_signature(None, c)


def test_settings_signature_folds_which_image_the_start_frame_is_for_i2v():
    face1 = _img("face1", "a face", 30, 1)
    face2 = _img("face2", "a face", 30, 2)
    scene = _img("scene", "a landscape", 30, 1)
    index = build_image_config_index([face1, face2, scene])

    def vid(frame):
        return json.dumps({"positive_prompt": "", "steps": 20, "input_image": frame})

    sig_face1 = settings_signature("wan22_i2v", vid("sdxl_t2i_face1.png"), index)
    sig_face2 = settings_signature("wan22_i2v", vid("sdxl_t2i_face2.png"), index)
    sig_scene = settings_signature("wan22_i2v", vid("sdxl_t2i_scene.png"), index)
    assert sig_face1 != sig_face2
    assert sig_face1 != sig_scene


def test_settings_signature_folds_the_frames_config_for_an_image_result():
    face1 = _img("face1", "a face", 30, 1)
    face2 = _img("face2", "a face", 30, 2)
    index = build_image_config_index([face1, face2])

    def enhanced(frame):
        return json.dumps({"positive_prompt": "", "input_image": frame})

    assert settings_signature("image_enhance", enhanced("sdxl_t2i_face1.png"), index) == \
        settings_signature("image_enhance", enhanced("sdxl_t2i_face2.png"), index), \
        "Images has no source-image level, so a batch of enhancements stays one folder"


def test_settings_signature_falls_back_to_the_frame_filename_when_unresolvable():
    def vid(frame):
        return json.dumps({"positive_prompt": "", "input_image": frame})

    same = settings_signature("wan22_i2v", vid("hand_picked.png"), {})
    also = settings_signature("wan22_i2v", vid("input/hand_picked.png [input]"), {})
    other = settings_signature("wan22_i2v", vid("someone_else.png"), {})
    assert same == also
    assert same != other


def test_settings_signature_tolerates_missing_or_invalid_params():
    assert settings_signature(None, None) == settings_signature(None, "{}")
    assert settings_signature(None, "not json") == settings_signature(None, "{}")


def test_settings_signature_splits_workflow_generations():
    old = json.dumps({"positive_prompt": "a lighthouse", "steps": 50})
    new = json.dumps(dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(),
                          positive_prompt="a lighthouse"))
    assert settings_signature("sdxl_t2i", old, None, workflow_version="v002") \
        != settings_signature("sdxl_t2i", new, None, workflow_version="v003"), (
        "an old version's row stores none of the newer settings, "
        "so by its settings alone it reads like a new run left at the defaults")
    assert settings_signature("sdxl_t2i", old, None, workflow_version="v002") \
        == settings_signature("sdxl_t2i", new, None, workflow_version="v002")


def test_settings_signature_gives_imports_and_live_forms_the_current_generation():
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    reroll = json.dumps(wf.default_params())
    assert settings_signature("sdxl_t2i", "{}", None, workflow_version="imported") \
        == settings_signature("sdxl_t2i", reroll, None, workflow_version=wf.version)
    assert settings_signature("sdxl_t2i", "{}", None, workflow_version="imported") \
        == settings_signature("sdxl_t2i", reroll)
    assert settings_signature("sdxl_t2i", "{}", None, workflow_version="unknown") \
        == settings_signature("sdxl_t2i", reroll), "the spelling imports stored before \"imported\""


def test_settings_signature_ignores_the_enhancement():
    def sdxl(**overrides):
        return json.dumps(dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(),
                               positive_prompt="a lighthouse", **overrides))

    plain = settings_signature("sdxl_t2i", sdxl(enhance=False), None, workflow_version="v004")
    assert settings_signature("sdxl_t2i", sdxl(enhance=True), None,
                              workflow_version="v004") == plain
    assert settings_signature("sdxl_t2i", sdxl(enhance=True, enhance_scale=4.0,
                                               enhance_steps=40, enhance_denoise=0.3,
                                               upscale_model="4x_other.pth"),
                              None, workflow_version="v004") == plain
    assert settings_signature("sdxl_t2i", sdxl(enhance=True, steps=12), None,
                              workflow_version="v004") != plain


def test_settings_signature_ignores_how_finely_a_video_was_compressed():
    wf = WORKFLOW_REGISTRY["wan22_flf2v_loop"]

    def loop(**stored):
        return json.dumps(dict(wf.default_params(), **stored))

    signatures = {settings_signature(wf.name, loop(**stored), {}, workflow_version=wf.version)
                  for stored in ({}, {"crf": 19}, {"crf": 23})}
    assert len(signatures) == 1


def test_flux_still_groups_by_its_namesake_upscale_model():
    def flux(**overrides):
        return json.dumps(dict(WORKFLOW_REGISTRY["flux_t2i_upscaled"].default_params(),
                               positive_prompt="a lighthouse", **overrides))

    assert settings_signature("flux_t2i_upscaled", flux(upscale_model="RealESRGAN_x4.pth")) \
        != settings_signature("flux_t2i_upscaled", flux(upscale_model="4x_crisp.pt"))
    assert settings_signature("flux_t2i_upscaled", flux(enhance=True)) \
        == settings_signature("flux_t2i_upscaled", flux(enhance=False))


def test_build_gallery_tree_puts_an_enhanced_render_beside_its_unenhanced_twin():
    def render(prompt_id, seed, enhance):
        return _row(
            prompt_id=prompt_id,
            params_json=json.dumps({"positive_prompt": "a cat", "steps": 30,
                                    "seed": seed, "enhance": enhance}),
            output_files=json.dumps([{"filename": f"sdxl_t2i_{prompt_id}.png"}]),
        )

    enhanced, plain = render("e1", 1, True), render("p1", 2, False)
    (lora,) = _workflows(build_gallery_tree([enhanced, plain]))[0].children[0].children
    (leaf,) = lora.children
    assert {r["prompt_id"] for r in leaf.rows} == {"e1", "p1"}


def test_is_enhanced_row_reads_the_flag_the_workflow_and_the_legacy_era():
    assert is_enhanced_row(_row(params_json=json.dumps({"enhance": True}))) is True
    assert is_enhanced_row(_row(params_json=json.dumps(
        {"enhance": False, "enhance_denoise": 0.15}))) is False
    assert is_enhanced_row(_row(
        params_json=json.dumps({"steps": 50}),
        original_files=json.dumps([{"filename": "sdxl_t2i_old.png"}]),
    )) is True
    assert is_enhanced_row(_row(workflow_name="image_enhance", params_json="{}")) is True
    assert is_enhanced_row(_row(params_json=json.dumps({"enhance_denoise": 0.3}))) is True
    assert is_enhanced_row(_row(params_json=json.dumps({"steps": 50}))) is False
    assert is_enhanced_row(_row(workflow_name="wan22_t2i",
                                params_json=json.dumps({"enhance_denoise": 0.15}))) is False


def test_a_video_is_enhanced_only_by_an_enhanced_copy_whatever_else_its_record_carries():
    video = _row(workflow_name="wan22_i2v",
                 output_files=json.dumps([{"filename": "wan22_i2v_v1.mp4"}]),
                 original_files=json.dumps([{"filename": "sdxl_t2i_old.png"}]),
                 enhance_history=json.dumps([{"filename": "wan22_i2v_v1.mp4"}]))

    assert is_enhanced_row(video) is False
    assert is_enhanced_row({**video, "evolver_upscale": "wan22_i2v_v1_topaz.mp4"}) is True


def test_a_videos_enhanced_copy_is_the_one_its_record_names():
    video = _row(workflow_name="wan22_i2v", output_files=json.dumps([{"filename": "clip.mp4"}]))

    assert enhanced_copy_of_row(video) is None
    assert enhanced_copy_of_row({**video, "evolver_upscale": "clip_topaz.mp4"}) == Path(
        "clip_topaz.mp4")


def test_a_sites_video_filed_among_the_enhanced_is_enhanced_and_offers_no_enhancing(tmp_path):
    copy = item_place(tmp_path, "enhanced", "scene one_topaz.mp4",
                      category=library_layout.EXTERNAL_SITE, subcategory="example_site")
    video = _row(workflow_name="outside video: example_site", source="outside",
                 output_files=json.dumps([{"filename": copy.name, "path": str(copy)}]))

    assert (is_enhanced_row(video), is_enhanceable_row(video)) == (True, False)


def test_rows_awaiting_enhancement_targets_only_plain_uncovered_images():
    plain = _img("plain", "a cat", 30, 1)
    inline = _row(prompt_id="inline",
                  params_json=json.dumps({"positive_prompt": "a cat", "enhance": True}),
                  output_files=json.dumps([{"filename": "sdxl_t2i_inline.png"}]))
    covered = _img("covered", "a cat", 30, 2)
    enhance_of_covered = _row(
        prompt_id="e1", workflow_name="image_enhance",
        params_json=json.dumps({"input_image": "image/sdxl_t2i_covered.png [output]"}),
        output_files=json.dumps([{"filename": "image_enhance_00001_.png"}]),
    )
    video = _row(prompt_id="vid", workflow_name="wan22_i2v",
                 output_files=json.dumps([{"filename": "wan22_i2v_v.mp4"}]))

    folder = [plain, inline, covered, video]
    awaiting = rows_awaiting_enhancement(folder, [*folder, enhance_of_covered])
    assert [r["prompt_id"] for r in awaiting] == ["plain"]


def test_enhance_params_for_builds_an_image_enhance_config():
    src = _row(
        prompt_id="s",
        params_json=json.dumps({
            "positive_prompt": "a lakeside cabin", "negative_prompt": "blurry",
            "checkpoint": "dreamscape_v3.safetensors",
        }),
        output_files=json.dumps([{"filename": "sdxl_t2i_s.png", "subfolder": "image",
                                  "type": "output"}]),
    )
    params = enhance_params_for(src)
    assert params["input_image"] == "image/sdxl_t2i_s.png [output]"
    assert params["positive_prompt"] == "a lakeside cabin"
    assert params["negative_prompt"] == "blurry"
    assert params["checkpoint"] == "dreamscape_v3.safetensors", \
        "the model that made the image keeps its enhancement in the image's own style"

    assert enhance_params_for(_row(output_files=None)) is None
    bare = _row(params_json="{}",
                output_files=json.dumps([{"filename": "wan22_t2i_b.png"}]))
    assert enhance_params_for(bare)["checkpoint"] == \
        WORKFLOW_REGISTRY["image_enhance"].default_params()["checkpoint"]
    folded = _row(
        params_json="{}",
        output_files=json.dumps([{"filename": "image_enhance_1_.png", "subfolder": "image",
                                  "type": "output"},
                                 {"filename": "sdxl_t2i_s.png", "subfolder": "image",
                                  "type": "output"}]),
        original_files=json.dumps([{"filename": "sdxl_t2i_s.png", "subfolder": "image",
                                    "type": "output"}]),
    )
    assert enhance_params_for(folded)["input_image"] == "image/sdxl_t2i_s.png [output]", \
        "an enhancement of the enhanced file would upscale an upscale"


def test_an_enhance_leaves_the_seed_at_the_workflows_default():
    src = _row(output_files=json.dumps([{"filename": "sdxl_t2i_s.png"}]))
    default_seed = WORKFLOW_REGISTRY["image_enhance"].default_params()["seed"]

    assert enhance_params_for(src)["seed"] == default_seed


def test_gallery_tree_splits_different_workflow_generations_into_folders():
    old = _row(prompt_id="old", workflow_version="v002",
               params_json=json.dumps({"positive_prompt": "a lighthouse"}),
               output_files=json.dumps([{"filename": "sdxl_t2i_old.png"}]))
    new = _row(prompt_id="new", workflow_version="v003",
               params_json=json.dumps({"positive_prompt": "a lighthouse"}),
               output_files=json.dumps([{"filename": "sdxl_t2i_new.png"}]))
    (workflow,) = _workflows(build_gallery_tree([old, new]))
    (model,) = workflow.children
    (lora,) = model.children
    assert len(lora.children) == 2
    assert [{r["prompt_id"] for r in leaf.rows} for leaf in lora.children] \
        == [{"old"}, {"new"}]


def test_a_video_reroll_on_the_same_frame_stays_in_its_folder():
    wf = WORKFLOW_REGISTRY["wan22_i2v"]
    frame = _img("fa", "a face", 30, 1)
    index = build_image_config_index([frame])

    model_and_loras = {key: wf.default_params()[key]
                       for key in ("unet_high", "unet_low", "lora_high", "lora_low")}
    sparse = _row(
        workflow_name="wan22_i2v",
        params_json=json.dumps({"positive_prompt": "a wave", "input_image": "sdxl_t2i_fa.png",
                                **model_and_loras}),
        output_files=json.dumps([{"filename": "wan22_i2v_a.mp4"}]),
    )
    reroll_params = prepared_params(sparse, wf)
    reroll = _row(
        workflow_name="wan22_i2v",
        params_json=json.dumps(reroll_params),
        output_files=json.dumps([{"filename": "wan22_i2v_b.mp4"}]),
    )
    assert settings_folder_key(reroll, index) == settings_folder_key(sparse, index)


def test_a_video_reroll_on_a_fresh_frame_opens_that_frames_own_folder():
    frame_a = _img("fa", "a face", 30, 1)
    frame_b = _img("fb", "a face", 30, 2)
    index = build_image_config_index([frame_a, frame_b])

    def video(frame, name):
        return _row(
            workflow_name="wan22_i2v",
            params_json=json.dumps({"positive_prompt": "a wave", "input_image": frame}),
            output_files=json.dumps([{"filename": name}]),
        )

    assert settings_folder_key(video("sdxl_t2i_fb.png", "b.mp4"), index) != \
        settings_folder_key(video("sdxl_t2i_fa.png", "a.mp4"), index)


def test_i2v_import_with_derived_size_shares_a_folder_with_a_generation():
    generated_params = dict(WORKFLOW_REGISTRY["wan22_i2v"].default_params())
    generated_params["positive_prompt"] = "a wave"
    imported_params = {**generated_params, "width": 720, "height": 544, "add_noise": "enable"}
    generated = _row(
        workflow_name="wan22_i2v",
        params_json=json.dumps(generated_params),
        output_files=json.dumps([{"filename": "wan22_i2v_g.mp4"}]),
    )
    imported = _row(
        workflow_name="wan22_i2v",
        params_json=json.dumps(imported_params),
        output_files=json.dumps([{"filename": "wan22_i2v_i.mp4"}]),
    )
    assert settings_folder_key(imported) == settings_folder_key(generated), (
        "the graph works the size out from the input image, so a generation never stores it "
        "and an imported graph does")


def _settings_folders(groups):
    for group in groups:
        if isinstance(group, SettingsGroup):
            yield group
        yield from _settings_folders(child_groups(group))


@pytest.mark.parametrize("row", [
    _row(prompt_id="i1", workflow_name="sdxl_t2i",
         params_json=json.dumps(dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(),
                                     positive_prompt="a lighthouse")),
         output_files=json.dumps([{"filename": "sdxl_t2i_i1.png"}])),
    _row(prompt_id="v1", workflow_name="wan22_i2v",
         params_json=json.dumps(dict(WORKFLOW_REGISTRY["wan22_i2v"].default_params(),
                                     positive_prompt="a wave")),
         output_files=json.dumps([{"filename": "wan22_i2v_v1.mp4"}])),
], ids=["image", "video"])
def test_a_generate_tab_on_a_folders_settings_wears_the_code_its_folder_wears(row):
    (folder,) = _settings_folders(build_gallery_tree([row]))
    signature = settings_signature(row["workflow_name"], row["params_json"])

    assert config_folder_name(row["workflow_name"], signature) == folder.label, (
        "a folder's generic name is the same code in the TOC and on a Generate tab holding "
        "its settings")


def test_a_run_that_recorded_no_model_never_shares_a_folder_key_with_the_default_models_run():
    named = dict(WORKFLOW_REGISTRY["wan22_t2i"].default_params(), positive_prompt="a lighthouse")
    rows = [
        _row(prompt_id="named", workflow_name="wan22_t2i", params_json=json.dumps(named),
             output_files=json.dumps([{"filename": "wan22_t2i_named.png"}])),
        _row(prompt_id="unrecorded", workflow_name="wan22_t2i",
             params_json=json.dumps({"positive_prompt": "a lighthouse"}),
             output_files=json.dumps([{"filename": "wan22_t2i_unrecorded.png"}])),
    ]

    folders = list(_settings_folders(build_gallery_tree(rows, {})))

    assert len({folder.key for folder in folders}) == len(folders) == 2


def test_a_rows_model_and_lora_are_read_once_however_often_they_are_asked(monkeypatch):
    reads = []
    real = signatures.parse_params
    monkeypatch.setattr(signatures, "parse_params",
                        lambda params_json: reads.append(params_json) or real(params_json))
    params = json.dumps({"checkpoint": "asked_often.safetensors", "steps": 31})

    for _ in range(3):
        model_signature("sdxl_t2i", params)
        lora_signature("sdxl_t2i", params)

    assert reads == [params, params]


def test_model_signature_groups_by_model_params_only():
    a = json.dumps({"checkpoint": "reapony_v80.safetensors", "steps": 50, "seed": 1})
    b = json.dumps({"checkpoint": "reapony_v80.safetensors", "steps": 40, "seed": 2})
    c = json.dumps({"checkpoint": "dreamshaper.safetensors", "steps": 50})
    assert model_signature("sdxl_t2i", a) == model_signature("sdxl_t2i", b)
    assert model_signature("sdxl_t2i", a) != model_signature("sdxl_t2i", c)


def test_model_signature_spans_every_model_key():
    base = {"unet_high": "h1.safetensors", "unet_low": "l1.safetensors"}
    same = model_signature("wan22_i2v", json.dumps(base))
    diff_low = model_signature("wan22_i2v", json.dumps({**base, "unet_low": "l2.safetensors"}))
    assert same != diff_low


def test_lora_signature_groups_by_lora_params_only():
    base = {"lora_high": "styleA_high.safetensors", "lora_low": "styleA_low.safetensors"}
    a = json.dumps({**base, "steps": 20, "seed": 1})
    b = json.dumps({**base, "steps": 30, "seed": 2})
    c = json.dumps({**base, "lora_low": "styleB_low.safetensors"})
    assert lora_signature("wan22_i2v", a) == lora_signature("wan22_i2v", b)
    assert lora_signature("wan22_i2v", a) != lora_signature("wan22_i2v", c)


def test_lora_signature_is_empty_for_a_workflow_without_lora_keys():
    a = json.dumps({"lora_high": "x.safetensors", "steps": 20})
    b = json.dumps({"steps": 30})
    assert lora_signature("sdxl_t2i", a) == lora_signature("sdxl_t2i", b)


def test_model_label_strips_directory_and_extension():
    assert model_label("sdxl_t2i", {"checkpoint": "reapony_v80.safetensors"}) == "reapony_v80"


def test_model_label_joins_multiple_model_keys():
    label = model_label("wan22_i2v", {
        "unet_high": "split_files\\diffusion_models\\wan_high_14B.safetensors",
        "unet_low": "split_files\\diffusion_models\\wan_low_14B.safetensors",
    })
    assert label == "wan_high_14B / wan_low_14B"


def test_model_label_falls_back_when_model_is_unknown():
    assert model_label("sdxl_t2i", {}) == "(other/unknown model)"
    assert model_label("nope", {"checkpoint": "x.safetensors"}) == "(other/unknown model)"


def test_lora_label_joins_cleaned_lora_filenames():
    label = lora_label("wan22_i2v", {
        "lora_high": "loras\\styleA-high-k3nk.safetensors",
        "lora_low": "styleA-low-k3nk.safetensors",
    })
    assert label == "styleA-high-k3nk / styleA-low-k3nk"


def test_lora_label_falls_back_when_no_lora_recorded():
    assert lora_label("wan22_i2v", {}) == "(no LoRA)"


def test_lora_label_treats_the_none_sentinel_as_no_lora():
    assert lora_label("wan22_i2v", {"lora_high": NO_LORA, "lora_low": NO_LORA}) == "(no LoRA)"
    label = lora_label("wan22_i2v", {"lora_high": "styleA-high.safetensors", "lora_low": NO_LORA})
    assert label == "styleA-high"


def test_a_model_folder_and_a_lora_folder_are_named_by_their_files_titles(titled_models):
    titled_models({"example_high": "Example Video (High)", "example_low": "Example Video (Low)",
                   "example_style": "Example Style v1"})
    params = {"unet_high": r"split_files\example_high.safetensors",
              "unet_low": "example_low.safetensors",
              "lora_high": "example_style.safetensors", "lora_low": NO_LORA}

    assert model_label("wan22_i2v", params) == "Example Video"
    assert lora_label("wan22_i2v", params) == "Example Style v1"


def test_a_folder_of_two_passes_on_different_models_names_both_in_pass_order(titled_models):
    titled_models({"example_high": "Example Video (High)", "other_low": "Other Video (Low)"})
    params = {"unet_high": "example_high.safetensors", "unet_low": "other_low.safetensors"}

    assert model_label("wan22_i2v", params) == "Example Video / Other Video"


def test_lora_signature_merges_the_none_sentinel_with_no_lora():
    generated = json.dumps({"lora_high": NO_LORA, "lora_low": NO_LORA, "steps": 20})
    imported = json.dumps({"steps": 30})
    assert lora_signature("wan22_i2v", generated) == lora_signature("wan22_i2v", imported)
    real = json.dumps({"lora_high": "styleA_high.safetensors", "lora_low": "styleA_low.safetensors"})
    assert lora_signature("wan22_i2v", generated) != lora_signature("wan22_i2v", real)


def test_find_source_image_matches_i2v_input_to_an_image_row_by_basename():
    image = _row(
        prompt_id="img-1",
        workflow_name="sdxl_t2i",
        output_files=json.dumps([{"filename": "sdxl_t2i_00007_.png",
                                  "subfolder": "image"}]),
    )
    other_image = _row(
        prompt_id="img-2",
        workflow_name="sdxl_t2i",
        output_files=json.dumps([{"filename": "sdxl_t2i_00099_.png"}]),
    )
    video = _row(
        prompt_id="vid-1",
        workflow_name="wan22_i2v",
        params_json=json.dumps({"input_image": "sdxl_t2i_00007_.png"}),
    )
    assert find_source_image_id(video, [image, other_image]) == "img-1"


def test_source_image_id_for_resolves_a_bare_input_value():
    image = _row(prompt_id="img-1", workflow_name="sdxl_t2i",
                 output_files=json.dumps([{"filename": "sdxl_t2i_00007_.png",
                                           "subfolder": "image"}]))
    assert source_image_id_for("image/sdxl_t2i_00007_.png [output]", [image]) == "img-1"
    assert source_image_id_for("", [image]) is None
    assert source_image_id_for("elsewhere.png", [image]) is None


def test_find_source_image_matches_through_an_output_annotation():
    image = _row(
        prompt_id="img-1",
        workflow_name="sdxl_t2i",
        output_files=json.dumps([{"filename": "sdxl_t2i_00007_.png",
                                  "subfolder": "image"}]),
    )
    video = _row(
        prompt_id="vid-1",
        workflow_name="wan22_i2v",
        params_json=json.dumps(
            {"input_image": "image/sdxl_t2i_00007_.png [output]"}
        ),
    )
    assert find_source_image_id(video, [image]) == "img-1"


def test_output_file_reference_annotates_the_first_output_for_loadimage():
    files = [{"filename": "sdxl_t2i_00007_.png", "subfolder": "image",
              "type": "output"}]
    assert output_file_reference(files) == "image/sdxl_t2i_00007_.png [output]"


def test_output_file_reference_without_subfolder_defaults_to_output():
    assert output_file_reference([{"filename": "img.png"}]) == "img.png [output]"


def test_output_file_reference_is_none_when_no_usable_file():
    assert output_file_reference([]) is None
    assert output_file_reference([{"subfolder": "image"}]) is None


@pytest.mark.parametrize("keys_of", [signatures_module._workflow_instance_keys,
                                     signatures_module._workflow_enhance_keys],
                         ids=["seed keys", "enhance keys"])
def test_a_workflows_keys_are_read_off_it_once(monkeypatch, keys_of):
    asked = []

    class Workflow:
        def seed_keys(self):
            asked.append("keys")
            return ["seed"]

        def enhance_keys(self):
            asked.append("keys")
            return ["enhance"]

    monkeypatch.setattr(signatures_module, "workflow_named", lambda name: Workflow())
    keys_of.cache_clear()
    try:
        keys_of("a workflow")
        keys_of("a workflow")
    finally:
        keys_of.cache_clear()

    assert asked == ["keys"], (
        "cached because seed_keys walks param_definitions, which scans the model directories")


def test_a_seed_a_workflow_declares_splits_no_folders(monkeypatch):
    class Workflow:
        loras_keyed_only_when_named = keyed_only_when_on = ()

        def seed_keys(self):
            return ["variation_seed"]

        def enhance_keys(self):
            return []

        def default_params(self):
            return {"steps": 30, "variation_seed": 0}

        def kept_apart_by(self, _params):
            return {}

        def as_filed(self, params):
            return params

    monkeypatch.setattr(signatures_module, "workflow_named", lambda name: Workflow())
    signatures_module._workflow_instance_keys.cache_clear()
    signatures_module._workflow_enhance_keys.cache_clear()
    try:
        first, second = (canonical_settings("a workflow", {"steps": 30, "variation_seed": seed})
                         for seed in (1, 2))
    finally:
        signatures_module._workflow_instance_keys.cache_clear()
        signatures_module._workflow_enhance_keys.cache_clear()

    assert first == second, (
        "a known workflow's seeds are read off its own declarations, so a workflow growing a "
        "seed cannot start splitting folders by it")


def test_the_images_are_gone_through_once_however_many_videos_ask_for_their_start():
    gone_through = []

    class CountedImages(list):
        def __iter__(self):
            gone_through.append("once")
            return super().__iter__()

    image = _row(prompt_id="img", workflow_name="sdxl_t2i",
                 output_files=json.dumps([{"filename": "start.png"}]))
    videos = [_row(prompt_id=f"v{n}", workflow_name="wan22_i2v",
                   params_json=json.dumps({"input_image": f"start{'' if n else '_other'}.png"}))
              for n in range(3)]

    start_image = source_image_module.start_images_among(CountedImages([image]))

    assert [(start_image(video) or {}).get("prompt_id") for video in videos] == [None, "img", "img"]
    assert gone_through == ["once"]


def test_the_same_images_are_gone_through_once_however_many_items_shown_ask_for_a_start():
    gone_through = []

    class CountedImages(list):
        def __iter__(self):
            gone_through.append("once")
            return super().__iter__()

    images = CountedImages([_row(prompt_id="img", workflow_name="sdxl_t2i",
                                 output_files=json.dumps([{"filename": "start.png"}]))])
    video = _row(prompt_id="v", workflow_name="wan22_i2v",
                 params_json=json.dumps({"input_image": "start.png"}))

    starts = [source_image_module.start_images_among(images)(video)["prompt_id"]
              for _shown in range(3)]

    assert (starts, gone_through) == (["img"] * 3, ["once"]), (
        "going through every image of the library again for each item shown held the window "
        "a fiftieth of a second a click")


def test_another_reading_of_the_images_is_gone_through_afresh():
    video = _row(prompt_id="v", workflow_name="wan22_i2v",
                 params_json=json.dumps({"input_image": "start.png"}))
    earlier = [_row(prompt_id="old", workflow_name="sdxl_t2i",
                    output_files=json.dumps([{"filename": "start.png"}]))]
    later = [_row(prompt_id="new", workflow_name="sdxl_t2i",
                  output_files=json.dumps([{"filename": "start.png"}]))]

    source_image_module.start_images_among(earlier)(video)

    assert source_image_module.start_images_among(later)(video)["prompt_id"] == "new"


def test_output_reference_round_trips_back_to_its_source_image():
    image = _row(
        prompt_id="img-1", workflow_name="sdxl_t2i",
        output_files=json.dumps([{"filename": "sdxl_t2i_00007_.png",
                                  "subfolder": "image", "type": "output"}]),
    )
    ref = output_file_reference(row_output_files(image))
    video = _row(prompt_id="vid", workflow_name="wan22_i2v",
                 params_json=json.dumps({"input_image": ref}))
    assert find_source_image_id(video, [image]) == "img-1"


def test_videos_from_source_image_lists_the_videos_that_animated_it():
    image = _row(prompt_id="img-1", workflow_name="sdxl_t2i",
                 output_files=json.dumps([{"filename": "sdxl_t2i_00007_.png",
                                           "subfolder": "image"}]))
    used = _row(prompt_id="v-used", workflow_name="wan22_i2v",
                params_json=json.dumps({"input_image": "image/sdxl_t2i_00007_.png [output]"}))
    other = _row(prompt_id="v-other", workflow_name="wan22_i2v",
                 params_json=json.dumps({"input_image": "somethingelse.png"}))
    assert videos_from_source_image(image, [used, other]) == [used]
    assert videos_from_source_image(image, [other]) == []


def test_asking_again_for_the_videos_an_image_started_reads_no_videos_settings_again(
        monkeypatch):
    image = _row(prompt_id="img-1", workflow_name="sdxl_t2i",
                 output_files=json.dumps([{"filename": "sdxl_t2i_00007_.png",
                                           "subfolder": "image"}]))
    videos = [_row(prompt_id=f"v-{n}", workflow_name="wan22_i2v",
                   params_json=json.dumps({"input_image": f"image/other_{n}.png [output]"}))
              for n in range(5)]
    videos_from_source_image(image, videos)
    read = []
    real = source_image_module.input_image_of
    monkeypatch.setattr(source_image_module, "input_image_of",
                        lambda params: read.append(params) or real(params))

    videos_from_source_image(image, videos)

    assert read == [], "every click read the settings of every video in the library"


def test_asking_about_the_videos_in_the_trash_between_clicks_keeps_the_librarys_reading(
        monkeypatch):
    image = _row(prompt_id="img-1", workflow_name="sdxl_t2i",
                 output_files=json.dumps([{"filename": "sdxl_t2i_00007_.png",
                                           "subfolder": "image"}]))
    library = [_row(prompt_id=f"v-{n}", workflow_name="wan22_i2v",
                    params_json=json.dumps({"input_image": f"image/other_{n}.png [output]"}))
               for n in range(5)]
    videos_from_source_image(image, library)
    read = []
    real = source_image_module.input_image_of
    monkeypatch.setattr(source_image_module, "input_image_of",
                        lambda params: read.append(params) or real(params))

    for trash_on_each_click in ([], [], []):
        videos_from_source_image(image, library)
        videos_from_source_image(image, trash_on_each_click)

    assert read == []


def test_the_videos_an_image_started_keep_the_order_of_the_library():
    image = _row(prompt_id="img-1", workflow_name="sdxl_t2i",
                 output_files=json.dumps([{"filename": "a.png", "subfolder": "image"},
                                          {"filename": "b.png", "subfolder": "image"}]))
    from_b = _row(prompt_id="v-b", workflow_name="wan22_i2v",
                  params_json=json.dumps({"input_image": "image/b.png [output]"}))
    from_a = _row(prompt_id="v-a", workflow_name="wan22_i2v",
                  params_json=json.dumps({"input_image": "image/a.png [output]"}))

    assert videos_from_source_image(image, [from_b, from_a]) == [from_b, from_a]


def test_a_video_no_source_image_made_names_none():
    no_input = _row(prompt_id="vid", workflow_name="wan22_i2v", params_json="{}")
    assert find_source_image_id(no_input, []) is None

    unmatched = _row(prompt_id="vid", workflow_name="wan22_i2v",
                     params_json=json.dumps({"input_image": "elsewhere.png"}))
    image = _row(prompt_id="img",
                 output_files=json.dumps([{"filename": "sdxl_t2i_00007_.png"}]))
    assert find_source_image_id(unmatched, [image]) is None


def _img(prompt_id, prompt, steps, seed, **extra):
    return _row(
        prompt_id=prompt_id,
        workflow_name="sdxl_t2i",
        params_json=json.dumps({"positive_prompt": prompt, "steps": steps, "seed": seed}),
        output_files=json.dumps([{"filename": f"sdxl_t2i_{prompt_id}.png"}]),
        **extra,
    )


def _img_model(prompt_id, prompt, checkpoint, steps, seed):
    return _row(
        prompt_id=prompt_id,
        workflow_name="sdxl_t2i",
        params_json=json.dumps({
            "positive_prompt": prompt, "checkpoint": checkpoint,
            "steps": steps, "seed": seed,
        }),
        output_files=json.dumps([{"filename": f"sdxl_t2i_{prompt_id}.png"}]),
    )


def _i2v(prompt_id, lora, prompt="dance", steps=20, seed=1):
    return _row(
        prompt_id=prompt_id,
        workflow_name="wan22_i2v",
        params_json=json.dumps({
            "positive_prompt": prompt,
            "unet_high": "wan_high.safetensors",
            "unet_low": "wan_low.safetensors",
            "lora_high": f"{lora}_high.safetensors",
            "lora_low": f"{lora}_low.safetensors",
            "steps": steps, "seed": seed,
        }),
        output_files=json.dumps([{"filename": f"wan22_i2v_{prompt_id}.mp4"}]),
    )


def _i2v_frame(prompt_id, frame_file, prompt=""):
    return _row(
        prompt_id=prompt_id,
        workflow_name="wan22_i2v",
        params_json=json.dumps({
            "positive_prompt": prompt,
            "unet_high": "wan_high.safetensors",
            "unet_low": "wan_low.safetensors",
            "lora_high": "styleA_high.safetensors",
            "lora_low": "styleA_low.safetensors",
            "steps": 20, "seed": 1, "input_image": frame_file,
        }),
        output_files=json.dumps([{"filename": f"wan22_i2v_{prompt_id}.mp4"}]),
    )


def _i2v_source_folders(rows, name_of=None):
    workflow = _workflows(build_gallery_tree(rows, name_of=name_of), "video")[0]
    return workflow.children[0].children[0].children


def _i2v_leaves(rows):
    (source,) = _i2v_source_folders(rows)
    return source.children


def test_i2v_videos_split_into_a_folder_per_input_image_config():
    face = _img("face", "a face", 30, 1)
    scene = _img("scene", "a landscape", 30, 1)
    sources = _i2v_source_folders([
        _i2v_frame("vface", "sdxl_t2i_face.png"),
        _i2v_frame("vscene", "sdxl_t2i_scene.png"),
        face, scene,
    ])
    assert len(sources) == 2
    assert {frozenset(r["prompt_id"] for r in rows_under(s)) for s in sources} == {
        frozenset({"vface"}), frozenset({"vscene"}),
    }


def test_every_video_in_a_source_folder_animates_the_one_image():
    face1 = _img("face1", "a face", 30, 1)
    face2 = _img("face2", "a face", 30, 2)
    sources = _i2v_source_folders([
        _i2v_frame("v1", "sdxl_t2i_face1.png"),
        _i2v_frame("v2", "sdxl_t2i_face2.png"),
        face1, face2,
    ])
    assert len(sources) == 2
    assert [{r["prompt_id"] for leaf in g.children for r in leaf.rows} for g in sources] == \
        [{"v1"}, {"v2"}]


def test_two_source_folders_of_one_prompt_are_told_apart_by_name():
    face1 = _img("face1", "a face", 30, 1)
    face2 = _img("face2", "a face", 30, 2)
    first, second = _i2v_source_folders([
        _i2v_frame("v1", "sdxl_t2i_face1.png"),
        _i2v_frame("v2", "sdxl_t2i_face2.png"),
        face1, face2,
    ], name_of={"face1": "8E1D3C2A 000", "face2": "8E1D3C2A 001"}.get)
    assert (first.label, second.label) == ("8E1D3C2A 000", "8E1D3C2A 001")


def test_i2v_source_folder_is_named_by_the_image_it_animates():
    face = _img("face", "a smiling face", 30, 1)
    rows = [_i2v_frame("vf", "sdxl_t2i_face.png"), face]
    (source,) = _i2v_source_folders(rows, name_of={"face": "3FA9C0D2 004"}.get)
    assert source.label == "3FA9C0D2 004"


def test_i2v_source_folder_labels_a_hand_picked_frame_by_its_filename():
    (source,) = _i2v_source_folders([_i2v_frame("vf", "input/hand_picked.png [input]")])
    assert source.label == "hand_picked.png"


def test_videos_made_without_a_start_frame_share_a_folder_named_in_the_forms_words():
    (source,) = _i2v_source_folders([_i2v("v1", "styleA")])
    assert source.label == "(no start image)"


def test_folder_key_at_level_source_image_resolves_the_frame_through_the_index():
    face = _img("face", "a face", 30, 1)
    video = _i2v_frame("vf", "sdxl_t2i_face.png")
    index = build_image_config_index([face])
    (source,) = _i2v_source_folders([video, face])
    assert source.key.startswith("video/wan22_i2v/i")
    assert folder_key_at_level(video, "source_image", index) == source.key
    assert folder_key_at_level(video, "source_image", index) != \
        folder_key_at_level(video, "source_image")


def test_settings_folder_key_matches_an_i2v_leaf_under_its_source_folder():
    face = _img("face", "a face", 30, 1)
    video = _i2v_frame("vf", "sdxl_t2i_face.png")
    index = build_image_config_index([face])
    (leaf,) = _i2v_leaves([video, face])
    assert settings_folder_key(video, index) == leaf.key, \
        "a Generate tab and a re-roll find the folder their run in flight will join by this key"


def test_an_i2v_workflow_still_gets_no_source_image_level_under_images():
    still = _row(
        prompt_id="still",
        workflow_name="wan22_flf2v_loop",
        params_json=json.dumps(
            {"positive_prompt": "a cat", "input_image": "sdxl_t2i_1_.png", "seed": 2}
        ),
        output_files=json.dumps([{"filename": "flf2v_loop_00001_.png"}]),
    )
    (images,) = build_gallery_tree([still])
    (workflow,) = images.children
    assert (images.key, workflow.key) == ("image", "image/wan22_flf2v_loop")
    (lora,) = workflow.children[0].children
    assert all(isinstance(child, SettingsGroup) for child in lora.children)


def _loop_output(prompt_id, filename):
    return _row(prompt_id=prompt_id, workflow_name="wan22_flf2v_loop",
                params_json=json.dumps({"positive_prompt": "a cat", "seed": 2}),
                output_files=json.dumps([{"filename": filename}]))


_LOOP_STILL = _loop_output("still", "flf2v_loop_00001_.png")
_LOOP_VIDEO = _loop_output("clip", "flf2v_loop_00002_.mp4")
_LOOPING = workflow_label("wan22_flf2v_loop")


def _workflow_labels(rows, meta=None):
    return {workflow.key: workflow.label
            for workflow in _workflows(build_gallery_tree(rows, meta))}


def test_a_retired_workflows_folder_keeps_the_name_it_had():
    retired = dict(_LOOP_VIDEO, prompt_id="old", workflow_name="wan21_ati_i2v")

    assert _workflow_labels([retired]) == {
        "video/wan21_ati_i2v": "I2V WAN 2.1 (Motion-Tracked)"}


def test_a_workflow_or_site_the_overlay_names_shows_the_overlays_name(monkeypatch):
    monkeypatch.setattr(display_names, "load_content", lambda: {"display_names": {
        "alpha_beta_i2v": "I2V Alpha Beta", "samplesite": "SampleSite"}})
    site = outside_workflow("samplesite", MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO)
    rows = [dict(_LOOP_VIDEO, prompt_id="paused", workflow_name="alpha_beta_i2v"),
            dict(_LOOP_VIDEO, prompt_id="outside", workflow_name=site)]

    assert _workflow_labels(rows) == {
        "video/alpha_beta_i2v": "I2V Alpha Beta", f"video/{site}": "I2V SampleSite"}


def test_items_no_workflow_is_known_for_are_under_unknown_workflow_in_parentheses():
    unrecorded = dict(_LOOP_VIDEO, prompt_id="found", workflow_name="unknown")

    assert _workflow_labels([unrecorded]) == {"video/unknown": "(other/unknown workflow)"}


def test_a_workflow_that_made_both_kinds_has_a_folder_of_each_by_the_workflows_own_name():
    assert _workflow_labels([_LOOP_STILL, _LOOP_VIDEO]) == {
        "image/wan22_flf2v_loop": _LOOPING, "video/wan22_flf2v_loop": _LOOPING}, \
        "Images holds the one and Videos the other, so neither name has to tell them apart"
    assert _workflow_labels([_LOOP_VIDEO]) == {"video/wan22_flf2v_loop": _LOOPING}


def test_copies_given_one_name_each_wear_it_as_given():
    named = {"image/wan22_flf2v_loop": {"custom_name": "Odds"},
             "video/wan22_flf2v_loop": {"custom_name": "Odds"}}

    assert _workflow_labels([_LOOP_STILL, _LOOP_VIDEO], named) == {
        "image/wan22_flf2v_loop": "Odds", "video/wan22_flf2v_loop": "Odds"}


def test_folder_key_at_level_settings_resolves_the_frame_through_the_index():
    face = _img("face", "a face", 30, 1)
    video = _i2v_frame("vf", "sdxl_t2i_face.png")
    index = build_image_config_index([face])
    assert folder_key_at_level(video, "settings", index) == settings_folder_key(video, index)
    assert folder_key_at_level(video, "settings", index) != settings_folder_key(video)


def test_legacy_preframe_settings_folder_key_drops_the_frame():
    face = _img("face", "a face", 30, 1)
    video = _i2v_frame("vf", "sdxl_t2i_face.png")
    index = build_image_config_index([face])
    assert legacy_preframe_settings_folder_key(video) != settings_folder_key(video, index)


def test_an_image_never_folded_a_frame_so_its_two_legacy_keys_agree():
    image = _img("cat", "a cat", 20, 1)
    assert legacy_preframe_settings_folder_key(image) \
        == legacy_preversion_settings_folder_key(image)
    assert legacy_preframe_settings_folder_key(image) != settings_folder_key(image), \
        "today's key folds in the workflow's version"


def test_build_gallery_tree_nests_lora_under_model_for_lora_workflows():
    rows = [
        _i2v("v1", "styleA"),
        _i2v("v2", "styleA", seed=2),
        _i2v("v3", "styleB"),
    ]
    workflow = _workflows(build_gallery_tree(rows))[0]
    (model,) = workflow.children
    loras = {lg.label: lg for lg in model.children}
    assert set(loras) == {"styleA_high / styleA_low", "styleB_high / styleB_low"}

    (a_source,) = loras["styleA_high / styleA_low"].children
    (a_settings,) = a_source.children
    assert {r["prompt_id"] for r in a_settings.rows} == {"v1", "v2"}
    assert {r["prompt_id"] for r in rows_under(loras["styleB_high / styleB_low"])} == {"v3"}


def test_settings_folder_key_matches_the_rows_tree_leaf():
    row = _img_model("i1", "a cat", "reapony_v80.safetensors", 50, 1)
    (lora,) = _workflows(build_gallery_tree([row]))[0].children[0].children
    (leaf,) = lora.children
    assert settings_folder_key(row) == leaf.key


def test_group_level_names_each_tier():
    rows = [_i2v("v1", "styleA")]
    (media,) = build_gallery_tree(rows)
    wf = media.children[0]
    model = wf.children[0]
    lora = model.children[0]
    source = lora.children[0]
    settings = source.children[0]
    assert [group_level(g) for g in (media, wf, model, lora, source, settings)] == \
        ["media", "workflow", "model", "lora", "source_image", "settings"]


def test_folder_key_at_level_recomputes_each_tiers_key_from_a_row_under_it():
    rows = [_i2v("v1", "styleA")]
    (media,) = build_gallery_tree(rows)
    wf = media.children[0]
    model = wf.children[0]
    lora = model.children[0]
    source = lora.children[0]
    settings = source.children[0]
    for g in (media, wf, model, lora, source, settings):
        assert folder_key_at_level(rows[0], group_level(g)) == g.key


def _animated(prompt_id, lora, frame_file):
    return _row(
        prompt_id=prompt_id,
        workflow_name="wan22_i2v",
        params_json=json.dumps({
            "unet_high": "wan_high.safetensors", "unet_low": "wan_low.safetensors",
            "lora_high": f"{lora}_high.safetensors", "lora_low": f"{lora}_low.safetensors",
            "steps": 20, "seed": 1, "input_image": frame_file,
        }),
        output_files=json.dumps([{"filename": f"wan22_i2v_{prompt_id}.mp4"}]),
    )


def test_two_folders_of_one_name_in_two_places_have_two_keys():
    face = _img("face", "a face", 30, 1)
    rows = [
        _img_model("i1", "a cat", "alpha.safetensors", 50, 1),
        _img_model("i2", "a cat", "beta.safetensors", 50, 1),
        face,
        _animated("va", "styleA", "sdxl_t2i_face.png"),
        _animated("vb", "styleB", "sdxl_t2i_face.png"),
    ]
    index = build_image_config_index([face])
    folders = []

    def walk(groups):
        for group in groups:
            folders.append(group)
            walk(child_groups(group))

    walk(build_gallery_tree(rows, image_index=index))

    assert len({folder.key for folder in folders}) == len(folders)
    for folder in folders:
        for row in rows_under(folder):
            assert folder_key_at_level(row, group_level(folder), index) == folder.key


def test_the_tree_files_each_row_under_one_folder_only():
    face = _img("face", "a face", 30, 1)
    rows = [face, _img_model("i1", "a cat", "alpha.safetensors", 50, 1),
            _animated("va", "styleA", "sdxl_t2i_face.png")]
    tree = build_gallery_tree(rows, image_index=build_image_config_index([face]))

    filed = [row["prompt_id"] for media in tree for row in rows_under(media)]

    assert sorted(filed) == ["face", "i1", "va"], (
        "only a custom collection can hold a row twice, so only its walk drops repeats")


def test_a_rows_folder_chain_is_the_path_the_tree_files_it_under():
    face = _img("face", "a face", 30, 1)
    rows = [face, _img_model("i1", "a cat", "alpha.safetensors", 50, 1),
            _animated("va", "styleA", "sdxl_t2i_face.png")]
    index = build_image_config_index([face])
    paths = {}

    def walk(group, above):
        path = (*above, group.key)
        for row in getattr(group, "rows", ()):
            paths[row["prompt_id"]] = path
        for child in child_groups(group):
            walk(child, path)

    walk(all_group(build_gallery_tree(rows, image_index=index)), ())

    assert {row["prompt_id"]: folder_chain(row, index) for row in rows} == paths


def test_legacy_settings_key_differs_from_the_current_normalized_key():
    row = _img("i1", "a cat", 50, 1)
    assert legacy_settings_folder_key(row) != settings_folder_key(row)
    assert legacy_settings_folder_key(row).startswith("image/sdxl_t2i/")


def test_build_gallery_tree_collapses_the_lora_level_without_lora_keys():
    rows = [_img_model("i1", "a cat", "reapony_v80.safetensors", 50, 1)]
    (model,) = _workflows(build_gallery_tree(rows))[0].children
    (lora,) = model.children
    assert isinstance(lora, LoraGroup), (
        "one empty LoRA level is drawn, so every branch of the tree nests to the same depth")
    assert lora.label == "(no LoRA)"
    assert all(isinstance(child, SettingsGroup) for child in lora.children)


def test_lora_folders_get_stable_keys_and_apply_custom_names_and_favorites():
    rows = [_i2v("v1", "styleA"), _i2v("v2", "styleB")]
    model = _workflows(build_gallery_tree(rows))[0].children[0]
    a, b = model.children
    assert a.key.startswith("video/wan22_i2v/l")
    assert a.key != b.key

    meta = {b.key: {"custom_name": "Style B", "favorite": True}}
    loras = {lora.key: lora for lora in
             _workflows(build_gallery_tree(rows, meta))[0].children[0].children}
    assert set(loras) == {a.key, b.key}
    assert loras[b.key].label == "Style B"
    assert loras[b.key].favorite is True
    assert loras[a.key].favorite is False


def test_build_gallery_tree_nests_workflow_then_model_then_settings():
    rows = [
        _img_model("i1", "a cat", "reapony_v80.safetensors", 50, 1),
        _img_model("i2", "a cat", "reapony_v80.safetensors", 50, 2),
        _img_model("i3", "a cat", "dreamshaper.safetensors", 50, 1),
    ]
    workflow = _workflows(build_gallery_tree(rows))[0]

    models = {m.label: m for m in workflow.children}
    assert set(models) == {"reapony_v80", "dreamshaper"}

    reapony = models["reapony_v80"]
    (reapony_lora,) = reapony.children
    assert len(reapony_lora.children) == 1
    assert {r["prompt_id"] for r in reapony_lora.children[0].rows} == {"i1", "i2"}
    assert {r["prompt_id"] for r in rows_under(models["dreamshaper"])} == {"i3"}


def test_model_folders_get_stable_keys_and_apply_custom_names_and_favorites():
    rows = [
        _img_model("i1", "a cat", "reapony_v80.safetensors", 50, 1),
        _img_model("i2", "a cat", "dreamshaper.safetensors", 50, 1),
    ]
    reapony, dream = _workflows(build_gallery_tree(rows))[0].children
    assert reapony.key.startswith("image/sdxl_t2i/")
    assert reapony.key != dream.key

    meta = {dream.key: {"custom_name": "Dreamy", "favorite": True}}
    models = _workflows(build_gallery_tree(rows, meta))[0].children
    assert [m.key for m in models] == [reapony.key, dream.key]
    assert models[1].label == "Dreamy"
    assert models[1].favorite is True
    assert models[0].favorite is False


def test_build_gallery_tree_excludes_failed_rows_that_produced_no_output():
    rows = [
        _img("i1", "a cat", 50, 1),
        _row(prompt_id="boom", workflow_name="wan22_i2v",
             status="error",
             params_json=json.dumps({"positive_prompt": "dance", "seed": 5}),
             output_files=None),
    ]
    tree = build_gallery_tree(rows)
    surfaced = {r["prompt_id"] for folder in tree for r in rows_under(folder)}
    assert surfaced == {"i1"}
    assert [w.key for w in _workflows(tree)] == ["image/sdxl_t2i"]


def test_build_gallery_tree_includes_in_progress_rows_so_a_new_folder_appears():
    rows = [
        _img("i1", "a cat", 50, 1),
        _row(prompt_id="run", workflow_name="wan22_i2v",
             status="running",
             params_json=json.dumps({"positive_prompt": "dance", "seed": 5}),
             output_files="[]"),
    ]
    tree = build_gallery_tree(rows)
    surfaced = {r["prompt_id"] for folder in tree for r in rows_under(folder)}
    assert surfaced == {"i1", "run"}, \
        "a Generate into a new settings folder needs that folder to go to while it runs"
    assert {w.key for w in _workflows(tree)} == {"image/sdxl_t2i", "video/wan22_i2v"}


def test_build_gallery_tree_includes_a_pending_row():
    rows = [_row(prompt_id="q", workflow_name="sdxl_t2i", status="pending",
                 params_json=json.dumps({"positive_prompt": "a cat", "seed": 1}),
                 output_files="[]")]
    tree = build_gallery_tree(rows)
    surfaced = {r["prompt_id"] for folder in tree for r in rows_under(folder)}
    assert surfaced == {"q"}


def test_build_gallery_tree_nests_experiments_like_any_other_generation():
    def _experiment(prompt_id, verdict, **kw):
        kw.setdefault("status", "completed")
        kw.setdefault("output_files", json.dumps([{"filename": f"{prompt_id}.png"}]))
        return _row(prompt_id=prompt_id, source="experiment",
                    experiment_verdict=verdict,
                    params_json=json.dumps({"positive_prompt": "x", "seed": 1}), **kw)

    rows = [
        _img("mine", "a cat", 50, 1),
        _experiment("approved", "up"),
        _experiment("unreviewed", None),
        _experiment("rejected", "down", output_files=None),
        _experiment("in_flight", None, status="running", output_files="[]"),
    ]
    tree = build_gallery_tree(rows)
    surfaced = {r["prompt_id"] for folder in tree for r in rows_under(folder)}
    assert surfaced == {"mine", "approved", "unreviewed", "in_flight"}


def test_unreviewed_experiments_lists_only_finished_unjudged_results():
    rows = [
        _row(prompt_id="mine", status="completed",
             output_files=json.dumps([{"filename": "mine.png"}])),
        _row(prompt_id="await-1", source="experiment", status="completed",
             experiment_verdict=None,
             output_files=json.dumps([{"filename": "a.png"}])),
        _row(prompt_id="judged", source="experiment", status="completed",
             experiment_verdict="up",
             output_files=json.dumps([{"filename": "b.png"}])),
        _row(prompt_id="failed", source="experiment", status="error",
             experiment_verdict=None, output_files=None),
        _row(prompt_id="in_flight", source="experiment", status="running",
             experiment_verdict=None, output_files="[]"),
    ]
    assert [r["prompt_id"] for r in unreviewed_experiments(rows)] == ["await-1"]


def test_build_gallery_tree_files_each_media_type_under_its_own_workflow_folder():
    rows = [
        _img("i1", "a cat", 50, 1),
        _img("i2", "a cat", 50, 2),
        _img("i3", "a cat", 40, 1),
        _row(prompt_id="v1", workflow_name="wan22_i2v",
             params_json=json.dumps({"positive_prompt": "dance", "seed": 5}),
             output_files=json.dumps([{"filename": "wan22_i2v_00001_.mp4"}])),
    ]

    tree = build_gallery_tree(rows)
    by_key = {w.key: w for w in _workflows(tree)}
    assert set(by_key) == {"image/sdxl_t2i", "video/wan22_i2v"}

    (model,) = by_key["image/sdxl_t2i"].children
    (lora,) = model.children
    settings = lora.children
    assert len(settings) == 2
    assert {r["prompt_id"] for r in settings[0].rows} == {"i1", "i2"}
    assert {r["prompt_id"] for r in settings[1].rows} == {"i3"}

    (video_model,) = by_key["video/wan22_i2v"].children
    (video_lora,) = video_model.children
    (video_source,) = video_lora.children
    assert len(video_source.children) == 1


def test_a_tree_of_videos_alone_keys_its_source_image_folders_the_same():
    face = _img("face", "a smiling face", 30, 1)
    video = _i2v_frame("vf", "sdxl_t2i_face.png")
    rows = [video, face]
    both = {w.key: w for w in _workflows(build_gallery_tree(rows))}["video/wan22_i2v"] \
        .children[0].children[0].children
    videos_only = _workflows(build_gallery_tree(
        [video], {}, image_index=start_frame_index(rows)))[0] \
        .children[0].children[0].children

    assert [(f.key, f.label) for f in videos_only] == [(f.key, f.label) for f in both]


def test_build_gallery_tree_assigns_stable_folder_keys():
    tree = build_gallery_tree([_img("i1", "a cat", 50, 1)])
    workflow = _workflows(tree)[0]
    assert workflow.key == "image/sdxl_t2i"
    model = workflow.children[0]
    assert model.key.startswith("image/sdxl_t2i/")
    settings = model.children[0].children[0]
    assert settings.key.startswith("image/sdxl_t2i/")

    again_model = _workflows(build_gallery_tree([_img("i9", "a cat", 50, 7)]))[0] \
        .children[0]
    assert again_model.key == model.key
    assert again_model.children[0].children[0].key == settings.key


def test_build_gallery_tree_applies_custom_names_and_favorites_in_place():
    rows = [_img("i1", "a cat", 50, 1), _img("i2", "a dog", 50, 1)]
    plain_lora = _workflows(build_gallery_tree(rows))[0] \
        .children[0].children[0]
    cat, dog = plain_lora.children

    meta = {dog.key: {"custom_name": "Doggos", "favorite": True}}
    settings = _workflows(build_gallery_tree(rows, meta))[0] \
        .children[0].children[0].children

    assert [s.key for s in settings] == [cat.key, dog.key]
    assert settings[1].label == "Doggos"
    assert settings[1].favorite is True
    assert settings[0].favorite is False


def test_a_new_generation_in_an_older_folder_leaves_the_folder_where_it_was():
    newest_first = [
        _img("cat2", "a cat", 50, 2),
        _img("dog", "a dog", 50, 1),
        _img("cat1", "a cat", 50, 1),
    ]
    lora = _workflows(build_gallery_tree(newest_first))[0].children[0].children[0]

    assert [[r["prompt_id"] for r in leaf.rows] for leaf in lora.children] \
        == [["dog"], ["cat2", "cat1"]]


def _made_with(workflow_name: str) -> dict:
    return _row(prompt_id=workflow_name, workflow_name=workflow_name,
                params_json=json.dumps({"positive_prompt": "a cat", "seed": 1}),
                output_files=json.dumps([{"filename": f"{workflow_name}.png"}]))


def test_each_kinds_workflow_folders_are_in_alphabetical_order():
    newest_first = [
        _img("i1", "a cat", 50, 1),
        _i2v("v1", "styleA"),
        _made_with("krea2_t2i"),
        _made_with("flux_t2i_upscaled"),
    ]

    assert [[w.label for w in kind.children] for kind in build_gallery_tree(newest_first)] \
        == [["T2I Flux", "T2I Krea 2", "T2I SDXL"], [workflow_label("wan22_i2v")]]


def test_a_workflow_folder_named_in_parentheses_comes_last():
    newest_first = [_img("i1", "a cat", 50, 1), _row(
        prompt_id="found", workflow_name="unknown",
        output_files=json.dumps([{"filename": "found.png"}]))]

    assert [w.label for w in build_gallery_tree(newest_first)[0].children] \
        == ["T2I SDXL", "(other/unknown workflow)"]


def test_a_workflows_model_folders_are_in_alphabetical_order_with_the_unknown_model_last():
    newest_first = [
        _img_model("z", "a cat", "zeta_model.safetensors", 50, 1),
        _row(prompt_id="none", params_json=json.dumps({"positive_prompt": "a cat"}),
             output_files=json.dumps([{"filename": "none.png"}])),
        _img_model("a", "a cat", "alpha_model.safetensors", 50, 1),
    ]

    models = _workflows(build_gallery_tree(newest_first))[0].children
    assert [m.label for m in models] == ["alpha_model", "zeta_model", "(other/unknown model)"]


def test_a_models_lora_folders_are_in_alphabetical_order_with_no_lora_last():
    newest_first = [_i2v("v1", "zeta_look"), _i2v("v2", "alpha_look"), _row(
        prompt_id="bare", workflow_name="wan22_i2v",
        params_json=json.dumps({"positive_prompt": "dance", "unet_high": "wan_high.safetensors",
                                "unet_low": "wan_low.safetensors"}),
        output_files=json.dumps([{"filename": "bare.mp4"}]))]

    loras = _workflows(build_gallery_tree(newest_first))[0].children[0].children
    assert [lora.label.split(" / ")[0] for lora in loras] \
        == ["alpha_look_high", "zeta_look_high", "(no LoRA)"]


def test_non_ai_folders_come_first_then_sites_then_workflows_each_in_alphabetical_order():
    rows = [dict(_LOOP_VIDEO, prompt_id=name, workflow_name=name) for name in (
        outside_workflow("zeta-site", MediaType.VIDEO), "wan22_i2v", non_ai_workflow("zeta folder"),
        outside_workflow("alpha-site", MediaType.VIDEO), "wan22_t2v",
        non_ai_workflow("alpha folder"))]

    videos = build_gallery_tree(rows)[0]

    assert [w.label for w in videos.children] == [
        "Alpha folder", "Zeta folder", "alpha-site", "zeta-site",
        workflow_label("wan22_i2v"), workflow_label("wan22_t2v")]


def _names_by_row(tree, folder_meta, custom_collections=()):
    names = {}
    for folder in named_folders(tree, folder_meta, custom_collections):
        for prompt_id in folder.prompt_ids:
            names.setdefault(prompt_id, []).append(folder.name)
    return names


def test_a_workflow_folder_given_a_name_is_placed_by_that_name():
    newest_first = [_made_with("flux_t2i_upscaled"), _img("i1", "a cat", 50, 1)]
    renamed = {"image/sdxl_t2i": {"custom_name": "alpha stills"}}

    images = build_gallery_tree(newest_first, renamed)[0]

    assert [w.label for w in images.children] == ["alpha stills", "T2I Flux"]


def test_a_name_given_a_folder_finds_every_row_beneath_it_at_any_depth():
    rows = [_img("i1", "a cat", 50, 1), _img("i2", "a dog", 50, 1)]
    tree = build_gallery_tree(rows)
    workflow = _workflows(tree)[0]
    cat_leaf = workflow.children[0].children[0].children[0]

    names = _names_by_row(
        tree, {workflow.key: {"custom_name": "Stills"},
               cat_leaf.key: {"custom_name": "Keepers"}})

    model = workflow.children[0]
    lora = model.children[0]
    dog_leaf = lora.children[1]
    assert names["i1"] == ["Stills", model.label, lora.label, "Keepers"]
    assert names["i2"] == ["Stills", model.label, lora.label, dog_leaf.label]


def test_a_folder_the_user_composed_names_what_it_gathers():
    rows = [_img("i1", "a cat", 50, 1), _img("i2", "a dog", 50, 1)]
    tree = build_gallery_tree(rows)
    cat_leaf = _workflows(tree)[0].children[0].children[0].children[0]

    names = _names_by_row(
        tree, {}, [CustomCollection("__custom__/1", "Beach trip", [cat_leaf])])

    assert "Beach trip" in names["i1"]
    assert "Beach trip" not in names["i2"]


def test_a_settings_folder_is_found_by_the_code_it_wears():
    rows = [_img("i1", "a cat", 50, 1)]
    tree = build_gallery_tree(rows)
    leaf = _workflows(tree)[0].children[0].children[0].children[0]

    assert leaf.label in _names_by_row(tree, {})["i1"]


def test_a_workflow_model_and_lora_folder_is_found_by_the_name_the_toc_shows():
    tree = build_gallery_tree([_i2v("v1", "styleA")])
    workflow = _workflows(tree)[0]
    model = workflow.children[0]
    lora = model.children[0]

    names = _names_by_row(tree, {})["v1"]

    assert {workflow.label, model.label, lora.label} <= set(names)
    assert tree[0].label not in names


def test_a_video_with_no_start_image_is_found_by_that_folders_name():
    rows = [_i2v("v1", "styleA")]

    assert "(no start image)" in _names_by_row(build_gallery_tree(rows), {})["v1"]


def test_favorite_folders_collects_favorite_across_every_level():
    rows = [_img("i1", "a cat", 50, 1), _img("i2", "a dog", 50, 1)]
    workflow = _workflows(build_gallery_tree(rows))[0]
    cat_leaf = workflow.children[0].children[0].children[0]

    meta = {
        workflow.key: {"custom_name": None, "favorite": True},
        cat_leaf.key: {"custom_name": None, "favorite": True},
    }
    favorite = favorite_folders(build_gallery_tree(rows, meta))
    assert [g.key for g in favorite] == [workflow.key, cat_leaf.key]


def test_favorite_folders_is_empty_when_nothing_is_favorite():
    tree = build_gallery_tree([_img("i1", "a cat", 50, 1)])
    assert favorite_folders(tree) == []


def test_recent_generations_keeps_rows_that_do_not_say_when_they_landed_in_the_order_asked():
    rows = [_img("i3", "c", 50, 3), _img("i2", "b", 50, 2), _img("i1", "a", 50, 1)]
    assert [r["prompt_id"] for r in recent_generations(rows)] == ["i3", "i2", "i1"]


def test_recent_generations_lists_a_run_by_when_it_finished_not_when_it_was_asked_for():
    slow = _img("asked_first", "a cat", 50, 1, id=1, created_at="2026-09-12 19:00:00",
                completed_at="2026-09-12T19:30:00+00:00")
    quick = _img("asked_second", "a dog", 50, 2, id=2, created_at="2026-09-12 19:10:00",
                 completed_at="2026-09-12T19:10:09+00:00")
    assert [r["prompt_id"] for r in recent_generations([quick, slow])] \
        == ["asked_first", "asked_second"]


def test_recent_generations_lists_imported_files_where_they_arrived():
    generated = _img("gen", "a cat", 50, 1)
    imported = _row(prompt_id="imp", source="imported", id=2,
                    output_files=json.dumps([{"filename": "imp.png"}]))
    assert [r["prompt_id"] for r in recent_generations([imported, generated])] == ["imp", "gen"], \
        "left off Latest, a video queued straight on ComfyUI showed in its workflow's folder alone"


def test_recent_generations_lists_a_file_found_on_disk_by_when_it_was_found_however_old_the_file():
    made = _img("gen", "a cat", 50, 1, id=1, created_at="2026-09-12 19:00:00",
                completed_at="2026-09-12T19:00:09+00:00")
    found = _row(prompt_id="imp", source="imported", id=2, created_at="2026-09-12 20:00:00",
                 completed_at="2026-09-01T08:00:00+00:00",
                 output_files=json.dumps([{"filename": "imp.png"}]))
    assert [r["prompt_id"] for r in recent_generations([found, made])] == ["imp", "gen"]


def test_recent_generations_leaves_experiments_to_their_own_collection():
    generated = _img("gen", "a cat", 50, 1)
    experiment = _row(prompt_id="exp", source="experiment", id=2,
                      output_files=json.dumps([{"filename": "exp.png"}]))
    cut = _row(prompt_id="cut", source="stroke_trim", id=3,
               output_files=json.dumps([{"filename": "cut.mp4"}]))
    assert [r["prompt_id"] for r in recent_generations([cut, experiment, generated])] == ["cut", "gen"], \
        "listed in Latest too, an experiment would read as something the user asked for"


def test_recent_generations_lists_a_cut_made_for_genau():
    cut = _row(prompt_id="cut", source="stroke_trim", id=3,
               output_files=json.dumps([{"filename": "cut.mp4"}]))
    assert recent_generations([cut]) == [cut], \
        "a cut lands in its video's settings folder, so nothing else says it was made"


def test_recent_generations_excludes_rows_that_produced_no_output():
    done = _img("done", "a cat", 50, 1)
    pending = _row(prompt_id="wip", output_files=None)
    assert [r["prompt_id"] for r in recent_generations([done, pending])] == ["done"]


def test_recent_generations_is_uncapped():
    rows = [_img(f"i{n}", "a cat", 50, n) for n in range(200)]
    assert len(recent_generations(rows)) == 200


def test_favorite_generations_collects_favorite_items_newest_first():
    rows = [_img("i3", "c", 50, 3, favorite=1), _img("i2", "b", 50, 2),
            _img("i1", "a", 50, 1, favorite=1)]
    assert [r["prompt_id"] for r in favorite_generations(rows)] == ["i3", "i1"]


def test_favorite_generations_includes_imported_files():
    imported = _row(prompt_id="imp", source="imported", favorite=1,
                    output_files=json.dumps([{"filename": "imp.png"}]))
    assert [r["prompt_id"] for r in favorite_generations([imported])] == ["imp"]


def test_favorite_generations_excludes_rows_with_no_output():
    favorite_wip = _row(prompt_id="wip", favorite=1, output_files=None)
    assert favorite_generations([favorite_wip]) == []


def _enhanced_img(prompt_id, seed):
    return _img(prompt_id, "a cat", 50, seed,
                original_files=json.dumps([{"filename": f"sdxl_t2i_{prompt_id}_base.png"}]))


def test_enhanced_generations_are_the_enhanced_images_with_a_file_in_the_order_given():
    being_made = _row(prompt_id="wip", status="running",
                      params_json=json.dumps({"enhance": True}))
    rows = [_enhanced_img("i3", 3), _img("i2", "a dog", 50, 2), being_made,
            _enhanced_img("i1", 1)]

    assert [row["prompt_id"] for row in enhanced_generations(rows, is_enhanced_row)] == ["i3", "i1"]


def _collection(*ids_and_seeds):
    return [_img(pid, "a cat", 50, n, id=n) for pid, n in ids_and_seeds]


def _enhance_run(prompt_id, source_file, row_id, *, done=None):
    return _row(prompt_id=prompt_id, workflow_name="image_enhance", id=row_id,
                params_json=json.dumps({"input_image": f"image/{source_file} [output]"}),
                output_files=json.dumps([{"filename": done}]) if done else None)


def test_recent_generations_lifts_an_image_an_enhance_is_running_on():
    running = _enhance_run("e1", "sdxl_t2i_i1.png", 4)
    rows = [running, *_collection(("i3", 3), ("i2", 2), ("i1", 1))]
    assert [r["prompt_id"] for r in recent_generations(rows)] == ["i1", "i3", "i2"]


def test_recent_generations_keeps_a_folded_enhancement_where_its_run_landed():
    i1, = _collection(("i1", 1))
    i1["enhance_history"] = json.dumps(
        [{"filename": "image_enhance_e1.png", "params": {}, "run_id": 4}])
    rows = [*_collection(("i3", 3), ("i2", 2)), i1]
    assert [r["prompt_id"] for r in recent_generations(rows)] == ["i1", "i3", "i2"]


def _finished(row, asked, finished):
    return {**row, "created_at": f"2026-09-12 {asked}", "completed_at": f"2026-09-12T{finished}+00:00"}


def test_recent_generations_places_an_enhanced_image_by_when_its_enhancement_finished():
    enhanced, slow, later = (_finished(row, asked, finished) for row, asked, finished in zip(
        _collection(("enhanced", 1), ("slow", 2), ("later", 4)),
        ("19:00:00", "19:05:00", "19:50:00"), ("19:00:09", "19:30:00", "19:50:09"), strict=True))
    enhanced["enhance_history"] = json.dumps([{
        "filename": "image_enhance_e1.png", "params": {}, "run_id": 3,
        "finished_at": "2026-09-12T19:40:00+00:00"}])
    assert [r["prompt_id"] for r in recent_generations([later, slow, enhanced])] \
        == ["later", "enhanced", "slow"], \
        "an enhancement is no item of its own, so the image itself is what moves"


def test_recent_generations_leads_with_an_image_being_enhanced_over_a_run_that_finished_before_it_was_asked():
    old, slow = (_finished(row, asked, finished) for row, asked, finished in zip(
        _collection(("old", 1), ("slow", 2)), ("08:00:00", "19:05:00"), ("08:00:09", "19:30:00"), strict=True))
    running = {**_enhance_run("e1", "sdxl_t2i_old.png", 3), "created_at": "2026-09-12 19:45:00"}
    assert [r["prompt_id"] for r in recent_generations([running, slow, old])] == ["old", "slow"]


def test_recent_generations_seats_an_enhancement_folded_before_finishes_were_recorded_under_the_next_thing_asked_for():
    old, before, after = (_finished(row, asked, finished) for row, asked, finished in zip(
        _collection(("old", 1), ("before", 2), ("after", 4)),
        ("08:00:00", "19:05:00", "19:50:00"), ("08:00:09", "19:05:09", "19:50:09"), strict=True))
    old["enhance_history"] = json.dumps(
        [{"filename": "image_enhance_e1.png", "params": {}, "run_id": 3}])
    assert [r["prompt_id"] for r in recent_generations([after, before, old])] \
        == ["after", "old", "before"]


def test_recent_generations_lets_a_newer_generation_outrank_an_enhancement():
    i1, = _collection(("i1", 1))
    i1["enhance_history"] = json.dumps(
        [{"filename": "image_enhance_e1.png", "params": {}, "run_id": 3}])
    rows = [*_collection(("i4", 4)), i1, *_collection(("i2", 2))]
    assert [r["prompt_id"] for r in recent_generations(rows)] == ["i4", "i1", "i2"]


def _video_made(prompt_id, row_id, finished, **fields):
    return _row(prompt_id=prompt_id, id=row_id, workflow_name="wan22_i2v",
                created_at=f"2026-09-12 {finished}",
                completed_at=f"2026-09-12T{finished}+00:00",
                output_files=json.dumps([{"filename": f"{prompt_id}.mp4"}]), **fields)


def test_recent_generations_leaves_a_video_evolver_upscaled_where_it_was_made():
    upscaled = _video_made("video_one", 1, "08:00:00",
                           evolver_upscaled_at="2026-09-12T20:00:00+00:00")
    newer = _video_made("video_two", 2, "19:00:00")
    assert [r["prompt_id"] for r in recent_generations([newer, upscaled])]         == ["video_two", "video_one"]


def test_recent_generations_leaves_a_video_never_upscaled_where_it_was_made():
    older = _video_made("video_one", 1, "08:00:00")
    newer = _video_made("video_two", 2, "19:00:00")
    assert [r["prompt_id"] for r in recent_generations([older, newer])] \
        == ["video_two", "video_one"]


def test_recent_generations_leaves_an_enhancement_older_than_the_record_in_place():
    i1, = _collection(("i1", 1))
    i1["enhance_history"] = json.dumps(
        [{"filename": "image_enhance_e1.png", "params": {}}])
    rows = [*_collection(("i3", 3), ("i2", 2)), i1]
    assert [r["prompt_id"] for r in recent_generations(rows)] == ["i3", "i2", "i1"], \
        "with no run recorded for its enhancement, there is no moment to move the image to"


def test_recent_generations_lifts_the_image_a_re_enhance_runs_on_its_original():
    i1, = _collection(("i1", 1))
    i1["output_files"] = json.dumps([{"filename": "image_enhance_e1.png"},
                                     {"filename": "sdxl_t2i_i1.png"}])
    i1["original_files"] = json.dumps([{"filename": "sdxl_t2i_i1.png"}])
    running = _enhance_run("e2", "sdxl_t2i_i1.png", 4)
    rows = [running, *_collection(("i3", 3), ("i2", 2)), i1]
    assert [r["prompt_id"] for r in recent_generations(rows)] == ["i1", "i3", "i2"]


def test_child_groups_and_rows_under_walk_the_tree():
    rows = [_img("i1", "a cat", 50, 1), _img("i2", "a cat", 50, 2),
            _img("i3", "a dog", 50, 1)]
    tree = build_gallery_tree(rows)

    assert [w.workflow_name for w in _workflows(tree)] == ["sdxl_t2i"]
    (model,) = child_groups(_workflows(tree)[0])
    (lora,) = child_groups(model)
    settings = child_groups(lora)
    assert len(settings) == 2
    assert child_groups(settings[0]) == []

    assert {r["prompt_id"] for r in rows_under(_workflows(tree)[0])} == {"i1", "i2", "i3"}
    assert {r["prompt_id"] for r in rows_under(settings[0])} == {"i1", "i2"}


def test_build_gallery_tree_labels_workflow_with_display_name():
    tree = build_gallery_tree([_img("i1", "a cat", 50, 1)])
    (wf,) = _workflows(tree)
    assert wf.label == "T2I SDXL"


def test_settings_folders_are_named_by_a_code_not_by_their_prompt():
    prompt = "a cat asleep on a windowsill in the late afternoon sun"
    (lora,) = _workflows(build_gallery_tree(
        [_img("i1", prompt, 50, 1)]))[0].children[0].children
    (leaf,) = lora.children

    assert leaf.label == folder_id(leaf.key)
    assert leaf.label.isalnum()
    assert leaf.label == leaf.label.upper()
    assert "cat" not in leaf.label.lower(), \
        "a prompt is a paragraph, and a folder's name is one line"


def test_a_folders_code_outlives_a_rebuild_and_no_sibling_shares_it():
    rows = [_img("i1", "a cat", 50, 1), _img("i2", "a dog", 50, 1)]
    lora = _workflows(build_gallery_tree(rows))[0].children[0].children[0]
    cat, dog = lora.children
    assert cat.label != dog.label

    grown = build_gallery_tree([_img("i3", "a bird", 50, 1), *rows])
    again = {leaf.key: leaf.label
             for leaf in _workflows(grown)[0].children[0].children[0].children}
    assert again[cat.key] == cat.label
    assert again[dog.key] == dog.label


def test_a_custom_name_replaces_the_code():
    rows = [_img("i1", "a cat", 50, 1)]
    (leaf,) = _workflows(build_gallery_tree(rows))[0].children[0].children[0].children

    named = _workflows(build_gallery_tree(
        rows, {leaf.key: {"custom_name": "Cats"}}))[0].children[0].children[0].children[0]
    assert named.label == "Cats"


def test_an_image_previews_from_its_own_full_file(tmp_path):
    out = tmp_path / "output"
    (out / "image").mkdir(parents=True)
    full = out / "image" / "sdxl_t2i_1_.png"
    full.write_bytes(b"x")
    row = _row(output_files=json.dumps([{"filename": "sdxl_t2i_1_.png",
                                         "subfolder": "image"}]))
    assert resolve_preview(row, places_in(out)) == (full, "image")


def test_a_video_previews_from_its_own_full_file(tmp_path):
    out = tmp_path / "output"
    (out / "video").mkdir(parents=True)
    full = out / "video" / "wan22_i2v_1_.mp4"
    full.write_bytes(b"x")
    row = _row(output_files=json.dumps([{"filename": "wan22_i2v_1_.mp4",
                                         "subfolder": "video"}]))
    assert resolve_preview(row, places_in(out)) == (full, "video")


def test_resolve_preview_falls_back_to_thumbnail_when_output_missing(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    thumb = tmp_path / "thumb.jpg"
    thumb.write_bytes(b"x")
    row = _row(output_files=json.dumps([{"filename": "gone_1_.mp4", "subfolder": "video"}]),
               thumbnail_path=str(thumb))
    assert resolve_preview(row, places_in(out)) == (thumb, "image")


def test_resolve_preview_follows_a_file_the_trash_has_re_pointed(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    trashed = tmp_path / "trash" / "abc" / "0_wan22_i2v_1_.mp4"
    trashed.parent.mkdir(parents=True)
    trashed.write_bytes(b"x")
    row = _row(output_files=json.dumps([{"filename": "wan22_i2v_1_.mp4",
                                         "subfolder": "video",
                                         "path": str(trashed)}]))
    assert resolve_preview(row, places_in(out)) == (trashed, "video")


def test_a_row_whose_files_are_gone_previews_nothing(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    row = _row(output_files=json.dumps([{"filename": "gone.png"}]),
               thumbnail_path=str(tmp_path / "missing.jpg"))
    assert resolve_preview(row, places_in(out)) is None


def test_resolve_preview_handles_missing_output_files(tmp_path):
    thumb = tmp_path / "thumb.jpg"
    thumb.write_bytes(b"x")
    row = _row(output_files=None, thumbnail_path=str(thumb))
    assert resolve_preview(row, places_in(tmp_path)) == (thumb, "image")


def test_a_rows_files_on_disk_include_the_one_it_points_at(tmp_path):
    out = tmp_path / "output"
    (out / "image").mkdir(parents=True)
    png = out / "image" / "sdxl_t2i_1_.png"
    png.write_bytes(b"x")
    row = _row(output_files=json.dumps([{"filename": "sdxl_t2i_1_.png",
                                         "subfolder": "image"}]))
    assert output_disk_files(row, places_in(out)) == [png]


def test_output_disk_files_includes_a_video_metadata_sidecar(tmp_path):
    out = tmp_path / "output"
    (out / "video").mkdir(parents=True)
    mp4 = out / "video" / "wan22_i2v_1_.mp4"
    mp4.write_bytes(b"v")
    sidecar = out / "video" / "wan22_i2v_1_.png"
    sidecar.write_bytes(b"p")
    row = _row(output_files=json.dumps([{"filename": "wan22_i2v_1_.mp4",
                                         "subfolder": "video"}]))
    assert output_disk_files(row, places_in(out)) == [mp4, sidecar]


def test_deleting_a_video_takes_its_soundless_copy_and_that_copys_still_along(tmp_path):
    out = tmp_path / "output"
    (out / "video").mkdir(parents=True)
    sounded = out / "video" / "flf2v_loop_1-audio.mp4"
    soundless = out / "video" / "flf2v_loop_1.mp4"
    still = out / "video" / "flf2v_loop_1.png"
    for file in (sounded, soundless, still):
        file.write_bytes(b"v")
    row = _row(output_files=json.dumps([
        {"filename": "flf2v_loop_1-audio.mp4", "subfolder": "video"},
        {"filename": "flf2v_loop_1.mp4", "subfolder": "video", "role": "silent"}]))
    assert output_disk_files(row, places_in(out)) == [sounded, soundless, still]


def test_binning_one_version_takes_only_the_files_named_and_their_sidecars(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    binned = out / "binned_1_.png"
    kept = out / "kept_1_.png"
    sidecar = out / "binned_1_.mp4"
    for file in (binned, kept, sidecar):
        file.write_bytes(b"x")
    row = _row(output_files=json.dumps([{"filename": "binned_1_.png", "subfolder": ""},
                                        {"filename": "kept_1_.png", "subfolder": ""}]))

    assert output_disk_files(row, places_in(out),
                             names={"binned_1_.png"}) == [binned, sidecar]


def test_a_file_with_a_place_of_its_own_is_found_there_whatever_its_subfolder_says(tmp_path):
    places = places_in(tmp_path / "output")
    kept = {"filename": "frame.png", "subfolder": "image", "path": str(tmp_path / "kept" / "frame.png")}
    shown = {"filename": "clip.mp4", "subfolder": "video",
             "library_path": str(tmp_path / "elsewhere" / "clip.mp4")}

    assert gallery_output.output_file_path(kept, places) == tmp_path / "kept" / "frame.png"
    assert gallery_output.output_file_path(shown, places) == tmp_path / "elsewhere" / "clip.mp4"


def test_a_generation_that_wrote_no_file_has_produced_nothing():
    assert output_files.produced_output(_row(output_files=json.dumps([{"filename": "a.png"}])))
    for nothing in (None, "", "[]", "not json", '{"filename": "a.png"}'):
        assert not output_files.produced_output(_row(output_files=nothing))


@pytest.mark.parametrize(("status", "in_progress"), [
    ("pending", True), ("running", True), ("completed", False), ("error", False)])
def test_a_row_is_in_progress_while_it_runs_or_waits_its_turn(status, in_progress):
    assert gallery_output.is_in_progress(_row(status=status)) is in_progress


def test_restored_files_come_back_under_the_new_names_in_every_list_that_names_them():
    row = _row(output_files=json.dumps([{"filename": "a.png"}, {"filename": "b.png"}]),
               original_files=json.dumps([{"filename": "a.png"}]),
               enhance_history=json.dumps([{"filename": "c.png"}]),
               thumbnail_path="a_thumb.jpg")

    renamed = gallery_output.with_files_renamed(row, {"a.png": "a (2).png"})

    assert gallery_output.parse_file_list(renamed["output_files"]) == [
        {"filename": "a (2).png"}, {"filename": "b.png"}]
    assert gallery_output.parse_file_list(renamed["original_files"]) == [{"filename": "a (2).png"}]
    assert gallery_output.parse_file_list(renamed["enhance_history"]) == [{"filename": "c.png"}]
    assert renamed["thumbnail_path"] == "a_thumb.jpg"
    assert gallery_output.with_files_renamed(row, {}) is row


def test_only_an_image_generation_can_be_started_from_as_an_input_image():
    files = json.dumps([{"filename": "made_1_.png", "subfolder": "image"}])
    video = json.dumps([{"filename": "made_1_.mp4", "subfolder": "video"}])

    assert gallery_output.input_image_reference(_row(output_files=files)) == "image/made_1_.png [output]"
    assert gallery_output.input_image_reference(_row(output_files=video)) is None
    assert gallery_output.input_image_reference(None) is None


def test_output_disk_files_omits_files_not_on_disk(tmp_path):
    out = tmp_path / "output"
    out.mkdir()
    row = _row(output_files=json.dumps([{"filename": "gone.png", "subfolder": ""}]))
    assert output_disk_files(row, places_in(out)) == []


def test_a_copy_the_library_renamed_is_traced_back_to_the_generation_it_copies():
    loop = _row(prompt_id="vid-7", workflow_name="wan22_i2v",
                output_files=json.dumps([{"filename": "wan22_i2v_00007_.mp4",
                                          "subfolder": "video"}]))
    neighbor = _row(prompt_id="vid-8", workflow_name="wan22_i2v",
                    output_files=json.dumps([{"filename": "wan22_i2v_00008_.mp4",
                                              "subfolder": "video"}]))
    delivered = "C:/library/videos/genau/clips/wan22_i2v_00007_ (2)_topaz (3).mp4"

    assert gallery_output.FilesMade.of([neighbor, loop]).generation_of(delivered) == "vid-7"


def test_a_lone_scene_groups_with_the_clip_length_it_runs_for():
    before = canonical_settings("wan22_i2v", {"frame_count": 121})
    rerolled = canonical_settings("wan22_i2v", {"frame_count": 121, "scene_frames": [121]})
    stale = canonical_settings("wan22_i2v", {"frame_count": 121, "scene_frames": [81]})
    assert before == rerolled == stale, \
        "a row from before scenes stores only frame_count, and its re-roll writes the one scene out"
    story = canonical_settings("wan22_i2v", {"frame_count": 241, "scene_frames": [161, 81]})
    assert story["scene_frames"] == [161, 81]


@pytest.mark.parametrize("name", ["sdxl_t2i"])
def test_the_redraw_amount_that_left_the_form_still_keys_every_sdxl_folder(name):
    assert canonical_settings(name, {})["denoise"] == 1.0, (
        "without the default every SDXL folder gets a new key, "
        "and is parted from its name and its favorite")
    assert canonical_settings(name, {"denoise": 0.4})["denoise"] == 0.4


def _worked_tree(*leaf_ids):
    leaves = [SettingsGroup(f"s{i}", f"S{i}", [{"prompt_id": f"g{i}", "id": i}])
              for i in leaf_ids]
    return [WorkflowGroup("w", "wf", "WF",
                          [ModelGroup("m", "M", [LoraGroup("l", "L", leaves)])])]


def test_the_folder_of_the_newest_generation_is_marked_lately_worked_in():
    marked = recently_worked_folders({PORTRAIT: _worked_tree(1, 2)}, [], limit=1)

    assert marked == {(PORTRAIT, "s2")}


def test_only_a_folder_with_nothing_nested_under_it_is_marked():
    marked = recently_worked_folders({PORTRAIT: _worked_tree(1)}, [])

    assert marked == {(PORTRAIT, "s1")}, \
        "a folder of folders is fresh whenever anything under it is, so a mark on it says nothing"


def test_a_folder_is_marked_only_on_the_side_the_work_landed_on():
    marked = recently_worked_folders(
        {PORTRAIT: _worked_tree(2), LANDSCAPE: _worked_tree()}, [])

    assert (PORTRAIT, "s2") in marked
    assert (LANDSCAPE, "s2") not in marked, \
        "both geometries' trees draw the same folder keys, each over its own rows"


def test_only_the_last_few_folders_worked_in_are_marked():
    marked = recently_worked_folders({PORTRAIT: _worked_tree(1, 2, 3)}, [], limit=2)

    assert marked == {(PORTRAIT, "s3"), (PORTRAIT, "s2")}, \
        "with every folder marked, the mark would tell none of them apart"


def test_enhancing_an_old_image_marks_the_folder_it_sits_in():
    old = {"prompt_id": "g1", "id": 1,
           "enhance_history": json.dumps([{"run_id": 9}])}
    newer = {"prompt_id": "g2", "id": 2}
    tree = [WorkflowGroup("w", "wf", "WF", [ModelGroup("m", "M", [LoraGroup("l", "L", [
        SettingsGroup("s1", "S1", [old]), SettingsGroup("s2", "S2", [newer]),
    ])])])]

    marked = recently_worked_folders({PORTRAIT: tree}, [old, newer], limit=1)

    assert marked == {(PORTRAIT, "s1")}


def test_a_video_another_site_made_is_found_by_where_it_is_kept(tmp_path):
    kept = tmp_path / "outbox" / "portrait" / "example_site" / "scene one_topaz.mp4"
    theirs = {"prompt_id": "o1", "output_files": json.dumps(
        [{"filename": kept.name, "library_path": str(kept)}])}
    ours = {"prompt_id": "v1", "output_files": json.dumps([{"filename": "scene one.mp4"}])}

    assert gallery_output.FilesMade.of([ours, theirs]).generation_of(str(kept)) == "o1"


def test_the_stems_a_row_was_made_as_are_read_from_its_files_once(monkeypatch):
    row = _row(prompt_id="v1", workflow_name="wan22_i2v",
               output_files=json.dumps([{"filename": "made_once_00001_.mp4"}]))
    first = gallery_output.stems_made_as(row)
    read = []
    monkeypatch.setattr(gallery_output, "parse_file_list",
                        lambda raw: read.append(raw) or [])

    assert gallery_output.stems_made_as(dict(row)) == first == frozenset({"made_once_00001_"})
    assert read == []


def test_the_image_a_video_starts_from_is_read_once_however_often_the_list_is_rebuilt(monkeypatch):
    image = {"prompt_id": "img1", "output_files": '[{"filename": "start_read_once_00007_.png"}]'}
    video = {"prompt_id": "vid1", "workflow_name": "wan22_i2v",
             "params_json": '{"input_image": "start_read_once_00007_.png"}'}
    parsed = []
    monkeypatch.setattr(signatures_module, "parse_params",
                        lambda params: (parsed.append(params), json.loads(params))[1])

    for _rebuilt in range(3):
        assert source_image_module.videos_from_source_image(image, [video]) == [video]

    assert len(parsed) == 1
