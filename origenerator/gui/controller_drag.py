from __future__ import annotations

import shiboken6
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QWidget

from origenerator.gui.drags import Carried


def _taker_under(widget: QWidget | None) -> QWidget | None:
    while widget is not None:
        if widget.acceptDrops() and widget.isEnabled():
            return widget
        if widget.isWindow():
            return None
        widget = widget.parentWidget()
    return None


class ControllerDrag:
    def __init__(self, carried: Carried) -> None:
        self._carried = carried
        self._actions = Qt.DropAction(carried.action)
        self._over: QWidget | None = None
        self._at = QPoint()
        self._takes_it = False

    def move(self, under: QWidget | None, at: QPoint) -> None:
        self._at = at
        taker = _taker_under(under)
        if taker is not self._over:
            self._leave()
            self._over = taker
            if taker is None or not self._sent(QDragEnterEvent(
                    taker.mapFromGlobal(at), self._actions, self._carried.mime,
                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)):
                self._takes_it = False
                return
        if self._over is not None:
            self._takes_it = self._sent(QDragMoveEvent(
                self._over.mapFromGlobal(at), self._actions, self._carried.mime,
                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))

    def let_go(self) -> None:
        if self._still_over() and self._takes_it:
            self._sent(QDropEvent(
                QPointF(self._over.mapFromGlobal(self._at)), self._actions, self._carried.mime,
                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
            self._over = None
        self.give_up()

    def give_up(self) -> None:
        self._leave()
        self._carried.ended()

    def _leave(self) -> None:
        if self._still_over():
            QApplication.sendEvent(self._over, QDragLeaveEvent())
        self._over = None

    def _still_over(self) -> bool:
        return self._over is not None and shiboken6.isValid(self._over)

    def _sent(self, event) -> bool:
        QApplication.sendEvent(self._over, event)
        return event.isAccepted()
