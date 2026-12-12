from __future__ import annotations

from origenerator.workflows.base import ParamDef, ParamType, width_and_height_rows


class StartsOnAnImage:
    @staticmethod
    def start_rows(defaults: dict) -> list[ParamDef]:
        return [ParamDef("input_image", "Start image", ParamType.IMAGE, defaults["input_image"])]

    @staticmethod
    def size_rows(_defaults: dict) -> list[ParamDef]:
        return []


class StartsOnWordsAlone:
    derives_size_from_input = False
    size_steps: int
    default_size: tuple[int, int]

    def default_params(self) -> dict:
        from_an_image = super().default_params()
        del from_an_image["input_image"]
        width, height = self.default_size
        return {**from_an_image, "width": width, "height": height, "filename_prefix": f"video/{self.name}"}

    @staticmethod
    def start_rows(_defaults: dict) -> list[ParamDef]:
        return []

    def size_rows(self, defaults: dict) -> list[ParamDef]:
        return width_and_height_rows(defaults, step=self.size_steps)

    def derived_display_size(self, _params: dict) -> None:
        return None
