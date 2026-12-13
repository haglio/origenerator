from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import ceil

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import (
    QFont,
    QImageReader,
    QPixmap,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextImageFormat,
    QTextLength,
    QTextTable,
    QTextTableFormat,
)
from PySide6.QtWidgets import QToolTip
from shared_ui.colors import TEXT_MUTED, TEXT_PRIMARY
from shared_ui.spacing import GAP_SMALL

from origenerator import config
from origenerator.gui.diff_text import write_request_change
from origenerator.gui.not_made import broken_image_pixmap, not_made_pixmap
from origenerator.gui.thumbnail_box import THUMBNAIL_BOX

_COMPARED = THUMBNAIL_BOX * 2
_NOT_MADE = ("not made question", not_made_pixmap)
_BROKEN = ("broken image", broken_image_pixmap)


@dataclass(frozen=True)
class Compared:
    role: str
    thumbnail: str | None = None
    name: str = ""
    explanation: str = ""


def change_tip(before: str | None, after: str | None, change: tuple[str, str, str, str],
               settings=(), *, with_thumbnails: bool = True) -> str:
    document = QTextDocument()
    cursor = QTextCursor(document)
    if with_thumbnails:
        _write_images(_side_by_side(cursor, 2), [before, after])
        cursor.movePosition(QTextCursor.MoveOperation.End)
    write_request_change(cursor, *change, settings=settings)
    return document.toHtml()


def comparison_tip(*sides: Compared) -> str:
    document = QTextDocument()
    cursor = QTextCursor(document)
    table = _side_by_side(cursor, len(sides), rows=4, width=_room_for([side.role for side in sides]))
    _write_images(table, [side.thumbnail for side in sides], row=1)
    for column, side in enumerate(sides):
        if not side.name:
            table.mergeCells(2, column, 2, 1)
        for row, words, look in ((0, side.role, _role_look()), (2, side.name, QTextCharFormat()),
                                 (3, side.explanation, _explanation_look())):
            table.cellAt(row, column).firstCursorPosition().insertText(words, look)
    return document.toHtml()


def _room_for(roles: list[str]) -> int:
    return max(_COMPARED.width(), *(_width_drawn(role) for role in roles))


def _width_drawn(role: str) -> int:
    alone = QTextDocument()
    alone.setDefaultFont(QToolTip.font())
    QTextCursor(alone).insertText(role, _role_look())
    return ceil(alone.idealWidth())


def _role_look() -> QTextCharFormat:
    look = QTextCharFormat()
    look.setFontWeight(QFont.Weight.Bold)
    return look


def _explanation_look() -> QTextCharFormat:
    look = QTextCharFormat()
    look.setForeground(TEXT_MUTED)
    return look


def fitted(thumbnail: str | None, box: QSize) -> QTextImageFormat | None:
    size = QImageReader(thumbnail).size() if thumbnail else QSize()
    if not size.isValid():
        return None
    scaled = size.scaled(box, Qt.AspectRatioMode.KeepAspectRatio)
    image_format = QTextImageFormat()
    image_format.setName(thumbnail)
    image_format.setWidth(scaled.width())
    image_format.setHeight(scaled.height())
    return image_format


def _side_by_side(cursor: QTextCursor, sides: int, *, rows: int = 1,
                  width: int = _COMPARED.width()) -> QTextTable:
    arrangement = QTextTableFormat()
    arrangement.setBorder(0)
    arrangement.setCellSpacing(GAP_SMALL)
    arrangement.setColumnWidthConstraints([QTextLength(QTextLength.Type.FixedLength, width)] * sides)
    return cursor.insertTable(rows, sides, arrangement)


def _write_images(table: QTextTable, thumbnails: list[str | None], *, row: int = 0) -> None:
    image_formats = [fitted(thumbnail, _COMPARED) for thumbnail in thumbnails]
    made = next((image_format for image_format in image_formats if image_format is not None), None)
    size = (QSize(round(made.width()), round(made.height())) if made is not None
            else _COMPARED)
    for column, (thumbnail, image_format) in enumerate(zip(thumbnails, image_formats, strict=True)):
        stand_in = _NOT_MADE if thumbnail is None else _BROKEN
        cell = table.cellAt(row, column).firstCursorPosition()
        cell.insertImage(image_format if image_format is not None else _gray_box(size, *stand_in))


def _gray_box(size: QSize, kept_as: str, draw: Callable[[QSize], QPixmap]) -> QTextImageFormat:
    drawn = f"{size.width()}x{size.height()} {TEXT_MUTED.name()[1:]} {TEXT_PRIMARY.name()[1:]}"
    path = config.STATE_DIR / "not made" / f"{kept_as} {drawn}.png"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        draw(size).save(str(path))
    image_format = QTextImageFormat()
    image_format.setName(str(path))
    image_format.setWidth(size.width())
    image_format.setHeight(size.height())
    return image_format
