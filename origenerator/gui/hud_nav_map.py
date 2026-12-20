from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from funestra.loop_cycle import SEED

from origenerator.slideshow import Slide, SlideshowPlaylist

Cell = tuple[str, int]
CORNER: Cell = ("corner", 0)


class NavMapRow(NamedTuple):
    slide: Slide
    label: str
    configuration: bool = False


@dataclass(frozen=True)
class NavMapNeighbors:
    seeds: tuple[Slide, ...] = ()
    column: tuple[NavMapRow, ...] = ()
    label: str = ""
    group: tuple[Slide, ...] = ()


NO_NEIGHBORS = NavMapNeighbors()


@dataclass(frozen=True)
class NavMap:
    corner: Slide
    seeds: tuple[Slide, ...]
    column: tuple[NavMapRow, ...]
    playing: Cell
    loop: str
    label: str

    @property
    def actions(self) -> tuple[Slide, ...]:
        return tuple(row.slide for row in self.column)

    def cells(self) -> tuple[Slide, ...]:
        return (self.corner, *self.seeds, *self.actions)


def build_nav_map(playlist: SlideshowPlaylist,
                  neighbors_of: Callable[[str | None], NavMapNeighbors]) -> NavMap | None:
    current = playlist.current()
    if current is None:
        return None
    if not playlist.loop:
        around = neighbors_of(current.prompt_id)
        return NavMap(current, around.seeds, around.column, CORNER, "",
                            around.label)
    anchor, *others = playlist.items
    at = playlist.current_item_index
    playing = CORNER if at == 0 else (playlist.loop, at - 1)
    at_anchor = neighbors_of(anchor.prompt_id)
    if playlist.loop == SEED:
        lit = neighbors_of(current.prompt_id)
        return NavMap(anchor, tuple(others), lit.column, playing, playlist.loop,
                            at_anchor.label)
    looped = {slide.prompt_id for slide in playlist.items}
    column = (*(NavMapRow(slide, neighbors_of(slide.prompt_id).label) for slide in others),
              *(row for row in at_anchor.column if row.slide.prompt_id not in looped))
    return NavMap(anchor, at_anchor.seeds, column, playing, playlist.loop,
                        at_anchor.label)


def actions_posted(query: str) -> str:
    return " ".join(str(query or "").replace("_", " ").split()).lower()


def step_in_ring(cells: tuple[Slide, ...], at: int, step: int) -> Slide | None:
    if len(cells) <= 1:
        return None
    return cells[(at + step) % len(cells)]
