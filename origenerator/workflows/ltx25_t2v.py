from __future__ import annotations

from origenerator.workflows.ltx25_i2v import SIZE_STEPS, Ltx25I2vWorkflow
from origenerator.workflows.video_start import StartsOnWordsAlone


class Ltx25T2vWorkflow(StartsOnWordsAlone, Ltx25I2vWorkflow):
    name = "ltx25_t2v"
    version = "v001"
    display_name = "T2V LTX-2.5"
    size_steps = SIZE_STEPS
    default_size = (512, 896)

    def start_and_small_size(self, params: dict) -> tuple[dict, list | None, tuple]:
        return {}, None, (params["width"] // 2, params["height"] // 2)
