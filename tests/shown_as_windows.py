from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QWidget


class _ShownAsWindows(QObject):
    def __init__(self):
        super().__init__()
        self.names: list[str] = []

    def eventFilter(self, watched, event):  # noqa: N802 -- Qt's name
        if (event.type() == QEvent.Type.Show and isinstance(watched, QWidget)
                and watched.isWindow()):
            self.names.append(type(watched).__name__)
        return False


@contextmanager
def shown_as_windows() -> Iterator[list[str]]:
    shown = _ShownAsWindows()
    QApplication.instance().installEventFilter(shown)
    try:
        yield shown.names
    finally:
        QApplication.instance().removeEventFilter(shown)
