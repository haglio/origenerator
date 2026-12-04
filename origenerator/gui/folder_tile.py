from __future__ import annotations

import html
from dataclasses import dataclass

from app_support.written_file import ReadEachWhenChanged
from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)
from shared_ui import colors
from shared_ui.colors import TEXT_PRIMARY
from shared_ui.icons import icon_then_text
from shared_ui.palette import TEXT_MUTED, as_hex
from shared_ui.spacing import BUTTON_ICON, BUTTON_RADIUS, GAP_SMALL, HAIRLINE

from origenerator.gui import palette, tile_shape
from origenerator.gui.text_color import color_text
from origenerator.one_look import stat_of

_CELLS = 4
_CELL_GAP = HAIRLINE
_CELL_SIZE = ((tile_shape.THUMBNAIL_SIZE[0] - _CELL_GAP) // 2,
              (tile_shape.THUMBNAIL_SIZE[1] - _CELL_GAP) // 2)
_INNER_WIDTH = tile_shape.TILE_WIDTH - 2 * tile_shape.TILE_MARGIN


def _fitted_cell(path: str) -> QPixmap | None:
    return _FITTED_CELLS.latest(path)


def _fitted(path: str) -> QPixmap | None:
    decoded = QPixmap(path)
    return None if decoded.isNull() else decoded.scaled(
        *_CELL_SIZE, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation)


_FITTED_CELLS = ReadEachWhenChanged(_fitted, most=1024, stat=stat_of)


@dataclass(frozen=True)
class FolderMarks:
    favorite: bool = False
    context: str = ""
    kind_icon: tuple | None = None


NO_MARKS = FolderMarks()


class FolderTile(QFrame):
    clicked = Signal(str)
    context_requested = Signal(str, QPoint)

    _KIND_ICON = BUTTON_ICON

    def __init__(self, key, text, preview_paths, count: str, marks=NO_MARKS):
        super().__init__()
        favorite, context, kind_icon = marks.favorite, marks.context, marks.kind_icon
        self._key = key
        self._selected = False
        self.setObjectName("folderTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(*tile_shape.folder_tile_size(folder_path=bool(context)))
        self.setStyleSheet(tile_shape.idle_css("folderTile"))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.context_requested.emit(self._key, self.mapToGlobal(pos))
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*(tile_shape.TILE_MARGIN,) * 4)
        layout.setSpacing(tile_shape.TILE_SPACING)
        self._thumbnails = self._build_thumbnails(preview_paths)
        layout.addWidget(self._thumbnails)

        if context:
            crumb = QLabel()
            color_text(crumb, colors.TEXT_MUTED)
            crumb.setFont(tile_shape.caption_font())
            crumb.setFixedHeight(tile_shape.line_height())
            crumb.setText(crumb.fontMetrics().elidedText(
                context, Qt.TextElideMode.ElideLeft, _INNER_WIDTH))
            crumb.setToolTip(context)
            layout.addWidget(crumb)

        caption_row = QHBoxLayout()
        caption_row.setContentsMargins(0, 0, 0, 0)
        caption_row.setSpacing(GAP_SMALL)
        if kind_icon is not None:
            caption_row.addWidget(self._kind_icon_label(*kind_icon), 0, Qt.AlignmentFlag.AlignTop)
        self._text = text
        self._caption = caption = QLabel()
        caption.setTextFormat(Qt.TextFormat.RichText)
        caption.setText(self._captioned(favorite))
        caption.setWordWrap(True)
        tile_shape.style_caption(caption)
        caption.setToolTip(text)
        caption_row.addWidget(caption, 1)
        layout.addLayout(caption_row)

        count_label = QLabel(count)
        color_text(count_label, colors.TEXT_MUTED)
        count_label.setFont(tile_shape.caption_font())
        count_label.setFixedHeight(tile_shape.line_height())
        layout.addWidget(count_label)

    @staticmethod
    def look_of(key, text, preview_paths, count: str, marks=NO_MARKS) -> tuple:
        cells = [_fitted_cell(str(path)) for path in list(preview_paths)[:_CELLS]]
        return (key, text, tuple(cell.cacheKey() if cell is not None else None for cell in cells),
                count, marks.favorite, marks.context,
                marks.kind_icon[1] if marks.kind_icon is not None else None)

    @property
    def key(self) -> str:
        return self._key

    def set_favorite(self, favorite: bool) -> None:
        self._caption.setText(self._captioned(favorite))

    def set_selected(self, selected: bool) -> None:
        if selected == self._selected:
            return
        self._selected = selected
        self.setStyleSheet(tile_shape.selected_css("folderTile") if selected
                           else tile_shape.idle_css("folderTile"))

    def _captioned(self, favorite: bool) -> str:
        if not favorite:
            return html.escape(self._text, quote=False)
        return icon_then_text("star", self._text, color=TEXT_PRIMARY,
                              size=tile_shape.line_height())

    def _kind_icon_label(self, icon, name: str) -> QLabel:
        label = QLabel()
        label.setFixedSize(self._KIND_ICON, self._KIND_ICON)
        label.setPixmap(icon.pixmap(QSize(self._KIND_ICON, self._KIND_ICON)))
        label.setToolTip(name)
        return label

    @staticmethod
    def _build_thumbnails(preview_paths) -> QWidget:
        thumbnails = QWidget()
        thumbnails.setFixedSize(tile_shape.thumbnail_size())
        grid = QGridLayout(thumbnails)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(_CELL_GAP)
        previews = list(preview_paths)[:_CELLS]
        if not previews:
            placeholder = QLabel("empty")
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            placeholder.setStyleSheet(
                f"color: {as_hex(TEXT_MUTED)}; background: {palette.EMPTY_PLATE};"
                f" border-radius: {BUTTON_RADIUS}px;")
            placeholder.setFixedSize(tile_shape.thumbnail_size())
            grid.addWidget(placeholder, 0, 0)
            return thumbnails
        for idx in range(_CELLS):
            cell = QLabel()
            cell.setFixedSize(*_CELL_SIZE)
            cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cell.setStyleSheet(
                f"background: {palette.EMPTY_PLATE}; border-radius: {BUTTON_RADIUS}px;")
            if idx < len(previews):
                fitted = _fitted_cell(str(previews[idx]))
                if fitted is not None:
                    cell.setPixmap(fitted)
            grid.addWidget(cell, idx // 2, idx % 2)
        return thumbnails

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)
