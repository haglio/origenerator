"""Run something on the next turn of the event loop, owned by whoever asked.

QTimer.singleShot(0, a_lambda) wraps the callable in a PyQt proxy parented to nothing, so a redraw
between the post and the delivery can free the callable while its event is queued, and the call then
crashes the process with an access violation and no traceback. Here the timer is a child of the owner and
holds the callable itself: destroying the owner destroys the timer and its pending event.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QTimer
from PySide6.QtWidgets import QWidget
from shared_ui import press_timing


class _DeferredCall(QTimer):
    def __init__(self, owner: QObject, work: Callable[[], None], after_ms: int):
        super().__init__(owner)
        self._work = work
        self.setSingleShot(True)
        self.timeout.connect(self._fire)
        self.start(after_ms)

    def _fire(self) -> None:
        work, self._work = self._work, None
        self.deleteLater()
        if work is not None:
            work()


def defer(owner: QObject, work: Callable[[], None], *, after_ms: int = 0) -> None:
    _DeferredCall(owner, work, after_ms)


def behind_the_press(owner: QWidget, work: Callable[[], None]) -> None:
    def once_the_press_is_answered() -> None:
        QCoreApplication.sendEvent(owner.window(), QEvent(QEvent.Type.UpdateRequest))
        press_timing.a_background_turn_begins()
        work()
    defer(owner, once_the_press_is_answered)
