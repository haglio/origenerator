from __future__ import annotations

import hashlib
import json
import os
import subprocess as sp
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

import origenerator.importer as imp
from origenerator.box_breaks import BOX_BREAK
from origenerator.db import Database, NewGeneration
from origenerator.generation_state import GenerationSource
from origenerator.importer import (
    backfill_import_params,
    backfill_import_workflows,
    backfill_imported_video_seeds,
    backfill_shared_thumbnails,
    import_comfyui_output,
    merge_video_sidecar_rows,
    name_start_images_by_their_library_places,
)
from origenerator.output_places import OutputPlaces
from origenerator.thumbnail import animated_thumbnail_path
from origenerator.workflows import WORKFLOW_REGISTRY
from tests.media_files import write_mp4


def _make_png_with_metadata(path, prompt_data, size=(64, 64)):
    img = Image.new("RGB", size, (128, 0, 0))
    pnginfo = PngInfo()
    pnginfo.add_text("prompt", json.dumps(prompt_data))
    img.save(path, pnginfo=pnginfo)


def test_import_png_extracts_metadata(tmp_path):
    output_dir = tmp_path / "output" / "image"
    output_dir.mkdir(parents=True)
    thumb_dir = tmp_path / "thumbs"

    prompt_data = {
        "2": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": "a beautiful sunset", "clip": ["1", 1]},
            "_meta": {"title": "CLIP Text Encode (Positive Prompt)"},
        },
        "3": {
            "class_type": "CLIPTextEncode",
            "inputs": {"text": "ugly", "clip": ["1", 1]},
            "_meta": {"title": "CLIP Text Encode (Negative Prompt)"},
        },
        "5": {
            "class_type": "KSampler",
            "inputs": {"seed": 12345, "steps": 50, "cfg": 7.5},
        },
    }
    _make_png_with_metadata(output_dir / "test_00001_.png", prompt_data)

    db = Database(tmp_path / "test.db")
    count = import_comfyui_output(OutputPlaces.in_one_folder(output_dir.parent), db, thumb_dir)
    assert count == 1

    rows = db.list_generations()
    assert len(rows) == 1
    row = rows[0]
    assert row["source"] == "imported"
    assert row["status"] == "completed"
    assert row["positive_prompt"] == "a beautiful sunset"
    assert row["negative_prompt"] == "ugly"
    assert row["seed"] == 12345


def test_import_video_infers_workflow_from_filename_prefix(tmp_path):
    output_dir = tmp_path / "output" / "video"
    output_dir.mkdir(parents=True)
    thumb_dir = tmp_path / "thumbs"

    (output_dir / "wan22_i2v_842719365028413_00001_.mp4").write_bytes(b"")
    (output_dir / "flf2v_loop_00001.mp4").write_bytes(b"")
    (output_dir / "mystery_clip_00001.mp4").write_bytes(b"")

    db = Database(tmp_path / "test.db")
    import_comfyui_output(OutputPlaces.in_one_folder(output_dir.parent), db, thumb_dir)

    name_by_file = {}
    for row in db.list_generations():
        files = json.loads(row["output_files"])
        name_by_file[files[0]["filename"]] = row["workflow_name"]

    assert name_by_file["wan22_i2v_842719365028413_00001_.mp4"] == "wan22_i2v"
    assert name_by_file["flf2v_loop_00001.mp4"] == "wan22_flf2v_loop"
    assert name_by_file["mystery_clip_00001.mp4"] == "unknown"


def test_an_imported_video_has_its_thumbnail_ready_to_animate(tmp_path):
    write_mp4(tmp_path / "output" / "video" / "wan22_i2v_00001_.mp4")
    db = Database(tmp_path / "test.db")

    import_comfyui_output(OutputPlaces.in_one_folder(tmp_path / "output"), db, tmp_path / "thumbs")

    row = db.list_generations()[0]
    assert animated_thumbnail_path(tmp_path / "thumbs", row["prompt_id"]).exists()


def test_an_item_made_for_a_found_file_is_dated_by_the_file_never_by_the_day_it_was_found(tmp_path):
    video = tmp_path / "output" / "video" / "video one.mp4"
    write_mp4(video)
    november = datetime(2026, 11, 3, 21, 15, 40, tzinfo=UTC).timestamp()
    os.utime(video, (november, november))
    db = Database(tmp_path / "test.db")

    import_comfyui_output(OutputPlaces.in_one_folder(tmp_path / "output"), db, tmp_path / "thumbs")

    assert db.list_generations()[0]["created_at"] == "2026-11-03 21:15:40", (
        "dated by the day it was found, a November video moved into the folders showed as the newest item")


def test_backfill_fills_the_model_and_lora_an_imports_graph_loaded(tmp_path):
    db = Database(tmp_path / "test.db")
    graph = {
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan_high.safetensors"}},
        "5": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan_low.safetensors"}},
        "6": {"class_type": "LoraLoaderModelOnly",
              "inputs": {"model": ["4", 0], "lora_name": "styleB_high.safetensors"}},
        "7": {"class_type": "LoraLoaderModelOnly",
              "inputs": {"model": ["5", 0], "lora_name": "styleB_low.safetensors"}},
        "15": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["6", 0], "add_noise": "enable"}},
        "16": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["7", 0], "add_noise": "disable"}},
    }
    db.insert_generation(NewGeneration(
        prompt_id="old", workflow_name="wan22_i2v", workflow_version="imported",
        params_json=json.dumps({"positive_prompt": "a fox", "seed": 1}),
        workflow_json=json.dumps(graph), source="imported",
    ))
    db.insert_generation(NewGeneration(
        prompt_id="fresh", workflow_name="wan22_i2v", workflow_version="v001",
        params_json=json.dumps({
            "unet_high": "u_h.safetensors", "unet_low": "u_l.safetensors",
            "lora_high": "l_h.safetensors", "lora_low": "l_l.safetensors",
        }),
        workflow_json=json.dumps(graph),
    ))

    updated = backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path))

    assert updated == 1
    old = json.loads(db.get_generation("old")["params_json"])
    assert old["unet_high"] == "wan_high.safetensors"
    assert old["lora_high"] == "styleB_high.safetensors"
    assert old["lora_low"] == "styleB_low.safetensors"
    assert old["positive_prompt"] == "a fox"
    assert json.loads(db.get_generation("fresh")["params_json"])["lora_high"] == "l_h.safetensors"
    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 0


def test_backfill_fills_a_videos_sound_settings_from_its_stored_graph(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="old", workflow_name="wan22_flf2v_loop", workflow_version="imported",
        params_json=json.dumps({"positive_prompt": "a fox", "noise_seed": 1}),
        workflow_json=json.dumps(_AUDIO_STAGE), source="imported",
    ))
    db.insert_generation(NewGeneration(
        prompt_id="made", workflow_name="wan22_i2v", workflow_version="v002",
        params_json=json.dumps({**_AUDIO_PARAMS, "audio_seed": 9}),
        workflow_json=json.dumps(_AUDIO_STAGE),
    ))

    updated = backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path))

    assert updated == 1
    old = json.loads(db.get_generation("old")["params_json"])
    assert {key: old[key] for key in _AUDIO_PARAMS} == _AUDIO_PARAMS
    assert old["positive_prompt"] == "a fox"
    assert json.loads(db.get_generation("made")["params_json"])["audio_seed"] == 9
    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 0


_A_GRAPH = json.dumps({"1": {"class_type": "WanImageToVideo", "inputs": {}}})


def _a_video_and_its_audio_version(db, *videos, **of_the_audio_version):
    for prompt_id, settings in videos:
        _completed(db, prompt_id, "scene_one_00001.mp4", f"kept/{prompt_id}", workflow_name="wan22_i2v",
                   workflow_json=_A_GRAPH, params_json=json.dumps(settings))
    _completed(db, "with-audio", "scene_one_00001-audio.mp4", "kept/other",
               **{"workflow_name": "wan22_i2v", "params_json": json.dumps({"steps": 12}),
                  **of_the_audio_version})


def test_an_audio_version_with_no_graph_takes_the_settings_of_its_video_wherever_that_is_kept(tmp_path):
    db = Database(tmp_path / "test.db")
    _a_video_and_its_audio_version(db, ("video", {"steps": 20, "lora_high": "look_high.safetensors"}))

    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 1

    settings = json.loads(db.get_generation("with-audio")["params_json"])
    assert settings == {"steps": 12, "lora_high": "look_high.safetensors"}
    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 0


def test_an_audio_version_two_videos_could_be_the_source_of_takes_neithers_settings(tmp_path):
    db = Database(tmp_path / "test.db")
    _a_video_and_its_audio_version(db, ("one", {"lora_high": "one_high.safetensors"}),
                                   ("another", {"lora_high": "another_high.safetensors"}))

    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 0


def test_an_audio_version_takes_nothing_from_a_video_of_another_workflow(tmp_path):
    db = Database(tmp_path / "test.db")
    _a_video_and_its_audio_version(db, ("video", {"lora_high": "look_high.safetensors"}),
                                   workflow_name="wan22_flf2v_loop")

    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 0


