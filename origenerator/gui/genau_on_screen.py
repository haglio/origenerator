from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from funestra.file_channel import append_command
from funestra.funestra_verbs import SCRUB_DONE, scrub_to
from funestra.osr2_beat import FlickShowing, the_phase_showing

from origenerator.osr2_beat_here import the_beat_here


class GenauOnScreen:
    playhead = None

    def __init__(self, command_file: Path, *, prompt_id_of: Callable[[str], str | None],
                 wall_clock: Callable[[], float] = time.time,
                 controls_go_to: Callable[[float], None] | None = None,
                 beat=None) -> None:
        self._command_file = command_file
        self._beat = beat or the_beat_here()
        self._wall_clock = wall_clock
        self._controls_go_to = controls_go_to
        self._prompt_id_of = prompt_id_of
        self._shown: FlickShowing | None = None
        self._prompt_id: str | None = None
        self._scrubbed_to: int | None = None

    @property
    def genau(self) -> GenauOnScreen:
        return self

    def plays(self, prompt_id: str) -> bool:
        return self.showing() is not None and self._prompt_id == prompt_id

    def showing(self) -> FlickShowing | None:
        shown = self._beat.flick_showing(now=self._wall_clock())
        if shown is not None and (self._shown is None or shown.flick != self._shown.flick):
            self._prompt_id = self._prompt_id_of(shown.flick)
        self._shown = shown
        return shown

    def scrub_to_ms(self, ms: int) -> None:
        if self._shown is None:
            return
        self._scrubbed_to = ms
        append_command(self._command_file, scrub_to(ms, self._shown.flick))

    def scrub_done(self) -> None:
        scrubbed_to, self._scrubbed_to = self._scrubbed_to, None
        shown = self._shown
        if scrubbed_to is not None and shown is not None and self._controls_go_to is not None:
            self._controls_go_to(the_phase_showing(
                scrubbed_to, frame_count=shown.frame_count,
                frames_per_second=shown.frames_per_second, flipped=shown.flipped))
        append_command(self._command_file, SCRUB_DONE)
