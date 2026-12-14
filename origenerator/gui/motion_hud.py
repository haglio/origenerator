from __future__ import annotations

from collections.abc import Callable
from types import MappingProxyType

from funestra.said_to_either_app import SPEED_DOWN, SPEED_UP

from origenerator.gui.key_meaning import meaning_of

_SPEEDS = {"speed_down": False, "speed_up": True}
SPEED_PRESSES = MappingProxyType({"speed_down": SPEED_DOWN, "speed_up": SPEED_UP})


def _always() -> bool:
    return True


def apply_motion_key(robot_hand, key, *,
                     robot_hand_drives: Callable[[], bool] = _always,
                     playback_speed: Callable[[bool], object] | None = None) -> bool:
    return apply_motion(robot_hand, meaning_of(key),
                        robot_hand_drives=robot_hand_drives, playback_speed=playback_speed)


def apply_motion(robot_hand, action: str | None, *,
                 robot_hand_drives: Callable[[], bool] = _always,
                 playback_speed: Callable[[bool], object] | None = None) -> bool:
    if robot_hand is None or action is None:
        return False
    if action in _SPEEDS:
        if playback_speed is not None and not robot_hand_drives():
            playback_speed(_SPEEDS[action])
            return True
        action = SPEED_PRESSES[action]
    return robot_hand.press(action)