def test_backfill_gives_an_imported_video_back_the_seed_that_added_its_noise(tmp_path):
    db = Database(tmp_path / "test.db")
    graph = {
        "15": {"class_type": "KSamplerAdvanced",
               "inputs": {"noise_seed": 555, "add_noise": "enable"}},
        "16": {"class_type": "KSamplerAdvanced",
               "inputs": {"noise_seed": 0, "add_noise": "disable"}},
    }
    db.insert_generation(NewGeneration(
        prompt_id="old", workflow_name="wan22_flf2v_loop", workflow_version="imported",
        params_json=json.dumps({"seed": 555, "noise_seed": 0}),
        workflow_json=json.dumps(graph), source="imported",
    ))
    db.insert_generation(NewGeneration(
        prompt_id="made", workflow_name="wan22_flf2v_loop", workflow_version="v009",
        params_json=json.dumps({"seed": 0, "noise_seed": 777}), workflow_json=json.dumps(graph),
    ))

    updated = backfill_imported_video_seeds(db)

    assert updated == 1
    assert json.loads(db.get_generation("old")["params_json"])["noise_seed"] == 555
    assert json.loads(db.get_generation("made")["params_json"])["noise_seed"] == 777
    assert backfill_imported_video_seeds(db) == 0


def test_backfill_fills_the_size_and_prompts_an_imports_graph_states(tmp_path):
    db = Database(tmp_path / "test.db")
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    graph = wf.build_api_payload(dict(
        wf.default_params(), width=720, height=1280, seed=9,
        positive_prompt="a lighthouse", negative_prompt="fog",
    ))
    db.insert_generation(NewGeneration(
        prompt_id="old", workflow_name="sdxl_t2i", workflow_version="imported",
        params_json=json.dumps({"positive_prompt": "a lighthouse", "seed": 9}),
        workflow_json=json.dumps(graph), source="imported",
    ))

    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 1

    params = json.loads(db.get_generation("old")["params_json"])
    assert (params["width"], params["height"]) == (720, 1280), (
        "a setting the first reading missed never shows as missing: it shows as the "
        "workflow's default wherever the item's settings are shown, and a re-roll then uses it")
    assert params["negative_prompt"] == "fog"
    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 0



def test_backfill_gives_an_import_whose_graph_states_no_size_the_size_of_its_image(tmp_path):
    output_dir = tmp_path / "output"
    (output_dir / "image").mkdir(parents=True)
    Image.new("RGB", (720, 1072)).save(output_dir / "image" / "sdxl_t2i_00009_.png")
    img2img = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "model.safetensors"}},
        "3": {"class_type": "VAEEncode", "inputs": {}},
        "4": {"class_type": "KSampler", "inputs": {"latent_image": ["3", 0], "seed": 9}},
    }
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="old", workflow_name="sdxl_t2i", workflow_version="imported",
        params_json=json.dumps({"seed": 9}), workflow_json=json.dumps(img2img),
        source="imported",
    ))
    db.update_generation("old", output_files=json.dumps(
        [{"filename": "sdxl_t2i_00009_.png", "subfolder": "image", "type": "output"}]))

    assert backfill_import_params(db, OutputPlaces.in_one_folder(output_dir)) == 1

    params = json.loads(db.get_generation("old")["params_json"])
    assert (params["width"], params["height"]) == (720, 1072)


def test_backfill_splits_the_imports_of_no_known_workflow_by_their_orientation(tmp_path):
    output_dir = tmp_path / "output"
    (output_dir / "image").mkdir(parents=True)
    db = Database(tmp_path / "test.db")
    for name, size in (("tall", (480, 832)), ("wide", (832, 480))):
        Image.new("RGB", size).save(output_dir / "image" / f"{name}.png")
        db.insert_generation(NewGeneration(prompt_id=name, workflow_name="unknown", workflow_version="imported",
                             params_json="{}", workflow_json="{}", source="imported"))
        db.update_generation(name, output_files=json.dumps(
            [{"filename": f"{name}.png", "subfolder": "image", "type": "output"}]))

    assert backfill_import_params(db, OutputPlaces.in_one_folder(output_dir)) == 2

    shapes = {row["prompt_id"]: json.loads(row["params_json"]) for row in db.list_generations()}
    assert shapes == {"tall": {"orientation": "portrait"}, "wide": {"orientation": "landscape"}}
    assert backfill_import_params(db, OutputPlaces.in_one_folder(output_dir)) == 0


def test_backfill_never_opens_again_a_file_whose_orientation_it_already_recorded(tmp_path, monkeypatch):
    output_dir = tmp_path / "output"
    (output_dir / "image").mkdir(parents=True)
    Image.new("RGB", (480, 832)).save(output_dir / "image" / "tall.png")
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="tall", workflow_name="unknown",
                                       workflow_version="imported", params_json="{}",
                                       workflow_json="{}", source="imported"))
    db.update_generation("tall", output_files=json.dumps(
        [{"filename": "tall.png", "subfolder": "image", "type": "output"}]))
    assert backfill_import_params(db, OutputPlaces.in_one_folder(output_dir)) == 1

    def opened_again(_path):
        raise AssertionError("every launch would open this file again, a video with ffprobe")

    monkeypatch.setattr(imp, "_media_size", opened_again)

    assert backfill_import_params(db, OutputPlaces.in_one_folder(output_dir)) == 0


def test_backfill_fills_the_start_frame_an_imports_graph_loaded(tmp_path):
    db = Database(tmp_path / "test.db")
    graph = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "sdxl_t2i_00022_.png"}},
        "5": {"class_type": "WanFirstLastFrameToVideo", "inputs": {"start_image": ["1", 0]}},
    }
    db.insert_generation(NewGeneration(
        prompt_id="old", workflow_name="wan22_flf2v_loop", workflow_version="imported",
        params_json=json.dumps({"positive_prompt": "a fox", "seed": 1}),
        workflow_json=json.dumps(graph), source="imported",
    ))
    db.insert_generation(NewGeneration(
        prompt_id="fresh", workflow_name="wan22_flf2v_loop", workflow_version="v005",
        params_json=json.dumps({"input_image": "video/x_00001.mp4 [output]"}),
        workflow_json=json.dumps(graph),
    ))
    db.insert_generation(NewGeneration(
        prompt_id="t2i", workflow_name="sdxl_t2i", workflow_version="imported",
        params_json=json.dumps({"seed": 9}),
        workflow_json=json.dumps({"5": {"class_type": "KSampler", "inputs": {}}}),
        source="imported",
    ))

    updated = backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path))

    assert updated == 1
    old = json.loads(db.get_generation("old")["params_json"])
    assert old["input_image"] == "sdxl_t2i_00022_.png"
    assert old["positive_prompt"] == "a fox"
    assert json.loads(db.get_generation("fresh")["params_json"])["input_image"] == "video/x_00001.mp4 [output]"
    assert "input_image" not in json.loads(db.get_generation("t2i")["params_json"])
    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 0


def test_backfill_relabels_unknown_imports_by_filename(tmp_path):
    db = Database(tmp_path / "test.db")

    def add_unknown(prompt_id, filename):
        db.insert_generation(NewGeneration(
            prompt_id=prompt_id, workflow_name="unknown",
            workflow_version="imported", params_json="{}",
            workflow_json="{}", source="imported",
        ))
        db.update_generation(prompt_id, output_files=json.dumps(
            [{"filename": filename, "subfolder": "video", "type": "output"}]
        ))

    add_unknown("bf-i2v", "wan22_i2v_842719365028413_00001_.mp4")
    add_unknown("bf-mystery", "mystery_00001.mp4")
    db.insert_generation(NewGeneration(
        prompt_id="bf-known", workflow_name="wan22_flf2v_loop",
        workflow_version="v004", params_json="{}", workflow_json="{}",
    ))

    updated = backfill_import_workflows(db)

    assert updated == 1
    assert db.get_generation("bf-i2v")["workflow_name"] == "wan22_i2v"
    assert db.get_generation("bf-mystery")["workflow_name"] == "unknown"
    assert db.get_generation("bf-known")["workflow_name"] == "wan22_flf2v_loop"


def _add_import(db, prompt_id, workflow_name, filename):
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name=workflow_name, workflow_version="imported",
        params_json="{}", workflow_json="{}", source="imported",
    ))
    db.update_generation(prompt_id, output_files=json.dumps(
        [{"filename": filename, "subfolder": "", "type": "output"}]
    ))


def test_backfill_takes_a_video_out_of_a_workflow_that_only_makes_images(tmp_path):
    db = Database(tmp_path / "test.db")
    _add_import(db, "video", "sdxl_t2i", "renamed_00001.mp4")
    _add_import(db, "image", "sdxl_t2i", "renamed_00002.png")
    _add_import(db, "first-frame", "wan22_flf2v_loop", "renamed_00003.png")
    _add_import(db, "named-like-a-image", "unknown", "sdxl_t2i_00004_.mp4")

    assert backfill_import_workflows(db) == 1
    assert db.get_generation("video")["workflow_name"] == "unknown"
    assert db.get_generation("image")["workflow_name"] == "sdxl_t2i"
    assert db.get_generation("first-frame")["workflow_name"] == "wan22_flf2v_loop"
    assert db.get_generation("named-like-a-image")["workflow_name"] == "unknown"


