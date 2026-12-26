from __future__ import annotations

import os
from dataclasses import replace

from origenerator.workflows.base import ParamDef, ParamType
from origenerator.workflows.derived_size import measure_derived_size
from origenerator.workflows.krea2_model import Krea2Workflow
from origenerator.workflows.model_files import EDIT_LORA_FOLDER
from origenerator.workflows.parts import NodeRefs

ADD_PERSON = "krea2_add_person"
_MEGAPIXELS = 1.0
_HOLD_TO_IMAGE_ITS_PAGE_RECOMMENDS = 4.0
_TOLD_TO_ADD_THEM = "Add this person to the image and keep everything else in it the same: "


class Krea2AddPersonWorkflow(Krea2Workflow):
    name = ADD_PERSON
    version = "v001"
    display_name = "I2I Krea 2 (Add a Person)"
    derives_size_from_input = True
    takes_only_ai_images = True

    def default_params(self) -> dict:
        return {
            **super().default_params(),
            "input_image": "",
            "edit_lora": os.path.join(EDIT_LORA_FOLDER, "krea2_general_edit_v2.safetensors"),
            "edit_lora_strength": 1.0,
            "hold_to_image": _HOLD_TO_IMAGE_ITS_PAGE_RECOMMENDS,
        }

    def param_definitions(self) -> list[ParamDef]:
        defaults = self.default_params()
        return [
            ParamDef("input_image", "Image", ParamType.IMAGE, defaults["input_image"]),
            *self.prompt_rows(defaults),
            *self.model_rows(defaults),
            ParamDef("seed", "Seed", ParamType.SEED, defaults["seed"]),
            *self.sampling_rows(defaults),
        ]

    def derived_display_size(self, params: dict) -> tuple[int, int] | None:
        return measure_derived_size(params.get("input_image", ""), _MEGAPIXELS)

    def build_api_payload(self, params: dict) -> dict:
        model_nodes, model_ref = self.model_nodes(params)
        sized = self.image_size_nodes(["image", 0], params, _MEGAPIXELS)

        def read_beside_the_image(text: str) -> dict:
            return {"class_type": "Krea2EditGroundedEncode",
                    "inputs": {"clip": ["2", 0], "prompt": text, "image": sized.image}}

        prompted, positive, negative = self.prompt_nodes(
            "", params["positive_prompt"], params["negative_prompt"])
        plain = NodeRefs(image=sized.image, model=model_ref, positive=positive,
                         negative=negative, vae=["3", 0])
        edited = replace(plain, model=["edit", 0], positive=["5", 0], negative=["6", 0])
        return {
            **model_nodes,
            "image": {"class_type": "LoadImage", "inputs": {"image": params["input_image"]}},
            **sized.nodes,
            "image_latent": {"class_type": "VAEEncode",
                             "inputs": {"pixels": sized.image, "vae": ["3", 0]}},
            "edit_lora": {"class_type": "LoraLoaderModelOnly", "inputs": {
                "model": model_ref, "lora_name": params["edit_lora"],
                "strength_model": params["edit_lora_strength"]}},
            "edit": {"class_type": "Krea2EditModelPatch", "inputs": {
                "model": ["edit_lora", 0], "source_latent": ["image_latent", 0],
                "source_image": sized.image, "vae": ["3", 0], "target_latent": ["7", 0],
                "ref_boost": params["hold_to_image"]}},
            "5": read_beside_the_image(_TOLD_TO_ADD_THEM + params["positive_prompt"]),
            "6": read_beside_the_image(params["negative_prompt"]),
            "7": {"class_type": "EmptySD3LatentImage", "inputs": {
                "width": sized.width, "height": sized.height, "batch_size": params["batch_size"]}},
            **(prompted if params.get("enhance") else {}),
            **self.sampled_and_saved(params, edited, enhanced_with=plain),
        }
