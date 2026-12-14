from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from funestra.flick_decode import load_flick_frames
from funestra.flick_scrub_by_the_host import frame_at
from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QVideoFrame

from origenerator.gui.off_thread import run_off_thread

_DRAWN_WITHIN_PX = 1080
_A_SCREEN_REFRESH_MS = 16


def _at_the_size_drawn(flick: Path) -> list:
    return load_flick_frames(flick, longest_side=_DRAWN_WITHIN_PX)


def _video_frame(pixels) -> QVideoFrame:
    height, width = pixels.shape[:2]
    return QVideoFrame(QImage(pixels.data, width, height, width * 3,
                              QImage.Format.Format_RGB888))


class FlickFrames(QObject):
    def __init__(self, draw: Callable[[QVideoFrame], None], *, moved: Callable[[int], None],
                 ready: Callable[[], None], parent: QObject,
                 load: Callable[[Path], list] = _at_the_size_drawn) -> None:
        super().__init__(parent)
        self._draw, self._moved, self._ready, self._load = draw, moved, ready, load
        self._genau = None
        self._flick: str | None = None
        self._frames: list = []
        self._frames_per_second = 0.0
        self._drawn: int | None = None
        self._scrubbed = False
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(_A_SCREEN_REFRESH_MS)
        self._timer.timeout.connect(self.draw_what_genau_shows)

    @property
    def in_step(self) -> bool:
        return bool(self._frames)

    @property
    def position_ms(self) -> int:
        return 0 if self._drawn is None else round(self._drawn * 1000 / self._frames_per_second)

    def follow(self, genau) -> None:
        self._genau = genau
        showing = None if genau is None else genau.showing()
        if showing is None:
            self._let_go_of_the_frames()
            return
        if showing.flick != self._flick:
            self._let_go_of_the_frames()
            self._flick, self._frames_per_second = showing.flick, showing.frames_per_second
            run_off_thread(lambda: self._load(Path(showing.flick)),
                           lambda frames: self._take(showing.flick, frames), owner=self)

    def _let_go_of_the_frames(self) -> None:
        self._timer.stop()
        self._flick, self._frames, self._drawn, self._scrubbed = None, [], None, False

    def _take(self, flick: str, frames: list | None) -> None:
        if flick != self._flick or not frames:
            return
        self._frames = frames
        self._timer.start()
        self.draw_what_genau_shows()
        self._ready()

    def draw_what_genau_shows(self) -> None:
        if self._scrubbed:
            return
        showing = self._genau.showing()
        if showing is not None and showing.flick == self._flick:
            self._show(showing.frame)

    def scrub_to_ms(self, ms: int) -> None:
        self._scrubbed = True
        self._show(frame_at(ms, frames_per_second=self._frames_per_second,
                            frame_count=len(self._frames)))

    def let_go(self) -> None:
        self._scrubbed = False

    def _show(self, frame: int) -> None:
        frame = min(frame, len(self._frames) - 1)
        if frame == self._drawn:
            return
        self._drawn = frame
        self._draw(_video_frame(self._frames[frame]))
        self._moved(self.position_ms)
