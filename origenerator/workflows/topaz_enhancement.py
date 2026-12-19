from __future__ import annotations

from app_support import topaz

from origenerator.media import MediaType
from origenerator.workflows.base import ParamDef, WorkflowTemplate


class TopazEnhancement(WorkflowTemplate):
    name = topaz.AI_UPSCALE_ORIGENERATOR.name
    version = topaz.AI_UPSCALE_ORIGENERATOR.version
    display_name = "V2V Enhance"
    output_type = MediaType.VIDEO
    output_node_id = ""
    selectable = False
    generates_here = False

    def default_params(self) -> dict:
        return {}

    def param_definitions(self) -> list[ParamDef]:
        return []

    def build_api_payload(self, params: dict) -> dict:
        raise NotImplementedError("Topaz enhances a video in a program of its own, never ComfyUI")


TOPAZ_ENHANCEMENT = TopazEnhancement()
