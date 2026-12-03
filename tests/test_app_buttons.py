from __future__ import annotations

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from shared_ui.colors import BG_PRIMARY
from shared_ui.reference import REFERENCE_WINDOW_TITLE, ReferenceDialog
from shared_ui.spacing import BUTTON_SIZE_HUD

from origenerator.gui import icons, omnipause, two_screens
from origenerator.gui.app_buttons import AppButtons, AppHandlers
from origenerator.gui.two_screens import TwoScreens
from tests.lit_switches import lit_in


def _handlers(**overrides) -> AppHandlers:
    fields = {name: (lambda *a: None) for name in AppHandlers._fields}
    fields.update(overrides)
    return AppHandlers(**fields)


@pytest.fixture
def buttons(qtbot):
    def build(handlers=None, *, sides=None):
        made = AppButtons(handlers or _handlers(), sides or TwoScreens())
        for group in made.groups:
            for button in group:
                qtbot.addWidget(button)
        return made
    return build


def test_the_buttons_stand_in_fun_times_dashboard_groups(buttons):
    made = buttons()

    assert made.groups == (
        (made.power, made.play_pause, made.reference, made.mic),
        (made.switch, made.radio),
    ), ("Quit, Pause everything, the reference and Voice first, as on Fun Time's Dashboard, "
        "then what only this app has")


def test_every_button_is_the_huds_square(buttons):
    made = buttons()

    assert {button.size() for group in made.groups for button in group} == {
        QSize(BUTTON_SIZE_HUD, BUTTON_SIZE_HUD)}


def test_the_microphone_is_voice_as_on_fun_times_dashboard(buttons):
    assert buttons().mic.toolTip().startswith("Voice: ")


def test_a_switch_hands_its_handler_the_state_it_landed_in(buttons):
    heard = []
    made = buttons(_handlers(toggle_radio=heard.append, toggle_mic=heard.append))

    made.radio.setChecked(True)
    made.radio.setChecked(False)
    made.mic.setChecked(True)

    assert heard == [True, False, True]


def test_turning_the_radio_on_presses_its_switch(buttons):
    heard = []
    made = buttons(_handlers(toggle_radio=heard.append))

    made.turn_the_radio_on()

    assert (made.radio.isChecked(), heard) == (True, [True])


def test_the_radio_switch_turned_on_in_a_paused_room_is_lit_yellow_at_once(buttons):
    switch = buttons().radio
    omnipause.freeze(True)

    switch.setChecked(True)

    assert lit_in(switch) == "yellow"


def test_the_radio_switch_lit_in_a_paused_room_draws_its_mark_dark_on_the_yellow(buttons):
    switch = buttons().radio
    omnipause.freeze(True)

    lit = switch.icon().pixmap(QSize(48, 48), QIcon.Mode.Normal, QIcon.State.On).toImage()
    inked = [lit.pixelColor(x, y) for y in range(lit.height()) for x in range(lit.width())
             if lit.pixelColor(x, y).alpha() == 255]

    assert inked
    assert all(color == BG_PRIMARY for color in inked), (
        "the family's yellow is light, so a mark on it takes the dark ink a lit yellow control "
        "on a HUD does")


def test_the_radio_switch_off_looks_the_same_in_a_paused_room_as_in_a_playing_one(buttons):
    switch = buttons().radio
    playing = switch.grab().toImage()

    omnipause.freeze(True)

    assert switch.grab().toImage() == playing


def test_the_play_pause_button_asks_the_room_to_pause_or_play(buttons):
    asked = []
    made = buttons(_handlers(pause_or_play=lambda: asked.append(True)))

    made.play_pause.click()

    assert asked == [True]


def test_the_play_pause_button_shows_what_a_press_would_do_as_fun_times_does(buttons):
    made = buttons()
    assert made.play_pause.toolTip() == "Pause everything"

    omnipause.freeze(True)
    assert made.play_pause.toolTip() == "Play everything"

    omnipause.freeze(False)
    assert made.play_pause.toolTip() == "Pause everything"


def test_the_play_pause_button_is_lit_exactly_while_everything_plays(buttons):
    made = buttons()
    assert made.play_pause.isChecked()

    omnipause.freeze(True)
    assert not made.play_pause.isChecked()

    made.play_pause.click()
    assert not made.play_pause.isChecked()


def test_the_power_button_quits(buttons):
    asked = []
    made = buttons(_handlers(quit=lambda: asked.append(True)))

    made.power.click()

    assert asked == [True]
    assert made.power.toolTip() == "Quit"


def test_the_question_mark_opens_the_reference_lit_blue_and_closing_the_reference_darkens_it(buttons):
    made = buttons()
    assert made.reference.toolTip() == REFERENCE_WINDOW_TITLE

    made.reference.click()
    [opened] = [window for window in QApplication.topLevelWidgets()
                if isinstance(window, ReferenceDialog) and window.isVisible()]
    assert made.reference.isChecked()

    opened.close()
    assert not made.reference.isChecked()

    made.reference.click()
    made.reference.click()
    assert not any(isinstance(window, ReferenceDialog) and window.isVisible()
                   for window in QApplication.topLevelWidgets())


@pytest.fixture
def pointed(monkeypatch):
    drawn = []
    real = icons.switch_icon
    monkeypatch.setattr(icons, "switch_icon",
                        lambda direction: drawn.append(direction) or real(direction))
    return drawn


def test_the_switch_points_the_way_core_would_move_once_core_is_up(buttons, pointed):
    sides = TwoScreens()
    made = buttons(sides=sides)

    sides.core_is_up.emit()

    assert (made.switch.toolTip(), pointed[-1]) == ("Switch Core and the slideshow", "right")


def test_the_buttons_ask_about_no_monitor_until_core_is_up(buttons, monkeypatch):
    def no_monitor_to_ask_about():
        raise AssertionError("a monitor was asked about")
    monkeypatch.setattr(two_screens, "screens", no_monitor_to_ask_about)

    buttons()


def test_a_press_on_the_switch_trades_the_monitors_and_turns_the_arrow_round(
        buttons, pointed):
    sides = TwoScreens()
    made = buttons(sides=sides)

    made.switch.click()

    assert (sides.core_on(), pointed[-1]) == ("portrait", "left")
