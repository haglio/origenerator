from __future__ import annotations

import pytest
from app_support.threading_utils import wait_until
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from origenerator.gui.forms_ahead import FormsAhead
from origenerator.gui.turn_shares import TurnShares

STEP_S = 0.003
ROWS = 10


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class _FormInSteps:
    def __init__(self, key: str, clock: _Clock) -> None:
        self.key = key
        self._clock = clock
        self.rows_left = ROWS
        self.deleted = False

    def build_a_step(self) -> bool:
        if self.rows_left == 0:
            return False
        self.rows_left -= 1
        self._clock.now += STEP_S
        return True

    def finish_building(self) -> None:
        while self.build_a_step():
            pass

    def deleteLater(self) -> None:
        self.deleted = True


def _ahead(qtbot, keys=("a", "b", "c"), *, definitions=None, shown=lambda: True):
    clock = _Clock()
    started: list[_FormInSteps] = []

    def start(key: str, _definitions) -> _FormInSteps:
        started.append(_FormInSteps(key, clock))
        return started[-1]
    owner = QObject()
    ahead = FormsAhead(owner, start, (definitions or {}).get, lambda: keys, shown, clock=clock)
    return ahead, started, owner


def test_making_forms_ahead_stops_for_the_turn_once_its_share_of_the_turn_is_spent(qtbot):
    ahead, started, _owner = _ahead(qtbot)
    ahead.take("a")

    ahead.shares.take_a_share()

    rows_built = sum(ROWS - form.rows_left for form in started)
    assert started
    assert rows_built * STEP_S <= TurnShares.SHARE_OF_A_TURN_S + STEP_S


def test_every_workflow_but_the_one_on_show_gets_a_form_made_ahead(qtbot):
    ahead, started, _owner = _ahead(qtbot)
    ahead.take("a")

    for _turn in range(20):
        ahead.shares.take_a_share()

    assert sorted(form.key for form in started) == ["b", "c"]
    assert all(form.rows_left == 0 for form in started)


def test_a_form_still_being_made_is_finished_when_its_workflow_is_picked(qtbot):
    ahead, started, _owner = _ahead(qtbot)
    ahead.take("a")
    ahead.shares.take_a_share()
    halfway = started[0]

    taken = ahead.take(halfway.key)

    assert (taken, taken.rows_left) == (halfway, 0)


def test_a_tab_out_of_sight_makes_no_forms_ahead(qtbot):
    ahead, started, _owner = _ahead(qtbot, shown=lambda: False)
    ahead.take("a")

    ahead.shares.take_a_share()

    assert started == []


def test_a_form_made_ahead_is_put_away_once_its_workflow_offers_something_else(qtbot):
    definitions = {"a": ["steps"], "b": ["steps"]}
    ahead, started, _owner = _ahead(qtbot, keys=("a", "b"), definitions=definitions)
    ahead.take("a")
    for _turn in range(10):
        ahead.shares.take_a_share()
    definitions["b"] = ["steps", "cfg"]

    assert ahead.take("b") is None
    assert started[0].deleted


def test_a_tab_coming_into_sight_goes_on_making_forms_ahead(qtbot):
    shown = [False]
    ahead, started, _owner = _ahead(qtbot, shown=lambda: shown[0])
    ahead.take("a")
    ahead.shares.take_a_share()
    shown[0] = True

    ahead.came_into_sight()

    wait_until(lambda: sorted(form.key for form in started) == ["b", "c"],
               pump=QApplication.processEvents)


def test_a_form_that_fails_to_start_leaves_the_next_turn_free_to_try_again(qtbot):
    clock = _Clock()
    started: list[_FormInSteps] = []
    failures = [RuntimeError("not ready")]

    def start(key: str, _definitions) -> _FormInSteps:
        if failures:
            raise failures.pop()
        started.append(_FormInSteps(key, clock))
        return started[-1]
    owner = QObject()
    ahead = FormsAhead(owner, start, {}.get, lambda: ("a", "b"), lambda: True, clock=clock)
    ahead.take("a")
    with pytest.raises(RuntimeError):
        ahead.shares.take_a_share()

    ahead.shares.take_a_share()

    assert [form.key for form in started] == ["b"]
