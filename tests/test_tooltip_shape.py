from __future__ import annotations

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QToolTip
from shared_ui.testing import hover
from shared_ui.tooltip_shape import shaped

from origenerator.gui.stylesheet import dress_application

LONG = ("How strictly the model obeys the prompt. Too low drifts off it; too high burns "
        "contrast & flattens <detail>.")


def test_the_dressed_app_shows_a_long_tooltip_as_a_block(qapp, qtbot):
    dress_application(qapp, None)
    label = QLabel("hover me")
    label.setToolTip(LONG)
    qtbot.addWidget(label)
    label.show()

    hover(label, QPoint(2, 2))

    assert QToolTip.text() == shaped(LONG)


def test_the_dressed_app_shows_a_long_choice_tooltip_as_a_block(qapp, qtbot):
    dress_application(qapp, None)
    choices = QListWidget()
    item = QListWidgetItem("euler")
    item.setToolTip(LONG)
    choices.addItem(item)
    qtbot.addWidget(choices)
    choices.show()

    hover(choices.viewport(), choices.visualItemRect(item).center())

    assert QToolTip.text() == shaped(LONG)
