from __future__ import annotations

from origenerator.media import MediaType
from origenerator.workflows.base import (
    DURATION_OPTIONS,
    ParamDef,
    ParamType,
    WorkflowTemplate,
)
from origenerator.workflows.derived_size import measure_derived_size
from origenerator.workflows.frame_rate import MAX_PLAYBACK_FPS, rate_options
from origenerator.workflows.lora_rows import LORA_KEYS, lora_defaults, lora_rows, picked_loras
from origenerator.workflows.model_arch import LTX
from origenerator.workflows.model_dropdowns import model_dropdown
from origenerator.workflows.parts import Segment, frames_on_steps, lengths_of_parts
from origenerator.workflows.prompt_readers import GEMMA4
from origenerator.workflows.video_writer import video_writer

LTX_FPS = 24.0
_FRAMES_PER_STEP = 8
_LONGEST_SEGMENT_TRIED_HERE = 121
_MEGAPIXELS = 0.4375
SIZE_STEPS = 64
_START_IMAGE_COMPRESSION = 18
_HOW_FAR_THE_SMALL_PASS_HOLDS_THE_START_IMAGE = 0.7
_LIGHTRICKS_SMALL_PASS_SIGMAS = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"
_LIGHTRICKS_FULL_SIZE_PASS_SIGMAS = "0.85, 0.7250, 0.4219, 0.0"
_FULL_SIZE_PASS_SEED = 42
_SEGMENT_PARTS = ("start", "small", "small_start", "silence", "small_both", "noise", "small_run",
                  "small_apart", "doubled", "full_start", "full_both", "full_noise", "full_run",
                  "full_apart", "decode", "sound")


def frames_on_the_models_steps(frames: int) -> int:
    return frames_on_steps(frames, 1, _FRAMES_PER_STEP)


_LONGEST_FRAMES = frames_on_the_models_steps(int(max(DURATION_OPTIONS) * LTX_FPS))


