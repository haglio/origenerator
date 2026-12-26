from __future__ import annotations

import gc
import re
import weakref
from pathlib import Path
from types import SimpleNamespace

import shiboken6
from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QWidget

from origenerator.deferred import behind_the_press, defer


def _pump(qtbot, ms=100):
    qtbot.wait(ms)


def test_deferred_work_runs_on_the_next_turn(qtbot):
    owner = QWidget()
    qtbot.addWidget(owner)
    ran = []

    defer(owner, lambda: ran.append("now"))

    assert ran == []
    _pump(qtbot)
    assert ran == ["now"]


def test_work_deferred_by_a_dead_owner_never_runs(qtbot):
    owner = QWidget()
    ran = []
    defer(owner, lambda: ran.append("stale"))

    shiboken6.delete(owner)
    _pump(qtbot)

    assert ran == []


class _Drawn(QWidget):
    def __init__(self, happened):
        super().__init__()
        self._happened = happened
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)

    def paintEvent(self, _event):  # noqa: N802 -- Qt's name
        self._happened.append("painted")


def test_work_behind_a_press_begins_once_what_was_drawn_is_painted_and_the_press_is_answered(
        qtbot, qapp, monkeypatch):
    happened = []
    drawn = _Drawn(happened)
    qtbot.addWidget(drawn)
    drawn.show()
    _pump(qtbot)
    happened.clear()
    monkeypatch.setattr(qapp, "press_timing", SimpleNamespace(
        a_background_turn_begins=lambda: happened.append("answered")), raising=False)

    drawn.update()
    behind_the_press(drawn, lambda: happened.append("worked"))
    _pump(qtbot)

    assert happened == ["painted", "answered", "worked"]


def test_the_deferred_call_is_owned_by_the_asker(qtbot):
    owner = QObject()
    defer(owner, lambda: None)

    (timer,) = [c for c in owner.children() if isinstance(c, QTimer)]
    assert timer.isSingleShot()
    assert timer.isActive()


def test_the_work_is_dropped_once_it_has_run(qtbot):
    owner = QObject()
    ran = []
    defer(owner, lambda: ran.append(1))

    (timer,) = [c for c in owner.children() if isinstance(c, QTimer)]
    _pump(qtbot)

    assert ran == [1]
    assert timer._work is None, (
        "a widget the work holds is not kept alive by a timer that has already fired")


def test_each_deferral_is_its_own_pending_call(qtbot):
    owner = QObject()
    ran = []

    defer(owner, lambda: ran.append("first"))
    defer(owner, lambda: ran.append("second"))
    _pump(qtbot)

    assert ran == ["first", "second"]


def test_what_a_dead_owners_work_holds_is_let_go(qtbot):
    owner = QObject()
    held = QObject()
    defer(owner, held.objectName)
    held_wrapper = weakref.ref(held)
    del held

    shiboken6.delete(owner)
    gc.collect()

    assert held_wrapper() is None, "a slideshow deleted before its first turn stayed alive for good"


def test_work_deferred_for_a_while_waits_that_long(qtbot):
    owner = QObject()

    defer(owner, lambda: None, after_ms=300)

    (timer,) = [c for c in owner.children() if isinstance(c, QTimer)]
    assert (timer.isSingleShot(), timer.isActive(), timer.interval()) == (True, True, 300)


def test_no_code_here_hands_qt_a_timer_call_tied_to_an_owner():
    tied = re.compile(r"singleShot\(\s*[^,()]+,\s*self\s*,")
    package = Path(__file__).parent.parent / "origenerator"
    found = [f"{path.relative_to(package)}:{number}"
             for path in package.rglob("*.py")
             for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if tied.search(line)]

    assert found == [], (
        "Qt for Python keeps the callable of a timer tied to an owner deleted before it fires, and "
        "everything the callable reaches with it, for as long as the app runs; defer() lets go")
