from __future__ import annotations

from origenerator.workflows import WORKFLOW_REGISTRY, workflow_named
from origenerator.workflows.audio_for_video import AUDIO_FOR_VIDEO

_ASKED = {**AUDIO_FOR_VIDEO.default_params(), "positive_prompt": "A red kite flies. The wind is heard.",
          "frames_shown": "origenerator/audio/kite.mp4 [temp]", "frame_count": 141, "width": 576,
          "height": 1024}


def test_the_model_holds_the_videos_frames_as_they_are_and_makes_only_the_audio():
    assert AUDIO_FOR_VIDEO.payload_for_comfyui(_ASKED) == {
        "1": {"class_type": "UNETLoader", "inputs": {
            "unet_name": "minimax_h3_fl2va_pruned_int8_convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "type": "minimax",
            "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_fp16.safetensors"}},
        "5": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
        "10": {"class_type": "LoadVideo", "inputs": {"file": "origenerator/audio/kite.mp4 [temp]"}},
        "11": {"class_type": "GetVideoComponents", "inputs": {"video": ["10", 0]}},
        "12": {"class_type": "ImageFromBatch", "inputs": {"image": ["11", 0], "batch_index": 0, "length": 1}},
        "h3": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {
            "clip": ["2", 0], "vae": ["3", 0], "prompt": "A red kite flies. The wind is heard.",
            "width": 576, "height": 1024, "length": 141, "first_frame": ["12", 0]}},
        "20": {"class_type": "VAEEncode", "inputs": {"pixels": ["11", 0], "vae": ["3", 0]}},
        "21": {"class_type": "SolidMask", "inputs": {"value": 0.0, "width": 576, "height": 1024}},
        "22": {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["20", 0], "mask": ["21", 0]}},
        "23": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["h3", 1]}},
        "24": {"class_type": "LTXVConcatAVLatent", "inputs": {
            "video_latent": ["22", 0], "audio_latent": ["23", 1]}},
        "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": 1}},
        "schedule": {"class_type": "BasicScheduler", "inputs": {
            "model": ["1", 0], "scheduler": "simple", "steps": 20, "denoise": 1.0}},
        "guide": {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": ["h3", 0]}},
        "15": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "res_multistep"}},
        "sample": {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": ["noise", 0], "guider": ["guide", 0], "sampler": ["15", 0],
            "sigmas": ["schedule", 0], "latent_image": ["24", 0]}},
        "30": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["sample", 0], "vae": ["5", 0]}},
        "31": {"class_type": "SaveAudio", "inputs": {"audio": ["30", 0], "filename_prefix": "audio"}},
    }


def test_the_audio_run_lists_no_file_for_the_library_to_take():
    saved = {"outputs": {"31": {"audio": [{"filename": "audio_00001_.flac", "subfolder": "origenerator/run",
                                           "type": "output"}]}}}

    assert AUDIO_FOR_VIDEO.extract_output_info(saved) == []


def test_a_row_naming_the_audio_run_finds_it_though_no_form_offers_it():
    assert workflow_named("audio_for_video") is AUDIO_FOR_VIDEO
    assert "audio_for_video" not in WORKFLOW_REGISTRY
