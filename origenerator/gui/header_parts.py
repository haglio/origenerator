from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from shared_ui.flow_layout import FlowLayout
from shared_ui.spacing import GAP_MEDIUM, GAP_SMALL

from origenerator.gui.thin_divider import THIN_DIVIDER_COLOR

_BETWEEN_PARTS = 2 * GAP_MEDIUM + 1
_BETWEEN_ROWS = 2 * GAP_SMALL + 1


def _no_least_height() -> int:
    return 0


def with_at_its_right_end(taking_the_row: QWidget, at_the_end: QWidget) -> QWidget:
    held = QWidget()
    row = QHBoxLayout(held)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(GAP_MEDIUM)
    row.addWidget(taking_the_row, 1)
    row.addWidget(at_the_end, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return held


class HeadingOverParts(QWidget):
    def __init__(self, heading: QWidget, *parts: QWidget):
        super().__init__()
        self._parts = parts
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(_BETWEEN_ROWS)
        column.addWidget(heading)
        rows_of_parts = FlowLayout(spacing=_BETWEEN_PARTS, row_spacing=_BETWEEN_ROWS,
                                   least_row_height=_no_least_height)
        column.addLayout(rows_of_parts)
        for part in parts:
            rows_of_parts.add_group([part])

    def line_rects(self) -> list[QRect]:
        lines = []
        for row in self._rows_of_parts():
            top = min(at.y() for at, _part in row)
            height = max(at.y() + part.height() for at, part in row) - top
            lines.append(QRect(0, top - GAP_SMALL - 1, self.width(), 1))
            lines.extend(QRect(at.x() - GAP_MEDIUM - 1, top, 1, height) for at, _part in row[1:])
        return lines

    def _rows_of_parts(self) -> list[list[tuple[QPoint, QWidget]]]:
        rows: list[list[tuple[QPoint, QWidget]]] = []
        for part in self._parts:
            if part.isHidden():
                continue
            at = part.pos()
            if rows and at.x() > rows[-1][-1][0].x():
                rows[-1].append((at, part))
            else:
                rows.append([(at, part)])
        return rows

    def hasHeightForWidth(self) -> bool:  # noqa: N802 -- Qt's name
        return False

    def sizeHint(self) -> QSize:  # noqa: N802 -- Qt's name
        return QSize(super().sizeHint().width(), self.minimumHeight())

    def resizeEvent(self, event):  # noqa: N802 -- Qt's name
        super().resizeEvent(event)
        self._ask_for_the_rows_it_needs()

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:
            self._ask_for_the_rows_it_needs()
        return super().event(event)

    def _ask_for_the_rows_it_needs(self) -> None:
        self.setMinimumHeight(self.layout().heightForWidth(self.width()))

    def paintEvent(self, event):  # noqa: N802 -- Qt's name
        painter = QPainter(self)
        for line in self.line_rects():
            painter.fillRect(line, THIN_DIVIDER_COLOR)
        painter.end()
