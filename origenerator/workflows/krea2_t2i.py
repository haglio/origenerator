from __future__ import annotations

import os
from types import MappingProxyType

from origenerator.workflows.base import ParamDef, ParamType
from origenerator.workflows.krea2_model import Krea2Workflow, nothing_to_avoid
from origenerator.workflows.model_arch import KREA2
from origenerator.workflows.model_files import (
    POSE_LORA_FOLDER,
    list_pose_lora_files,
)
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


def _negative_conditioning(negative_prompt: str) -> dict:
    if negative_prompt:
        return {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": negative_prompt}}
    return nothing_to_avoid(["5", 0])


_POSE_LORA = os.path.join(POSE_LORA_FOLDER, "krea2_turbo_openpose_controlnet.safetensors")


def _reference_method(conditioning_ref: list) -> dict:
    return {"class_type": "FluxKontextMultiReferenceLatentMethod",
            "inputs": {"conditioning": conditioning_ref,
                       "reference_latents_method": "index_timestep_zero"}}


class Krea2T2iWorkflow(Krea2Workflow):
    name = "krea2_t2i"
    version = "v002"
    display_name = "T2I Krea 2"
    keyed_only_when_on = (POSE_TRANSFER,)
    keyed_with_its_switch = MappingProxyType({POSE_TRANSFER: SWITCHED_KEYS})

    def default_params(self) -> dict:
        return {
            **super().default_params(),
            "width": 720,
            "height": 1280,
            **pose_transfer_defaults({"controlnet": _POSE_LORA}, control_mode=POSE, strength=1.0),
        }

    def param_definitions(self) -> list[ParamDef]:
        defaults = self.default_params()
        return [
            *self.prompt_rows(defaults),
            *self.model_rows(defaults),
            *pose_transfer_rows(defaults, StructureModel(
                (ParamDef("controlnet", "Structure model", ParamType.DROPDOWN, defaults["controlnet"],
                          options=list_pose_lora_files([defaults["controlnet"]], accepts=(KREA2,)),
                          folder="loras"),),
                from_choices=(POSE,),
                left_off=("control_mode", "controlnet_end"),
                good_strength=(0.5, 1.0))),
            ParamDef("seed", "Seed", ParamType.SEED, defaults["seed"]),
            ParamDef("width", "Width", ParamType.INT, defaults["width"], min_val=512, max_val=2048, step=16),
            ParamDef("height", "Height", ParamType.INT, defaults["height"], min_val=512, max_val=2048, step=16),
            *self.sampling_rows(defaults),
        ]

    def before_the_loras(self, params: dict, prefix: str, model_ref: list) -> tuple[dict, list]:
        if not is_on(params):
            return {}, model_ref
        return {
            f"{prefix}pose_patch": {"class_type": "Krea2OstrisEditModelPatch",
                                    "inputs": {"model": model_ref, "kv_cache": True}},
            f"{prefix}pose_lora": {"class_type": "LoraLoaderModelOnly", "inputs": {
                "model": [f"{prefix}pose_patch", 0], "lora_name": params["controlnet"],
                "strength_model": params["controlnet_strength"]}},
        }, [f"{prefix}pose_lora", 0]

    def redraw_refs(self, params: dict, image_ref: list, positive: str,
                    negative: str) -> tuple[dict, NodeRefs]:
        return super().redraw_refs({**params, POSE_TRANSFER: False}, image_ref, positive, negative)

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
                    else {"6": nothing_to_avoid(["5", 0])})
        return {
            **structure,
            **encoded("5", params["positive_prompt"]),
            **negative,
            "pose_positive": _reference_method(["5", 0]),
            "pose_negative": _reference_method(["6", 0]),
        }, ["pose_positive", 0], ["pose_negative", 0]

    def build_api_payload(self, params: dict) -> dict:
        model_nodes, model_ref = self.model_nodes(params)
        prompted, positive, negative = self._prompted(params)
        refs = NodeRefs(image=["9", 0], model=model_ref, positive=positive, negative=negative,
                        vae=["3", 0])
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
            **self.sampled_and_saved(params, refs, enhanced_with=refs),
        }
