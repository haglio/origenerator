from __future__ import annotations

from collections.abc import Callable, Hashable
from typing import NamedTuple

import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget, QWidgetItem
from shared_ui.flow_layout import FlowLayout
from shared_ui.spacing import GAP_MEDIUM

from origenerator.gui.pane_place import show_the_tiles_qt_queued_to_show

TILE_SPACING = GAP_MEDIUM


class _Put(NamedTuple):
    look: Hashable
    tile: QWidget


class TilePane:
    def __init__(self, left: dict[Hashable, _Put] | None = None):
        self.widget = QWidget()
        self._flow = FlowLayout(self.widget, spacing=TILE_SPACING)
        self._put: dict[Hashable, _Put] = {}
        self._left = {} if left is None else left

    def followed_by_another(self) -> TilePane:
        return TilePane(dict(self._put))

    def draw_again(self) -> None:
        self._left, self._put = self._put, {}
        while self._flow.count():
            self._flow.takeAt(self._flow.count() - 1)

    def put(self, key: Hashable, look: Hashable, make: Callable[[], QWidget]) -> QWidget:
        tile = self._left_by(key, look) or make()
        if tile.parentWidget() is self.widget:
            self._flow.addItem(QWidgetItem(tile))
        else:
            self._flow.addWidget(tile)
        self._put[key] = _Put(look, tile)
        return tile

    def take(self, key: Hashable) -> None:
        put = self._put.pop(key, None)
        if put is None or not shiboken6.isValid(put.tile):
            return
        self._flow.removeWidget(put.tile)
        put.tile.setParent(None)
        put.tile.deleteLater()

    def put_own(self, tile: QWidget) -> None:
        self._flow.addWidget(tile)

    def put_heading(self, text: str) -> None:
        heading = QLabel(text)
        heading.setObjectName("tileGroupHeading")
        self._flow.add_full_row(heading)

    def _left_by(self, key: Hashable, look: Hashable) -> QWidget | None:
        left = self._left.get(key)
        if left is None or left.look != look or not shiboken6.isValid(left.tile):
            return None
        return self._left.pop(key).tile

    def finish(self) -> None:
        self._left = {}
        put = {item.widget() for item in map(self._flow.itemAt, range(self._flow.count()))}
        for tile in self.widget.findChildren(
                QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if tile not in put:
                tile.setParent(None)
                tile.deleteLater()
        if self.widget.isVisible():
            show_the_tiles_qt_queued_to_show(self.widget)
