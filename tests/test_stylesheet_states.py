from __future__ import annotations

from app_support.threading_utils import wait_until
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QPlainTextEdit, QVBoxLayout, QWidget
from shared_ui.colors import BG_BUTTON, BG_BUTTON_ACTIVE, BLUE, BORDER_SUBTLE

from origenerator.gui.prompt_boxes import mark_in_use
from origenerator.gui.stylesheet import CHOSEN, build_stylesheet


def _lightness(color: QColor) -> float:
    return 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()


def test_a_checked_button_takes_the_familys_on_ground(qtbot):
    sheet = build_stylesheet()

    assert BG_BUTTON_ACTIVE.name() in sheet
    assert "QToolButton:checked" in sheet
    assert "QPushButton:checked" in sheet


def test_the_on_ground_is_lighter_than_the_resting_one(qtbot):
    assert _lightness(BG_BUTTON_ACTIVE) > _lightness(BG_BUTTON), (
        "a button comes forward when it is engaged: a darker ground when on would read as pressed and stuck")


def test_a_button_whose_on_state_is_a_choice_goes_blue(qtbot):
    sheet = build_stylesheet()

    assert f'QAbstractButton[{CHOSEN}="true"]:checked' in sheet
    assert BLUE.name() in sheet


def _border_color_while_focused(qtbot, in_use: bool) -> QColor:
    window = QWidget()
    window.setStyleSheet(build_stylesheet())
    box = QPlainTextEdit("a made-up prompt", window)
    QVBoxLayout(window).addWidget(box)
    mark_in_use(box, in_use, "")
    qtbot.addWidget(window)
    window.show()
    window.activateWindow()
    box.setFocus()
    wait_until(box.hasFocus, pump=QApplication.processEvents)
    return box.grab().toImage().pixelColor(0, box.height() // 2)


def test_a_box_you_can_type_in_shows_the_blue_border_while_it_has_the_keyboard(qtbot):
    assert _border_color_while_focused(qtbot, in_use=True) == BLUE


def test_a_box_the_run_ignores_never_shows_the_blue_border(qtbot):
    assert _border_color_while_focused(qtbot, in_use=False) == BORDER_SUBTLE


def _crossed_out_after_marking(qtbot, *uses: bool) -> bool:
    window = QWidget()
    window.setStyleSheet(build_stylesheet())
    box = QPlainTextEdit("a made-up prompt", window)
    QVBoxLayout(window).addWidget(box)
    qtbot.addWidget(window)
    window.show()
    for in_use in uses:
        mark_in_use(box, in_use, "")
    return box.font().strikeOut()


def test_the_text_of_a_box_the_run_ignores_is_crossed_out(qtbot):
    assert _crossed_out_after_marking(qtbot, False)


def test_the_text_of_a_box_back_in_use_is_no_longer_crossed_out(qtbot):
    assert not _crossed_out_after_marking(qtbot, False, True)
