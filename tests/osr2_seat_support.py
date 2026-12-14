from __future__ import annotations

from dataclasses import replace

from funestra.osr2_turns import ScriptedStatus

from origenerator.gui.funestra_program import genau_beside
from origenerator.gui.osr2_driving import Osr2Seat

DRIVING_SCRIPT = ScriptedStatus(video="C:/videos/video one.mp4", position_ms=10, has_funscript=True,
                                funscript_driving=True)
NO_SCRIPT = ScriptedStatus(video="C:/videos/video two.mp4", position_ms=10)


def _told(path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


class SeatedSlideshow:
    def __init__(self, folder, *, kino_shows=True, status=NO_SCRIPT):
        self.seat = Osr2Seat(command_file=folder / "cmd.txt", genau=genau_beside(folder),
                             readout=folder / "osr2_readout.txt", kino_shows=kino_shows,
                             status=status)

    def osr2_seat(self):
        return self.seat

    def shows(self, **changes):
        self.seat = replace(self.seat, **changes)

    def told(self):
        return _told(self.seat.command_file)

    def genau_told(self):
        return _told(self.seat.genau.command)

    def forget_what_it_was_told(self):
        for path in (self.seat.command_file, self.seat.genau.command):
            path.unlink(missing_ok=True)
