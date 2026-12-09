from __future__ import annotations

from origenerator.workflows.base import ParamDef, width_and_height_rows
from origenerator.workflows.minimax_h3_i2v import SIZE_STEPS, MiniMaxH3I2vWorkflow


class MiniMaxH3T2vWorkflow(MiniMaxH3I2vWorkflow):
    name = "minimax_h3_t2v"
    version = "v001"
    display_name = "T2V MiniMax H3"
    derives_size_from_input = False

    def default_params(self) -> dict:
        from_an_image = super().default_params()
        del from_an_image["input_image"]
        return {**from_an_image, "width": 576, "height": 1024, "filename_prefix": "video/minimax_h3_t2v"}

    @staticmethod
    def start_rows(_defaults: dict) -> list[ParamDef]:
        return []

    @staticmethod
    def size_rows(defaults: dict) -> list[ParamDef]:
        return width_and_height_rows(defaults, step=SIZE_STEPS)

    def derived_display_size(self, params: dict) -> tuple[int, int] | None:
        return None

    def start_and_size(self, params: dict) -> tuple[dict, list | None, tuple[int, int]]:
        return {}, None, (params["width"], params["height"])
