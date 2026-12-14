from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from funestra.genau_status import GenauStatus
from funestra.inclusion_pair import BOTH, Included

from origenerator.gallery.geometries import PORTRAIT
from origenerator.gallery.output import is_a_flick
from origenerator.item_geometry import row_geometry


@dataclass(frozen=True)
class GenauFilters:
    favorites: bool = False
    enhanced: bool = False
    geometries: Included = BOTH


NO_FILTER = GenauFilters()


@dataclass(frozen=True)
class GenauLeft:
    filters: GenauFilters = NO_FILTER
    showing: bool = False
    latest: bool = False
    locked: bool = GenauStatus().locked
    seconds: int = GenauStatus().interval
    flick: str = ""


AS_GENAU_STARTS = GenauLeft()


def saved(left: GenauLeft) -> dict:
    filters = left.filters
    return {"favorites": filters.favorites, "enhanced": filters.enhanced,
            "shapes": list(filters.geometries), "showing": left.showing, "latest": left.latest,
            "locked": left.locked, "seconds": left.seconds, "flick": left.flick}


def _as_saved(saved_as: dict, key: str, kind: type, otherwise):
    value = saved_as.get(key)
    return value if type(value) is kind else otherwise


def restored(saved_as) -> GenauLeft:
    if not isinstance(saved_as, dict):
        return AS_GENAU_STARTS
    geometries = saved_as.get("shapes")
    kept = (tuple(geometries) if isinstance(geometries, list) and len(geometries) == 2
            and all(type(one) is bool for one in geometries) else NO_FILTER.geometries)
    starts = AS_GENAU_STARTS
    return GenauLeft(
        filters=GenauFilters(favorites=saved_as.get("favorites") is True,
                             enhanced=saved_as.get("enhanced") is True, geometries=kept),
        showing=saved_as.get("showing") is True, latest=saved_as.get("latest") is True,
        locked=_as_saved(saved_as, "locked", bool, starts.locked),
        seconds=_as_saved(saved_as, "seconds", int, starts.seconds),
        flick=_as_saved(saved_as, "flick", str, starts.flick))


@dataclass(frozen=True)
class Flick:
    path: Path
    prompt_id: str
    flipped: bool = False


class FlicksLibrary(Protocol):
    recent_rows: list[dict]

    def is_enhanced(self, row: dict) -> bool: ...

    def slides_of(self, rows) -> list[tuple]: ...


def _kept(row: dict, library: FlicksLibrary, filters: GenauFilters) -> bool:
    portrait, landscape = filters.geometries
    return (is_a_flick(row)
            and (portrait if row_geometry(row) == PORTRAIT else landscape)
            and (not filters.favorites or bool(row.get("favorite")))
            and (not filters.enhanced or library.is_enhanced(row)))


def flicks_of(library: FlicksLibrary, filters: GenauFilters) -> list[Flick]:
    rows = [row for row in library.recent_rows if _kept(row, library, filters)]
    flipped = {row["prompt_id"] for row in rows if row.get("genau_flipped")}
    return [Flick(Path(path), prompt_id, prompt_id in flipped)
            for path, _kind, prompt_id, _thumb in library.slides_of(rows)]
