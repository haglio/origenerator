from __future__ import annotations

from origenerator.media import ItemType
from origenerator.workflows.minimax_h3_i2v import MiniMaxH3I2vWorkflow


class MiniMaxH3LoopWorkflow(MiniMaxH3I2vWorkflow):
    name = "minimax_h3_loop"
    version = "v001"
    display_name = "I2V MiniMax H3 (Looping)"
    item_type = ItemType.FLICK
    ends_on_its_start_image = True

    def default_params(self) -> dict:
        return {**super().default_params(), "filename_prefix": "video/minimax_h3_loop"}
