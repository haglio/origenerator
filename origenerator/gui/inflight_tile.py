from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from origenerator.gui import icons, tile_shape
from origenerator.gui.corner_buttons import CornerButtons, bar_between_the_bottom_corners
from origenerator.gui.inflight import InFlightItem
from origenerator.gui.item_type_icon import ItemTypeIcon
from origenerator.gui.run_over_thumbnail import RunOverThumbnail
from origenerator.gui.style_property import set_style_property
from origenerator.gui.tile_rules import ITEM_TILE, SELECTED

_IMAGE_SIZE = tile_shape.THUMBNAIL_SIZE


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
        self._caption = QLabel()
        self._caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._caption.setWordWrap(True)
        tile_shape.style_caption(self._caption)
        self._caption.setStyleSheet("background-color: transparent;")

        self._image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        layout.addWidget(self._image)
        layout.addWidget(self._caption)

        self._run = RunOverThumbnail(self._image, self, bar_within=bar_between_the_bottom_corners)
        self._controls = CornerButtons(self)
        self._controls.triggered.connect(
            lambda action: self.control_triggered.emit(self._key, action))

        self._run.drawn.connect(lambda: self._controls.place(self._image.geometry()))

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
        self._caption.setText(item.caption)
        if item.is_an_item:
            self._controls.show_for(favorite=item.favorite, enhance=_enhance_of(item),
                                    kind=item.item_type)
        else:
            self._controls.hide_all()
        self._run.update_item(item)

    def _place_overlays(self):
        """Qt positions the frame only once the tile's layout has run, so it is forced here before the overlays are placed."""
        self.layout().activate()
        self._run.place_the_bar()
        self._controls.place(self._image.geometry())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)
