from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app_support.broker_state import NO_BROKER
from funestra.his_command import tell_funscripts_on, tell_the_max_intensity
from funestra.main_hud import OSR2_DRIVING, OSR2_PARKED
from funestra.modes import device_is_on
from funestra.osr2_hold_asked import Osr2Hold, ask_as_it_changes, ask_as_the_app_quits
from funestra.osr2_turns import DeviceArbiter, ScriptedStatus
from funestra.osr2_visualizer import DRIVEN_BY_FUNSCRIPT, DRIVEN_BY_ROBOT_HAND
from funestra.program.genau_launch import GenauLaunch
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from origenerator import osr2, osr2_beat_here
from origenerator.gui import omnipause
from origenerator.gui.osr2_control import Osr2Control
from origenerator.gui.robot_hand_on_genau import RobotHandOnGenau


@dataclass(frozen=True)
class Osr2Seat:
    command_file: Path
    genau: GenauLaunch
    readout: Path
    kino_shows: bool
    status: ScriptedStatus


class _TheBroker:
    def __init__(self, news: Callable[[], None]) -> None:
        self._hearing = osr2.listen_to_the_broker(news)

    def device_on(self) -> bool:
        return device_is_on((self._hearing.latest or NO_BROKER).mode)


def _let_go_of_the_beat() -> None:
    osr2_beat_here.let_go_of_the_beat()


class Osr2Driving(QObject):
    _the_broker_spoke = Signal()

    def __init__(self, slideshow_in_front: Callable[[], object], *, hosted: bool,
                 robot_hand: RobotHandOnGenau | None = None, device_on: Callable[[], bool] | None = None,
                 waits_for_the_window: bool = False,
                 ask_the_broker: Callable[[str], object] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._slideshow_in_front = slideshow_in_front
        self._waits_for_the_window = waits_for_the_window
        self.robot_hand = None if hosted else (robot_hand or RobotHandOnGenau())
        self._kept = self.robot_hand
        self.control = Osr2Control(can_drive=self.robot_hand is not None, source=self._source,
                                   parent=self)
        self.control.changed.connect(self.reconcile)
        self._device_on = device_on
        self._ask_the_broker = ask_the_broker or osr2.ask_the_broker
        self._hold_asked: Osr2Hold | None = None
        if device_on is None and self.robot_hand is not None:
            self._the_broker_spoke.connect(self.reconcile)
            self._device_on = _TheBroker(self._the_broker_spoke.emit).device_on
        self._frozen = omnipause.frozen()
        self._arbiter: DeviceArbiter[Path] | None = None
        self._seat: Osr2Seat | None = None
        self._told_max: int | None = None
        self._told_funscripts = True
        self._left_in = None
        self._last_source: str | None = None
        if self.robot_hand is not None:
            omnipause.holds(self)
        if app := QApplication.instance():
            app.aboutToQuit.connect(_let_go_of_the_beat)
            app.aboutToQuit.connect(self._hold_the_osr2_as_the_app_quits)

    def _hold_the_osr2_as_the_app_quits(self) -> None:
        if self.robot_hand is not None:
            ask_as_the_app_quits(self._ask_the_broker, self.control.state())

    def set_frozen(self, frozen: bool) -> None:
        if frozen != self._frozen:
            self._frozen = frozen
            self.reconcile()

    def toggle(self) -> None:
        self.control.setChecked(not self.control.isChecked())

    def robot_hand_drives(self) -> bool:
        return self.control.source() == DRIVEN_BY_ROBOT_HAND

    def _source(self) -> str | None:
        seat = self._seat
        if seat is None or self.control.state() != OSR2_DRIVING or self._waits_for_the_window:
            return None
        if seat.status.drives(kino_shows=seat.kino_shows):
            return DRIVEN_BY_FUNSCRIPT
        return DRIVEN_BY_ROBOT_HAND

    def reconcile(self) -> None:
        if self.robot_hand is None:
            return
        self._tell_the_broker_how_to_hold()
        in_front = self._slideshow_in_front()
        seat = None if in_front is None else in_front.osr2_seat()
        if seat is None:
            self._let_go_of_the_seat()
        else:
            self._sit(seat)
        if self._source() != self._last_source:
            self._last_source = self._source()
            self.control.settled.emit()

    def _tell_the_broker_how_to_hold(self) -> None:
        hold = Osr2Hold(paused=self._frozen, control=self.control.state())
        ask_as_it_changes(self._ask_the_broker, self._hold_asked, hold)
        self._hold_asked = hold

    def _let_go_of_the_seat(self) -> None:
        if self._seat is not None:
            self.robot_hand.follow(None)
        self._seat = self._arbiter = None

    def _sit(self, seat: Osr2Seat) -> None:
        if self._seat is None or seat.command_file != self._seat.command_file:
            self._arbiter = DeviceArbiter(
                holders={seat.command_file: seat.command_file}, main=seat.command_file,
                scripted_status=lambda _holder: self._seat.status,
                genau_cmd_file=seat.genau.command, device_on=self._device_on)
            self.robot_hand.follow(seat.genau, seat.readout)
            self._told_max = None
            self._told_funscripts = True
        self._seat = seat
        self._tell_the_max_intensity(seat)
        self._tell_whether_funscripts_play(seat)
        engaged = self.control.engaged() and not self._waits_for_the_window
        self._arbiter.sync(kino_shows=seat.kino_shows, paused=self._frozen,
                           control=self.control.state() if engaged else OSR2_PARKED)

    def _tell_the_max_intensity(self, seat: Osr2Seat) -> None:
        level = self.control.max_intensity
        if level == self._told_max:
            return
        tell_the_max_intensity((seat.genau.command, seat.command_file), level)
        self._told_max = level

    def _tell_whether_funscripts_play(self, seat: Osr2Seat) -> None:
        on = self.control.funscripts_on
        if on != self._told_funscripts:
            tell_funscripts_on((seat.command_file,), on=on)
            self._told_funscripts = on

    def the_window_is_up(self) -> None:
        if self._waits_for_the_window:
            self._waits_for_the_window = False
            self.reconcile()

    def let_go_for_a_session(self) -> None:
        self.control.drive_with(False)

    def leave_the_device_to_the_session(self) -> None:
        self._kept = self.robot_hand
        self._let_go_of_the_seat()
        self.robot_hand = None

    def take_the_device_back(self) -> None:
        self.robot_hand = self._kept
        self.control.drive_with(self.robot_hand is not None)

    def state(self):
        if not self.control.isEnabled():
            return self._left_in
        return self.control.state()

    def restore_state(self, saved) -> None:
        self._left_in = saved
        self.control.restore(saved)

    def max_intensity(self) -> int:
        return self.control.max_intensity

    def set_max_intensity(self, saved) -> None:
        if isinstance(saved, int):
            self.control.set_max_intensity(saved)

    def funscripts_on(self) -> bool:
        return self.control.funscripts_on

    def set_funscripts_on(self, saved) -> None:
        if isinstance(saved, bool):
            self.control.set_funscripts_on(saved)

    def motion_settings(self) -> dict | None:
        return None if self.robot_hand is None else self.robot_hand.saved()

    def set_motion_settings(self, saved) -> None:
        if self.robot_hand is not None:
            self.robot_hand.take_saved(saved)
