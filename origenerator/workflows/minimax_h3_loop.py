from __future__ import annotations

from dataclasses import replace

from origenerator.media import ItemType
from origenerator.workflows import wan22_flf2v_loop
from origenerator.workflows.base import ParamDef
from origenerator.workflows.minimax_h3_i2v import (
    H3_FPS,
    MiniMaxH3I2vWorkflow,
    frames_on_the_models_steps,
)


def _as_long_as_a_looping_wan_flick() -> int:
    wan = wan22_flf2v_loop.Wan22Flf2vLoopWorkflow().default_params()
    return frames_on_the_models_steps(int(wan["frame_count"] / wan["frame_rate"] * H3_FPS))


class MiniMaxH3LoopWorkflow(MiniMaxH3I2vWorkflow):
    name = "minimax_h3_loop"
    version = "v001"
    display_name = "I2V MiniMax H3 (Looping)"
    item_type = ItemType.FLICK
    ends_on_its_start_image = True

    def default_params(self) -> dict:
        return {**super().default_params(), "frame_count": _as_long_as_a_looping_wan_flick(),
                "filename_prefix": "video/minimax_h3_loop"}

    def param_definitions(self) -> list[ParamDef]:
        return [replace(pd, good=None) if pd.key == "frame_count" else pd for pd in super().param_definitions()]
