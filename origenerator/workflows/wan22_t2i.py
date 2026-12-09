from __future__ import annotations

from types import MappingProxyType

from origenerator.media import MediaType
from origenerator.workflows.base import (
    GENTLE_ENHANCE_DENOISE,
    SOURCE_MODEL_PREFIX,
    ParamDef,
    ParamType,
    WorkflowTemplate,
    prompt_conditioning,
)
from origenerator.workflows.lora_rows import keys_with_strengths, lora_defaults, picked_loras
from origenerator.workflows.model_arch import WAN, WAN_FUN_CONTROL, WAN_T2V
from origenerator.workflows.model_dropdowns import model_dropdown
from origenerator.workflows.model_files import list_model_files
from origenerator.workflows.parts import NodeRefs
from origenerator.workflows.pose_transfer import (
    POSE,
    POSE_TRANSFER,
    SWITCHED_KEYS,
    StructureModel,
    is_on,
    pose_transfer_defaults,
    pose_transfer_rows,
    structure_map_nodes,
)
from origenerator.workflows.prompt_readers import UMT5
from origenerator.workflows.wan_experts import (
    FIRST_PASS_LORA_KEYS,
    LORA_KEYS_OF_BOTH_PASSES,
    SECOND_PASS_LORA_KEYS,
    wan_expert_lora_params,
    wan_expert_shift_param,
)


def _installed_pose_model(expert: str) -> str:
    installed = list_model_files("diffusion_models", [], accepts=(WAN_FUN_CONTROL,), expert=expert)
    return installed[0] if installed else ""


