from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from PySide6.QtWidgets import QToolButton, QWidget
from shared_ui.colors import BG_PRIMARY
from shared_ui.icon_button import fill_square_with_icon
from shared_ui.palette import YELLOW, as_hex
from shared_ui.reference import REFERENCE_WINDOW_TITLE
from shared_ui.spacing import BUTTON_SIZE_HUD

from origenerator.config import RADIO_STATIONS
from origenerator.gui import icons, omnipause
from origenerator.gui.lit_buttons import (
    LIT,
    LitOnlyByWhatItShows,
    lit,
    lit_by_what_it_shows,
    lit_switch,
    tool_button,
)
from origenerator.gui.reference_window import ReferenceWindow
from origenerator.gui.two_screens import LEFT, TwoScreens

_LIT_WHILE_THE_ROOM_IS_PAUSED = lit(as_hex(YELLOW))

VOICE_TIP = ("Voice: bare words for the collections and this bank (“experiments”, "
             "“undo”, “star”), Fun Time's own words over a slideshow (“next”, "
             "“trash”, “lock”), and orders about the image (“enhance”, “fix "
             "hands”, “animate as kino”)")


class AppHandlers(NamedTuple):
    quit: Callable[[], None]
    pause_or_play: Callable[[], None]
    toggle_mic: Callable[[bool], None]
    toggle_radio: Callable[[bool], None]


class _AudioSwitch(QToolButton):
    def set_frozen(self, frozen: bool) -> None:
        self.setStyleSheet(_LIT_WHILE_THE_ROOM_IS_PAUSED if frozen else LIT)
        self.setIcon(icons.radio_icon(lit_ink=BG_PRIMARY if frozen else None))


class _PlayPause(LitOnlyByWhatItShows):
    def set_frozen(self, frozen: bool) -> None:
        self.setChecked(not frozen)
        self.setIcon(icons.play_icon() if frozen else icons.pause_icon())
        self.setToolTip("Play everything" if frozen else "Pause everything")


def _reference_button() -> QToolButton:
    button = QToolButton()
    button.setIcon(icons.question_icon())
    button.setToolTip(REFERENCE_WINDOW_TITLE)
    button.setCheckable(True)
    button.setStyleSheet(LIT)
    ReferenceWindow(button)
    return button


class AppButtons:
    def __init__(self, handlers: AppHandlers, two_screens: TwoScreens):
        self._two_screens = two_screens
        self.power = tool_button(icons.power_icon(), "Quit", handlers.quit)
        self.play_pause = lit_by_what_it_shows(icons.pause_icon(), "", handlers.pause_or_play,
                                               kind=_PlayPause)
        omnipause.holds(self.play_pause)
        self.reference = _reference_button()
        self.mic = lit_switch(icons.mic_icon(), VOICE_TIP, handlers.toggle_mic)
        self.switch = tool_button(icons.switch_icon(LEFT), "Switch Core and the slideshow",
                                  two_screens.switch)
        self.radio = tool_button(
            icons.radio_icon(),
            f"Origenerator Radio: play {RADIO_STATIONS} library videos at once, "
            "audio only, shuffling endlessly",
            handlers.toggle_radio, checkable=True, kind=_AudioSwitch,
        )
        omnipause.holds(self.radio)
        self.groups = ((self.power, self.play_pause, self.reference, self.mic),
                       (self.switch, self.radio))
        for group in self.groups:
            for button in group:
                fill_square_with_icon(button, size=BUTTON_SIZE_HUD)
        two_screens.core_is_up.connect(self._point_the_switch_where_core_would_move)
        two_screens.switched.connect(self._point_the_switch_where_core_would_move)

    def keep_out_of_sight_in(self, owner: QWidget) -> None:
        for group in self.groups:
            for button in group:
                button.setParent(owner)
                button.hide()

    def _point_the_switch_where_core_would_move(self) -> None:
        self.switch.setIcon(icons.switch_icon(self._two_screens.core_would_move()))

    def turn_the_radio_on(self) -> None:
        self.radio.setChecked(True)