_A_FLUX_IMAGES_GRAPH = {
    "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "example_flux.gguf"}},
    "2": {"class_type": "DualCLIPLoader", "inputs": {"type": "flux"}},
    "5": {"class_type": "FluxGuidance", "inputs": {"guidance": 3.5}},
    "8": {"class_type": "KSampler", "inputs": {"seed": 1}},
    "12": {"class_type": "SaveImage", "inputs": {"filename_prefix": "image/image_enhance"}},
}


def _import_filed_as_an_enhancement(db, prompt_id, graph):
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="image_enhance",
                         workflow_version="imported", params_json="{}",
                         workflow_json=json.dumps(graph), source="imported"))


def test_an_import_filed_as_an_enhancement_that_a_flux_workflow_made_is_filed_under_flux(tmp_path):
    db = Database(tmp_path / "test.db")
    enhance = WORKFLOW_REGISTRY["image_enhance"]
    _import_filed_as_an_enhancement(db, "flux-image", _A_FLUX_IMAGES_GRAPH)
    _import_filed_as_an_enhancement(db, "enhancement", enhance.build_api_payload(
        dict(enhance.default_params(), input_image="image/scene_one.png [output]")))

    assert imp.refile_enhancements_another_workflow_made(db) == 1

    assert db.get_generation("flux-image")["workflow_name"] == "flux_t2i_upscaled"
    assert db.get_generation("enhancement")["workflow_name"] == "image_enhance"


def test_backfill_files_an_import_whose_name_says_nothing_under_the_workflow_its_graph_names(
        tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="flux-image", workflow_name="unknown",
                         workflow_version="imported", params_json="{}",
                         workflow_json=json.dumps(_A_FLUX_IMAGES_GRAPH), source="imported"))
    db.update_generation("flux-image", output_files=json.dumps(
        [{"filename": "my_flux_00001_.png", "subfolder": "image", "type": "output"}]))

    assert backfill_import_workflows(db) == 1
    assert db.get_generation("flux-image")["workflow_name"] == "flux_t2i_upscaled"


def test_extract_metadata_from_video_recovers_prompts_image_dims(tmp_path, monkeypatch):
    graph = {
        "1": {"class_type": "LoadImage", "inputs": {"image": "start.png"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "a serene lake"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry"}},
        "4": {"class_type": "KSamplerAdvanced", "inputs": {"noise_seed": 555, "add_noise": "enable"}},
        "5": {"class_type": "WanImageToVideo", "inputs": {
            "positive": ["2", 0], "negative": ["3", 0], "start_image": ["1", 0],
            "width": 768, "height": 512, "length": 81}},
    }
    monkeypatch.setattr(imp, "_video_prompt_graph", lambda p: graph)
    meta = imp._extract_metadata(tmp_path / "wan22_i2v_555_00001_.mp4", ".mp4")
    assert meta["positive_prompt"] == "a serene lake"
    assert meta["negative_prompt"] == "blurry"
    assert meta["seed"] == 555
    assert meta["params"]["input_image"] == "start.png"
    assert meta["params"]["width"] == 768
    assert meta["params"]["frame_count"] == 81
    assert meta["workflow_name"] == "wan22_i2v"


_AUDIO_STAGE = {
    "20": {"class_type": "HunyuanModelLoader",
           "inputs": {"model_name": "foley_model.safetensors", "precision": "bf16"}},
    "21": {"class_type": "HunyuanDependenciesLoader",
           "inputs": {"vae_name": "foley_vae.safetensors",
                      "synchformer_name": "sync.safetensors"}},
    "22": {"class_type": "HunyuanFoleySampler",
           "inputs": {"hunyuan_model": ["20", 0], "hunyuan_deps": ["21", 0],
                      "prompt": "footsteps on gravel", "negative_prompt": "music",
                      "seed": 4242, "cfg_scale": 4.5, "steps": 50}},
}

_AUDIO_PARAMS = {
    "audio_seed": 4242, "audio_prompt": "footsteps on gravel",
    "audio_negative_prompt": "music", "foley_model": "foley_model.safetensors",
    "foley_vae": "foley_vae.safetensors", "foley_synchformer": "sync.safetensors",
}


def test_a_plain_samplers_seed_stands_over_a_later_sampler_that_adds_no_noise(tmp_path, monkeypatch):
    graph = {
        "3": {"class_type": "KSampler", "inputs": {"seed": 77}},
        "9": {"class_type": "KSamplerAdvanced",
              "inputs": {"noise_seed": 5, "add_noise": "disable"}},
    }
    monkeypatch.setattr(imp, "_video_prompt_graph", lambda p: graph)

    meta = imp._extract_metadata(tmp_path / "flf2v_loop_00001_.mp4", ".mp4")

    assert meta["seed"] == 77


def test_extract_metadata_keeps_the_seed_that_added_noise_as_the_videos_seed(tmp_path,
                                                                            monkeypatch):
    graph = {
        "15": {"class_type": "KSamplerAdvanced",
               "inputs": {"noise_seed": 555, "add_noise": "enable"}},
        "16": {"class_type": "KSamplerAdvanced",
               "inputs": {"noise_seed": 0, "add_noise": "disable"}},
    }
    monkeypatch.setattr(imp, "_video_prompt_graph", lambda p: graph)

    meta = imp._extract_metadata(tmp_path / "flf2v_loop_00001_.mp4", ".mp4")

    assert meta["params"]["noise_seed"] == 555


def test_extract_metadata_reads_a_videos_sound_settings(tmp_path, monkeypatch):
    graph = {
        "15": {"class_type": "KSamplerAdvanced",
               "inputs": {"noise_seed": 7, "add_noise": "enable", "steps": 8}},
        **_AUDIO_STAGE,
    }
    monkeypatch.setattr(imp, "_video_prompt_graph", lambda p: graph)

    meta = imp._extract_metadata(tmp_path / "wan22_i2v_00001_.mp4", ".mp4")

    assert {key: meta["params"][key] for key in _AUDIO_PARAMS} == _AUDIO_PARAMS
    assert meta["params"]["steps"] == 8


def test_extract_metadata_reads_high_low_unet_and_lora_from_graph(tmp_path, monkeypatch):
    graph = {
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "a fox"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry"}},
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan_high.safetensors"}},
        "5": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan_low.safetensors"}},
        "6": {"class_type": "LoraLoaderModelOnly",
              "inputs": {"model": ["4", 0], "lora_name": "styleB_high.safetensors"}},
        "7": {"class_type": "LoraLoaderModelOnly",
              "inputs": {"model": ["5", 0], "lora_name": "styleB_low.safetensors"}},
        "8": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["6", 0]}},
        "9": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["7", 0]}},
        "14": {"class_type": "WanImageToVideo",
               "inputs": {"positive": ["2", 0], "negative": ["3", 0],
                          "width": 720, "height": 544, "length": 121}},
        "15": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["8", 0], "noise_seed": 7, "add_noise": "enable"}},
        "16": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["9", 0], "add_noise": "disable"}},
    }
    monkeypatch.setattr(imp, "_video_prompt_graph", lambda p: graph)
    meta = imp._extract_metadata(tmp_path / "wan22_i2v_00001_.mp4", ".mp4")

    assert meta["workflow_name"] == "wan22_i2v"
    assert meta["params"]["unet_high"] == "wan_high.safetensors"
    assert meta["params"]["unet_low"] == "wan_low.safetensors"
    assert meta["params"]["lora_high"] == "styleB_high.safetensors"
    assert meta["params"]["lora_low"] == "styleB_low.safetensors"


def test_video_prompt_graph_handles_double_encoded(tmp_path, monkeypatch):
    graph = {"1": {"class_type": "LoadImage", "inputs": {"image": "x.png"}}}
    double = json.dumps(json.dumps(graph))
    out = json.dumps({"format": {"tags": {"prompt": double}}})
    monkeypatch.setattr(imp.shutil, "which", lambda n: "ffprobe")
    monkeypatch.setattr(imp.subprocess, "run",
                        lambda *a, **k: sp.CompletedProcess(a, 0, stdout=out, stderr=""))
    g = imp._video_prompt_graph(tmp_path / "v.mp4")
    assert g["1"]["class_type"] == "LoadImage"


def test_video_prompt_graph_empty_without_ffprobe(tmp_path, monkeypatch):
    monkeypatch.setattr(imp.shutil, "which", lambda n: None)
    assert imp._video_prompt_graph(tmp_path / "v.mp4") == {}


def test_video_prompt_graph_runs_ffprobe_without_a_console_window(tmp_path, monkeypatch):
    captured: dict = {}

    def fake_run(*args, **kwargs):
        captured.update(kwargs)
        return sp.CompletedProcess(args, 0, stdout=json.dumps({"format": {}}), stderr="")

    monkeypatch.setattr(imp.shutil, "which", lambda n: "ffprobe")
    monkeypatch.setattr(imp.subprocess, "run", fake_run)

    imp._video_prompt_graph(tmp_path / "v.mp4")

    assert captured.get("creationflags") == getattr(sp, "CREATE_NO_WINDOW", 0)


