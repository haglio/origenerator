from __future__ import annotations

import logging
from collections.abc import Callable

from PySide6.QtCore import QObject, QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import QLabel, QWidget
from shared_ui.spacing import BUTTON_RADIUS

from origenerator.gui import palette
from origenerator.gui.blurred import blurred_backdrop
from origenerator.gui.cancel_bar import CancelBar
from origenerator.gui.inflight import (
    TICK_MS,
    InFlightItem,
    cancel_tooltip,
    foreign_jobs_tooltip,
    queue_wait_text,
)
from origenerator.gui.lit_foreign_jobs import lit_foreign_jobs
from origenerator.gui.live_frames import pixmap_of
from origenerator.gui.progress_bar import BAR_HEIGHT
from origenerator.gui.tile_status_scrim import TileStatusScrim, place_on

logger = logging.getLogger(__name__)

BORDER_PX = 2
_THUMBNAIL = "runThumbnail"
_THUMBNAIL_CSS = (f"#{_THUMBNAIL} {{ background-color: transparent; border: {BORDER_PX}px solid"
                  f" {palette.IN_FLIGHT_BORDER}; border-radius: {BUTTON_RADIUS}px; }}")


def bar_along_the_bottom(area: QRect, inset: int) -> QRect:
    return QRect(area.x() + inset, area.bottom() + 1 - inset - BAR_HEIGHT,
                 area.width() - 2 * inset, BAR_HEIGHT)


def _stage_message(item: InFlightItem) -> str:
    return (queue_wait_text(item.foreign_ahead, item.starts_at)
            or {"running": "Generating…", "speaking": "Speaking her lines…"}.get(
                item.reading.status, "Queued…"))


class RunOverThumbnail(QObject):
    drawn = Signal()

    def __init__(self, thumbnail: QLabel, tile: QWidget, *,
                 bar_within: Callable[[QRect, int], QRect]):
        super().__init__(tile)
        self._thumbnail = thumbnail
        self._tile = tile
        self._bar_within = bar_within
        self.item: InFlightItem | None = None
        self._shown: tuple | None = None
        thumbnail.setObjectName(_THUMBNAIL)
        thumbnail.setStyleSheet(_THUMBNAIL_CSS)
        self.scrim = TileStatusScrim(tile)
        self.bar = CancelBar("", tile)
        self.bar.clicked.connect(self._cancel)
        self.tick = QTimer(self)
        self.tick.setInterval(TICK_MS)
        self.tick.timeout.connect(self._render_timing)

    def update_item(self, item: InFlightItem) -> None:
        self.item = item
        self.bar.set_cancelable(item.cancel is not None)
        self.bar.setToolTip(cancel_tooltip(item.populating) if item.cancel is not None else "")
        self._draw_the_thumbnail(item)
        self._render_timing()
        if item.reading.started_at is None and item.starts_at is None:
            self.tick.stop()
        else:
            self.tick.start()

    def place_the_bar(self) -> None:
        self.bar.setGeometry(self._bar_within(
            place_on(self._tile, self._thumbnail), BORDER_PX))

    def _draw_the_thumbnail(self, item: InFlightItem) -> None:
        shown = (item.reading.frame, item.source_file)
        if shown == self._shown:
            return
        self._shown = shown
        pixmap = pixmap_of(item.reading.frame) if item.reading.frame else None
        if pixmap is not None:
            logger.info("Tile of %s shows its own preview frame", item.key)
            self._thumbnail.setPixmap(pixmap.scaled(
                self._thumbnail.size(), Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
            return
        backdrop = blurred_backdrop(item.source_file, self._thumbnail.size())
        if backdrop is not None:
            logger.info("Tile of %s shows a blurred %s", item.key, item.source_file)
            self._thumbnail.setPixmap(backdrop)

    def _render_timing(self) -> None:
        item = self.item
        foreign = item.foreign_ahead or ()
        message = lit_foreign_jobs(_stage_message(item), foreign,
                                   icon=self.scrim.fontMetrics().height())
        self.scrim.cover(self._thumbnail, message, inset=BORDER_PX)
        self._tile.setToolTip(foreign_jobs_tooltip(foreign))
        self.bar.raise_()
        self.bar.show_progress(item.reading.caption(compact=True), *item.reading.bars())
        self.drawn.emit()

    def _cancel(self) -> None:
        if self.item.cancel is not None:
            self.item.cancel()
