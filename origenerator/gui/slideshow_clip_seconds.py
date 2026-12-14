from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from shared_ui.orientation import ORIENTATIONS as GEOMETRIES

STEP_S = 1
MIN_S, MAX_S = 1, 60
DEFAULT_S = 4


class SlideshowClipSeconds(QObject):
    changed = Signal(int)

    def __init__(self, seconds: int = DEFAULT_S, parent=None):
        super().__init__(parent)
        self._seconds = self._clamped(seconds)

    @property
    def seconds(self) -> int:
        return self._seconds

    def set_seconds(self, seconds: int) -> None:
        seconds = self._clamped(seconds)
        if seconds != self._seconds:
            self._seconds = seconds
            self.changed.emit(seconds)

    def step(self, delta: int) -> None:
        self.set_seconds(self._seconds + delta)

    @staticmethod
    def _clamped(seconds: int) -> int:
        return max(MIN_S, min(MAX_S, int(seconds)))




class ClipSeconds(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._on = {geometry: SlideshowClipSeconds(parent=self) for geometry in GEOMETRIES}
        for one in self._on.values():
            one.changed.connect(lambda _seconds: self.changed.emit())

    def of(self, geometry: str) -> SlideshowClipSeconds:
        return self._on.get(geometry, self._on["landscape"])

    def saved(self) -> dict[str, int]:
        return {geometry: one.seconds for geometry, one in self._on.items()}

    def restore(self, saved) -> None:
        if type(saved) is int:
            saved = dict.fromkeys(GEOMETRIES, saved)
        if not isinstance(saved, dict):
            return
        for geometry, one in self._on.items():
            if type(seconds := saved.get(geometry)) is int:
                one.set_seconds(seconds)
