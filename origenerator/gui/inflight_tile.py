from __future__ import annotations

import logging

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
from shared_ui.spacing import BUTTON_RADIUS

from origenerator.gui import icons, palette, tile_shape
from origenerator.gui.blurred import blurred_backdrop
from origenerator.gui.cancel_bar import CancelBar
from origenerator.gui.corner_buttons import CornerButtons, bar_between_the_bottom_corners
from origenerator.gui.inflight import (
    TICK_MS,
    InFlightItem,
    cancel_tooltip,
    foreign_jobs_tooltip,
    queue_wait_text,
)
from origenerator.gui.item_type_icon import ItemTypeIcon
from origenerator.gui.lit_foreign_jobs import lit_foreign_jobs
from origenerator.gui.live_frames import pixmap_of
from origenerator.gui.style_property import set_style_property
from origenerator.gui.tile_rules import ITEM_TILE, SELECTED
from origenerator.gui.tile_status_scrim import TileStatusScrim

logger = logging.getLogger(__name__)

_IMAGE_SIZE = tile_shape.THUMBNAIL_SIZE
_BORDER_PX = 2
_BORDER = f"{_BORDER_PX}px solid {palette.IN_FLIGHT_BORDER}"


def _enhance_of(item: InFlightItem) -> str | None:
    if not item.enhanceable:
        return None
    return icons.ENHANCE_QUEUED if item.enhance_queued else icons.ENHANCE_OPEN


class InFlightTile(QWidget):
    clicked = Signal(str)
    context_requested = Signal(str, QPoint)
    control_triggered = Signal(str, str)

    def __init__(self, item: InFlightItem, parent=None):
        super().__init__(parent)
        self._key = item.key
        self._item = item
        self._shown: tuple | None = None
        self._selected = False
        self.setObjectName(ITEM_TILE)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.context_requested.emit(self._key, self.mapToGlobal(pos))
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*(tile_shape.TILE_MARGIN,) * 4)
        layout.setSpacing(tile_shape.TILE_SPACING)

        self._image = QLabel()
        self._image.setFixedSize(*_IMAGE_SIZE)
        self._image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image.setStyleSheet(
            f"background-color: transparent; border: {_BORDER}; border-radius: {BUTTON_RADIUS}px;"
        )
        self._caption = QLabel()
        self._caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._caption.setWordWrap(True)
        tile_shape.style_caption(self._caption)
        self._caption.setStyleSheet("background-color: transparent;")

        self._image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        layout.addWidget(self._image)
        layout.addWidget(self._caption)

        self._status_scrim = TileStatusScrim(self)
        self._bar = CancelBar(cancel_tooltip(item.populating), self)
        self._bar.clicked.connect(self._cancel)
        self._controls = CornerButtons(self)
        self._controls.triggered.connect(
            lambda action: self.control_triggered.emit(self._key, action))

        self._tick = QTimer(self)
        self._tick.setInterval(TICK_MS)
        self._tick.timeout.connect(self._render_timing)

        self.setFixedSize(*tile_shape.tile_size())
        self._place_overlays()
        self.update_item(item)

        if item.item_type:
            ItemTypeIcon(item.item_type, self).place(self._image.geometry())

    @staticmethod
    def look_of(item: InFlightItem) -> tuple:
        return item.item_type, item.populating

    @property
    def key(self) -> str:
        return self._key

    def set_selected(self, selected: bool):
        self._selected = selected
        set_style_property(self, SELECTED, selected)

    def update_item(self, item: InFlightItem):
        self._item = item
        self._caption.setText(item.caption)
        self._bar.set_cancelable(item.cancel is not None)
        self._bar.setToolTip(cancel_tooltip(item.populating) if item.cancel is not None else "")
        if item.is_an_item:
            self._controls.show_for(favorite=item.favorite, enhance=_enhance_of(item),
                                    kind=item.item_type)
        else:
            self._controls.hide_all()
        self._draw_the_thumbnail(item)
        self._render_timing()
        if item.reading.started_at is None and item.starts_at is None:
            self._tick.stop()
        else:
            self._tick.start()

    def _draw_the_thumbnail(self, item: InFlightItem):
        shown = (item.reading.frame, item.source_file)
        if shown == self._shown:
            return
        self._shown = shown
        pixmap = pixmap_of(item.reading.frame) if item.reading.frame else None
        if pixmap is not None:
            logger.info("Tile of %s shows its own preview frame", item.key)
            self._image.setPixmap(pixmap.scaled(
                *_IMAGE_SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            ))
        else:
            self._show_backdrop(item)

    def _show_backdrop(self, item: InFlightItem):
        backdrop = blurred_backdrop(item.source_file, QSize(*_IMAGE_SIZE))
        if backdrop is not None:
            logger.info("Tile of %s shows a blurred %s", item.key, item.source_file)
            self._image.setPixmap(backdrop)

    @staticmethod
    def _stage_message(item: InFlightItem) -> str:
        return (queue_wait_text(item.foreign_ahead, item.starts_at)
                or {"running": "Generating…", "speaking": "Speaking her lines…"}.get(
                    item.reading.status, "Queued…"))

    def _render_timing(self):
        foreign = self._item.foreign_ahead or ()
        message = lit_foreign_jobs(self._stage_message(self._item), foreign,
                                   icon=self._status_scrim.fontMetrics().height())
        self._status_scrim.cover(self._image, message, inset=_BORDER_PX)
        self.setToolTip(foreign_jobs_tooltip(foreign))
        self._bar.raise_()
        self._controls.place(self._image.geometry())
        self._bar.show_progress(
            self._item.reading.caption(compact=True),
            *self._item.reading.bars(),
        )

    def _place_overlays(self):
        """Qt positions the frame only once the tile's layout has run, so it is forced here before the overlays are placed."""
        self.layout().activate()
        self._bar.setGeometry(bar_between_the_bottom_corners(self._image.geometry(), _BORDER_PX))
        self._controls.place(self._image.geometry())

    def _cancel(self):
        if self._item.cancel is not None:
            self._item.cancel()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)
