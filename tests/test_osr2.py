from __future__ import annotations

import json
import threading

from app_support.osr2_device import Osr2Mode, Osr2Trouble
from app_support.osr2_turn_off_reminder import what_closed
from app_support.state_files import BROKER_CMD
from app_support.testing import a_broker_says
from funestra.broker import CONTRACT_FILE
from funestra.testing import broker_pressed

from origenerator.osr2 import (
    ask_for_the_turn_off_reminder,
    ask_the_broker,
    listen_to_the_broker,
    press_the_broker,
    what_the_broker_says,
)


def test_asking_the_broker_writes_the_verb_where_the_broker_reads_its_commands(tmp_path):
    ask_the_broker("PARK", state_dir=tmp_path)

    assert (tmp_path / BROKER_CMD).read_text(encoding="utf-8").split() == ["PARK"]


def test_no_broker_means_the_osr2_is_off_and_the_broker_is_down(tmp_path):
    assert what_the_broker_says(state_dir=tmp_path) is None


def test_the_osr2_is_what_the_broker_says_it_is(tmp_path):
    a_broker_says(tmp_path, Osr2Mode.CONTROLLED)

    said = what_the_broker_says(state_dir=tmp_path)
    assert (said.mode, said.trouble, said.running) == (Osr2Mode.CONTROLLED, None, True)


def test_a_broker_that_cannot_find_the_osr2_says_why_it_is_unheard_and_still_runs(tmp_path):
    a_broker_says(tmp_path, Osr2Mode.OFF, trouble=Osr2Trouble.NOT_FOUND, connected=False)

    said = what_the_broker_says(state_dir=tmp_path)
    assert (said.mode, said.trouble, said.running) == (Osr2Mode.OFF, Osr2Trouble.NOT_FOUND, True)


def test_listening_to_the_broker_hears_what_it_says_next(tmp_path):
    heard = threading.Event()
    hearing = listen_to_the_broker(heard.set, state_dir=tmp_path)
    try:
        a_broker_says(tmp_path, Osr2Mode.AUTO)

        heard.wait()
        assert hearing.latest.mode is Osr2Mode.AUTO
    finally:
        hearing.close()


def test_closing_asks_the_broker_to_remind_him_to_turn_the_osr2_off_naming_origenerator(
        tmp_path):
    ask_for_the_turn_off_reminder(state_dir=tmp_path)

    assert what_closed(tmp_path) == "Origenerator"


def test_a_press_on_the_broker_goes_through_the_launcher_its_checkout_names(
        tmp_path, monkeypatch):
    checkout = tmp_path / "relay"
    checkout.mkdir()
    (checkout / CONTRACT_FILE).write_text(json.dumps({
        "app_name": "Relay", "package_dir": "relay_pkg", "broker_module": "relay_pkg.app",
        "tray_module": "relay_pkg.tray", "tray_launcher": "launch_relay_tray.vbs",
    }), encoding="utf-8")
    pressed = []

    with broker_pressed(side_effect=lambda *args: pressed.append(args)):
        press_the_broker(state_dir=tmp_path, checkout=checkout)

    assert pressed == [(tmp_path, checkout / "launch_relay_tray.vbs")]