def test_an_import_of_no_known_workflow_records_its_orientation_so_its_folder_has_one(tmp_path):
    path = tmp_path / "mystery_00001_.png"
    Image.new("RGB", (480, 832)).save(path)

    meta = imp._extract_metadata(path, ".png")

    assert meta["workflow_name"] == "unknown"
    assert meta["params"] == {"orientation": "portrait"}


def test_a_video_import_of_no_workflow_that_makes_videos_takes_its_orientation_from_its_frames(
        tmp_path, monkeypatch):
    graph = _graph_of("CheckpointLoaderSimple", "VHS_VideoCombine")

    def fake_run(*args, **kwargs):
        return sp.CompletedProcess(args, 0, stderr="", stdout=json.dumps({
            "format": {"tags": {"prompt": json.dumps(graph)}},
            "streams": [{"codec_type": "audio"},
                        {"codec_type": "video", "width": 616, "height": 768}],
        }))

    monkeypatch.setattr(imp.shutil, "which", lambda n: "ffprobe")
    monkeypatch.setattr(imp.subprocess, "run", fake_run)

    meta = imp._extract_metadata(tmp_path / "sdxl_t2i_00001.mp4", ".mp4")

    assert meta["workflow_name"] == "unknown"
    assert meta["params"] == {"orientation": "portrait"}

def test_import_skips_already_imported(tmp_path):
    output_dir = tmp_path / "output" / "image"
    output_dir.mkdir(parents=True)
    thumb_dir = tmp_path / "thumbs"

    _make_png_with_metadata(output_dir / "test_00001_.png", {"2": {}})

    db = Database(tmp_path / "test.db")
    assert import_comfyui_output(OutputPlaces.in_one_folder(output_dir.parent), db, thumb_dir) == 1
    assert import_comfyui_output(OutputPlaces.in_one_folder(output_dir.parent), db, thumb_dir) == 0


@pytest.mark.parametrize("source", [GenerationSource.REPLACED, GenerationSource.LEFT_OUT])
def test_the_import_scan_never_imports_a_file_a_replaced_or_left_out_video_lists(tmp_path, source):
    output_dir = tmp_path / "output" / "video"
    output_dir.mkdir(parents=True)
    (output_dir / "old_00001.mp4").write_bytes(b"made before")
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="old", workflow_name="wan22_i2v", workflow_version="v1",
                         params_json="{}", workflow_json="{}", source=source))
    db.update_generation("old", status="completed", output_files=json.dumps(
        [{"filename": "old_00001.mp4", "subfolder": "video", "type": "output"}]))

    assert import_comfyui_output(OutputPlaces.in_one_folder(output_dir.parent), db,
                                 tmp_path / "thumbs") == 0


def test_a_still_image_left_behind_by_a_moved_video_its_item_holds_is_no_new_item(tmp_path):
    output_dir = tmp_path / "output" / "video"
    output_dir.mkdir(parents=True)
    _make_png_with_metadata(output_dir / "moved_00001.png", {"2": {}})
    db = Database(tmp_path / "test.db")
    _made_here(db, "made", "moved_00001.mp4", favorite=True)

    imported = import_comfyui_output(OutputPlaces.in_one_folder(output_dir.parent), db,
                                     tmp_path / "thumbs")
    merge_video_sidecar_rows(db)

    assert imported == 0
    assert [row["prompt_id"] for row in db.list_generations()] == ["made"]


def test_import_consolidates_video_with_metadata_png_sidecar(tmp_path):
    output_dir = tmp_path / "output" / "video"
    output_dir.mkdir(parents=True)
    thumb_dir = tmp_path / "thumbs"

    prompt_data = {
        "9": {"class_type": "CLIPTextEncode", "inputs": {"text": "a dancing cat"}},
        "10": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry"}},
        "12": {"class_type": "WanFirstLastFrameToVideo",
               "inputs": {"positive": ["9", 0], "negative": ["10", 0]}},
        "13": {"class_type": "KSamplerAdvanced",
               "inputs": {"noise_seed": 777, "add_noise": "enable"}},
    }
    _make_png_with_metadata(output_dir / "flf2v_loop_00001.png", prompt_data)
    (output_dir / "flf2v_loop_00001.mp4").write_bytes(b"")

    db = Database(tmp_path / "test.db")
    count = import_comfyui_output(OutputPlaces.in_one_folder(output_dir.parent), db, thumb_dir)

    assert count == 1
    rows = db.list_generations()
    assert len(rows) == 1
    row = rows[0]
    files = json.loads(row["output_files"])
    assert files[0]["filename"] == "flf2v_loop_00001.mp4"
    assert row["positive_prompt"] == "a dancing cat"
    assert row["seed"] == 777
    assert row["workflow_name"] == "wan22_flf2v_loop"


def test_a_video_is_never_filed_under_a_workflow_that_only_makes_images(tmp_path):
    output_dir = tmp_path / "output" / "video"
    output_dir.mkdir(parents=True)
    _make_png_with_metadata(output_dir / "renamed_00001.png",
                            _graph_of("CheckpointLoaderSimple", "VHS_VideoCombine"))
    (output_dir / "renamed_00001.mp4").write_bytes(b"")

    db = Database(tmp_path / "test.db")
    import_comfyui_output(OutputPlaces.in_one_folder(output_dir.parent), db, tmp_path / "thumbs")

    (row,) = db.list_generations()
    assert json.loads(row["output_files"])[0]["filename"] == "renamed_00001.mp4"
    assert row["workflow_name"] == "unknown"


def test_import_same_stem_image_and_video_get_distinct_thumbnails(tmp_path):
    output_dir = tmp_path / "output"
    (output_dir / "video").mkdir(parents=True)
    thumb_dir = tmp_path / "thumbs"
    _make_png_with_metadata(output_dir / "ComfyUI_00001_.png", {"2": {}})
    (output_dir / "video" / "ComfyUI_00001_.mp4").write_bytes(b"")

    db = Database(tmp_path / "test.db")
    assert import_comfyui_output(OutputPlaces.in_one_folder(output_dir), db, thumb_dir) == 2

    thumbs = [r["thumbnail_path"] for r in db.list_generations()]
    assert all(thumbs)
    assert len(set(thumbs)) == 2
    assert all(Path(t).exists() for t in thumbs)


def test_import_standalone_video_without_sidecar_still_imports(tmp_path):
    output_dir = tmp_path / "output" / "video"
    output_dir.mkdir(parents=True)
    (output_dir / "wan22_i2v_00001_.mp4").write_bytes(b"")

    db = Database(tmp_path / "test.db")
    assert import_comfyui_output(OutputPlaces.in_one_folder(output_dir.parent), db, tmp_path / "thumbs") == 1
    files = json.loads(db.list_generations()[0]["output_files"])
    assert files[0]["filename"] == "wan22_i2v_00001_.mp4"


def test_a_finished_videos_soundless_copy_and_image_are_not_found_as_a_new_item(tmp_path):
    output_dir = tmp_path / "output"
    (output_dir / "video").mkdir(parents=True)
    _make_png_with_metadata(output_dir / "video" / "flf2v_loop_00001.png", {"2": {}})
    (output_dir / "video" / "flf2v_loop_00001.mp4").write_bytes(b"")
    (output_dir / "video" / "flf2v_loop_00001-audio.mp4").write_bytes(b"")
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="made-here", workflow_name="wan22_flf2v_loop",
                         workflow_version="v009", params_json="{}", workflow_json="{}"))
    db.update_generation("made-here", status="completed", output_files=json.dumps(
        WORKFLOW_REGISTRY["wan22_flf2v_loop"].extract_output_info({"outputs": {"16": {"gifs": [
            {"filename": "flf2v_loop_00001-audio.mp4", "subfolder": "video", "type": "output",
             "workflow": "flf2v_loop_00001.png"}]}}})))

    assert import_comfyui_output(OutputPlaces.in_one_folder(output_dir), db, tmp_path / "thumbs") == 0
    assert len(db.list_generations()) == 1


def _completed(db, prompt_id, filename, subfolder, **fields):
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name=fields.get("workflow_name", "wan22_flf2v_loop"),
        workflow_version="imported", positive_prompt=fields.get("positive_prompt"),
        seed=fields.get("seed"), params_json=fields.get("params_json", "{}"),
        workflow_json=fields.get("workflow_json", "{}"), source="imported",
    ))
    db.update_generation(
        prompt_id, status="completed",
        output_files=json.dumps([{"filename": filename, "subfolder": subfolder}]),
        thumbnail_path=fields.get("thumbnail_path"),
    )


def test_merge_repoints_image_sidecar_to_video_and_drops_video_row(tmp_path):
    db = Database(tmp_path / "test.db")
    _completed(db, "img", "flf2v_loop_00001.png", "video",
               positive_prompt="a dancing cat", seed=777,
               params_json=json.dumps({"steps": 4, "seed": 777}),
               thumbnail_path="thumbs/flf2v_loop_00001.jpg")
    _completed(db, "vid", "flf2v_loop_00001.mp4", "video")

    assert merge_video_sidecar_rows(db) == 1
    assert db.get_generation("vid") is None
    survivor = db.get_generation("img")
    files = json.loads(survivor["output_files"])
    assert files[0]["filename"] == "flf2v_loop_00001.mp4"
    assert survivor["positive_prompt"] == "a dancing cat"
    assert survivor["thumbnail_path"] == "thumbs/flf2v_loop_00001.jpg"


