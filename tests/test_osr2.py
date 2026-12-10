from __future__ import annotations

import json
import logging
import queue
import threading
import time

import pytest
from app_support.file_channel import consume_command_file
from app_support.osr2_device import Osr2Mode, Osr2Trouble
from app_support.osr2_hold import PARK
from app_support.osr2_slot import Osr2Slot
from app_support.osr2_turn_off_reminder import what_closed
from app_support.state_files import (
    BROKER_CMD,
)
from app_support.testing import a_broker_says, osr2_slot_at
from app_support.threading_utils import start_daemon_thread
from funestra.broker import CONTRACT_FILE
from funestra.testing import broker_pressed

from origenerator.osr2 import (
    Osr2Broker,
    ask_for_the_turn_off_reminder,
    format_position,
    listen_to_the_broker,
    press_the_broker,
    what_the_broker_says,
)


@pytest.fixture
def the_brokers_slot():
    lines: queue.Queue[tuple[str, str]] = queue.Queue()
    slot = Osr2Slot(port=0, logger=logging.getLogger("test.origenerator.osr2"),
                    start_thread=start_daemon_thread)
    slot.write_through(lambda sender, line: lines.put((sender, line)))
    slot.start()
    yield slot, lines
    slot.close()


def _first_line_handed_on(broker: Osr2Broker, lines) -> tuple[str, str]:
    deadline = time.monotonic() + 5.0
    while lines.empty() and time.monotonic() < deadline:
        broker.send_position(50, 100)
        time.sleep(0.005)
    return lines.get_nowait()


def test_format_position_maps_percent_to_four_digit_axis_and_interval():
    assert format_position(0, 100) == "L00000I100"
    assert format_position(50, 100) == "L05000I100"
    assert format_position(100, 250) == "L09999I250"


def test_format_position_clamps_out_of_range():
    assert format_position(-20, 40) == "L00000I40"
    assert format_position(140, 40) == "L09999I40"


def test_a_hold_is_asked_of_the_broker_where_it_drains_its_verbs(tmp_path):
    Osr2Broker(state_dir=tmp_path).ask(PARK)

    assert consume_command_file(tmp_path / BROKER_CMD) == [PARK]


def test_a_driving_app_reaches_the_osr2_through_the_brokers_slot_as_origenerator(
        the_brokers_slot):
    slot, lines = the_brokers_slot
    broker = Osr2Broker(port=slot.address[1])
    broker.want(True)
    try:
        assert _first_line_handed_on(broker, lines) == ("origenerator", "L05000I100")
    finally:
        broker.close()


def test_an_app_that_does_not_want_the_osr2_sends_it_nothing(the_brokers_slot):
    slot, lines = the_brokers_slot
    broker = Osr2Broker(port=slot.address[1])
    try:
        for _ in range(50):
            broker.send_position(50, 100)
            time.sleep(0.005)
    finally:
        broker.close()

    assert lines.empty()
    assert slot.holder is None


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


def test_an_app_named_no_port_reaches_the_brokers_own_slot(the_brokers_slot):
    slot, lines = the_brokers_slot
    with osr2_slot_at(slot.address[1]):
        broker = Osr2Broker()
        broker.want(True)
        try:
            assert _first_line_handed_on(broker, lines)[0] == "origenerator"
        finally:
            broker.close()
