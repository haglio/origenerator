from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer
from PySide6.QtMultimedia import QVideoFrame

from origenerator.gui.flick_frames import FlickFrames
from origenerator.gui.funestra_playhead import FunestraPlayhead

_TOO_FAR_TO_CATCH_UP_MS = 150
_CAUGHT_UP_OVER_MS = 1000
_SAME_RATE = 0.005
_SAME_MOMENT_MS = 20
_KEEPS_STEP_EVERY_MS = 200


class KeepingStep:
    def __init__(self, player) -> None:
        self._player = player
        self._stood_on: int | None = None

    def keep(self, playhead: FunestraPlayhead | None) -> None:
        if playhead is None:
            self._stood_on = None
            self._play_at_its_own_speed()
            return
        duration = self._player.duration()
        if duration <= 0:
            return
        there = playhead.position() % duration
        behind_by = self._shortest_way_round(there - self._player.position(), duration)
        if playhead.paused:
            self._stand_on(there, behind_by)
            return
        self._stood_on = None
        if abs(behind_by) > _TOO_FAR_TO_CATCH_UP_MS:
            self._player.setPosition(there)
            behind_by = 0
        self._play_at(playhead.speed * (1 + behind_by / _CAUGHT_UP_OVER_MS))

    @staticmethod
    def _shortest_way_round(ms: int, duration: int) -> float:
        return (ms + duration / 2) % duration - duration / 2

    def _stand_on(self, there: int, behind_by: float) -> None:
        # Qt Multimedia: a paused player answers with the start of the frame it shows, which may never be the moment it was sent to.
        if there != self._stood_on and abs(behind_by) > _SAME_MOMENT_MS:
            self._player.setPosition(there)
        self._stood_on = there

    def _play_at(self, rate: float) -> None:
        if abs(rate - self._player.playbackRate()) > _SAME_RATE:
            self._player.setPlaybackRate(rate)

    def _play_at_its_own_speed(self) -> None:
        if self._player.playbackRate() != 1.0:
            self._player.setPlaybackRate(1.0)


class StepWithTheSlideshows(QObject):
    def __init__(self, player, *, showing: Callable[[], str | None],
                 pause_moved: Callable[[], None], draw: Callable[[QVideoFrame], None],
                 moved: Callable[[int], None], parent: QObject) -> None:
        super().__init__(parent)
        self._player = player
        self._step = KeepingStep(player)
        self._frames = FlickFrames(draw, moved=moved, ready=self.keep, parent=self)
        self._showing = showing
        self._pause_moved = pause_moved
        self._slideshow_playing: Callable[[str], object] | None = None
        self._scrubbing = None
        self._held = False
        self.paused = False
        self._timer = QTimer(self)
        self._timer.setInterval(_KEEPS_STEP_EVERY_MS)
        self._timer.timeout.connect(self.keep)
        player.durationChanged.connect(self._opened)

    def follow(self, slideshow_playing: Callable[[str], object]) -> None:
        self._slideshow_playing = slideshow_playing

    def watch(self, seen: bool) -> None:
        if not seen or self._slideshow_playing is None:
            self._timer.stop()
            self._follow_genau(None)
            self.paused = False
            return
        self._timer.start()
        self._keep()

    def _opened(self, _duration_ms: int) -> None:
        self.keep()

    def keep(self) -> None:
        if not self._timer.isActive():
            return
        before = self.paused
        self._keep()
        if self.paused != before:
            self._pause_moved()

    def _keep(self) -> None:
        if self._held:
            return
        slideshow = self._found()
        self._follow_genau(None if slideshow is None else slideshow.genau)
        if self._frames.in_step:
            self.paused = True
            return
        playhead = None if slideshow is None else slideshow.playhead
        self.paused = playhead is not None and playhead.paused
        self._step.keep(playhead)

    def _follow_genau(self, genau) -> None:
        drawn_until = self._frames.position_ms if self._frames.in_step else None
        self._frames.follow(genau)
        if drawn_until is not None and not self._frames.in_step:
            self._player.setPosition(drawn_until)

    def _found(self):
        prompt_id = self._showing()
        if prompt_id is None or self._slideshow_playing is None:
            return None
        return self._slideshow_playing(prompt_id)

    def hold(self) -> None:
        self._held = True
        self._scrubbing = self._found()

    def scrub_to_ms(self, ms: int) -> None:
        if self._frames.in_step:
            self._frames.scrub_to_ms(ms)
        else:
            self._player.setPosition(ms)
        if self._scrubbing is not None:
            self._scrubbing.scrub_to_ms(ms)

    def let_go(self) -> None:
        self._held = False
        self._frames.let_go()
        scrubbing, self._scrubbing = self._scrubbing, None
        if scrubbing is not None:
            scrubbing.scrub_done()