class Ltx25I2vWorkflow(WorkflowTemplate):
    name = "ltx25_i2v"
    version = "v001"
    display_name = "I2V LTX-2.5"
    output_type = MediaType.VIDEO
    derives_size_from_input = True
    native_fps = LTX_FPS
    video_model = "LTX-2.5"
    model_keys = ("unet",)
    lora_keys = LORA_KEYS
    text_reader = GEMMA4
    loras_keyed_only_when_named = LORA_KEYS[1:]
    keyed_only_when_on = ("enable_audio",)
    output_node_id = "19"

    def default_params(self) -> dict:
        return {
            "positive_prompt": "",
            "input_image": "",
            "noise_seed": 0,
            "frame_count": frames_on_the_models_steps(int(5 * LTX_FPS)),
            "sampler_name": "euler_ancestral",
            "frame_rate": LTX_FPS,
            "enable_audio": False,
            "unet": "ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors",
            **lora_defaults(LORA_KEYS),
            "clip_name": "gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot.safetensors",
            "vae_name": "ltx-2.5-video-vae-bf16.safetensors",
            "audio_vae_name": "ltx-2.5-audio-vae-bf16.safetensors",
            "latent_upscaler": "ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors",
            "filename_prefix": "video/ltx25_i2v",
        }

    def param_definitions(self) -> list[ParamDef]:
        defaults = self.default_params()
        rates = rate_options(LTX_FPS)
        return [
            ParamDef("positive_prompt", "Positive prompt", ParamType.STR, defaults["positive_prompt"],
                     multiline=True),
            *self.start_rows(defaults),
            ParamDef("enable_audio", "Enable audio", ParamType.BOOL, defaults["enable_audio"], switch=True),
            ParamDef("noise_seed", "Seed", ParamType.SEED, defaults["noise_seed"]),
            *self.size_rows(defaults),
            ParamDef("frame_count", "Duration", ParamType.INT, defaults["frame_count"], min_val=5,
                     max_val=_LONGEST_FRAMES, step=_FRAMES_PER_STEP, options=DURATION_OPTIONS,
                     unit="s", shown_in_seconds_at=LTX_FPS),
            model_dropdown("unet", "Model", defaults["unet"], "diffusion_models", accepts=(LTX,)),
            *lora_rows(defaults, LORA_KEYS, accepts=(LTX,)),
            ParamDef("frame_rate", "Frame rate", ParamType.FLOAT, defaults["frame_rate"],
                     min_val=LTX_FPS, max_val=min(MAX_PLAYBACK_FPS, max(rates)), step=LTX_FPS,
                     options=rates, unit="fps"),
        ]

    def derived_display_size(self, params: dict) -> tuple[int, int] | None:
        return measure_derived_size(params.get("input_image", ""), _MEGAPIXELS, SIZE_STEPS)

    @staticmethod
    def segment_lengths(frame_count: int) -> list[int]:
        return lengths_of_parts(frame_count, _LONGEST_SEGMENT_TRIED_HERE, frames_on_the_models_steps)

    def build_api_payload(self, params: dict) -> dict:
        loras = self.lora_chain("4", ["1", 0], picked_loras(params, LORA_KEYS))
        start_nodes, start_ref, (small_width, small_height) = self.start_and_small_size(params)
        sounds: list[list] = []

        def segment(at: Segment):
            prefix = "" if at.index == 0 else f"s{at.index}_"
            ids = {part: prefix + part for part in _SEGMENT_PARTS}
            sounds.append([ids["sound"], 0])
            held = at.start is not None
            nodes = {
                ids["small"]: {"class_type": "EmptyLTXVLatentVideo", "inputs": {
                    "width": small_width, "height": small_height, "length": at.length, "batch_size": 1}},
                ids["silence"]: {"class_type": "LTXVEmptyLatentAudio", "inputs": {
                    "frames_number": at.length, "frame_rate": int(LTX_FPS), "batch_size": 1,
                    "audio_vae": ["5", 0]}},
                ids["small_both"]: self._with_sound(
                    [ids["small_start" if held else "small"], 0], [ids["silence"], 0]),
                ids["noise"]: {"class_type": "RandomNoise",
                               "inputs": {"noise_seed": params["noise_seed"] + at.index}},
                ids["small_run"]: self._sampled(ids, "noise", "16", "small_both"),
                ids["small_apart"]: self._apart(ids["small_run"]),
                ids["doubled"]: {"class_type": "LTXVLatentUpsampler", "inputs": {
                    "samples": [ids["small_apart"], 0], "upscale_model": ["6", 0], "vae": ["3", 0]}},
                ids["full_both"]: self._with_sound(
                    [ids["full_start" if held else "doubled"], 0], [ids["small_apart"], 1]),
                ids["full_noise"]: {"class_type": "RandomNoise",
                                    "inputs": {"noise_seed": _FULL_SIZE_PASS_SEED}},
                ids["full_run"]: self._sampled(ids, "full_noise", "17", "full_both"),
                ids["full_apart"]: self._apart(ids["full_run"]),
                ids["decode"]: {"class_type": "VAEDecodeTiled", "inputs": {
                    "samples": [ids["full_apart"], 0], "vae": ["3", 0], "tile_size": 512,
                    "overlap": 64, "temporal_size": 64, "temporal_overlap": 8}},
            }
            if held:
                nodes[ids["start"]] = {"class_type": "LTXVPreprocess", "inputs": {
                    "image": at.start, "img_compression": _START_IMAGE_COMPRESSION}}
                nodes[ids["small_start"]] = self._held_to_the_start_image(
                    ids, "small", _HOW_FAR_THE_SMALL_PASS_HOLDS_THE_START_IMAGE)
                nodes[ids["full_start"]] = self._held_to_the_start_image(ids, "doubled", 1.0)
            if params["enable_audio"]:
                nodes[ids["sound"]] = {"class_type": "LTXVAudioVAEDecode", "inputs": {
                    "samples": [ids["full_apart"], 1], "audio_vae": ["5", 0]}}
            return nodes, [ids["decode"], 0]

        segments, decoded_ref, _frames = self.chain_segments(params, start_ref, segment)
        sound_nodes, sound_ref = self.sounds_joined(sounds) if params["enable_audio"] else ({}, None)
        interpolate, frames_ref = self.interpolation_nodes("25", decoded_ref, params)
        return {
            **start_nodes,
            **loras.nodes,
            **segments,
            **sound_nodes,
            **interpolate,
            "1": {"class_type": "UNETLoader",
                  "inputs": {"unet_name": params["unet"], "weight_dtype": "default"}},
            "2": {"class_type": "CLIPLoader",
                  "inputs": {"clip_name": params["clip_name"], "type": "ltxv", "device": "default"}},
            "3": {"class_type": "VAELoader", "inputs": {"vae_name": params["vae_name"]}},
            "5": {"class_type": "VAELoader", "inputs": {"vae_name": params["audio_vae_name"]}},
            "6": {"class_type": "LatentUpscaleModelLoader",
                  "inputs": {"model_name": params["latent_upscaler"]}},
            "7": {"class_type": "CLIPTextEncode",
                  "inputs": {"clip": ["2", 0], "text": params["positive_prompt"]}},
            "8": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": ""}},
            "9": {"class_type": "LTXVConditioning", "inputs": {
                "positive": ["7", 0], "negative": ["8", 0], "frame_rate": LTX_FPS}},
            "10": {"class_type": "LTXVDualCFGGuider", "inputs": {
                "model": loras.model, "positive": ["9", 0], "negative": ["9", 1],
                "video_cfg": 1.0, "audio_cfg": 1.0}},
            "15": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": params["sampler_name"]}},
            "16": {"class_type": "ManualSigmas", "inputs": {"sigmas": _LIGHTRICKS_SMALL_PASS_SIGMAS}},
            "17": {"class_type": "ManualSigmas", "inputs": {"sigmas": _LIGHTRICKS_FULL_SIZE_PASS_SIGMAS}},
            self.output_node_id: video_writer(frames_ref, sound_ref, params, LTX_FPS),
        }

    def start_and_small_size(self, params: dict) -> tuple[dict, list | None, tuple]:
        sized = self.image_size_nodes(["12", 0], params, _MEGAPIXELS, SIZE_STEPS)
        return {
            **sized.nodes,
            "12": {"class_type": "LoadImage", "inputs": {"image": params["input_image"]}},
            "13": {"class_type": "ImageScaleBy", "inputs": {
                "image": sized.image, "upscale_method": "lanczos", "scale_by": 0.5}},
            "14": {"class_type": "GetImageSize", "inputs": {"image": ["13", 0]}},
        }, sized.image, (["14", 0], ["14", 1])

    @staticmethod
    def start_rows(defaults: dict) -> list[ParamDef]:
        return [ParamDef("input_image", "Start image", ParamType.IMAGE, defaults["input_image"])]

    @staticmethod
    def size_rows(_defaults: dict) -> list[ParamDef]:
        return []

    @staticmethod
    def _held_to_the_start_image(ids: dict, latent: str, strength: float) -> dict:
        return {"class_type": "LTXVImgToVideoInplace", "inputs": {
            "vae": ["3", 0], "image": [ids["start"], 0], "latent": [ids[latent], 0],
            "strength": strength, "bypass": False}}

    @staticmethod
    def _with_sound(video_ref: list, sound_ref: list) -> dict:
        return {"class_type": "LTXVConcatAVLatent",
                "inputs": {"video_latent": video_ref, "audio_latent": sound_ref}}

    @staticmethod
    def _sampled(ids: dict, noise: str, sigmas_id: str, latent: str) -> dict:
        return {"class_type": "SamplerCustomAdvanced", "inputs": {
            "noise": [ids[noise], 0], "guider": ["10", 0], "sampler": ["15", 0],
            "sigmas": [sigmas_id, 0], "latent_image": [ids[latent], 0]}}

    @staticmethod
    def _apart(run_id: str) -> dict:
        return {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": [run_id, 0]}}
