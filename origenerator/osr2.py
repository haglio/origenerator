from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app_support import broker_state, osr2_device
from app_support.broker_state import BrokerState, BrokerStateFile
from app_support.osr2_hold import ask_the_broker
from app_support.osr2_slot import Osr2Sender
from app_support.osr2_turn_off_reminder import remind_to_turn_off
from app_support.state_files import BROKER_STATE
from funestra import broker
from funestra.tcode import format_tcode_command, to_tcode_position

from origenerator.config import project_dir

SENDER = "origenerator"
SHARED_STATE_DIR = project_dir("fun_time") / "state"


def _state_dir(state_dir) -> Path:
    return Path(state_dir) if state_dir is not None else SHARED_STATE_DIR


def what_the_broker_says(*, state_dir=None) -> BrokerState | None:
    return broker_state.read(_state_dir(state_dir) / BROKER_STATE)


def listen_to_the_broker(on_news: Callable[[], None], *,
                         state_dir=None) -> BrokerStateFile:
    return BrokerStateFile(_state_dir(state_dir) / BROKER_STATE, on_news=on_news)


def device(said: BrokerState | None) -> tuple[osr2_device.Osr2Mode, osr2_device.Osr2Trouble | None, bool]:
    if said is None:
        return osr2_device.Osr2Mode.OFF, None, False
    return said.mode, said.trouble, said.running


def press_the_broker(*, state_dir=None, checkout: Path | None = None) -> None:
    checkout = project_dir("broker") if checkout is None else checkout
    broker.press(_state_dir(state_dir), broker.tray_launcher_in(checkout))


def ask_for_the_turn_off_reminder(*, state_dir=None) -> None:
    remind_to_turn_off(_state_dir(state_dir), closed="Origenerator")


def format_position(pos_0_100: float, interval_ms: float) -> str:
    return format_tcode_command("L0", to_tcode_position(pos_0_100), int(interval_ms))


class Osr2Broker:
    def __init__(self, *, port: int | None = None, state_dir: Path = SHARED_STATE_DIR):
        self._sender = Osr2Sender(SENDER, port=port)
        self._state_dir = Path(state_dir)

    def want(self, wanted: bool) -> None:
        self._sender.want(wanted)

    def send_position(self, pos_0_100: float, interval_ms: float) -> None:
        self._sender.send(format_position(pos_0_100, interval_ms))

    def ask(self, verb: str) -> None:
        ask_the_broker(self._state_dir, verb)

    def close(self) -> None:
        self._sender.close()
