from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from origenerator.gallery.output import is_in_progress


class Arrivals(NamedTuple):
    to_favorite: list[str]
    to_enhance: dict[str, list[dict]]
    marks: dict[str, tuple[int | None, int | None]]


def _highest_id(rows: list[dict]) -> int:
    return max((row["id"] for row in rows), default=0)


def arrivals_in(leaves: dict[str, list[dict]], meta: dict[str, dict], *,
                would_enhance: Callable[[str, dict], bool], older_favorites: bool = False) -> Arrivals:
    to_favorite: list[str] = []
    to_enhance: dict[str, list[dict]] = {}
    marks: dict[str, tuple[int | None, int | None]] = {}
    for key, rows in leaves.items():
        held = meta.get(key) or {}
        favorite_from = held.get("favorite_after_id") if held.get("favorite") else None
        enhancing_from = held.get("enhance_after_id")
        favorite_mark, enhance_mark = favorite_from, enhancing_from
        taken_up = older_favorites and held.get("favorite") and favorite_from is None
        if favorite_from is not None or taken_up:
            arrived = [row for row in rows if row["id"] > (favorite_from or 0)]
            to_favorite += [row["prompt_id"] for row in arrived if not row.get("favorite")]
            favorite_mark = max(favorite_from or 0, _highest_id(arrived))
        if enhancing_from is not None:
            arrived = [row for row in rows if row["id"] > enhancing_from]
            waiting = [row["id"] for row in arrived if is_in_progress(row)]
            ready = [row for row in arrived
                     if not is_in_progress(row) and would_enhance(key, row)]
            if ready:
                to_enhance[key] = ready
            enhance_mark = (min(waiting) - 1 if waiting
                            else max(enhancing_from, _highest_id(arrived)))
        if (favorite_mark, enhance_mark) != (favorite_from, enhancing_from):
            marks[key] = (favorite_mark, enhance_mark)
    return Arrivals(to_favorite, to_enhance, marks)