def test_merge_leaves_standalone_rows_untouched(tmp_path):
    db = Database(tmp_path / "test.db")
    _completed(db, "solo-img", "sdxl_t2i_1_.png", "image", workflow_name="sdxl_t2i")
    _completed(db, "solo-vid", "wan22_i2v_1_.mp4", "video", workflow_name="wan22_i2v")

    assert merge_video_sidecar_rows(db) == 0
    assert db.get_generation("solo-img") is not None
    assert db.get_generation("solo-vid") is not None


def _made_here(db, prompt_id, filename, subfolder="video", favorite=False):
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="wan22_flf2v_loop",
                         workflow_version="v009", params_json="{}", workflow_json="{}"))
    db.update_generation(prompt_id, status="completed", output_files=json.dumps(
        [{"filename": filename, "subfolder": subfolder, "type": "output"}]))
    if favorite:
        db.set_generation_favorite(prompt_id, True)


def _nothing_to_send(video, lane):
    raise AssertionError(f"{video['prompt_id']} was sent down the {lane} lane")


def test_merge_folds_a_found_soundless_copy_into_the_video_the_app_made(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")

    assert imp.merge_silent_copy_rows(db, send_down=_nothing_to_send) == 1
    assert db.get_generation("copy") is None
    files = json.loads(db.get_generation("sounded")["output_files"])
    assert [f["filename"] for f in files] == ["flf2v_loop_00001-audio.mp4", "flf2v_loop_00001.mp4"]
    assert files[1]["role"] == "silent"


def test_a_folded_copys_favorite_goes_to_its_video(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")
    db.set_generation_favorite("copy", True)

    imp.merge_silent_copy_rows(db, send_down=_nothing_to_send)

    assert db.get_generation("sounded")["favorite"] == 1


def test_a_combine_made_from_a_folded_copy_now_names_its_video_as_the_source(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")
    _made_here(db, "combined", "flf2v_loop_00002-audio.mp4")
    db.set_settings_source("combined", category="alpha", video_prompt_id="copy")

    imp.merge_silent_copy_rows(db, send_down=_nothing_to_send)

    combined = db.get_generation("combined")
    assert (combined["action"], combined["source_video"]) == ("alpha", "sounded")


def test_a_folded_copy_combines_slot_had_is_listed_as_the_video_that_stays(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")
    db.record_combine_video_use("genau", "copy")

    imp.merge_silent_copy_rows(db, send_down=_nothing_to_send)

    assert [use["video_prompt_id"] for use in db.list_combine_video_uses()] == ["sounded"]


def test_a_favorite_folder_keyed_from_a_folded_copy_stays_a_favorite(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")
    db.upsert_folder_meta("wan22_flf2v_loop/example/abc123", custom_name="Kept for later",
                          favorite=True, level="settings", ref_prompt_id="copy")

    imp.merge_silent_copy_rows(db, send_down=_nothing_to_send)

    (folder_meta,) = db.folder_meta_full()
    assert folder_meta["ref_prompt_id"] == "sounded"


def test_a_found_sound_version_joins_the_found_video_that_carries_its_graph(tmp_path):
    db = Database(tmp_path / "test.db")
    graph = json.dumps({"1": {"class_type": "WanFirstLastFrameToVideo", "inputs": {}}})
    _completed(db, "silent", "scene_one_00001.mp4", "video", workflow_json=graph)
    _completed(db, "with-sound", "scene_one_00001-audio.mp4", "video")
    db.set_generation_favorite("with-sound", True)

    assert imp.fold_audio_versions_into_their_videos(db) == 1

    assert db.get_generation("with-sound") is None
    video = db.get_generation("silent")
    assert [(f["filename"], f.get("role")) for f in json.loads(video["output_files"])] == [
        ("scene_one_00001-audio.mp4", None), ("scene_one_00001.mp4", "silent")]
    assert video["favorite"] == 1


def test_a_videos_first_frame_filed_apart_from_it_is_one_to_scrap(tmp_path):
    db = Database(tmp_path / "test.db")
    one = json.dumps({"1": {"class_type": "WanFirstLastFrameToVideo", "inputs": {"length": 81}}})
    another = json.dumps({"1": {"class_type": "WanFirstLastFrameToVideo", "inputs": {"length": 49}}})
    _completed(db, "video", "scene_one_00001.mp4", "video", workflow_json=one)
    _completed(db, "its-first-frame", "scene_one_00001.png", "image", workflow_json=one)
    _completed(db, "another-video", "scene_two_00001.mp4", "video", workflow_json=one)
    _completed(db, "a-image-of-its-own", "scene_two_00001.png", "image", workflow_json=another)

    scrap = imp.first_frames_filed_apart_from_their_videos(db.list_generations())

    assert [row["prompt_id"] for row in scrap] == ["its-first-frame"]


def test_the_first_frames_of_two_videos_sharing_a_name_are_both_ones_to_scrap(tmp_path):
    db = Database(tmp_path / "test.db")
    one = json.dumps({"1": {"class_type": "WanFirstLastFrameToVideo", "inputs": {"length": 81}}})
    another = json.dumps({"1": {"class_type": "WanFirstLastFrameToVideo", "inputs": {"length": 49}}})
    _completed(db, "first-video", "scene_one_00001.mp4", "video", workflow_json=one)
    _completed(db, "later-video", "scene_one_00001.mp4", "video/later", workflow_json=another)
    _completed(db, "first-videos-frame", "scene_one_00001.png", "image", workflow_json=one)
    _completed(db, "later-videos-frame", "scene_one_00001.png", "image/later",
               workflow_json=another)

    scrap = imp.first_frames_filed_apart_from_their_videos(db.list_generations())

    assert {row["prompt_id"] for row in scrap} == {"first-videos-frame", "later-videos-frame"}


def test_a_found_soundless_file_beside_a_found_sounded_one_is_left_as_its_own_item(tmp_path):
    db = Database(tmp_path / "test.db")
    _completed(db, "found-sounded", "old_clip_00001-audio.mp4", "video")
    _completed(db, "found-copy", "old_clip_00001.mp4", "video")
    _completed(db, "lone", "wan22_i2v_00001_.mp4", "video", workflow_name="wan22_i2v")

    assert imp.merge_silent_copy_rows(db, send_down=_nothing_to_send) == 0
    assert imp.fold_audio_versions_into_their_videos(db) == 0
    assert {r["prompt_id"] for r in db.list_generations()} == {"found-sounded", "found-copy", "lone"}


def test_folding_again_finds_nothing_and_lists_the_copy_once(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")
    imp.merge_silent_copy_rows(db, send_down=_nothing_to_send)

    assert imp.merge_silent_copy_rows(db, send_down=_nothing_to_send) == 0
    files = json.loads(db.get_generation("sounded")["output_files"])
    assert [f["filename"] for f in files] == ["flf2v_loop_00001-audio.mp4", "flf2v_loop_00001.mp4"]


def test_a_copy_sent_down_a_lane_its_video_never_went_down_sends_the_video_there(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")
    db.mark_genau_exported("copy")
    sent = []

    imp.merge_silent_copy_rows(
        db, send_down=lambda video, lane: sent.append((video["prompt_id"], lane)))

    assert sent == [("sounded", "genau")]
    assert db.get_generation("copy") is None


def test_a_copy_sent_down_a_lane_its_video_already_went_down_sends_nothing(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")
    db.mark_evolver_exported("copy")
    db.mark_evolver_exported("sounded")
    sent = []

    imp.merge_silent_copy_rows(
        db, send_down=lambda video, lane: sent.append((video["prompt_id"], lane)))

    assert sent == []
    assert db.get_generation("copy") is None


def test_a_video_taken_back_from_a_lane_is_not_sent_there_for_its_copy(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")
    db.mark_genau_exported("copy")
    db.mark_genau_exported("sounded")
    db.mark_genau_unsent("sounded")
    sent = []

    imp.merge_silent_copy_rows(
        db, send_down=lambda video, lane: sent.append((video["prompt_id"], lane)))

    assert sent == []


def test_a_copy_whose_video_could_not_be_sent_waits_for_the_next_launch(tmp_path):
    db = Database(tmp_path / "test.db")
    _made_here(db, "sounded", "flf2v_loop_00001-audio.mp4")
    _completed(db, "copy", "flf2v_loop_00001.mp4", "video")
    _made_here(db, "sounded-2", "flf2v_loop_00002-audio.mp4")
    _completed(db, "copy-2", "flf2v_loop_00002.mp4", "video")
    db.mark_genau_exported("copy")

    def unreachable(video, lane):
        raise OSError("inbox unreachable")

    assert imp.merge_silent_copy_rows(db, send_down=unreachable) == 1
    assert db.get_generation("copy")["genau_exported_at"]
    assert db.get_generation("copy-2") is None


def test_backfill_resplits_thumbnail_shared_by_a_stem_collision(tmp_path):
    output_dir = tmp_path / "output"
    (output_dir / "video").mkdir(parents=True)
    thumb_dir = tmp_path / "thumbs"
    thumb_dir.mkdir()
    the_images_portrait = (512, 768)
    the_videos_landscape_frame = (256, 144)
    Image.new("RGB", the_images_portrait, (255, 0, 0)).save(output_dir / "ComfyUI_00001_.png")
    (output_dir / "video" / "ComfyUI_00001_.mp4").write_bytes(b"")
    shared = thumb_dir / "ComfyUI_00001_.jpg"
    Image.new("RGB", the_videos_landscape_frame, (0, 255, 0)).save(shared)

    db = Database(tmp_path / "test.db")
    _completed(db, "img", "ComfyUI_00001_.png", "", thumbnail_path=str(shared))
    _completed(db, "vid", "ComfyUI_00001_.mp4", "video", thumbnail_path=str(shared))

    assert backfill_shared_thumbnails(db, OutputPlaces.in_one_folder(output_dir), thumb_dir) == 2

    img_thumb = db.get_generation("img")["thumbnail_path"]
    vid_thumb = db.get_generation("vid")["thumbnail_path"]
    assert img_thumb != vid_thumb
    assert Path(img_thumb).name == "img.jpg"
    assert Path(img_thumb).exists()
    assert Path(vid_thumb).exists()
    assert Image.open(img_thumb).size[0] < Image.open(img_thumb).size[1]


def test_backfill_leaves_a_uniquely_owned_thumbnail_untouched(tmp_path):
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    thumb_dir = tmp_path / "thumbs"
    thumb_dir.mkdir()
    Image.new("RGB", (64, 64), (1, 2, 3)).save(output_dir / "sdxl_t2i_1_.png")
    thumb = thumb_dir / "sdxl_t2i_1_.jpg"
    Image.new("RGB", (64, 64), (0, 0, 0)).save(thumb)

    db = Database(tmp_path / "test.db")
    _completed(db, "solo", "sdxl_t2i_1_.png", "", thumbnail_path=str(thumb))

    assert backfill_shared_thumbnails(db, OutputPlaces.in_one_folder(output_dir), thumb_dir) == 0
    assert db.get_generation("solo")["thumbnail_path"] == str(thumb)


def test_backfill_regenerates_a_missing_thumbnail(tmp_path):
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    thumb_dir = tmp_path / "thumbs"
    thumb_dir.mkdir()
    Image.new("RGB", (64, 64), (9, 9, 9)).save(output_dir / "sdxl_t2i_5_.png")

    db = Database(tmp_path / "test.db")
    _completed(db, "gone", "sdxl_t2i_5_.png", "",
               thumbnail_path=str(thumb_dir / "sdxl_t2i_5_.jpg"))

    assert backfill_shared_thumbnails(db, OutputPlaces.in_one_folder(output_dir), thumb_dir) == 1
    new = db.get_generation("gone")["thumbnail_path"]
    assert Path(new).name == "gone.jpg"
    assert Path(new).exists()


def test_a_row_whose_output_is_gone_keeps_the_thumbnail_it_names(tmp_path):
    thumb_dir = tmp_path / "thumbs"
    thumb_dir.mkdir()
    named = str(thumb_dir / "sdxl_t2i_6_.jpg")
    db = Database(tmp_path / "test.db")
    _completed(db, "nothing_left", "sdxl_t2i_6_.png", "", thumbnail_path=named)

    assert backfill_shared_thumbnails(db, OutputPlaces.in_one_folder(tmp_path / "output"), thumb_dir) == 0
    assert db.get_generation("nothing_left")["thumbnail_path"] == named


def test_a_graph_that_is_only_a_refinement_still_reports_its_settings():
    graph = {
        "1": {"class_type": "VAEEncode", "inputs": {}},
        "2": {"class_type": "KSampler",
              "inputs": {"latent_image": ["1", 0], "steps": 12, "denoise": 0.3, "seed": 9}},
    }

    params = imp._graph_params(graph)

    assert (params["steps"], params["denoise"], params["seed"]) == (12, 0.3, 9)


def test_extract_metadata_identifies_flux_t2i_upscaled_from_graph(tmp_path):
    graph = {
        "1": {"class_type": "UnetLoaderGGUF",
              "inputs": {"unet_name": "ultrarealFineTune_v4_fp16.gguf"}},
        "2": {"class_type": "DualCLIPLoader",
              "inputs": {"clip_name1": "clip_l.safetensors",
                         "clip_name2": "t5xxl_fp16.safetensors", "type": "flux"}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": "a portrait"},
              "_meta": {"title": "Positive Prompt"}},
        "5": {"class_type": "FluxGuidance",
              "inputs": {"conditioning": ["4", 0], "guidance": 4.5}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": ""},
              "_meta": {"title": "Negative (empty)"}},
        "8": {"class_type": "KSampler",
              "inputs": {"seed": 355448440510534, "steps": 20, "cfg": 1.0}},
        "12": {"class_type": "SaveImage",
               "inputs": {"filename_prefix": "image/flux_t2i_upscaled"}},
    }
    _make_png_with_metadata(tmp_path / "renamed_flux.png", graph)
    meta = imp._extract_metadata(tmp_path / "renamed_flux.png", ".png")

    assert meta["workflow_name"] == "flux_t2i_upscaled"
    assert meta["positive_prompt"] == "a portrait"
    assert meta["seed"] == 355448440510534
    assert meta["params"]["unet"] == "ultrarealFineTune_v4_fp16.gguf"


def test_an_sdxl_image_whose_prompts_were_read_in_boxes_re_imports_in_its_boxes(tmp_path):
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    graph = wf.payload_for_comfyui(dict(wf.default_params(),
                                        positive_prompt=f"a harbor{BOX_BREAK}at dawn",
                                        negative_prompt=f"blurry{BOX_BREAK}dim"))
    _make_png_with_metadata(tmp_path / "renamed.png", graph)

    meta = imp._extract_metadata(tmp_path / "renamed.png", ".png")

    assert (meta["positive_prompt"], meta["negative_prompt"]) == (
        f"a harbor{BOX_BREAK}at dawn", f"blurry{BOX_BREAK}dim")


def test_a_krea2_images_own_graph_re_imports_as_krea2(tmp_path):
    wf = WORKFLOW_REGISTRY["krea2_t2i"]
    graph = wf.build_api_payload(dict(wf.default_params(), positive_prompt="a harbor at dawn",
                                      seed=4242, unet="a_krea2_model.safetensors"))
    _make_png_with_metadata(tmp_path / "renamed.png", graph)

    meta = imp._extract_metadata(tmp_path / "renamed.png", ".png")

    assert meta["workflow_name"] == "krea2_t2i"
    assert meta["positive_prompt"] == "a harbor at dawn"
    assert meta["seed"] == 4242
    assert meta["params"]["unet"] == "a_krea2_model.safetensors"


def test_backfill_relabels_unknown_flux_import_by_filename(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="flux", workflow_name="unknown", workflow_version="imported",
        params_json="{}", workflow_json="{}", source="imported",
    ))
    db.update_generation("flux", output_files=json.dumps(
        [{"filename": "flux_t2i_upscaled_00004_.png", "subfolder": "image", "type": "output"}]
    ))
    assert backfill_import_workflows(db) == 1
    assert db.get_generation("flux")["workflow_name"] == "flux_t2i_upscaled"


def test_backfill_fills_flux_unet_from_stored_graph(tmp_path):
    db = Database(tmp_path / "test.db")
    graph = {
        "1": {"class_type": "UnetLoaderGGUF",
              "inputs": {"unet_name": "cyberrealisticFlux_v25GGUFQ80.gguf"}},
        "8": {"class_type": "KSampler", "inputs": {"seed": 1}},
    }
    db.insert_generation(NewGeneration(
        prompt_id="flux-old", workflow_name="flux_t2i_upscaled", workflow_version="imported",
        params_json=json.dumps({"positive_prompt": "a portrait", "seed": 1}),
        workflow_json=json.dumps(graph), source="imported",
    ))
    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 1
    params = json.loads(db.get_generation("flux-old")["params_json"])
    assert params["unet"] == "cyberrealisticFlux_v25GGUFQ80.gguf"
    assert params["positive_prompt"] == "a portrait"
    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 0


def test_backfill_fills_the_prompt_strength_a_flux_imports_graph_was_guided_by(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="flux-old", workflow_name="flux_t2i_upscaled", workflow_version="imported",
        params_json="{}", workflow_json=json.dumps(_A_FLUX_IMAGES_GRAPH), source="imported",
    ))

    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 1
    assert json.loads(db.get_generation("flux-old")["params_json"])["guidance"] == 3.5


def test_backfill_fills_the_lora_a_flux_imports_graph_loaded_at_the_strength_it_ran(tmp_path):
    graph = {
        **_A_FLUX_IMAGES_GRAPH,
        "11": {"class_type": "LoraLoader",
               "inputs": {"model": ["1", 0], "clip": ["2", 0],
                          "lora_name": "example_style.safetensors",
                          "strength_model": 0.5, "strength_clip": 0.5}},
        "8": {"class_type": "KSampler", "inputs": {"model": ["11", 0], "seed": 1}},
    }
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="flux-old", workflow_name="flux_t2i_upscaled", workflow_version="imported",
        params_json="{}", workflow_json=json.dumps(graph), source="imported",
    ))

    backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path))

    params = json.loads(db.get_generation("flux-old")["params_json"])
    assert (params["lora"], params["lora_strength"]) == ("example_style.safetensors", 0.5)


def test_backfill_fills_the_strength_each_wan_stage_ran_its_lora_at(tmp_path):
    graph = {
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan_high.safetensors"}},
        "5": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan_low.safetensors"}},
        "6": {"class_type": "LoraLoaderModelOnly",
              "inputs": {"model": ["4", 0], "lora_name": "styleB_high.safetensors",
                         "strength_model": 0.8}},
        "7": {"class_type": "LoraLoaderModelOnly",
              "inputs": {"model": ["5", 0], "lora_name": "styleB_low.safetensors",
                         "strength_model": 0.6}},
        "15": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["6", 0], "add_noise": "enable"}},
        "16": {"class_type": "KSamplerAdvanced",
               "inputs": {"model": ["7", 0], "add_noise": "disable"}},
    }
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="old", workflow_name="wan22_i2v", workflow_version="imported",
        params_json="{}", workflow_json=json.dumps(graph), source="imported",
    ))

    backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path))

    params = json.loads(db.get_generation("old")["params_json"])
    assert (params["lora_strength_high"], params["lora_strength_low"]) == (0.8, 0.6)


