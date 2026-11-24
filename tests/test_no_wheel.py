from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QStyle,
    QStyleOptionSpinBox,
    QWidget,
)

from origenerator.gui.no_wheel import (
    NoWheelDoubleSpinBox,
    NoWheelDropdown,
    NoWheelSpinBox,
)
from origenerator.gui.stylesheet import build_stylesheet

_MODELS = [
    "split_files/diffusion_models/example_i2v_high_noise_14B_fp8.safetensors",
    "split_files/diffusion_models/example_i2v_low_noise_14B_fp8.safetensors",
]


def _wheel():
    return QWheelEvent(
        QPointF(1, 1), QPointF(1, 1), QPoint(0, 0), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )


def _long_dropdown(qtbot):
    w = NoWheelDropdown()
    w.addItems(_MODELS)
    qtbot.addWidget(w)
    return w


def test_a_dropdown_ignores_the_wheel(qtbot):
    w = NoWheelDropdown()
    w.addItems(["a", "b", "c"])
    w.setCurrentIndex(1)
    qtbot.addWidget(w)
    event = _wheel()

    w.wheelEvent(event)

    assert w.currentIndex() == 1
    assert not event.isAccepted()


def test_a_spinner_ignores_the_wheel(qtbot):
    w = NoWheelSpinBox()
    w.setRange(0, 100)
    w.setValue(5)
    qtbot.addWidget(w)
    event = _wheel()

    w.wheelEvent(event)

    assert w.value() == 5
    assert not event.isAccepted()


def test_a_double_spinner_ignores_the_wheel(qtbot):
    w = NoWheelDoubleSpinBox()
    w.setRange(0.0, 10.0)
    w.setValue(2.5)
    qtbot.addWidget(w)
    event = _wheel()

    w.wheelEvent(event)

    assert w.value() == 2.5
    assert not event.isAccepted()


def test_a_long_item_does_not_hold_the_form_open(qtbot):
    w = _long_dropdown(qtbot)

    assert w.minimumSizeHint().width() < w.fontMetrics().horizontalAdvance(_MODELS[0]) / 3


def test_a_placeholder_does_not_hold_the_form_open_either(qtbot):
    bare = _long_dropdown(qtbot)
    w = _long_dropdown(qtbot)
    w.setPlaceholderText("Select a workflow…")

    assert w.minimumSizeHint().width() == bare.minimumSizeHint().width()



def test_a_dropdowns_floor_grows_with_its_font(qtbot):
    w = _long_dropdown(qtbot)
    floor = w.minimumSizeHint().width()
    font = w.font()
    font.setPointSizeF(font.pointSizeF() * 2)

    w.setFont(font)

    assert w.minimumSizeHint().width() > floor + w.floor_chars * 4, (
        "the floor is the sum Qt makes for a full-length value, so it tracks the font")


def test_a_dropdowns_floor_grows_with_its_stylesheets_padding(
        qtbot, sheet_put_back_for_later_tests):
    app = sheet_put_back_for_later_tests
    sheet = app.styleSheet()
    app.setStyleSheet(sheet + " QComboBox { padding: 4px 8px; }")
    floor = _long_dropdown(qtbot).minimumSizeHint().width()

    app.setStyleSheet(sheet + " QComboBox { padding: 4px 8px 4px 48px; }")

    assert _long_dropdown(qtbot).minimumSizeHint().width() > floor + 20, (
        "the floor is the sum Qt makes for a full-length value, so it tracks the stylesheet")


def test_a_dropdown_with_nothing_picked_shows_its_placeholder(qtbot):
    w = _long_dropdown(qtbot)
    w.setPlaceholderText("Select a workflow…")
    w.setCurrentIndex(-1)

    assert w.display_text(1000) == "Select a workflow…"


def test_a_squeezed_value_elides_rather_than_cuts_off(qtbot):
    w = _long_dropdown(qtbot)
    w.setCurrentIndex(0)
    whole = w.fontMetrics().horizontalAdvance(_MODELS[0])

    assert w.display_text(whole) == _MODELS[0]
    squeezed = w.display_text(whole // 4)
    assert squeezed != _MODELS[0]
    assert squeezed.endswith("…")


def test_it_still_asks_for_its_longest_item(qtbot):
    labels = ["Newest first", "Model + LoRA bands"]
    stock = QComboBox()
    stock.addItems(labels)
    qtbot.addWidget(stock)
    w = NoWheelDropdown()
    w.addItems(labels)
    qtbot.addWidget(w)

    assert w.sizeHint() == stock.sizeHint()
    assert w.display_text(w.sizeHint().width()) == "Newest first"


@pytest.mark.parametrize("make", [NoWheelSpinBox, NoWheelDoubleSpinBox])
def test_a_spinner_squeezed_to_its_floor_still_shows_its_longest_value_clear_of_its_arrows(
        qtbot, sheet_put_back_for_later_tests, make):
    sheet_put_back_for_later_tests.setStyleSheet(build_stylesheet())
    host = QWidget()
    row = QHBoxLayout(host)
    spinner = make()
    spinner.setMaximum(8192)
    spinner.setValue(8192)
    row.addWidget(spinner)
    row.addStretch(1)
    qtbot.addWidget(host)
    host.show()
    spinner.setFixedWidth(spinner.minimumSizeHint().width())
    QApplication.processEvents()

    edit = spinner.lineEdit()
    edit.setCursorPosition(len(edit.text()))
    text_ends = edit.mapTo(spinner, QPoint(edit.cursorRect().right(), 0)).x()
    option = QStyleOptionSpinBox()
    spinner.initStyleOption(option)
    arrows_start = spinner.style().subControlRect(
        QStyle.ComplexControl.CC_SpinBox, option, QStyle.SubControl.SC_SpinBoxUp, spinner).left()

    assert 0 < arrows_start - text_ends <= 12, (
        "the floor is the room its longest value needs beside its arrows, and no wider")

