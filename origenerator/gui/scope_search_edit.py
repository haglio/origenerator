from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLineEdit, QToolButton
from shared_ui.spacing import BUTTON_ICON, GAP_SMALL
from shared_ui.working_icon import WorkingIcon

_CIRCLE_ROOM = BUTTON_ICON + 2 * GAP_SMALL
_PREFIX = "Search "
_TRAILING = "…"
_CHROME = 12


class ScopeSearchEdit(QLineEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._scope = ""
        self._circle = WorkingIcon(self)
        self._circle.valueChanged.connect(lambda _angle: self.update())
        self._render_placeholder()

    def working(self) -> bool:
        return self._circle.state() == WorkingIcon.State.Running

    def set_working(self, working: bool):
        if working == self.working():
            return
        self.setTextMargins(0, 0, _CIRCLE_ROOM if working else 0, 0)
        if working:
            self._circle.start()
        else:
            self._circle.stop()
        self.update()

    def set_scope(self, path: str):
        if path != self._scope:
            self._scope = path
            self._render_placeholder()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            if self.text():
                self.clear()
            else:
                self.clearFocus()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render_placeholder()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.working():
            return
        painter = QPainter(self)
        self._circle.draw(painter, self._circle_box())
        painter.end()

    def _circle_box(self) -> QRectF:
        end = min((button.geometry().left() for button in self.findChildren(QToolButton)
                   if button.isVisibleTo(self)), default=self.contentsRect().right())
        return QRectF(end - _CIRCLE_ROOM + GAP_SMALL, (self.height() - BUTTON_ICON) / 2,
                      BUTTON_ICON, BUTTON_ICON)

    def _render_placeholder(self):
        metrics = self.fontMetrics()
        room = (self.contentsRect().width() - _CHROME
                - metrics.horizontalAdvance(_PREFIX + _TRAILING))
        path = metrics.elidedText(self._scope, Qt.TextElideMode.ElideLeft,
                                  max(room, 0))
        tail = _TRAILING if path == self._scope else ""
        self.setPlaceholderText(f"{_PREFIX}{path}{tail}")