class Wan22T2iWorkflow(WorkflowTemplate):
    name = "wan22_t2i"
    version = "v003"
    display_name = "T2I WAN 2.2"
    output_type = MediaType.IMAGE
    model_keys = ("unet_high", "unet_low")
    lora_keys = loras_keyed_only_when_named = LORA_KEYS_OF_BOTH_PASSES
    text_reader = UMT5
    keyed_only_when_on = (POSE_TRANSFER,)
    keyed_with_its_switch = MappingProxyType({POSE_TRANSFER: SWITCHED_KEYS})
    extra_enhance_keys = ("upscale_model",)
    redraw_model_key = "unet_low"
    redraw_keys = ("unet_low", "shift_low", "clip_name", "vae_name", "cfg", "sampler_name", "scheduler",
                   *keys_with_strengths(SECOND_PASS_LORA_KEYS))
    output_node_id = "14"
    base_output_node_id = "21"

    def default_params(self) -> dict:
        return {
            "positive_prompt": "",
            "negative_prompt": "",
            "noise_seed": 0,
            "seed": 0,
            "width": 1088,
            "height": 1920,
            "length": 5,
            "batch_size": 1,
            "steps": 20,
            "cfg": 3.5,
            "sampler_name": "euler",
            "scheduler": "simple",
            "shift_high": 8.0,
            "shift_low": 8.0,
            "enhance": False,
            "upscale_model": "4xUltrasharp_4xUltrasharpV10.pt",
            "enhance_scale": 2.0,
            "enhance_steps": 20,
            "enhance_denoise": GENTLE_ENHANCE_DENOISE,
            "filename_prefix": "image/wan22_t2i",
            "clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
            "vae_name": "wan_2.1_vae.safetensors",
            "unet_high": "wan2.2_t2v_high_noise_14B_fp8_scaled.safetensors",
            "unet_low": "wan2.2_t2v_low_noise_14B_fp8_scaled.safetensors",
            **lora_defaults(LORA_KEYS_OF_BOTH_PASSES),
            **pose_transfer_defaults({
                "pose_unet_high": _installed_pose_model("high"),
                "pose_unet_low": _installed_pose_model("low"),
            }, control_mode=POSE),
        }

    def param_definitions(self) -> list[ParamDef]:
        defaults = self.default_params()
        return [
            ParamDef("positive_prompt", "Positive prompt", ParamType.STR, defaults["positive_prompt"], multiline=True),
            ParamDef("negative_prompt", "Negative prompt", ParamType.STR, defaults["negative_prompt"], multiline=True),
            *pose_transfer_rows(defaults, StructureModel(
                (model_dropdown("pose_unet_high", "Structure model (first pass)",
                                defaults["pose_unet_high"], "diffusion_models",
                                accepts=(WAN_FUN_CONTROL,), expert="high"),
                 model_dropdown("pose_unet_low", "Structure model (second pass)",
                                defaults["pose_unet_low"], "diffusion_models",
                                accepts=(WAN_FUN_CONTROL,), expert="low")),
                left_off=("controlnet_strength", "controlnet_end"))),
            ParamDef("noise_seed", "Seed", ParamType.SEED, defaults["noise_seed"]),
            ParamDef("width", "Width", ParamType.INT, defaults["width"], min_val=64, max_val=2048, step=16),
            ParamDef("height", "Height", ParamType.INT, defaults["height"], min_val=64, max_val=2048, step=16),
            ParamDef("steps", "Steps", ParamType.INT, defaults["steps"], min_val=1, max_val=50, good=(20, 30)),
            ParamDef("cfg", "Prompt strength", ParamType.FLOAT, defaults["cfg"], min_val=0.0, max_val=30.0, step=0.1, good=(3, 5)),
            wan_expert_shift_param(defaults),
            *wan_expert_lora_params(defaults, accepts=(WAN_T2V, WAN)),
            ParamDef("enhance", "Enhance (upscale + re-sample)", ParamType.BOOL, defaults["enhance"]),
            ParamDef("enhance_scale", "Upscale factor", ParamType.FLOAT, defaults["enhance_scale"],
                     min_val=1.0, max_val=4.0, step=0.25, good=(1.5, 2.0)),
            ParamDef("enhance_steps", "Enhance steps", ParamType.INT, defaults["enhance_steps"], min_val=1, max_val=100, good=(15, 25)),
            ParamDef("enhance_denoise", "Enhance redraw amount", ParamType.FLOAT, defaults["enhance_denoise"],
                     min_val=0.0, max_val=1.0, step=0.05, good=(0.1, 0.2)),
        ]

    @classmethod
    def _low_noise_nodes(cls, params: dict, prefix: str = "") -> dict:
        loras = cls._second_pass_loras(params, f"{prefix}4", prefix)
        return {
            **loras.nodes,
            f"{prefix}1": {
                "class_type": "CLIPLoader",
                "inputs": {
                    "clip_name": params["clip_name"],
                    "type": "wan",
                    "device": "default",
                },
            },
            f"{prefix}2": {
                "class_type": "VAELoader",
                "inputs": {"vae_name": params["vae_name"]},
            },
            f"{prefix}4": {
                "class_type": "UNETLoader",
                "inputs": {"unet_name": params["unet_low"], "weight_dtype": "default"},
            },
            f"{prefix}6": {
                "class_type": "ModelSamplingSD3",
                "inputs": {"model": loras.model, "shift": params["shift_low"]},
            },
        }

    @classmethod
    def _second_pass_loras(cls, params: dict, unet_id: str, prefix: str = ""):
        return cls.lora_chain(f"{prefix}lora_low", [unet_id, 0], picked_loras(params, SECOND_PASS_LORA_KEYS))

    def redraw_refs(self, params: dict, image_ref: list, positive: str,
                    negative: str) -> tuple[dict, NodeRefs]:
        prefix = SOURCE_MODEL_PREFIX
        clip_ref = [f"{prefix}1", 0]
        positive_id, negative_id = f"{prefix}positive", f"{prefix}negative"
        return {
            **self._low_noise_nodes(params, prefix),
            **prompt_conditioning(positive_id, clip_ref, positive),
            **prompt_conditioning(negative_id, clip_ref, negative),
        }, NodeRefs(image=image_ref, model=[f"{prefix}6", 0], positive=[positive_id, 0],
                    negative=[negative_id, 0], vae=[f"{prefix}2", 0], clip_ref=clip_ref)

    @staticmethod
    def _drawn_with(params: dict) -> dict:
        if not is_on(params):
            return params
        return {**params, "unet_high": params["pose_unet_high"],
                "unet_low": params["pose_unet_low"]}

    @staticmethod
    def _latent_and_prompts(params: dict) -> tuple[dict, list, list, list]:
        if not is_on(params):
            return {
                "9": {
                    "class_type": "EmptyHunyuanLatentVideo",
                    "inputs": {
                        "width": params["width"],
                        "height": params["height"],
                        "length": params["length"],
                        "batch_size": params["batch_size"],
                    },
                },
            }, ["9", 0], ["7", 0], ["8", 0]
        structure, map_ref = structure_map_nodes(params, params["width"], params["height"])
        return {
            **structure,
            "9": {
                "class_type": "Wan22FunControlToVideo",
                "inputs": {
                    "positive": ["7", 0],
                    "negative": ["8", 0],
                    "vae": ["2", 0],
                    "width": params["width"],
                    "height": params["height"],
                    "length": params["length"],
                    "batch_size": params["batch_size"],
                    "control_video": map_ref,
                },
            },
        }, ["9", 2], ["9", 0], ["9", 1]

    def _enhance_tail(self, params: dict) -> tuple[dict, list]:
        if not params.get("enhance"):
            return {}, ["13", 0]
        resampler: dict = {}
        model_ref = ["6", 0]
        if is_on(params):
            # WAN's pose models read the structure map with every step, and an enhance has none.
            loras = self._second_pass_loras(params, "enhance_unet", "enhance_")
            resampler = {
                "enhance_unet": {"class_type": "UNETLoader", "inputs": {
                    "unet_name": params["unet_low"], "weight_dtype": "default"}},
                **loras.nodes,
                "enhance_sampling": {"class_type": "ModelSamplingSD3", "inputs": {
                    "model": loras.model, "shift": params["shift_low"]}},
            }
            model_ref = ["enhance_sampling", 0]
        tail = self.enhance_image_nodes(
            NodeRefs(image=["13", 0], model=model_ref, positive=["7", 0],
                     negative=["8", 0], vae=["2", 0]),
            params,
        )
        return {**resampler, **tail.nodes}, tail.image

    def build_api_payload(self, params: dict) -> dict:
        half_steps = params["steps"] // 2
        drawn = self._drawn_with(params)
        latent_nodes, latent_ref, positive, negative = self._latent_and_prompts(params)
        enhance_nodes, enhanced_ref = self._enhance_tail(params)
        loras_high = self.lora_chain("lora_high", ["3", 0], picked_loras(params, FIRST_PASS_LORA_KEYS))
        return {
            **loras_high.nodes,
            **self._low_noise_nodes(drawn),
            "3": {
                "class_type": "UNETLoader",
                "inputs": {"unet_name": drawn["unet_high"], "weight_dtype": "default"},
            },
            "5": {
                "class_type": "ModelSamplingSD3",
                "inputs": {"model": loras_high.model, "shift": params["shift_high"]},
            },
            "7": {
                "class_type": "CLIPTextEncode",
                "inputs": {"clip": ["1", 0], "text": params["positive_prompt"]},
            },
            "8": {
                "class_type": "CLIPTextEncode",
                "inputs": {"clip": ["1", 0], "text": params["negative_prompt"]},
            },
            **latent_nodes,
            # WAN 2.2's high-noise expert has to run the stage that adds the noise and its low-noise
            # expert the stage after it: swapped, the render is ruined.
            "10": {
                "class_type": "KSamplerAdvanced",
                "inputs": {
                    "model": ["5", 0],
                    "positive": positive,
                    "negative": negative,
                    "latent_image": latent_ref,
                    "add_noise": "enable",
                    "noise_seed": params["noise_seed"],
                    "steps": params["steps"],
                    "cfg": params["cfg"],
                    "sampler_name": params["sampler_name"],
                    "scheduler": params["scheduler"],
                    "start_at_step": 0,
                    "end_at_step": half_steps,
                    "return_with_leftover_noise": "enable",
                },
            },
            "11": {
                "class_type": "KSamplerAdvanced",
                "inputs": {
                    "model": ["6", 0],
                    "positive": positive,
                    "negative": negative,
                    "latent_image": ["10", 0],
                    "add_noise": "disable",
                    "noise_seed": params["seed"],
                    "steps": params["steps"],
                    "cfg": params["cfg"],
                    "sampler_name": params["sampler_name"],
                    "scheduler": params["scheduler"],
                    "start_at_step": half_steps,
                    "end_at_step": 10000,
                    "return_with_leftover_noise": "disable",
                },
            },
            "12": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["11", 0], "vae": ["2", 0]},
            },
            "13": {
                "class_type": "ImageFromBatch",
                "inputs": {"image": ["12", 0], "batch_index": 0, "length": 1},
            },
            "14": {
                "class_type": "SaveImage",
                "inputs": {
                    "images": enhanced_ref,
                    "filename_prefix": params["filename_prefix"],
                },
            },
            **enhance_nodes,
            **self.base_save_node(self.base_output_node_id, ["13", 0], params),
        }
