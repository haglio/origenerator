from __future__ import annotations

import pytest
from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QApplication, QPushButton
from shared_ui.colors import TEXT_SECONDARY
from shared_ui.icons import CANVAS, icon_pixmap
from shared_ui.spacing import BUTTON_SIZE

from origenerator.gui.copy_button import CopyButton
from origenerator.gui.square_buttons import draw_in_fun_time, landing


@pytest.fixture(autouse=True)
def _clear_clipboard():
    QApplication.clipboard().clear()


def test_copies_fixed_text(qtbot):
    btn = CopyButton("out.png")
    qtbot.addWidget(btn)
    btn.click()
    assert QApplication.clipboard().text() == "out.png"


def test_copies_a_live_value_read_at_click_time(qtbot):
    edited = {"value": "first"}
    btn = CopyButton(lambda: edited["value"])
    qtbot.addWidget(btn)
    edited["value"] = "second"
    btn.click()
    assert QApplication.clipboard().text() == "second"


def test_is_a_button_tagged_for_styling_and_lookup(qtbot):
    btn = CopyButton("x")
    qtbot.addWidget(btn)
    assert isinstance(btn, QPushButton)
    assert btn.objectName() == "copyButton"


@pytest.mark.parametrize("in_fun_time", [False, True])
def test_is_a_square_the_size_of_every_other_icon_button(qtbot, in_fun_time):
    draw_in_fun_time(in_fun_time)
    try:
        btn = CopyButton("x")
        qtbot.addWidget(btn)
        edge = landing(BUTTON_SIZE)
        assert (btn.minimumSize(), btn.maximumSize()) == (QSize(edge, edge), QSize(edge, edge))
    finally:
        draw_in_fun_time(False)


def test_wears_the_familys_copy_mark(qtbot):
    btn = CopyButton("x")
    qtbot.addWidget(btn)
    side = int(CANVAS)

    drawn = btn.icon().pixmap(QSize(side, side)).toImage()
    assert drawn == icon_pixmap("copy", side, TEXT_SECONDARY).toImage()


def test_a_click_shows_the_check_mark_for_about_a_second_and_then_the_copy_mark_again(qtbot):
    btn = CopyButton("x")
    qtbot.addWidget(btn)
    side = btn.iconSize().width()
    before = btn.icon().pixmap(QSize(side, side)).toImage()

    btn.click()
    shown = btn.icon().pixmap(QSize(side, side)).toImage()
    back, = btn.findChildren(QTimer)
    back.timeout.emit()

    assert shown == icon_pixmap("check", side, TEXT_SECONDARY).toImage()
    assert btn.icon().pixmap(QSize(side, side)).toImage() == before
