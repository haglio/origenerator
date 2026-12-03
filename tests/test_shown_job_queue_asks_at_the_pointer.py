from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMessageBox, QWidget
from shared_ui.asking import asked_at
from shared_ui.testing import questions_answered

from origenerator.gui.inflight import InFlightItem, RunReading
from tests.qt_exec import faking_exec
from tests.shown_job_queue_support import shown_job_queue


def test_cancel_all_asks_its_question_where_the_pointer_is(qtbot, monkeypatch):
    pointer = QGuiApplication.primaryScreen().availableGeometry().center()
    over = QWidget()
    qtbot.addWidget(over)
    item = InFlightItem(key="a", caption="Alpha Workflow › a paper kite",
                        reading=RunReading(status="queued"), reveal=lambda: None,
                        cancel=lambda: None)
    queue = shown_job_queue(lambda **_kw: [item], over, cursor=lambda: pointer)
    asked_at = []


    def shown(box):
        box.show()
        asked_at.append(box.frameGeometry().center())
        box.close()
        return QMessageBox.StandardButton.No
    faking_exec(monkeypatch, QMessageBox, shown)

    queue.cancel_all()

    [center] = asked_at
    assert (center - pointer).manhattanLength() <= 2, (
        "in a Fun Time session Core sits out of sight, so a question placed over Core "
        "opened where nobody was looking")


def test_a_question_asked_at_the_pointer_has_yes_as_the_default(qtbot, monkeypatch):
    over = QWidget()
    qtbot.addWidget(over)

    asked = questions_answered(monkeypatch, QMessageBox.StandardButton.No)

    asked_at(QPoint(900, 500), over, "Clear ComfyUI's queue", "Clear it?")

    [box] = asked
    assert box.default == QMessageBox.StandardButton.Yes
