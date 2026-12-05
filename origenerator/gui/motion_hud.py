from __future__ import annotations

from collections.abc import Callable

from funestra.robot_hand import AMPLITUDE_STEP, CENTER_STEP, SPEED_STEP
from PySide6.QtCore import Qt

_SPEED_KEYS = {Qt.Key.Key_J: False, Qt.Key.Key_L: True}



def _always() -> bool:
    return True


def apply_motion_key(motion, key, *,
                     robot_hand_drives: Callable[[], bool] = _always,
                     playback_speed: Callable[[bool], object] | None = None) -> bool:
    if motion is None:
        return False
    if key in _SPEED_KEYS:
        faster = _SPEED_KEYS[key]
        if playback_speed is not None and not robot_hand_drives():
            playback_speed(faster)
        else:
            motion.adjust_speed(SPEED_STEP if faster else -SPEED_STEP)
    elif key == Qt.Key.Key_7:
        motion.adjust_amplitude(-AMPLITUDE_STEP)
    elif key == Qt.Key.Key_9:
        motion.adjust_amplitude(AMPLITUDE_STEP)
    elif key == Qt.Key.Key_U:
        motion.adjust_center(-CENTER_STEP)
    elif key == Qt.Key.Key_O:
        motion.adjust_center(CENTER_STEP)
    elif key == Qt.Key.Key_I:
        motion.cycle_shape()
    else:
        return False
    return True
