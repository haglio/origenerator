from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication
from shared_ui.geometry import GEOMETRIES, LANDSCAPE, PORTRAIT, geometry_of_size

from origenerator.gui.on_top import OnTop

_THE_OTHER = {PORTRAIT: LANDSCAPE, LANDSCAPE: PORTRAIT}
LEFT = "left"
RIGHT = "right"


def screens():
    return QGuiApplication.screens()


def monitor_of_geometry(geometry: str):
    return _first_monitor_of_each_geometry().get(geometry)


def missing_monitor() -> str | None:
    here = _first_monitor_of_each_geometry()
    return next((geometry for geometry in GEOMETRIES if geometry not in here), None)


def _first_monitor_of_each_geometry() -> dict:
    by_geometry: dict = {}
    for screen in screens():
        area = screen.geometry()
        by_geometry.setdefault(geometry_of_size(area.width(), area.height()), screen)
    return by_geometry


class TwoScreens(QObject):
    switched = Signal()
    core_is_up = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._core_on = LANDSCAPE
        self.on_top = OnTop(self)

    def core_on(self) -> str:
        return self._core_on

    def put_core_on(self, geometry) -> None:
        if geometry in _THE_OTHER and geometry != self._core_on:
            self._core_on = geometry
            self.switched.emit()

    def switch(self) -> None:
        self.put_core_on(_THE_OTHER[self._core_on])

    def put_the_slideshow_on(self, geometry: str) -> None:
        self.put_core_on(_THE_OTHER.get(geometry))

    def slideshow_on(self) -> str:
        return _THE_OTHER[self._core_on]

    def cores_monitor(self):
        return monitor_of_geometry(self._core_on)

    def slideshows_monitor(self):
        return monitor_of_geometry(self.slideshow_on())

    def core_would_move(self) -> str:
        here, there = self.cores_monitor(), self.slideshows_monitor()
        return LEFT if there.geometry().x() < here.geometry().x() else RIGHT
