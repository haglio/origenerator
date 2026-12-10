from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QPushButton, QWidget
from shared_ui.colors import TEXT_SECONDARY
from shared_ui.copied import show_the_check_mark
from shared_ui.icons import CANVAS, icon_pixmap
from shared_ui.spacing import BUTTON_ICON_INSET, BUTTON_PAD_H_TIGHT

from origenerator.gui.kept_room import kept_room_while_hidden

HIDE_AFTER_LEAVING_MS = 150


class IconButton(QPushButton):

    def __init__(self, icon: QIcon, tooltip: str, name: str, parent=None):
        super().__init__(parent)
        self.setObjectName(name)
        self.setIcon(icon)
        self.setIconSize(QSize(14, 14))
        self.setToolTip(tooltip)
        self.setStyleSheet(f"padding: {BUTTON_ICON_INSET}px {BUTTON_PAD_H_TIGHT}px;")
        self.setCursor(Qt.CursorShape.PointingHandCursor)


class CopyButton(IconButton):
    def __init__(self, source, parent=None):
        super().__init__(_copy_icon(), "Copy to clipboard", "copyButton", parent)
        self._source = source
        self.clicked.connect(self._copy)

    def _copy(self):
        text = self._source() if callable(self._source) else self._source
        QApplication.clipboard().setText(text)
        show_the_check_mark(self, color=TEXT_SECONDARY)


class _ShownWhileHovered(QObject):
    def __init__(self, button: QWidget, areas: tuple[QWidget, ...]):
        super().__init__(button)
        self._button = button
        self._hovered: set[int] = set()
        self._hide_soon = QTimer(self)
        self._hide_soon.setSingleShot(True)
        self._hide_soon.setInterval(HIDE_AFTER_LEAVING_MS)
        self._hide_soon.timeout.connect(self._hide_unless_hovered)
        kept_room_while_hidden(button).hide()
        for area in areas:
            area.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Enter:
            self._hovered.add(id(watched))
            self._hide_soon.stop()
            self._button.show()
        elif event.type() == QEvent.Type.Leave:
            self._hovered.discard(id(watched))
            if not self._hovered:
                self._hide_soon.start()
        return False

    def _hide_unless_hovered(self):
        if not self._hovered:
            self._button.hide()


def shown_while_hovered(button: QWidget, *areas: QWidget) -> None:
    _ShownWhileHovered(button, areas)


def _copy_icon() -> QIcon:
    return QIcon(icon_pixmap("copy", int(CANVAS), TEXT_SECONDARY))
