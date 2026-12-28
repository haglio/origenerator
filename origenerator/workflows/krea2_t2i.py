from __future__ import annotations

import os
from types import MappingProxyType

from origenerator.box_breaks import unboxed
from origenerator.workflows.base import ParamDef, ParamType, prompt_conditioning
from origenerator.workflows.krea2_model import Krea2Workflow, prompts_read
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


def _read_whole(node_id: str, text: str) -> dict:
    return prompt_conditioning(node_id, ["2", 0], unboxed(text))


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
        patch_id = f"{prefix}pose_patch"
        posed = self.lora_chain(f"{prefix}pose_lora", [patch_id, 0],
                                [(params["controlnet"], params["controlnet_strength"])])
        return {
            patch_id: {"class_type": "Krea2OstrisEditModelPatch",
                       "inputs": {"model": model_ref, "kv_cache": True}},
            **posed.nodes,
        }, posed.model

    def redraw_refs(self, params: dict, image_ref: list, positive: str,
                    negative: str) -> tuple[dict, NodeRefs]:
        return super().redraw_refs({**params, POSE_TRANSFER: False}, image_ref, positive, negative)

    @staticmethod
    def _prompted(params: dict) -> tuple[dict, list, list]:
        prompts = ("5", "6", params["positive_prompt"], params["negative_prompt"])
        if not is_on(params):
            return prompts_read(*prompts, _read_whole), ["5", 0], ["6", 0]
        structure, map_ref = structure_map_nodes(
            {**params, "control_mode": POSE}, params["width"], params["height"])

        def read_beside_the_map(node_id: str, text: str) -> dict:
            return {node_id: {"class_type": "TextEncodeKrea2OstrisEdit", "inputs": {
                "clip": ["2", 0], "prompt": text, "vae": ["3", 0], "image1": map_ref}}}

        return {
            **structure,
            **prompts_read(*prompts, read_beside_the_map),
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
