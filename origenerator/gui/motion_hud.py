from __future__ import annotations

from collections.abc import Callable

from funestra.robot_hand import AMPLITUDE_STEP, CENTER_STEP, SPEED_STEP

from origenerator.gui.key_meaning import meaning_of

_SPEEDS = {"speed_down": False, "speed_up": True}
_MOVES = {
    "robot_hand_amplitude_down": ("adjust_amplitude", -AMPLITUDE_STEP),
    "robot_hand_amplitude_up": ("adjust_amplitude", AMPLITUDE_STEP),
    "robot_hand_center_down": ("adjust_center", -CENTER_STEP),
    "robot_hand_center_up": ("adjust_center", CENTER_STEP),
    "robot_hand_cycle_shape": ("cycle_shape",),
}


def _always() -> bool:
    return True


def apply_motion_key(motion, key, *,
                     robot_hand_drives: Callable[[], bool] = _always,
                     playback_speed: Callable[[bool], object] | None = None) -> bool:
    return apply_motion(motion, meaning_of(key),
                        robot_hand_drives=robot_hand_drives, playback_speed=playback_speed)


def apply_motion(motion, action: str | None, *,
                 robot_hand_drives: Callable[[], bool] = _always,
                 playback_speed: Callable[[bool], object] | None = None) -> bool:
    if motion is None:
        return False
    if action in _SPEEDS:
        faster = _SPEEDS[action]
        if playback_speed is not None and not robot_hand_drives():
            playback_speed(faster)
        else:
            motion.adjust_speed(SPEED_STEP if faster else -SPEED_STEP)
    elif action in _MOVES:
        verb, *amount = _MOVES[action]
        getattr(motion, verb)(*amount)
    else:
        return False
    return True
