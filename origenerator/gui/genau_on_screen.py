from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

from app_support.file_channel import read_key_values
from funestra.file_channel import append_command
from funestra.funestra_verbs import SCRUB_DONE, scrub_to
from funestra.genau_status import genau_status_from

from origenerator.gui.funestra_playhead import FunestraPlayhead

_READ_AT_MOST_EVERY_S = 0.1


class GenauOnScreen:
    def __init__(self, command_file: Path, *, prompt_id_of: Callable[[str], str | None],
                 clock: Callable[[], float] = time.monotonic,
                 status_file: Path | None = None) -> None:
        self._command_file = command_file
        self._status_file = status_file
        self._clock = clock
        self._read_at: float | None = None
        self._prompt_id_of = prompt_id_of
        self.playhead = FunestraPlayhead(clock, shown_by_seeking=True)
        self._flick: str | None = None
        self._prompt_id: str | None = None

    def heard(self, values: dict[str, str]) -> None:
        status = genau_status_from(values)
        if status.moment is None or not status.flick:
            self._flick = self._prompt_id = None
            return
        if status.flick != self._flick:
            self._flick, self._prompt_id = status.flick, self._prompt_id_of(status.flick)
        self.playhead.heard(values)

    def plays(self, prompt_id: str) -> bool:
        self._read_the_status_file()
        return self._flick is not None and self._prompt_id == prompt_id

    def _read_the_status_file(self) -> None:
        now = self._clock()
        if self._status_file is None or (
                self._read_at is not None and now - self._read_at < _READ_AT_MOST_EVERY_S):
            return
        self._read_at = now
        try:
            values = read_key_values(self._status_file)
        except OSError:
            values = {}
        self.heard(values)

    def scrub_to(self, ms: int) -> None:
        if self._flick is None:
            return
        self.playhead.scrub_to(ms)
        append_command(self._command_file, scrub_to(ms, self._flick))

    def scrub_done(self) -> None:
        self.playhead.scrub_done()
        append_command(self._command_file, SCRUB_DONE)