def test_extract_metadata_identifies_wan22_t2i_from_graph(tmp_path):
    graph = {
        "99": {"class_type": "CLIPTextEncode", "inputs": {"text": "a kitten"},
               "_meta": {"title": "CLIP Text Encode (Positive Prompt)"}},
        "91": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry"},
               "_meta": {"title": "CLIP Text Encode (Negative Prompt)"}},
        "95": {"class_type": "KSamplerAdvanced",
               "inputs": {"noise_seed": 674502243979425, "add_noise": "disable"}},
        "96": {"class_type": "KSamplerAdvanced",
               "inputs": {"noise_seed": 746703007625838, "add_noise": "enable"}},
        "104": {"class_type": "EmptyHunyuanLatentVideo",
                "inputs": {"width": 1088, "height": 1920, "length": 5}},
        "117": {"class_type": "ImageFromBatch", "inputs": {"batch_index": 0, "length": 1}},
        "116": {"class_type": "SaveImage", "inputs": {"filename_prefix": "image/wan22_t2i"}},
    }
    _make_png_with_metadata(tmp_path / "renamed_99.png", graph)
    meta = imp._extract_metadata(tmp_path / "renamed_99.png", ".png")

    assert meta["workflow_name"] == "wan22_t2i"
    assert meta["positive_prompt"] == "a kitten"
    assert meta["negative_prompt"] == "blurry"
    assert meta["seed"] == 746703007625838


