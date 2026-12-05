from __future__ import annotations

from funestra.robot_hand import AMPLITUDE_STEP, CENTER_STEP, SPEED_STEP
from PySide6.QtCore import Qt


def apply_motion_key(motion, key) -> bool:
    if motion is None:
        return False
    if key == Qt.Key.Key_J:
        motion.adjust_speed(-SPEED_STEP)
    elif key == Qt.Key.Key_L:
        motion.adjust_speed(SPEED_STEP)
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
    elif key == Qt.Key.Key_Semicolon:
        motion.toggle_learned()
    else:
        return False
    return True
