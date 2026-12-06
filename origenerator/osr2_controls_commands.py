from __future__ import annotations

from typing import NamedTuple

from funestra import drive_layout
from funestra.robot_hand import within_full_intensity

ROBOT_HAND = "robot_hand_"

AXES = (drive_layout.AMPLITUDE, drive_layout.CENTER, drive_layout.SPEED)


class Level(NamedTuple):
    axis: str
    value: int


def level_asked_for(action: str) -> Level | None:
    if not action.startswith(ROBOT_HAND):
        return None
    axis, _, value = action.removeprefix(ROBOT_HAND).rpartition("_")
    if axis in AXES and value.isdigit():
        return Level(axis, int(value))
    return None


def max_intensity_asked_for(action: str) -> int | None:
    value = action.removeprefix(f"{drive_layout.MAX_INTENSITY}_")
    if value != action and value.isdigit():
        return int(value)
    return None


def max_intensity_said(level: int) -> str:
    return f"Max intensity {within_full_intensity(level)}%"


FILTER = "filter"


def orientation_press(orientation: str, verb: str, argument: str = "") -> tuple[str, str]:
    filtering = spelled_filter(orientation, "")
    if verb.startswith(filtering):
        return FILTER, verb[len(filtering):]
    return verb.removeprefix(f"{orientation}_"), argument


def spelled_for(orientation: str, action: str) -> str:
    return f"{orientation}_{action}"


def spelled_filter(orientation: str, row: str) -> str:
    return f"{FILTER}_{orientation}_{row}"


def orientation_spoken_to(keyword: str, orientations) -> str | None:
    folded = keyword.casefold()
    for orientation in orientations:
        if folded.startswith((spelled_for(orientation, ""), spelled_filter(orientation, ""))):
            return orientation
    return None
