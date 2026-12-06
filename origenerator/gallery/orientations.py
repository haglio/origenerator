from __future__ import annotations

from collections.abc import Callable, Iterable

from shared_ui.orientation import LANDSCAPE, ORIENTATIONS, PORTRAIT

BOTH = "both"
ORIENTATIONS_AND_BOTH = (*ORIENTATIONS, BOTH)
ORIENTATION_LABELS = {PORTRAIT: "Portrait", LANDSCAPE: "Landscape", BOTH: "Both"}
SEPARATE = ORIENTATIONS
TOGETHER = (BOTH,)

_EVERY_ORIENTATION = frozenset(ORIENTATIONS)
_ORIENTATIONS_ON = {
    PORTRAIT: frozenset({PORTRAIT}),
    LANDSCAPE: frozenset({LANDSCAPE}),
    BOTH: _EVERY_ORIENTATION,
    None: _EVERY_ORIENTATION,
}


def orientation_holds(orientation: str | None, of_item: str | None) -> bool:
    return of_item in _ORIENTATIONS_ON[orientation]


def orientation_covers(orientation: str | None, other: str | None) -> bool:
    return _ORIENTATIONS_ON[other] <= _ORIENTATIONS_ON[orientation]


def the_one_orientation_on(orientation: str | None) -> str | None:
    orientations = _ORIENTATIONS_ON[orientation]
    return next(iter(orientations)) if len(orientations) == 1 else None


def the_orientation_of(orientations: Iterable[str]) -> str | None:
    held = frozenset(orientations)
    return next((orientation for orientation in ORIENTATIONS_AND_BOTH if _ORIENTATIONS_ON[orientation] == held), None)


def orientation_holding(of_item: str | None, orientations: Iterable[str]) -> str | None:
    return next((orientation for orientation in orientations if orientation_holds(orientation, of_item)), None)


def on_orientation(things: Iterable, orientation: str | None, orientation_of: Callable) -> list:
    orientations = _ORIENTATIONS_ON[orientation]
    if orientations == _EVERY_ORIENTATION:
        return list(things)
    return [thing for thing in things if orientation_of(thing) in orientations]
