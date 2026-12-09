from __future__ import annotations

from origenerator.workflows.base import ParamDef, width_and_height_rows
from origenerator.workflows.ltx25_i2v import SIZE_STEPS, Ltx25I2vWorkflow


class Ltx25T2vWorkflow(Ltx25I2vWorkflow):
    name = "ltx25_t2v"
    version = "v001"
    display_name = "T2V LTX-2.5"
    derives_size_from_input = False

    def default_params(self) -> dict:
        from_an_image = super().default_params()
        del from_an_image["input_image"]
        return {**from_an_image, "width": 512, "height": 896, "filename_prefix": "video/ltx25_t2v"}

    @staticmethod
    def start_rows(_defaults: dict) -> list[ParamDef]:
        return []

    @staticmethod
    def size_rows(defaults: dict) -> list[ParamDef]:
        return width_and_height_rows(defaults, step=SIZE_STEPS)

    def derived_display_size(self, params: dict) -> tuple[int, int] | None:
        return None

    def start_and_small_size(self, params: dict) -> tuple[dict, list | None, tuple]:
        return {}, None, (params["width"] // 2, params["height"] // 2)
