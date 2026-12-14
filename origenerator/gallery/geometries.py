from __future__ import annotations

from collections.abc import Callable, Iterable

from shared_ui.orientation import LANDSCAPE, PORTRAIT
from shared_ui.orientation import ORIENTATIONS as GEOMETRIES

BOTH = "both"
GEOMETRIES_AND_BOTH = (*GEOMETRIES, BOTH)
GEOMETRY_LABELS = {PORTRAIT: "Portrait", LANDSCAPE: "Landscape", BOTH: "Both"}
SEPARATE = GEOMETRIES
TOGETHER = (BOTH,)

_EVERY_GEOMETRY = frozenset(GEOMETRIES)
_GEOMETRIES_ON = {
    PORTRAIT: frozenset({PORTRAIT}),
    LANDSCAPE: frozenset({LANDSCAPE}),
    BOTH: _EVERY_GEOMETRY,
    None: _EVERY_GEOMETRY,
}


def geometry_holds(geometry: str | None, of_item: str | None) -> bool:
    return of_item in _GEOMETRIES_ON[geometry]


def geometry_covers(geometry: str | None, other: str | None) -> bool:
    return _GEOMETRIES_ON[other] <= _GEOMETRIES_ON[geometry]


def the_one_geometry_on(geometry: str | None) -> str | None:
    geometries = _GEOMETRIES_ON[geometry]
    return next(iter(geometries)) if len(geometries) == 1 else None


def the_geometry_of(geometries: Iterable[str]) -> str | None:
    held = frozenset(geometries)
    return next((geometry for geometry in GEOMETRIES_AND_BOTH if _GEOMETRIES_ON[geometry] == held), None)


def geometry_holding(of_item: str | None, geometries: Iterable[str]) -> str | None:
    return next((geometry for geometry in geometries if geometry_holds(geometry, of_item)), None)


def on_geometry(things: Iterable, geometry: str | None, geometry_of: Callable) -> list:
    geometries = _GEOMETRIES_ON[geometry]
    if geometries == _EVERY_GEOMETRY:
        return list(things)
    return [thing for thing in things if geometry_of(thing) in geometries]
