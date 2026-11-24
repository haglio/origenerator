from __future__ import annotations

import os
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
from origenerator.workflows.lora_rows import (
    LORA_KEYS,
    lora_defaults,
    lora_rows,
    picked_loras,
    strength_key_of,
)
from origenerator.workflows.model_arch import KREA2
from origenerator.workflows.model_dropdowns import model_dropdown
from origenerator.workflows.model_files import POSE_LORA_FOLDER, list_pose_lora_files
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
from origenerator.workflows.prompt_readers import QWEN3VL


def _nothing_to_avoid(positive_ref: list) -> dict:
    return {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": positive_ref}}


def _negative_conditioning(negative_prompt: str) -> dict:
    if negative_prompt:
        return {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": negative_prompt}}
    return _nothing_to_avoid(["5", 0])


_POSE_LORA = os.path.join(POSE_LORA_FOLDER, "krea2_turbo_openpose_controlnet.safetensors")
_POSE_ONLY = "Krea 2's pose model reads only a pose, so Structure from is always pose here."
_HELD_THROUGHOUT = ("Krea 2's pose model holds the pose for the whole drawing, so Structure hold "
                    "does nothing here.")


def _reference_method(conditioning_ref: list) -> dict:
    return {"class_type": "FluxKontextMultiReferenceLatentMethod",
            "inputs": {"conditioning": conditioning_ref,
                       "reference_latents_method": "index_timestep_zero"}}


def _diffusion_model_loader(unet: str) -> dict:
    if unet.endswith(".gguf"):
        return {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": unet}}
    return {"class_type": "UNETLoader", "inputs": {"unet_name": unet, "weight_dtype": "default"}}


class Krea2T2iWorkflow(WorkflowTemplate):
    name = "krea2_t2i"
    version = "v002"
    display_name = "T2I Krea 2"
    output_type = MediaType.IMAGE
    model_keys = ("unet",)
    lora_keys = LORA_KEYS
    text_reader = QWEN3VL
    prompts_take_weights = False
    loras_keyed_only_when_named = LORA_KEYS[1:]
    keyed_only_when_on = (POSE_TRANSFER,)
    keyed_with_its_switch = MappingProxyType({POSE_TRANSFER: SWITCHED_KEYS})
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
            "width": 720,
            "height": 1280,
            "batch_size": 1,
            "sampler_name": "euler",
            "scheduler": "simple",
            "unet": "krea2_turbo_fp8_scaled.safetensors",
            **lora_defaults(LORA_KEYS),
            **pose_transfer_defaults({"controlnet": _POSE_LORA}, control_mode=POSE),
            "clip_name": "qwen3vl_4b_fp8_scaled.safetensors",
            "vae": "qwen_image_vae.safetensors",
            "enhance": False,
            "upscale_model": "4xFaceUpDAT.pth",
            "enhance_scale": 2.0,
            "enhance_steps": 20,
            "enhance_denoise": GENTLE_ENHANCE_DENOISE,
            "filename_prefix": "image/krea2_t2i",
        }

    def param_definitions(self) -> list[ParamDef]:
        defaults = self.default_params()
        return [
            ParamDef("positive_prompt", "Positive prompt", ParamType.STR, defaults["positive_prompt"], multiline=True),
            ParamDef("negative_prompt", "Negative prompt", ParamType.STR, defaults["negative_prompt"], multiline=True),
            model_dropdown("unet", "Model", defaults["unet"], "diffusion_models",
                         accepts=(KREA2,)),
            *lora_rows(defaults, LORA_KEYS, accepts=(KREA2,), beside_model="unet"),
            *pose_transfer_rows(defaults, StructureModel(
                (ParamDef("controlnet", "Structure model", ParamType.DROPDOWN, defaults["controlnet"],
                          options=list_pose_lora_files([defaults["controlnet"]], accepts=(KREA2,)),
                          folder="loras"),),
                from_choices=(POSE,),
                idle={"control_mode": _POSE_ONLY, "controlnet_end": _HELD_THROUGHOUT})),
            ParamDef("seed", "Seed", ParamType.SEED, defaults["seed"]),
            ParamDef("width", "Width", ParamType.INT, defaults["width"], min_val=512, max_val=2048, step=16),
            ParamDef("height", "Height", ParamType.INT, defaults["height"], min_val=512, max_val=2048, step=16),
            ParamDef("steps", "Steps", ParamType.INT, defaults["steps"], min_val=1, max_val=100, good=(8, 12)),
            ParamDef("cfg", "Prompt strength", ParamType.FLOAT, defaults["cfg"], min_val=0.0, max_val=10.0, step=0.1, good=(1.0, 3.5)),
            ParamDef("enhance", "Enhance (upscale + re-sample)", ParamType.BOOL, defaults["enhance"]),
            ParamDef("enhance_scale", "Upscale factor", ParamType.FLOAT, defaults["enhance_scale"],
                     min_val=1.0, max_val=4.0, step=0.25, good=(1.5, 2.0)),
            ParamDef("enhance_steps", "Enhance steps", ParamType.INT, defaults["enhance_steps"], min_val=1, max_val=100, good=(15, 25)),
            ParamDef("enhance_denoise", "Enhance redraw amount", ParamType.FLOAT, defaults["enhance_denoise"],
                     min_val=0.0, max_val=1.0, step=0.05, good=(0.1, 0.2)),
        ]

    def _model_nodes(self, params: dict, prefix: str = "") -> tuple[dict, list]:
        posed: dict = {}
        model_ref = [f"{prefix}1", 0]
        if is_on(params):
            posed = {
                f"{prefix}pose_patch": {"class_type": "Krea2OstrisEditModelPatch",
                                        "inputs": {"model": model_ref, "kv_cache": False}},
                f"{prefix}pose_lora": {"class_type": "LoraLoaderModelOnly", "inputs": {
                    "model": [f"{prefix}pose_patch", 0], "lora_name": params["controlnet"],
                    "strength_model": params["controlnet_strength"]}},
            }
            model_ref = [f"{prefix}pose_lora", 0]
        # A Krea 2 LoRA trains the diffusion model alone and leaves its prompt reader as it is.
        loras = self.lora_chain(f"{prefix}4", model_ref, picked_loras(params, LORA_KEYS))
        return {
            **posed,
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

    def redraw_refs(self, params: dict, image_ref: list, positive: str,
                    negative: str) -> tuple[dict, NodeRefs]:
        prefix = SOURCE_MODEL_PREFIX
        nodes, model_ref = self._model_nodes({**params, POSE_TRANSFER: False}, prefix)
        clip_ref = [f"{prefix}2", 0]
        positive_ref = [f"{prefix}positive", 0]
        negative_id = f"{prefix}negative"
        return {
            **nodes,
            **prompt_conditioning(positive_ref[0], clip_ref, positive),
            **(prompt_conditioning(negative_id, clip_ref, negative) if negative
               else {negative_id: _nothing_to_avoid(positive_ref)}),
        }, NodeRefs(image=image_ref, model=model_ref, positive=positive_ref,
                    negative=[negative_id, 0], vae=[f"{prefix}3", 0], clip_ref=clip_ref)

    @staticmethod
    def _prompted(params: dict) -> tuple[dict, list, list]:
        if not is_on(params):
            return {
                "5": {"class_type": "CLIPTextEncode",
                      "inputs": {"clip": ["2", 0], "text": params["positive_prompt"]}},
                "6": _negative_conditioning(params["negative_prompt"]),
            }, ["5", 0], ["6", 0]
        structure, map_ref = structure_map_nodes(
            {**params, "control_mode": POSE}, params["width"], params["height"])

        def encoded(node_id: str, text: str) -> dict:
            return {node_id: {"class_type": "TextEncodeKrea2OstrisEdit", "inputs": {
                "clip": ["2", 0], "prompt": text, "vae": ["3", 0], "image1": map_ref}}}

        negative = (encoded("6", params["negative_prompt"]) if params["negative_prompt"]
                    else {"6": _nothing_to_avoid(["5", 0])})
        return {
            **structure,
            **encoded("5", params["positive_prompt"]),
            **negative,
            "pose_positive": _reference_method(["5", 0]),
            "pose_negative": _reference_method(["6", 0]),
        }, ["pose_positive", 0], ["pose_negative", 0]

    def build_api_payload(self, params: dict) -> dict:
        model_nodes, model_ref = self._model_nodes(params)
        prompted, positive, negative = self._prompted(params)
        tail: dict = {}
        saved_ref = ["9", 0]
        if params.get("enhance"):
            enhanced = self.enhance_image_nodes(
                NodeRefs(image=["9", 0], model=model_ref, positive=positive,
                         negative=negative, vae=["3", 0]),
                params,
            )
            tail, saved_ref = enhanced.nodes, enhanced.image
        return {
            **model_nodes,
            **prompted,
            "7": {
                "class_type": "EmptyLatentImage",
                "inputs": {
                    "width": params["width"],
                    "height": params["height"],
                    "batch_size": params["batch_size"],
                },
            },
            "8": {
                "class_type": "KSampler",
                "inputs": {
                    "model": model_ref,
                    "positive": positive,
                    "negative": negative,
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
            **self.base_save_node(self.base_output_node_id, ["9", 0], params),
        }
