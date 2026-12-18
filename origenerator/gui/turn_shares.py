from __future__ import annotations

import time
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer
from shared_ui import press_timing

from origenerator.one_look import one_look


class TurnShares(QObject):
    SHARE_OF_A_TURN_S = 0.008

    def __init__(self, parent: QObject, step: Callable[[], bool], *,
                 may_go_on: Callable[[], bool] = lambda: True,
                 clock: Callable[[], float] = time.perf_counter,
                 turn_begins: Callable[[], None] = press_timing.a_background_turn_begins):
        super().__init__(parent)
        self._step = step
        self._may_go_on = may_go_on
        self._clock = clock
        self._turn_begins = turn_begins
        self._next_turn = QTimer(self)
        self._next_turn.setSingleShot(True)
        self._next_turn.setInterval(0)
        self._next_turn.timeout.connect(self.take_a_share)

    def start(self) -> None:
        self._next_turn.start()

    def take_a_share(self) -> None:
        if not self._may_go_on():
            return
        self._turn_begins()
        with one_look():
            until = self._clock() + self.SHARE_OF_A_TURN_S
            while self._clock() < until:
                if not self._step():
                    return
        self._next_turn.start()
