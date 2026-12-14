from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app_support import broker_state, osr2_hold
from app_support.broker_state import BrokerState, BrokerStateFile
from app_support.osr2_turn_off_reminder import remind_to_turn_off
from app_support.state_files import BROKER_STATE
from funestra import broker

from origenerator.config import project_dir

SHARED_STATE_DIR = project_dir("fun_time") / "state"


def _state_dir(state_dir) -> Path:
    return Path(state_dir) if state_dir is not None else SHARED_STATE_DIR


def what_the_broker_says(*, state_dir=None) -> BrokerState | None:
    return broker_state.read(_state_dir(state_dir) / BROKER_STATE)


def listen_to_the_broker(on_news: Callable[[], None], *,
                         state_dir=None) -> BrokerStateFile:
    return BrokerStateFile(_state_dir(state_dir) / BROKER_STATE, on_news=on_news)


def ask_the_broker(verb: str, *, state_dir=None) -> None:
    osr2_hold.ask_the_broker(_state_dir(state_dir), verb)


def press_the_broker(*, state_dir=None, checkout: Path | None = None) -> None:
    checkout = project_dir("broker") if checkout is None else checkout
    broker.press(_state_dir(state_dir), broker.tray_launcher_in(checkout))


def ask_for_the_turn_off_reminder(*, state_dir=None) -> None:
    remind_to_turn_off(_state_dir(state_dir), closed="Origenerator")

