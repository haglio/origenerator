from __future__ import annotations

from origenerator.workflows.minimax_h3_i2v import SIZE_STEPS, MiniMaxH3I2vWorkflow
from origenerator.workflows.video_start import StartsOnWordsAlone


class MiniMaxH3T2vWorkflow(StartsOnWordsAlone, MiniMaxH3I2vWorkflow):
    name = "minimax_h3_t2v"
    version = "v001"
    display_name = "T2V MiniMax H3"
    size_steps = SIZE_STEPS
    default_size = (576, 1024)

    def start_and_size(self, params: dict) -> tuple[dict, list | None, tuple[int, int]]:
        return {}, None, (params["width"], params["height"])
