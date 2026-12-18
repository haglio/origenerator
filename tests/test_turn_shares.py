from __future__ import annotations

from app_support.threading_utils import wait_until
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from origenerator.gui.turn_shares import TurnShares


def test_each_share_of_a_turn_tells_the_press_timing_it_is_background_work(qapp):
    told = []
    steps_left = [3]

    def a_step() -> bool:
        steps_left[0] -= 1
        return False

    owner = QObject()
    shares = TurnShares(owner, a_step, turn_begins=lambda: told.append(steps_left[0]))
    shares.start()
    wait_until(lambda: told, pump=QApplication.processEvents)

    assert told == [3]
