from __future__ import annotations

from dataclasses import replace

from origenerator.media import ItemType
from origenerator.workflows.base import ParamDef
from origenerator.workflows.duration import flick_lengths
from origenerator.workflows.minimax_h3_i2v import (
    FRAMES_PER_STEP,
    H3_FPS,
    LONGEST_IT_WAS_TRAINED_ON,
    MiniMaxH3I2vWorkflow,
    frames_on_the_models_steps,
)

_SHORTEST_HALF = 22
_SHORTEST_FLICK = _SHORTEST_HALF + _SHORTEST_HALF - 1


class MiniMaxH3LoopWorkflow(MiniMaxH3I2vWorkflow):
    name = "minimax_h3_loop"
    version = "v002"
    display_name = "I2V MiniMax H3 (Looping)"
    item_type = ItemType.FLICK
    ends_on_its_start_image = True

    def default_params(self) -> dict:
        return {**super().default_params(), "frame_count": _SHORTEST_FLICK,
                "filename_prefix": "video/minimax_h3_loop"}

    def param_definitions(self) -> list[ParamDef]:
        lengths = flick_lengths(_SHORTEST_FLICK, FRAMES_PER_STEP, H3_FPS)
        return [replace(pd, good=None, min_val=_SHORTEST_FLICK, options=lengths, unit="frames", shown_in_seconds_at=None)
                if pd.key == "frame_count" else pd
                for pd in super().param_definitions()]

    @staticmethod
    def segment_lengths(frame_count: int) -> list[int]:
        half = (frame_count + 1) // 2 - (FRAMES_PER_STEP - 1)
        back = frames_on_the_models_steps(max(_SHORTEST_HALF, min(half, LONGEST_IT_WAS_TRAINED_ON)))
        out = max(_SHORTEST_HALF, frame_count - back + 1)
        return [*MiniMaxH3I2vWorkflow.segment_lengths(out), back]
