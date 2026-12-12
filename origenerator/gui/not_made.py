from __future__ import annotations

from PySide6.QtCore import QRectF, QSize
from PySide6.QtGui import QColor, QPainter, QPixmap
from shared_ui.colors import TEXT_MUTED, TEXT_PRIMARY
from shared_ui.icons import draw_icon_filling

_MARK_SHARE = 0.576


def question_mark_box(size: QSize, fill: QColor, ink: QColor, mark: QRectF) -> QPixmap:
    box = QPixmap(size)
    box.fill(QColor(fill))
    painter = QPainter(box)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_icon_filling(painter, "question", QColor(ink), mark)
    painter.end()
    return box


def not_made_pixmap(size: QSize) -> QPixmap:
    side = min(size.width(), size.height()) * _MARK_SHARE
    mark = QRectF((size.width() - side) / 2, (size.height() - side) / 2, side, side)
    return question_mark_box(size, TEXT_MUTED, TEXT_PRIMARY, mark)
