from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtWidgets import QWidget

from origenerator.gui.picking import Picking, Picks

REVEAL_MARGIN = 40


@dataclass(frozen=True)
class PanePlace:
    picks: Picks
    offset: int
    item: str | None = None
    item_at: int = 0


def place_of(scroll, selection: Picking, tiles: dict) -> PanePlace:
    offset = scroll.verticalScrollBar().value()
    item = _picked_in_view(scroll, selection, tiles) if offset else None
    return PanePlace(selection.picks(), offset, item,
                     0 if item is None else _below_the_top(scroll, tiles[item]))


def stand_at(scroll, tiles: dict, place: PanePlace, drawn) -> None:
    if scroll.widget() is not drawn:
        return
    tile = tiles.get(place.item) if place.item else None
    scroll.verticalScrollBar().setValue(
        place.offset if tile is None
        else tile.mapTo(drawn, QPoint(0, 0)).y() - place.item_at)


def _picked_in_view(scroll, selection: Picking, tiles: dict) -> str | None:
    seen = scroll.viewport().rect()
    for prompt_id in selection.in_shown_order():
        tile = tiles.get(prompt_id)
        if tile is not None and seen.intersects(
                QRect(tile.mapTo(scroll.viewport(), QPoint(0, 0)), tile.size())):
            return prompt_id
    return None


def _below_the_top(scroll, tile) -> int:
    return tile.mapTo(scroll.viewport(), QPoint(0, 0)).y()


def bring_into_view(scroll, tile) -> None:
    _lay_out_what_holds(scroll)
    lay_out_now(scroll)
    bar = scroll.verticalScrollBar()
    seen = scroll.viewport().rect().height()
    tall = tile.size().height()
    room = min(REVEAL_MARGIN, max(0, seen - tall) // 2)
    top = tile.mapTo(scroll.widget(), QPoint(0, 0)).y()
    bar.setValue(min(max(bar.value(), top + tall + room - seen), top - room))


def _lay_out_what_holds(scroll) -> None:
    holder = scroll.parentWidget()
    while holder is not None:
        if holder.layout() is not None:
            holder.layout().activate()
        holder = holder.parentWidget()


def lay_out_now(scroll) -> None:
    content = scroll.widget()
    show_the_tiles_qt_queued_to_show(content)
    if content.layout() is not None:
        content.layout().activate()
    QCoreApplication.sendEvent(scroll, QEvent(QEvent.Type.LayoutRequest))


def show_the_tiles_qt_queued_to_show(content, added_since: int | None = None) -> None:
    grid = content.layout()
    if grid is not None:
        # Qt lays the whole grid out again for each tile it shows while its layout is on.
        grid.setEnabled(False)
    tiles = (content.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
             if grid is None or added_since is None
             else [grid.itemAt(at).widget() for at in range(added_since, grid.count())])
    for tile in tiles:
        QCoreApplication.sendPostedEvents(tile, QEvent.Type.MetaCall)
    if grid is not None:
        grid.setEnabled(True)
        grid.activate()