def test_extract_metadata_reads_the_base_sampler_not_the_enhance_pass(tmp_path):
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    graph = wf.build_api_payload(dict(
        wf.default_params(), positive_prompt="a harbor at dawn", seed=4242,
        steps=50, enhance=True, enhance_steps=20, enhance_denoise=0.3,
    ))
    _make_png_with_metadata(tmp_path / "sdxl_t2i_00001_.png", graph)
    meta = imp._extract_metadata(tmp_path / "sdxl_t2i_00001_.png", ".png")

    assert meta["workflow_name"] == "sdxl_t2i"
    assert meta["positive_prompt"] == "a harbor at dawn"
    assert meta["seed"] == 4242
    assert meta["params"]["steps"] == 50
    assert meta["params"]["denoise"] == 1.0


def test_an_image_this_app_made_re_imports_at_the_size_it_was_made(tmp_path):
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    portrait = dict(wf.default_params(), width=720, height=1280)
    path = tmp_path / "sdxl_t2i_00001_.png"
    _make_png_with_metadata(path, wf.build_api_payload(portrait))

    params = imp._extract_metadata(path, ".png")["params"]

    assert (params["width"], params["height"]) == (720, 1280)


def test_an_image_this_app_made_re_imports_with_what_it_was_told_to_avoid(tmp_path):
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    made_with = dict(wf.default_params(), positive_prompt="a lighthouse", negative_prompt="fog")
    path = tmp_path / "sdxl_t2i_00001_.png"
    _make_png_with_metadata(path, wf.build_api_payload(made_with))

    meta = imp._extract_metadata(path, ".png")

    assert (meta["positive_prompt"], meta["negative_prompt"]) == ("a lighthouse", "fog")


def test_the_prompts_wired_to_the_sampler_beat_a_title_left_on_an_unused_one(tmp_path):
    graph = {
        "1": {"class_type": "CLIPTextEncode", "inputs": {"text": "an older idea, wired to nothing"},
              "_meta": {"title": "CLIP Text Encode (Positive Prompt)"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": "a harbor at dawn"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "fog"}},
        "4": {"class_type": "KSampler",
              "inputs": {"positive": ["2", 0], "negative": ["3", 0], "seed": 7}},
    }
    path = tmp_path / "sdxl_t2i_00001_.png"
    _make_png_with_metadata(path, graph)

    meta = imp._extract_metadata(path, ".png")

    assert (meta["positive_prompt"], meta["negative_prompt"]) == ("a harbor at dawn", "fog")



def _posed_sdxl_graph(**settings):
    wf = WORKFLOW_REGISTRY["sdxl_t2i"]
    return wf.build_api_payload({**wf.default_params(), "positive_prompt": "a lighthouse",
                                 "pose_transfer": True, "structure_image": "standing.png", **settings})


_POSED_BY_SKELETON = {"control_mode": "pose", "controlnet": "openpose_example.safetensors",
                      "controlnet_strength": 0.85, "controlnet_end": 0.75,
                      "pose_bbox_detector": "example_detector.onnx",
                      "pose_estimator": "example_estimator.pt"}
_POSED_BY_DEPTH = {"control_mode": "depth", "controlnet": "example_union.safetensors",
                   "controlnet_strength": 0.8, "controlnet_end": 1.0,
                   "depth_model": "example_depth.safetensors"}


@pytest.mark.parametrize("settings", [_POSED_BY_SKELETON, _POSED_BY_DEPTH])
def test_an_image_made_with_pose_transfer_re_imports_with_it_on(tmp_path, settings):
    made = tmp_path / "posed.png"
    _make_png_with_metadata(made, _posed_sdxl_graph(**settings))

    params = imp._extract_metadata(made, ".png")["params"]

    expected = {"pose_transfer": True, "structure_image": "standing.png", **settings}
    assert {key: params.get(key) for key in expected} == expected
    assert "input_image" not in params, "the image it takes its pose from is not its start image"


def test_backfill_turns_pose_transfer_on_for_an_import_that_took_its_pose_for_a_start_image(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="old", workflow_name="sdxl_t2i", workflow_version="imported",
        params_json=json.dumps({"positive_prompt": "a lighthouse", "input_image": "standing.png"}),
        workflow_json=json.dumps(_posed_sdxl_graph()), source="imported",
    ))

    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 1

    params = json.loads(db.get_generation("old")["params_json"])
    assert (params["pose_transfer"], params["structure_image"]) == (True, "standing.png")
    assert "input_image" not in params
    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 0


def test_an_import_whose_graph_states_no_size_takes_the_size_of_its_own_image(tmp_path):
    img2img = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "model.safetensors"}},
        "2": {"class_type": "LoadImage", "inputs": {"image": "start.png"}},
        "3": {"class_type": "VAEEncode", "inputs": {"pixels": ["2", 0]}},
        "4": {"class_type": "KSampler", "inputs": {"latent_image": ["3", 0], "seed": 3}},
    }
    path = tmp_path / "sdxl_t2i_00001_.png"
    _make_png_with_metadata(path, img2img, size=(720, 1072))

    params = imp._extract_metadata(path, ".png")["params"]

    assert (params["width"], params["height"]) == (720, 1072)

def _graph_of(*class_types):
    return {str(i): {"class_type": name, "inputs": {}}
            for i, name in enumerate(class_types, start=1)}


_READ_AS = (
    (("WanFirstLastFrameToVideo",), "wan22_flf2v_loop"),
    (("WanFirstLastFrameToVideo", "WanImageToVideo"), "wan22_flf2v_loop"),
    (("WanImageToVideo",), "wan22_i2v"),
    (("WanImageToVideo", "CheckpointLoaderSimple"), "wan22_i2v"),
    (("EmptyHunyuanLatentVideo", "SaveImage"), "wan22_t2i"),
    (("EmptyHunyuanLatentVideo", "SaveImage", "CheckpointLoaderSimple"), "wan22_t2i"),
    (("FluxGuidance",), "flux_t2i_upscaled"),
    (("UnetLoaderGGUF", "DualCLIPLoader"), "flux_t2i_upscaled"),
    (("FluxGuidance", "CheckpointLoaderSimple"), "flux_t2i_upscaled"),
    (("CheckpointLoaderSimple",), "sdxl_t2i"),
    (("EmptyHunyuanLatentVideo",), "unknown"),
    (("UnetLoaderGGUF",), "unknown"),
    (("SomeNodeNobodyHasHeardOf",), "unknown"),
)


