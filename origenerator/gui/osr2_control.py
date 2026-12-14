from __future__ import annotations

import logging
from collections.abc import Callable

from funestra.main_hud import OSR2_DRIVING, OSR2_PARKED
from funestra.robot_hand import FULL_INTENSITY, within_full_intensity
from PySide6.QtCore import QObject, Signal

logger = logging.getLogger(__name__)


def _no_one() -> str | None:
    return None


class Osr2Control(QObject):
    changed = Signal()
    settled = Signal()

    def __init__(self, *, can_drive: bool = True, source: Callable[[], str | None] = _no_one,
                 parent=None) -> None:
        super().__init__(parent)
        self._can_drive = can_drive
        self._source = source
        self._held = OSR2_PARKED
        self._engaged = False
        self._session_has_it = False
        self._max_intensity = FULL_INTENSITY
        self._funscripts_on = True

    def drive_with(self, can_drive: bool) -> None:
        self._engage(False)
        self._can_drive = can_drive

    @property
    def max_intensity(self) -> int:
        return self._max_intensity

    def set_max_intensity(self, level: int) -> None:
        self._max_intensity = within_full_intensity(level)
        self.changed.emit()

    @property
    def funscripts_on(self) -> bool:
        return self._funscripts_on

    def set_funscripts_on(self, on: bool) -> None:
        if on == self._funscripts_on:
            return
        self._funscripts_on = on
        logger.info("FunScripts %s", "on" if on else "off")
        self.changed.emit()

    def isEnabled(self) -> bool:  # noqa: N802 - a button's name, deliberately
        return self._can_drive and not self._session_has_it

    def isChecked(self) -> bool:  # noqa: N802 - a button's name, deliberately
        return self.state() == OSR2_DRIVING

    def setChecked(self, on) -> None:  # noqa: N802 - a button's name, deliberately
        if bool(on) == self.isChecked() or not self.isEnabled():
            return
        self.set_state(OSR2_DRIVING if on else OSR2_PARKED)

    def engaged(self) -> bool:
        return self._engaged

    def state(self) -> str:
        return self._held if self._engaged else OSR2_PARKED

    def set_state(self, state: str) -> None:
        if not self.isEnabled():
            return
        self._held = state
        was = self._engaged
        self._engage(True)
        if self._engaged == was:
            self._say_where_the_device_stands()
            self.changed.emit()

    def _engage(self, on: bool) -> None:
        on = bool(on) and self.isEnabled()
        if on == self._engaged:
            return
        self._engaged = on
        self._say_where_the_device_stands()
        self.changed.emit()

    def the_session_has_it(self, held: bool) -> None:
        if held == self._session_has_it:
            return
        logger.info("The OSR2 is %s", "Fun Time's" if held else "ours again")
        self._session_has_it = held
        was = self._engaged
        self._engage(False)
        if self._engaged == was:
            self.changed.emit()

    def _say_where_the_device_stands(self) -> None:
        logger.info("OSR2 control: %s", self.state())

    def restore(self, saved) -> None:
        self.set_state(OSR2_DRIVING if saved in (True, OSR2_DRIVING) else OSR2_PARKED)

    def source(self) -> str | None:
        return self._source()


class FunscriptsSwitch:
    def __init__(self, control: Osr2Control) -> None:
        self._control = control

    def isEnabled(self) -> bool:  # noqa: N802 - a button's name, deliberately
        return self._control.isEnabled()

    def isChecked(self) -> bool:  # noqa: N802 - a button's name, deliberately
        return self._control.funscripts_on

    def setChecked(self, on: bool) -> None:  # noqa: N802 - a button's name, deliberately
        self._control.set_funscripts_on(on)
