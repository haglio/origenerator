from __future__ import annotations

from funestra import drive_layout
from funestra.robot_hand import within_full_intensity


def max_intensity_asked_for(action: str) -> int | None:
    value = action.removeprefix(f"{drive_layout.MAX_INTENSITY}_")
    if value != action and value.isdigit():
        return int(value)
    return None


def max_intensity_said(level: int) -> str:
    return f"Max intensity {within_full_intensity(level)}%"


FILTER = "filter"


def geometry_press(geometry: str, verb: str, argument: str = "") -> tuple[str, str]:
    filtering = spelled_filter(geometry, "")
    if verb.startswith(filtering):
        return FILTER, verb[len(filtering):]
    return verb.removeprefix(f"{geometry}_"), argument


def spelled_for(geometry: str, action: str) -> str:
    return f"{geometry}_{action}"


def spelled_filter(geometry: str, row: str) -> str:
    return f"{FILTER}_{geometry}_{row}"


def geometry_spoken_to(keyword: str, geometries) -> str | None:
    folded = keyword.casefold()
    for geometry in geometries:
        if folded.startswith((spelled_for(geometry, ""), spelled_filter(geometry, ""))):
            return geometry
    return None
