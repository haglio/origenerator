from __future__ import annotations

from collections.abc import Callable

from funestra.osr2_visualizer import DRIVEN_BY_ROBOT_HAND, DriveHud
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication

from origenerator.gui import omnipause
from origenerator.gui.osr2_control import Osr2Control
from origenerator.osr2_beat_here import let_go_of_the_beat
from origenerator.osr2_motion_driver import Osr2MotionDriver
from origenerator.script_on_the_funestra import ScriptOnTheFunestra


class Osr2Driving(QObject):
    def __init__(self, slideshow_in_front: Callable[[], object], *, hosted: bool,
                 motion: Osr2MotionDriver | None = None, waits_for_the_window: bool = False,
                 parent=None) -> None:
        super().__init__(parent)
        self._slideshow_in_front = slideshow_in_front
        self._waits_for_the_window = waits_for_the_window
        self.motion = None if hosted else (
            motion if motion is not None else Osr2MotionDriver(parent=self))
        self.driver = ScriptOnTheFunestra() if self.motion is not None else None
        for device in self._device():
            omnipause.holds(device)
        self.control = Osr2Control(self.motion, script=self.driver, parent=self)
        self.control.changed.connect(self.reconcile)
        self._kept = (self.motion, self.driver)
        self._left_in = None
        self._driving = None
        self._reconciling = False
        self._stop_when_the_app_quits()

    def _device(self) -> tuple:
        return (self.motion, self.driver) if self.motion is not None else ()

    def _stop_when_the_app_quits(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        if self.driver is not None:
            app.aboutToQuit.connect(self.driver.stop)
            app.aboutToQuit.connect(self.motion.stop)
        app.aboutToQuit.connect(let_go_of_the_beat)

    def toggle(self) -> None:
        self.control.setChecked(not self.control.isChecked())

    def robot_hand_drives(self) -> bool:
        return self.control.source() == DRIVEN_BY_ROBOT_HAND

    def readout(self, hand: DriveHud) -> DriveHud:
        in_front = self._slideshow_in_front()
        if in_front is None or not self.control.funscripts_on:
            return hand
        return in_front.osr2_readout(hand)

    def reconcile(self) -> None:
        if self.driver is None or self._reconciling:
            return
        self._reconciling = True
        try:
            held = self.motion.held is not None
            engaged = self.control.engaged() and not self._waits_for_the_window
            in_front = self._slideshow_in_front()
            target = (in_front.osr2_drive_target()
                      if in_front is not None and engaged and not held
                      and self.control.funscripts_on
                      else None)
            wants_motion = engaged and target is None
            if not wants_motion and self.motion.active:
                self._end(self.motion, succeeded=target is not None)
            self._drive(target, succeeded=wants_motion and not held)
            if wants_motion and not self.motion.active:
                self.motion.start()
            self.control.settled.emit()
        finally:
            self._reconciling = False

    @staticmethod
    def _end(sender: ScriptOnTheFunestra | Osr2MotionDriver, *, succeeded: bool) -> None:
        if succeeded:
            sender.hand_over()
        else:
            sender.stop()

    def _drive(self, target, *, succeeded: bool) -> None:
        if target is None:
            if self._driving is not None:
                self._end(self.driver, succeeded=succeeded)
                self._driving = None
            return
        video_path, player, actions = target
        if self._driving != (video_path, player):
            self.driver.start(player, actions)
            self._driving = (video_path, player)

    def the_window_is_up(self) -> None:
        if self._waits_for_the_window:
            self._waits_for_the_window = False
            self.reconcile()

    def let_go_for_a_session(self) -> None:
        self.control.drive_with(None, None)
        if self.motion is not None:
            self.motion.stop()

    def leave_the_device_to_the_session(self) -> None:
        self._kept = (self.motion, self.driver)
        self.motion = self.driver = None

    def take_the_device_back(self) -> None:
        self.motion, self.driver = self._kept
        self.control.drive_with(self.motion, self.driver)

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
        return None if self.motion is None else self.motion.settings()

    def set_motion_settings(self, saved) -> None:
        if self.motion is not None:
            self.motion.take_settings(saved)
