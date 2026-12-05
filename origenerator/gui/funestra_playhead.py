from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from funestra.status import FunestraStatus, parse_status

_A_SCRUB_REACHES_THE_FUNESTRA_WITHIN_S = 0.5


class FunestraPlayhead:
    def __init__(self, clock: Callable[[], float], *, shown_by_seeking: bool = False) -> None:
        self._clock = clock
        self.shown_by_seeking = shown_by_seeking
        self._said = FunestraStatus(paused=True)
        self._said_at = 0.0
        self._paused_before_the_scrub: bool | None = None
        self._knows_of_the_scrub_from = 0.0

    def heard(self, fields: dict) -> None:
        said = parse_status(fields)
        said_at = said.read_at or self._clock()
        if self._paused_before_the_scrub is None and said_at >= self._knows_of_the_scrub_from:
            self._said, self._said_at = said, said_at

    def scrub_to(self, ms: int) -> None:
        if self._paused_before_the_scrub is None:
            self._paused_before_the_scrub = self._said.paused
        self._say(position_ms=ms, paused=True)

    def scrub_done(self) -> None:
        if self._paused_before_the_scrub is None:
            return
        self._say(paused=self._paused_before_the_scrub)
        self._paused_before_the_scrub = None
        self._knows_of_the_scrub_from = self._clock() + _A_SCRUB_REACHES_THE_FUNESTRA_WITHIN_S

    def _say(self, **said) -> None:
        self._said, self._said_at = replace(self._said, **said), self._clock()

    @property
    def paused(self) -> bool:
        return self.shown_by_seeking or self._said.paused

    @property
    def speed(self) -> float:
        return self._said.speed

    def position(self) -> int:
        rate = 0.0 if self._said.paused else self.speed
        return round(self._said.position_ms + (self._clock() - self._said_at) * 1000 * rate)
