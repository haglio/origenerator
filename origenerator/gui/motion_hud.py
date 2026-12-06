from __future__ import annotations

from collections.abc import Callable

from origenerator.gui.key_meaning import meaning_of

_SPEEDS = {"speed_down": False, "speed_up": True}
_MOVES = {
    "robot_hand_amplitude_down": ("adjust_amplitude", -10),
    "robot_hand_amplitude_up": ("adjust_amplitude", 10),
    "robot_hand_center_down": ("adjust_center", -5),
    "robot_hand_center_up": ("adjust_center", 5),
    "robot_hand_cycle_shape": ("cycle_shape",),
}


def _always() -> bool:
    return True


def apply_motion_key(motion, key, *, on_drive_toggle=None,
                     robot_hand_drives: Callable[[], bool] = _always,
                     playback_speed: Callable[[bool], object] | None = None) -> bool:
    return apply_motion(motion, meaning_of(key), on_drive_toggle=on_drive_toggle,
                        robot_hand_drives=robot_hand_drives, playback_speed=playback_speed)


def apply_motion(motion, action: str | None, *, on_drive_toggle=None,
                 robot_hand_drives: Callable[[], bool] = _always,
                 playback_speed: Callable[[bool], object] | None = None) -> bool:
    if motion is None:
        return False
    if action == "enter_omnipause":
        (on_drive_toggle or motion.toggle)()
    elif action in _SPEEDS:
        faster = _SPEEDS[action]
        if playback_speed is not None and not robot_hand_drives():
            playback_speed(faster)
        else:
            motion.adjust_speed(5 if faster else -5)
    elif action in _MOVES:
        verb, *amount = _MOVES[action]
        getattr(motion, verb)(*amount)
    else:
        return False
    return True