@pytest.mark.parametrize(("node_types", "expected"), _READ_AS)
def test_the_graphs_nodes_name_the_workflow(tmp_path, node_types, expected):
    path = tmp_path / "renamed_00001_.png"
    _make_png_with_metadata(path, _graph_of(*node_types))

    assert imp._extract_metadata(path, ".png")["workflow_name"] == expected


def test_a_text_encoder_loaded_over_a_video_latent_is_not_read_as_krea_2():
    wan_like = {"1": {"class_type": "CLIPLoader"}, "2": {"class_type": "EmptyHunyuanLatentVideo"}}

    assert imp._workflow_from_nodes(wan_like) != "krea2_t2i", (
        "every WAN graph loads its text encoder with CLIPLoader too")


def test_the_graph_overrules_what_the_filename_claimed(tmp_path):
    path = tmp_path / "sdxl_t2i_00001_.png"
    _make_png_with_metadata(path, _graph_of("WanImageToVideo"))

    assert imp._extract_metadata(path, ".png")["workflow_name"] == "wan22_i2v", (
        "the workflow's name is stored in the row at import and never read from the file again")


@pytest.mark.parametrize("name", sorted(WORKFLOW_REGISTRY))
def test_every_workflows_own_output_re_imports_as_itself(tmp_path, name):
    workflow = WORKFLOW_REGISTRY[name]
    prefix = workflow.default_params().get("filename_prefix", "").rsplit("/", 1)[-1]
    if not prefix:
        pytest.skip(f"{name} names no output prefix")
    path = tmp_path / f"{prefix}_00001_.png"
    _make_png_with_metadata(path, workflow.build_api_payload(dict(workflow.default_params())))

    assert imp._extract_metadata(path, ".png")["workflow_name"] == name


def test_a_graph_that_names_nothing_leaves_the_filenames_guess_standing(tmp_path):
    path = tmp_path / "flux_t2i_upscaled_00001_.png"
    _make_png_with_metadata(path, _graph_of("SomeNodeNobodyHasHeardOf"))

    assert imp._extract_metadata(path, ".png")["workflow_name"] == "flux_t2i_upscaled"


def test_a_file_with_no_embedded_graph_keeps_the_filenames_guess(tmp_path):
    path = tmp_path / "wan22_t2i_00001_.png"
    Image.new("RGB", (8, 8)).save(path)

    meta = imp._extract_metadata(path, ".png")

    assert meta["workflow_name"] == "wan22_t2i"
    assert meta["prompt_data"] == {}


def test_a_file_with_no_embedded_graph_still_says_how_big_it_is(tmp_path):
    path = tmp_path / "wan22_t2i_00001_.png"
    Image.new("RGB", (832, 480)).save(path)

    assert imp._extract_metadata(path, ".png")["params"] == {"width": 832, "height": 480}


def test_an_imported_performance_gains_the_video_it_performed(tmp_path):
    db = Database(tmp_path / "t.db")
    graph = {
        "12": {"class_type": "VHS_LoadVideoPath",
               "inputs": {"video": "C:/library/videos/videos/scene one.mp4", "force_rate": 16,
                          "skip_first_frames": 32, "frame_load_cap": 81}},
        "19": {"class_type": "WanAnimateToVideo", "inputs": {"length": 81}},
    }
    db.insert_generation(NewGeneration(
        prompt_id="performed", workflow_name="wan22_animate", workflow_version="imported",
        params_json=json.dumps({"positive_prompt": "a person", "seed": 1}),
        workflow_json=json.dumps(graph), source="imported",
    ))

    assert backfill_import_params(db, OutputPlaces.in_one_folder(tmp_path)) == 1

    params = json.loads(db.get_generation("performed")["params_json"])
    assert params["video"] == "C:/library/videos/videos/scene one.mp4"
    assert params["video_start"] == 2.0


def _asked_after_one_by_one(monkeypatch, under: Path) -> list[str]:
    asked = []

    def asking_through(real):
        def asking(path, *args, **kwargs):
            if under in path.parents and path.suffix:
                asked.append(path.name)
            return real(path, *args, **kwargs)
        return asking

    monkeypatch.setattr(Path, "exists", asking_through(Path.exists))
    monkeypatch.setattr(Path, "is_file", asking_through(Path.is_file))
    return asked


def test_a_scan_of_files_already_in_the_gallery_lists_each_folder_rather_than_asking_after_each(
        tmp_path, monkeypatch):
    output_dir = tmp_path / "output" / "image"
    output_dir.mkdir(parents=True)
    for n in range(4):
        Image.new("RGB", (8, 8)).save(output_dir / f"image {n}.png")
    db = Database(tmp_path / "test.db")
    places = OutputPlaces.in_one_folder(output_dir.parent)
    assert import_comfyui_output(places, db, tmp_path / "thumbs") == 4
    asked = _asked_after_one_by_one(monkeypatch, tmp_path / "output")

    assert import_comfyui_output(places, db, tmp_path / "thumbs") == 0
    assert asked == []


def test_the_thumbnail_repair_lists_the_thumbnails_folder_rather_than_asking_after_each(
        tmp_path, monkeypatch):
    output_dir = tmp_path / "output" / "image"
    output_dir.mkdir(parents=True)
    for n in range(4):
        Image.new("RGB", (8, 8)).save(output_dir / f"image {n}.png")
    db = Database(tmp_path / "test.db")
    places = OutputPlaces.in_one_folder(output_dir.parent)
    import_comfyui_output(places, db, tmp_path / "thumbs")
    asked = _asked_after_one_by_one(monkeypatch, tmp_path / "thumbs")

    assert backfill_shared_thumbnails(db, places, tmp_path / "thumbs") == 0
    assert asked == []


def _a_start_image_and_its_temp_copy(output_dir: Path) -> str:
    start = output_dir / "image" / "start_00001_.png"
    start.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (0, 90, 0)).save(start)
    content = hashlib.sha256(start.read_bytes()).hexdigest()[:12]
    return f"origenerator/{content}/start_00001_.png [temp]"


def test_an_import_names_its_start_image_by_its_library_place_not_comfyuis_copy(tmp_path):
    output_dir = tmp_path / "output"
    copy = _a_start_image_and_its_temp_copy(output_dir)
    _make_png_with_metadata(output_dir / "made_00001_.png",
                            {"1": {"class_type": "LoadImage", "inputs": {"image": copy}}})
    db = Database(tmp_path / "test.db")

    import_comfyui_output(OutputPlaces.in_one_folder(output_dir), db, tmp_path / "thumbs")

    [made] = [r for r in db.list_generations() if r["output_files"] and "made_" in r["output_files"]]
    assert json.loads(made["params_json"])["input_image"] == "image/start_00001_.png [output]"


def test_items_naming_comfyuis_copy_of_a_start_image_name_its_library_place_instead(tmp_path):
    output_dir = tmp_path / "output"
    copy = _a_start_image_and_its_temp_copy(output_dir)
    db = Database(tmp_path / "test.db")
    for prompt_id, source, start in (("re-rolled", "generated", copy), ("imported", "imported", copy),
                                     ("from a download", "imported", "origenerator/0123456789ab/x.jpg [temp]")):
        db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="wan22_i2v", workflow_version="1",
                                           params_json=json.dumps({"input_image": start, "steps": 4}), workflow_json="{}",
                                           source=source))
    places = OutputPlaces.in_one_folder(output_dir)

    assert name_start_images_by_their_library_places(db, places) == 2
    assert name_start_images_by_their_library_places(db, places) == 0

    def start_of(prompt_id):
        return json.loads(db.get_generation(prompt_id)["params_json"])
    assert start_of("re-rolled") == {"input_image": "image/start_00001_.png [output]", "steps": 4}
    assert start_of("imported")["input_image"] == "image/start_00001_.png [output]"
    assert start_of("from a download")["input_image"] == "origenerator/0123456789ab/x.jpg [temp]"


def test_a_start_image_a_reorganized_library_files_under_its_items_is_named_there(tmp_path, monkeypatch):
    library = tmp_path / "library"
    kept = library / "items/enhanced/images/2D/portrait/AI/origenerator/T2I_SDXL"
    copy = _a_start_image_and_its_temp_copy(tmp_path / "output")
    kept.mkdir(parents=True)
    (tmp_path / "output/image/start_00001_.png").rename(kept / "start_00001_.png")
    db = Database(tmp_path / "test.db")
    for prompt_id in ("one", "another"):
        db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="wan22_i2v", workflow_version="1",
                                           params_json=json.dumps({"input_image": copy}), workflow_json="{}"))
    places = replace(OutputPlaces.in_one_folder(tmp_path / "output"), reorganized_library=library)
    looks = []
    listed = OutputPlaces.files
    monkeypatch.setattr(OutputPlaces, "files", lambda self: looks.append(self) or listed(self))

    assert name_start_images_by_their_library_places(db, places) == 2

    assert json.loads(db.get_generation("one")["params_json"])["input_image"] == (
        "items/enhanced/images/2D/portrait/AI/origenerator/T2I_SDXL/start_00001_.png [output]")
    assert len(looks) == 1
