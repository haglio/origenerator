from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication
from shared_ui.orientation import LANDSCAPE, PORTRAIT, orientation_of_size

from origenerator.gui.on_top import OnTop

_THE_OTHER = {PORTRAIT: LANDSCAPE, LANDSCAPE: PORTRAIT}
LEFT = "left"
RIGHT = "right"


def screens():
    return QGuiApplication.screens()


def monitor_of_orientation(orientation: str):
    return _every_orientations_first_monitor().get(orientation)


def _every_orientations_first_monitor() -> dict:
    by_orientation: dict = {}
    for screen in screens():
        area = screen.geometry()
        by_orientation.setdefault(orientation_of_size(area.width(), area.height()), screen)
    return by_orientation


class TwoScreens(QObject):
    switched = Signal()
    core_is_up = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._core_on = LANDSCAPE
        self.on_top = OnTop(self)

    def core_on(self) -> str:
        return self._core_on

    def put_core_on(self, orientation) -> None:
        if orientation in _THE_OTHER and orientation != self._core_on:
            self._core_on = orientation
            self.switched.emit()

    def switch(self) -> None:
        self.put_core_on(_THE_OTHER[self._core_on])

    def put_the_slideshow_on(self, orientation: str) -> None:
        self.put_core_on(_THE_OTHER.get(orientation))

    def slideshow_on(self) -> str:
        return _THE_OTHER[self._core_on]

    def cores_monitor(self):
        return monitor_of_orientation(self._core_on)

    def slideshows_monitor(self):
        return monitor_of_orientation(self.slideshow_on())

    def core_would_move(self) -> str:
        here, there = self.cores_monitor(), self.slideshows_monitor()
        return LEFT if there.geometry().x() < here.geometry().x() else RIGHT
