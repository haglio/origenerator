from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import (
    QImageReader,
    QTextCursor,
    QTextDocument,
    QTextImageFormat,
    QTextLength,
    QTextTableFormat,
)
from shared_ui.colors import TEXT_MUTED, TEXT_PRIMARY
from shared_ui.spacing import GAP_SMALL

from origenerator import config
from origenerator.gui.diff_text import write_request_change
from origenerator.gui.not_made import not_made_pixmap
from origenerator.gui.thumbnail_box import THUMBNAIL_BOX

_COMPARED = THUMBNAIL_BOX * 2


def change_tip(before: str | None, after: str | None, change: tuple[str, str, str, str],
               settings=(), *, with_thumbnails: bool = True) -> str:
    document = QTextDocument()
    cursor = QTextCursor(document)
    if with_thumbnails:
        _write_comparison(cursor, before, after)
    write_request_change(cursor, *change, settings=settings)
    return document.toHtml()


def comparison_tip(before: str | None, after: str | None, words: str = "") -> str:
    document = QTextDocument()
    cursor = QTextCursor(document)
    _write_comparison(cursor, before, after)
    if words:
        cursor.insertBlock()
        cursor.insertText(words)
    return document.toHtml()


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


def _write_comparison(cursor: QTextCursor, *thumbnails: str | None) -> None:
    orientation = QTextTableFormat()
    orientation.setBorder(0)
    orientation.setCellSpacing(GAP_SMALL)
    orientation.setColumnWidthConstraints([QTextLength(QTextLength.Type.FixedLength, _COMPARED.width())]
                                    * len(thumbnails))
    table = cursor.insertTable(1, len(thumbnails), orientation)
    image_formats = [fitted(thumbnail, _COMPARED) for thumbnail in thumbnails]
    made = next((image_format for image_format in image_formats if image_format is not None), None)
    size = (QSize(round(made.width()), round(made.height())) if made is not None
            else _COMPARED)
    for column, image_format in enumerate(image_formats):
        cell = table.cellAt(0, column).firstCursorPosition()
        cell.insertImage(image_format if image_format is not None else _not_made(size))
    cursor.movePosition(QTextCursor.MoveOperation.End)


def _not_made(size: QSize) -> QTextImageFormat:
    drawn = f"{size.width()}x{size.height()} {TEXT_MUTED.name()[1:]} {TEXT_PRIMARY.name()[1:]}"
    path = config.STATE_DIR / "not made" / f"not made question {drawn}.png"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        not_made_pixmap(size).save(str(path))
    image_format = QTextImageFormat()
    image_format.setName(str(path))
    image_format.setWidth(size.width())
    image_format.setHeight(size.height())
    return image_format
