from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from funestra.file_channel import append_command
from funestra.funestra_verbs import SCRUB_DONE, scrub_to
from funestra.osr2_beat import FlickShowing, moment_the_beat_shows, the_phase_showing

from origenerator.gui.funestra_playhead import FunestraPlayhead
from origenerator.osr2_beat_here import BEAT_TOLD_BY, the_beat_here


class GenauOnScreen:
    def __init__(self, command_file: Path, *, prompt_id_of: Callable[[str], str | None],
                 clock: Callable[[], float] = time.monotonic,
                 wall_clock: Callable[[], float] = time.time,
                 controls_go_to: Callable[[float], None] | None = None,
                 beat=None) -> None:
        self._command_file = command_file
        self._beat = beat or the_beat_here()
        self._clock, self._wall_clock = clock, wall_clock
        self._controls_go_to = controls_go_to
        self._prompt_id_of = prompt_id_of
        self.playhead = FunestraPlayhead(clock, shown_by_seeking=True)
        self._status: FlickShowing | None = None
        self._prompt_id: str | None = None
        self._scrubbed_to: int | None = None

    def plays(self, prompt_id: str) -> bool:
        self._take_what_genau_shows()
        self._follow_the_beat()
        return self._status is not None and self._prompt_id == prompt_id

    def _take_what_genau_shows(self) -> None:
        status = self._beat.flick_showing(now=self._wall_clock())
        if status is not None and (self._status is None or status.flick != self._status.flick):
            self._prompt_id = self._prompt_id_of(status.flick)
        self._status = status

    def _follow_the_beat(self) -> None:
        status, wall = self._status, self._wall_clock()
        if status is None:
            return
        beat = self._beat.the_beat_driving(now=wall)
        if beat is None:
            self.playhead.heard({"speed": "0", "paused": "1", "read_at": f"{self._clock()}",
                                 "position_ms": str(self.playhead.position())})
            return
        moment = moment_the_beat_shows(beat, wall, frame_count=status.frame_count,
                                       frames_per_second=status.frames_per_second,
                                       flipped=status.flipped)
        self.playhead.heard({"position_ms": str(moment.position_ms), "speed": f"{moment.speed}",
                             "paused": "0" if moment.speed else "1",
                             "read_at": f"{self._clock()}"})

    def scrub_to(self, ms: int) -> None:
        if self._status is None:
            return
        self._scrubbed_to = ms
        self.playhead.scrub_to(ms)
        append_command(self._command_file, scrub_to(ms, self._status.flick))

    def scrub_done(self) -> None:
        self.playhead.scrub_done()
        append_command(self._command_file, SCRUB_DONE)
        scrubbed_to, self._scrubbed_to = self._scrubbed_to, None
        status = self._status
        if scrubbed_to is None or status is None or self._controls_go_to is None:
            return
        beat = self._beat.the_beat_driving(now=self._wall_clock())
        if beat is not None and beat.by == BEAT_TOLD_BY:
            self._controls_go_to(the_phase_showing(
                scrubbed_to, frame_count=status.frame_count,
                frames_per_second=status.frames_per_second, flipped=status.flipped))
