from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from origenerator.media import MediaType
from origenerator.workflows.base import (
    GENTLE_ENHANCE_DENOISE,
    SOURCE_MODEL_PREFIX,
    ParamDef,
    ParamType,
    WorkflowTemplate,
    prompt_conditioning,
)
from origenerator.workflows.lora_rows import (
    LORA_KEYS,
    lora_defaults,
    lora_rows,
    picked_loras,
    strength_key_of,
)
from origenerator.workflows.model_arch import KREA2
from origenerator.workflows.model_dropdowns import model_dropdown
from origenerator.workflows.parts import NodeRefs
from origenerator.workflows.prompt_readers import QWEN3VL


def prompts_read(positive_id: str, negative_id: str, positive: str, negative: str,
                 read: Callable[[str, str], dict]) -> dict:
    nothing_to_avoid = {"class_type": "ConditioningZeroOut",
                        "inputs": {"conditioning": [positive_id, 0]}}
    return {
        **read(positive_id, positive),
        **(read(negative_id, negative) if negative else {negative_id: nothing_to_avoid}),
    }


def _diffusion_model_loader(unet: str) -> dict:
    if unet.endswith(".gguf"):
        return {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": unet}}
    return {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}}


class Krea2Workflow(WorkflowTemplate):
    output_type = MediaType.IMAGE
    model_keys = ("unet",)
    lora_keys = LORA_KEYS
    text_reader = QWEN3VL
    loras_keyed_only_when_named = LORA_KEYS[1:]
    extra_enhance_keys = ("upscale_model",)
    redraw_model_key = "unet"
    redraw_keys = ("unet", "clip_name", "vae", "cfg", "sampler_name", "scheduler", *LORA_KEYS,
                   *map(strength_key_of, LORA_KEYS))
    output_node_id = "10"
    base_output_node_id = "11"

    def default_params(self) -> dict:
        return {
            "positive_prompt": "",
            "negative_prompt": "",
            "seed": 0,
            # Krea 2 Turbo is step-distilled: eight steps at a prompt strength of 1.
            "steps": 8,
            "cfg": 1.0,
            "batch_size": 1,
            "sampler_name": "euler",
            "scheduler": "simple",
            "unet": "krea2_turbo_fp8_scaled.safetensors",
            **lora_defaults(LORA_KEYS),
            "clip_name": "qwen3vl_4b_fp8_scaled.safetensors",
            "vae": "qwen_image_vae.safetensors",
            "enhance": False,
            "upscale_model": "4xFaceUpDAT.pth",
            "enhance_scale": 2.0,
            "enhance_steps": 20,
            "enhance_denoise": GENTLE_ENHANCE_DENOISE,
            "filename_prefix": f"image/{self.name}",
        }

    @staticmethod
    def prompt_rows(defaults: dict) -> list[ParamDef]:
        return [
            ParamDef("positive_prompt", "Positive prompt", ParamType.STR, defaults["positive_prompt"], multiline=True),
            ParamDef("negative_prompt", "Negative prompt", ParamType.STR, defaults["negative_prompt"], multiline=True),
        ]

    @staticmethod
    def model_rows(defaults: dict) -> list[ParamDef]:
        return [
            model_dropdown("unet", "Model", defaults["unet"], "diffusion_models",
                         accepts=(KREA2,)),
            *lora_rows(defaults, LORA_KEYS, accepts=(KREA2,), beside_model="unet"),
        ]

    @staticmethod
    def sampling_rows(defaults: dict) -> list[ParamDef]:
        return [
            ParamDef("steps", "Steps", ParamType.INT, defaults["steps"], min_val=1, max_val=100, good=(8, 12)),
            ParamDef("cfg", "Prompt strength", ParamType.FLOAT, defaults["cfg"], min_val=0.0, max_val=10.0, step=0.1, good=(1.0, 3.5)),
            ParamDef("enhance", "Enhance (upscale + re-sample)", ParamType.BOOL, defaults["enhance"]),
            ParamDef("enhance_scale", "Upscale factor", ParamType.FLOAT, defaults["enhance_scale"],
                     min_val=1.0, max_val=4.0, step=0.25, good=(1.5, 2.0)),
            ParamDef("enhance_steps", "Enhance steps", ParamType.INT, defaults["enhance_steps"], min_val=1, max_val=100, good=(15, 25)),
            ParamDef("enhance_denoise", "Enhance redraw amount", ParamType.FLOAT, defaults["enhance_denoise"],
                     min_val=0.0, max_val=1.0, step=0.05, good=(0.1, 0.2)),
        ]

    def before_the_loras(self, _params: dict, _prefix: str, model_ref: list) -> tuple[dict, list]:
        return {}, model_ref

    def model_nodes(self, params: dict, prefix: str = "") -> tuple[dict, list]:
        added, model_ref = self.before_the_loras(params, prefix, [f"{prefix}1", 0])
        # A Krea 2 LoRA trains the diffusion model alone and leaves its prompt reader as it is.
        loras = self.lora_chain(f"{prefix}4", model_ref, picked_loras(params, LORA_KEYS))
        return {
            **added,
            f"{prefix}1": _diffusion_model_loader(params["unet"]),
            f"{prefix}2": {
                "class_type": "CLIPLoader",
                "inputs": {"clip_name": params["clip_name"], "type": "krea2", "device": "default"},
            },
            f"{prefix}3": {
                "class_type": "VAELoader",
                "inputs": {"vae_name": params["vae"]},
            },
            **loras.nodes,
        }, loras.model

    @staticmethod
    def prompt_nodes(prefix: str, positive: str, negative: str) -> tuple[dict, list, list]:
        positive_id, negative_id = f"{prefix}positive", f"{prefix}negative"

        def read_by_its_boxes(node_id: str, text: str) -> dict:
            return prompt_conditioning(node_id, [f"{prefix}2", 0], text)

        return (prompts_read(positive_id, negative_id, positive, negative, read_by_its_boxes),
                [positive_id, 0], [negative_id, 0])

    def redraw_refs(self, params: dict, image_ref: list, positive: str,
                    negative: str) -> tuple[dict, NodeRefs]:
        prefix = SOURCE_MODEL_PREFIX
        nodes, model_ref = self.model_nodes(params, prefix)
        prompted, positive_ref, negative_ref = self.prompt_nodes(prefix, positive, negative)
        return {**nodes, **prompted}, NodeRefs(
            image=image_ref, model=model_ref, positive=positive_ref, negative=negative_ref,
            vae=[f"{prefix}3", 0], clip_ref=[f"{prefix}2", 0])

    def sampled_and_saved(self, params: dict, sampled_with: NodeRefs,
                          enhanced_with: NodeRefs) -> dict:
        tail: dict = {}
        decoded = saved_ref = ["9", 0]
        if params.get("enhance"):
            enhanced = self.enhance_image_nodes(replace(enhanced_with, image=decoded), params)
            tail, saved_ref = enhanced.nodes, enhanced.image
        return {
            "8": {
                "class_type": "KSampler",
                "inputs": {
                    "model": sampled_with.model,
                    "positive": sampled_with.positive,
                    "negative": sampled_with.negative,
                    "latent_image": ["7", 0],
                    "seed": params["seed"],
                    "steps": params["steps"],
                    "cfg": params["cfg"],
                    "sampler_name": params["sampler_name"],
                    "scheduler": params["scheduler"],
                    "denoise": 1.0,
                },
            },
            "9": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["8", 0], "vae": ["3", 0]},
            },
            **tail,
            "10": {
                "class_type": "SaveImage",
                "inputs": {
                    "images": saved_ref,
                    "filename_prefix": params["filename_prefix"],
                },
            },
            **self.base_save_node(self.base_output_node_id, decoded, params),
        }
