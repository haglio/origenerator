from __future__ import annotations

import pytest
from app_support.state_files import BROKER_CMD
from PySide6.QtCore import Qt, QTimer

from origenerator import osr2
from origenerator.osr2 import ask_the_broker
from tests.slideshow_hud_support import press_key_on
from tests.test_gallery_view_room import _a_gallery_with_its_slideshow_in_front


@pytest.fixture
def app(qtbot, tmp_path, monkeypatch):
    broker = tmp_path / "broker"
    broker.mkdir()
    monkeypatch.setattr(osr2, "ask_the_broker",
                        lambda verb: ask_the_broker(verb, state_dir=broker))
    view, _radio, slideshow = _a_gallery_with_its_slideshow_in_front(qtbot, tmp_path, monkeypatch)
    view.osr2.control.setChecked(True)
    return view, slideshow, broker / BROKER_CMD


def _last_told(commands):
    return commands.read_text(encoding="utf-8").split()[-1]


def _esc(view, slideshow):
    press_key_on(slideshow, Qt.Key.Key_Escape)


def _the_play_pause_button(view, slideshow):
    view._app_buttons.play_pause.click()


@pytest.mark.parametrize("press", [_esc, _the_play_pause_button])
def test_pausing_parks_the_osr2_and_playing_again_lets_it_go(app, press):
    view, slideshow, commands = app

    press(view, slideshow)
    assert _last_told(commands) == "PARK"

    press(view, slideshow)
    assert _last_told(commands) == "RESUME"


def test_switching_osr2_control_off_parks_the_osr2_and_on_again_lets_it_go(app):
    view, _slideshow, commands = app

    view.osr2.control.setChecked(False)
    assert _last_told(commands) == "PARK"

    view.osr2.control.setChecked(True)
    assert _last_told(commands) == "RESUME"


def test_quitting_parks_the_osr2(app, qapp):
    _view, _slideshow, commands = app
    assert _last_told(commands) == "RESUME"

    QTimer.singleShot(0, qapp.quit)
    qapp.exec()

    assert _last_told(commands) == "PARK"
