from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtGui import QPainter, QPixmap
from shared_ui.colors import TEXT_MUTED, TEXT_PRIMARY
from shared_ui.icons import icon_pixmap

_MARK_SHARE = 0.7


def not_made_pixmap(size: QSize) -> QPixmap:
    stand_in = QPixmap(size)
    stand_in.fill(TEXT_MUTED)
    side = round(min(size.width(), size.height()) * _MARK_SHARE)
    painter = QPainter(stand_in)
    painter.drawPixmap((size.width() - side) // 2, (size.height() - side) // 2,
                       icon_pixmap("question", side, TEXT_PRIMARY))
    painter.end()
    return stand_in
