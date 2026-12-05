from __future__ import annotations

from origenerator.media import MediaType
from origenerator.workflows.base import ParamDef, WorkflowTemplate
from origenerator.workflows.minimax_h3_i2v import MiniMaxH3I2vWorkflow

NAME = "audio_for_video"
_MODELS = ("unet", "clip_name", "vae_name", "audio_vae_name", "steps", "sampler_name", "scheduler")


class AudioForVideoWorkflow(WorkflowTemplate):
    name = NAME
    version = "v001"
    display_name = "Audio for a video"
    output_type = MediaType.VIDEO
    video_model = MiniMaxH3I2vWorkflow.video_model
    output_node_id = "31"

    def default_params(self) -> dict:
        h3 = MiniMaxH3I2vWorkflow().default_params()
        return {
            "positive_prompt": "",
            "frames_shown": "",
            "frame_count": h3["frame_count"],
            "width": 0,
            "height": 0,
            "noise_seed": 1,
            **{key: h3[key] for key in _MODELS},
            "filename_prefix": "audio",
        }

    def param_definitions(self) -> list[ParamDef]:
        return []

    def build_api_payload(self, params: dict) -> dict:
        return {
            "1": {"class_type": "UNETLoader",
                  "inputs": {"unet_name": params["unet"], "weight_dtype": "default"}},
            "2": {"class_type": "CLIPLoader",
                  "inputs": {"clip_name": params["clip_name"], "type": "minimax", "device": "default"}},
            "3": {"class_type": "VAELoader", "inputs": {"vae_name": params["vae_name"]}},
            "5": {"class_type": "VAELoader", "inputs": {"vae_name": params["audio_vae_name"]}},
            "10": {"class_type": "LoadVideo", "inputs": {"file": params["frames_shown"]}},
            "11": {"class_type": "GetVideoComponents", "inputs": {"video": ["10", 0]}},
            "12": {"class_type": "ImageFromBatch",
                   "inputs": {"image": ["11", 0], "batch_index": 0, "length": 1}},
            "h3": {"class_type": "MiniMaxH3ImageToVideo", "inputs": {
                "clip": ["2", 0], "vae": ["3", 0], "prompt": params["positive_prompt"],
                "width": params["width"], "height": params["height"],
                "length": params["frame_count"], "first_frame": ["12", 0]}},
            "20": {"class_type": "VAEEncode", "inputs": {"pixels": ["11", 0], "vae": ["3", 0]}},
            "21": {"class_type": "SolidMask", "inputs": {
                "value": 0.0, "width": params["width"], "height": params["height"]}},
            "22": {"class_type": "SetLatentNoiseMask",
                   "inputs": {"samples": ["20", 0], "mask": ["21", 0]}},
            "23": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["h3", 1]}},
            "24": {"class_type": "LTXVConcatAVLatent",
                   "inputs": {"video_latent": ["22", 0], "audio_latent": ["23", 1]}},
            "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": params["noise_seed"]}},
            "schedule": {"class_type": "BasicScheduler", "inputs": {
                "model": ["1", 0], "scheduler": params["scheduler"], "steps": params["steps"],
                "denoise": 1.0}},
            "guide": {"class_type": "BasicGuider",
                      "inputs": {"model": ["1", 0], "conditioning": ["h3", 0]}},
            "15": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": params["sampler_name"]}},
            "sample": {"class_type": "SamplerCustomAdvanced", "inputs": {
                "noise": ["noise", 0], "guider": ["guide", 0], "sampler": ["15", 0],
                "sigmas": ["schedule", 0], "latent_image": ["24", 0]}},
            "30": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["sample", 0], "vae": ["5", 0]}},
            self.output_node_id: {"class_type": "SaveAudio", "inputs": {
                "audio": ["30", 0], "filename_prefix": params["filename_prefix"]}},
        }


AUDIO_FOR_VIDEO = AudioForVideoWorkflow()
