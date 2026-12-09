from __future__ import annotations

from funestra.osr2_beat import BeatEnd

BEAT_TOLD_BY = "origenerator"

_here: list[BeatEnd] = []


def the_beat_here() -> BeatEnd:
    if not _here:
        _here.append(BeatEnd(BEAT_TOLD_BY))
    return _here[0]


def let_go_of_the_beat() -> None:
    while _here:
        _here.pop().close()
