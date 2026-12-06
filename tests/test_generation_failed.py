from __future__ import annotations

from collections import Counter

from PySide6.QtWidgets import QPushButton, QWidget

from origenerator.gui.generation_failed import TITLE, GenerationFailed, worded
from tests.alert_windows import message_of, open_alerts


def test_each_reason_is_said_once_with_how_many_generations_it_stopped():
    assert worded(Counter({"no such model": 1, "out of memory": 2})) == (
        "no such model\n\nout of memory (2 generations)")


def test_a_failure_is_said_in_the_familys_alert_window(qtbot):
    window = QWidget()
    qtbot.addWidget(window)

    GenerationFailed(window).say("no such model", a_session_can_work_on=True)

    (shown,) = open_alerts(window)
    assert shown.windowTitle() == TITLE
    assert message_of(shown) == "no such model"


def test_a_failure_window_offers_work_on_this(qtbot):
    window = QWidget()
    qtbot.addWidget(window)

    GenerationFailed(window).say("no such model", a_session_can_work_on=True)

    (shown,) = open_alerts(window)
    assert offers_work_on_this(shown)


def test_a_failure_no_session_can_work_on_offers_no_work_on_this(qtbot):
    window = QWidget()
    qtbot.addWidget(window)

    GenerationFailed(window).say("the site refused it", a_session_can_work_on=False)

    (shown,) = open_alerts(window)
    assert not offers_work_on_this(shown)


def test_a_window_saying_both_kinds_offers_work_on_this(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    generation_failed = GenerationFailed(window)

    generation_failed.say("no such model", a_session_can_work_on=True)
    generation_failed.say("the site refused it", a_session_can_work_on=False)

    (shown,) = open_alerts(window)
    assert offers_work_on_this(shown)


def offers_work_on_this(shown) -> bool:
    return "Work on this" in [button.text() for button in shown.findChildren(QPushButton)]


def test_failures_while_it_is_open_leave_one_window_saying_them_all(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    generation_failed = GenerationFailed(window)

    for reason in ("no such model", "out of memory", "no such model"):
        generation_failed.say(reason, a_session_can_work_on=True)

    (shown,) = open_alerts(window)
    assert message_of(shown) == "no such model (2 generations)\n\nout of memory"


def test_a_failure_after_the_window_is_dismissed_is_counted_afresh(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    generation_failed = GenerationFailed(window)
    generation_failed.say("no such model", a_session_can_work_on=True)
    generation_failed.say("no such model", a_session_can_work_on=True)
    (first,) = open_alerts(window)

    first.accept()
    generation_failed.say("no such model", a_session_can_work_on=True)

    (second,) = open_alerts(window)
    assert second is not first
    assert message_of(second) == "no such model"
