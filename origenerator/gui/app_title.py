from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
from shared_ui.app_row import app_row
from shared_ui.fonts import wordmark_font
from shared_ui.palette import as_hex
from shared_ui.preview import Preview, window_title
from shared_ui.spacing import MARGIN_STANDARD
from shared_ui.wordmark import wordmark_ink

from origenerator.gui import thin_divider


class AppTitle(QWidget):
    def __init__(self, name: str, icon: QIcon, preview: Preview | None, parent=None):
        super().__init__(parent)
        row = app_row(())
        self.setFixedHeight(row.height)
        self.logo = QLabel(self)
        self.logo.setPixmap(icon.pixmap(row.logo.width, row.logo.height))
        self.logo.setGeometry(QRect(*row.logo))
        self.name = QLabel(name, self)
        self.name.setFont(wordmark_font())
        self.name.setStyleSheet(f"color: {as_hex(wordmark_ink(preview))};")
        self.name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.name.setGeometry(QRect(*row.name))
        self._ends_at = row.name.x + row.name.width
        self.setMinimumWidth(self._ends_at + MARGIN_STANDARD)
        if preview is not None:
            self.setToolTip(window_title(name, preview))

    def hold(self, groups: Sequence[Sequence[QWidget]]) -> None:
        row = app_row([len(group) for group in groups])
        for group, places in zip(groups, row.buttons, strict=True):
            for button, place in zip(group, places, strict=True):
                button.setParent(self)
                button.setGeometry(QRect(*place))
                self._ends_at = max(self._ends_at, place.x + place.width)
        self.setMinimumWidth(self._ends_at + MARGIN_STANDARD)


def under(title: AppTitle, content: QWidget) -> QWidget:
    stacked = QWidget()
    column = QVBoxLayout(stacked)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(0)
    column.addWidget(title)
    column.addWidget(thin_divider.across())
    column.addWidget(content, 1)
    return stacked
