from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from app_support.file_channel import read_key_values
from app_support.written_file import ReadWhenChanged
from funestra.file_channel import append_command
from funestra.genau_status import GenauStatus, genau_status_from
from funestra.osr2_visualizer import DriveHud, read_drive
from funestra.program.genau_launch import GenauLaunch
from funestra.robot_hand_presses import genau_line
from funestra.robot_hand_settings import RobotHandSettings, lines_putting_back

_NUMBERS = ("speed", "amplitude", "center")


def _genau_status(path: Path) -> GenauStatus | None:
    try:
        values = read_key_values(path)
    except OSError:
        return None
    return genau_status_from(values) if values else None


class _Hearing:
    def __init__(self, genau: GenauLaunch, readout: Path | None) -> None:
        self.command = genau.command
        self.drive = ReadWhenChanged(genau.drive, read_drive)
        self.status = ReadWhenChanged(genau.status, _genau_status)
        self.readout = None if readout is None else ReadWhenChanged(readout, read_drive)
        self.drawn: DriveHud | None = None


class RobotHandOnGenau:
    def __init__(self) -> None:
        self._hearing: _Hearing | None = None
        self.settings = RobotHandSettings()

    def follow(self, genau: GenauLaunch | None, readout: Path | None = None) -> None:
        self._hearing = None if genau is None else _Hearing(genau, readout)
        for line in lines_putting_back(self.settings):
            self.tell(line)

    def press(self, action: str) -> bool:
        line = genau_line(action)
        if line is None:
            return False
        self.tell(line)
        return True

    def tell(self, line: str) -> None:
        if self._hearing is not None:
            append_command(self._hearing.command, line)

    def hear(self) -> None:
        hearing = self._hearing
        if hearing is None:
            return
        settings = self.settings
        drive = hearing.drive.latest()
        if drive is not None:
            settings = RobotHandSettings.heard(drive, learned=settings.learned, off=settings.off)
        status = hearing.status.latest()
        if status is not None:
            settings = replace(settings, learned=status.learned_active, off=status.robot_hand_off)
        self.settings = settings

    def drawn(self) -> DriveHud | None:
        self.hear()
        hearing = self._hearing
        if hearing is None or hearing.readout is None:
            return None
        hearing.drawn = hearing.readout.latest() or hearing.drawn
        return hearing.drawn

    def saved(self) -> dict:
        self.hear()
        settings = self.settings
        return {"speed": settings.speed, "amplitude": settings.amplitude,
                "center": settings.center, "shape": settings.waveform,
                "human_inspired": settings.learned, "robot_hand_off": settings.off}

    def take_saved(self, saved) -> None:
        if not isinstance(saved, dict):
            return
        settings = self.settings
        if all(type(saved.get(name)) is int for name in _NUMBERS):
            settings = replace(settings, **{name: saved[name] for name in _NUMBERS})
        if isinstance(saved.get("shape"), str):
            settings = replace(settings, waveform=saved["shape"])
        self.settings = replace(settings, learned=saved.get("human_inspired") is True,
                                off=saved.get("robot_hand_off") is True)
