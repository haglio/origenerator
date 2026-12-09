from __future__ import annotations

import logging
from unittest.mock import patch

import pytest
from app_support.win32 import TaskbarApp
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from origenerator.app import CHECKOUT
from origenerator.boot_passes import (
    MAINTENANCE,
)
from origenerator.boot_steps import (
    BUILDING_THE_INTERFACE,
    CONNECTING,
    OPENING_THE_LIBRARY,
    STARTING_PCLOUD,
    STARTING_THE_SERVER,
    boot_steps,
)
from origenerator.fun_time_mode import WINDOW_TITLE
from origenerator.gui.loading_screen import (
    CANCEL_HINT,
    CAPTION,
    Loading,
    LoadingCanceled,
    loading_screen,
)
from tests.loading_screens import LoadingScreenInThisProcess

_STEPS = boot_steps(MAINTENANCE)


def _screen():
    with patch("origenerator.gui.loading_screen.LoadingProcess.open",
               side_effect=LoadingScreenInThisProcess):
        return loading_screen(CHECKOUT / "icon.ico", None, _STEPS, app_id=None, taskbar=None)


def test_window_title_identifies_app(qtbot):
    screen = _screen()
    qtbot.addWidget(screen)

    assert screen.windowTitle() == CAPTION


def test_the_splash_never_wears_the_apps_own_caption(qtbot):
    screen = _screen()
    qtbot.addWidget(screen)

    assert screen.windowTitle() != WINDOW_TITLE, (
        "a hosting Fun Time session finds Core by that exact caption, and would take the loading "
        "screen for it")


def test_it_opens_on_the_boots_first_words_offering_esc(qtbot):
    screen = _screen()
    qtbot.addWidget(screen)

    assert (screen.panel.wordmark, screen.panel.status, screen.panel.hint) == (
        "Origenerator", STARTING_THE_SERVER, CANCEL_HINT)
    assert screen.panel.icon is not None


def test_every_line_the_boot_says_is_a_step_the_bar_knows():
    said = [step for step, _weight in _STEPS]

    assert said[:3] == [STARTING_THE_SERVER, STARTING_PCLOUD, OPENING_THE_LIBRARY]
    assert said[-2:] == [CONNECTING, BUILDING_THE_INTERFACE]
    assert said[3:-2] == [boot_pass.status for boot_pass in MAINTENANCE if boot_pass.status]


def test_it_runs_in_a_process_of_its_own_wearing_the_taskbar_button_it_is_handed(tmp_path):
    button = TaskbarApp("Origenerator - preview of the example", tmp_path / "preview.ico",
                        "example relaunch command")

    with patch("origenerator.gui.loading_screen.LoadingProcess") as process:
        loading_screen(CHECKOUT / "icon.ico", None, _STEPS, app_id="Example.App", taskbar=button)

    process.open.assert_called_once_with(
        caption=CAPTION, wordmark="Origenerator", icon=CHECKOUT / "icon.ico", preview=None,
        steps=_STEPS, cancel_hint=CANCEL_HINT, app_id="Example.App", taskbar=button)


def test_esc_stops_the_boot_at_its_next_step_with_the_screen_saying_so(qtbot, qapp):
    screen = _screen()
    qtbot.addWidget(screen)
    loading = Loading(qapp, logging.getLogger("test.boot"), screen)
    loading.say(OPENING_THE_LIBRARY)

    QTest.keyClick(screen, Qt.Key.Key_Escape)

    with pytest.raises(LoadingCanceled):
        loading.say(CONNECTING)
    assert (screen.panel.status, screen.panel.hint) == ("Canceling...", "")


def test_closing_the_loading_screen_cancels_rather_than_hides_it(qtbot, qapp):
    screen = _screen()
    qtbot.addWidget(screen)
    loading = Loading(qapp, logging.getLogger("test.boot"), screen)
    screen.show()

    screen.close()

    with pytest.raises(LoadingCanceled):
        loading.stop_if_canceled()
    assert screen.panel.status == "Canceling..."
