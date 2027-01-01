from __future__ import annotations

from origenerator.workflows.frame_rate import FRAMES_PER_STEP as WAN_FRAMES_PER_STEP
from origenerator.workflows.frame_rate import NATIVE_FPS
from origenerator.workflows.ltx25_i2v import FRAMES_PER_STEP as LTX_FRAMES_PER_STEP
from origenerator.workflows.ltx25_i2v import LTX_FPS
from origenerator.workflows.minimax_h3_i2v import FRAMES_PER_STEP as H3_FRAMES_PER_STEP
from origenerator.workflows.minimax_h3_i2v import H3_FPS
from origenerator.workflows.video_writer import VIDEO_WRITER

WAN_MOMENTS_A_SECOND = NATIVE_FPS / WAN_FRAMES_PER_STEP
_H3_MOMENTS_PER_STEP = 5
_BY_THE_NODE_THAT_SIZES_THE_VIDEO = {
    "EmptyLTXVLatentVideo": LTX_FPS / LTX_FRAMES_PER_STEP,
    "MiniMaxH3ImageToVideo": H3_FPS * _H3_MOMENTS_PER_STEP / H3_FRAMES_PER_STEP,
}


def moments_a_second(payload: dict) -> float | None:
    kinds = {node.get("class_type") for node in payload.values()}
    if VIDEO_WRITER not in kinds:
        return None
    return next((rate for kind, rate in _BY_THE_NODE_THAT_SIZES_THE_VIDEO.items() if kind in kinds),
                WAN_MOMENTS_A_SECOND)
