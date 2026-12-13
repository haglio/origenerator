from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app_support import osr2_hold
from app_support.funscript import read_actions
from app_support.osr2_hold import PARK, RESUME
from app_support.written_file import Look, ReadEachWhenChanged
from funestra.funscript import Funscript
from funestra.robot_hand import FULL_INTENSITY

from origenerator.config import OUTPUT_PLACES
from origenerator.funscript import funscript_of
from origenerator.osr2 import SHARED_STATE_DIR

logger = logging.getLogger(__name__)


def drive_script(actions) -> Funscript | None:
    if not actions:
        return None
    return Funscript(sorted((int(a["at"]), int(a["pos"])) for a in actions))


@dataclass(frozen=True)
class ScriptRead:
    look: Look[Funscript | None]
    script: Funscript | None


class DriveScripts:
    def __init__(self, *, read=read_actions, kept: int = 4,
                 now_ns: Callable[[], int] = time.time_ns) -> None:
        self._read = read
        self._kept: ReadEachWhenChanged[Path, Funscript | None] = ReadEachWhenChanged(
            most=kept, now_ns=now_ns)

    def read_ahead(self, video_path) -> ScriptRead | None:
        path = _script_path_of(video_path)
        looked = None if path is None else self._kept.look(path)
        if looked is None or looked.fresh or not looked.holds_something:
            return None
        return ScriptRead(looked, self._script_at(path))

    def keep(self, read: ScriptRead | None) -> None:
        if read is not None:
            read.look.keep(read.script)

    def script_of(self, video_path) -> Funscript | None:
        path = _script_path_of(video_path)
        looked = None if path is None else self._kept.look(path)
        if looked is None or not looked.holds_something:
            return None
        return looked.value if looked.fresh else looked.keep(self._script_at(path))

    def _script_at(self, path: Path) -> Funscript | None:
        return drive_script(self._read(path))


def _script_path_of(video_path) -> Path | None:
    return funscript_of(video_path, places=OUTPUT_PLACES)


SCRIPTS = DriveScripts()


def drive_target_for(video_path, player):
    if video_path is None:
        return None
    script = SCRIPTS.script_of(video_path)
    return None if script is None else (video_path, player, script)


def read_the_script_ahead(video_path, run, *, owner) -> None:
    scripts = SCRIPTS
    run(lambda: scripts.read_ahead(video_path), scripts.keep, owner=owner)


def ask_the_broker(verb: str) -> None:
    osr2_hold.ask_the_broker(SHARED_STATE_DIR, verb)


def _the_brokers_asked(verb: str) -> None:
    ask_the_broker(verb)


class ScriptOnTheFunestra:
    def __init__(self, *, ask_the_broker: Callable[[str], None] | None = None) -> None:
        self._ask = ask_the_broker if ask_the_broker is not None else _the_brokers_asked
        self._player: object | None = None
        self._frozen = False
        self._max_intensity = FULL_INTENSITY

    @property
    def max_intensity(self) -> int:
        return self._max_intensity

    @max_intensity.setter
    def max_intensity(self, level: int) -> None:
        self._max_intensity = level
        if self._player is not None:
            self._player.set_max_intensity(level)

    def set_frozen(self, frozen: bool) -> None:
        if frozen == self._frozen:
            return
        self._frozen = frozen
        if self._player is None:
            return
        self._player.let_the_script_drive(not frozen)
        self._ask(PARK if frozen else RESUME)

    @property
    def parked_by_the_pause(self) -> bool:
        return self._player is not None and self._frozen

    def start(self, player, script: Funscript) -> None:
        self.hand_over()
        self._player = player
        player.set_max_intensity(self._max_intensity)
        self._ask(PARK if self._frozen else RESUME)
        if not self._frozen:
            player.let_the_script_drive(True)
        logger.info("The slideshow's Funestra drives the OSR2 from its funscript: %d actions",
                    len(script.actions))

    def stop(self) -> None:
        if not self.hand_over():
            return
        if not self._frozen:
            self._ask(PARK)
        logger.info("The slideshow's Funestra let go of the OSR2: parked")

    def hand_over(self) -> bool:
        if self._player is None:
            return False
        self._player.let_the_script_drive(False)
        self._player = None
        return True

    @property
    def active(self) -> bool:
        return self._player is not None
