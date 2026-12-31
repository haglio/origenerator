from __future__ import annotations

import ctypes
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from app_support import ports
from app_support.file_channel import publish_whole
from app_support.threading_utils import start_daemon_thread
from funestra.funestra import Channels
from funestra.funestra_verbs import QUIT
from funestra.program.genau_launch import GenauLaunch
from funestra.program.launch import Asked, launch_command
from funestra.program.placement import WindowPlacement
from funestra.program.window_verbs import (
    WINDOW_HIDE,
    WINDOW_MINIMIZE,
    WINDOW_NOT_ON_TOP,
    WINDOW_ON_TOP,
    WINDOW_SHOW,
    window_place,
)
from PySide6.QtWidgets import QApplication

from origenerator.config import PROJECT_DIR, STATE_DIR
from origenerator.fun_time_mode import FunestraChannel, Rect
from origenerator.funestras_engine import offer_the_copy_beside_the_checkouts
from origenerator.gui.taskbar_identity import TaskbarIdentity

logger = logging.getLogger(__name__)

SLIDESHOW_SENDER = "origenerator slideshow"
LOG_OF_THE_PROGRAMS = STATE_DIR / "slideshow_funestras.log"
_FILES = ("playlist.tsv", "cmd.txt", "status.txt", "hud.json", "asks.txt", "paused.txt",
          "funestras_messages.txt", "osr2_readout.txt")
_GENAUS_FILES = ("genau_cmd.txt", "genau_paused.txt", "genau_status.txt", "genau_drive.txt",
                 "genau_flicks.tsv")
_ANY_PROGRAM = 0xFFFFFFFF


def _let_a_program_take_the_keyboard() -> None:
    # Windows lets a window come to the front only if the program in front allows it; the program
    # with the window is a child of the one this app started, so its process id is not known here.
    if sys.platform == "win32":
        ctypes.WinDLL("user32").AllowSetForegroundWindow(_ANY_PROGRAM)


OSR2_PORT = ports.OSR2_SLOT


def genau_beside(folder: Path) -> GenauLaunch:
    command, paused, status, drive, flicks = (folder / name for name in _GENAUS_FILES)
    return GenauLaunch(command=command, paused=paused, status=status, drive=drive, flicks=flicks,
                       robot_hand_port=OSR2_PORT)


def _the_interpreter_that_is_not_pythonw() -> Path:
    here = Path(sys.executable)
    plain = here.with_name("python.exe")
    return plain if plain.exists() else here


@dataclass(frozen=True)
class Wearing:
    title: str = "Slideshow"
    taskbar_identity: str | None = None
    icon: Path | None = None


AS_IT_COMES = Wearing()


def _log_how_it_ends(process: subprocess.Popen) -> None:
    exit_code = process.wait()
    logger.log(logging.ERROR if exit_code else logging.INFO,
               "A Funestra of this app's own ended with exit code %d", exit_code)


class FunestraProgram:

    def __init__(self, folder: Path, *, wearing: Wearing = AS_IT_COMES, python_exe: Path | None = None,
                 popen=subprocess.Popen, app_pid: int | None = None,
                 let_it_take_the_keyboard=_let_a_program_take_the_keyboard,
                 start_thread=start_daemon_thread) -> None:
        self._folder = Path(folder)
        self.wearing = wearing
        self._python_exe = python_exe
        self._popen = popen
        self._app_pid = app_pid
        self._process = None
        self._let_it_take_the_keyboard = let_it_take_the_keyboard
        self._start_thread = start_thread
        self.place: Rect | None = None
        self.minimized = False
        playlist, command, status, hud, asks, paused, funestras_messages, osr2_readout = (
            self._folder / name for name in _FILES)
        self.channel = FunestraChannel(playlist, command, status, hud)
        self.asks_file = asks
        self.paused_file = paused
        self.funestras_messages_file = funestras_messages
        self.osr2_readout_file = osr2_readout
        self.genau = genau_beside(self._folder)

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        offer_the_copy_beside_the_checkouts()
        channel = self.channel
        command = launch_command(
            self._python_exe or _the_interpreter_that_is_not_pythonw(),
            Channels(playlist=channel.playlist, command=channel.command_file,
                     status=channel.status_file, hud=channel.hud_file,
                     dashboard_cmd=self.asks_file, paused=self.paused_file,
                     notice=self.funestras_messages_file,
                     osr2_sender=SLIDESHOW_SENDER, osr2_port=OSR2_PORT,
                     drive=self.genau.drive, osr2_readout=self.osr2_readout_file),
            WindowPlacement(title=self.wearing.title, icon=self.wearing.icon,
                            taskbar_identity=self.wearing.taskbar_identity),
            Asked(hidden=True, keys=True,
                  ends_with=os.getpid() if self._app_pid is None else self._app_pid,
                  log_file=LOG_OF_THE_PROGRAMS),
            genau=self.genau)
        self._process = self._popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        logger.info("Started a Funestra of this app's own, waiting for its list")
        self._start_thread(target=partial(_log_how_it_ends, self._process), name="its funestra ends")

    def show_on(self, place: Rect) -> None:
        self.place, self.minimized = place, False
        self._let_it_take_the_keyboard()
        self.channel.send(window_place(place.x, place.y, place.width, place.height))
        self.channel.send(WINDOW_SHOW)

    def hide(self) -> None:
        self.channel.send(WINDOW_HIDE)

    def minimize(self) -> None:
        self.minimized = True
        self.channel.send(WINDOW_MINIMIZE)

    def stand_on_top(self, on: bool) -> None:
        self.channel.send(WINDOW_ON_TOP if on else WINDOW_NOT_ON_TOP)

    def set_paused(self, paused: bool) -> None:
        publish_whole(self.paused_file, "1" if paused else "0")

    def end(self) -> None:
        if self._process is None:
            return
        self.channel.send(QUIT)
        self.place = None


def worn_by_this_app(taskbar: TaskbarIdentity | None = None) -> Wearing:
    application = QApplication.instance()
    if taskbar is None and application is not None:
        taskbar = application.findChild(TaskbarIdentity)
    own_app = None if taskbar is None else taskbar.own_app
    icon = PROJECT_DIR / "icon.ico" if own_app is None else own_app.icon
    return Wearing(taskbar_identity=None if taskbar is None else taskbar.wearing[0],
                   icon=icon if icon.is_file() else None)


def _started(folder: Path, wearing: Wearing) -> FunestraProgram:
    program = FunestraProgram(folder, wearing=wearing)
    program.start()
    return program


class OwnFunestras:
    def __init__(self, folder: Path, *,
                 started: Callable[[Path, Wearing], FunestraProgram] | None = None,
                 wearing: Callable[[], Wearing] = worn_by_this_app) -> None:
        self._folder = Path(folder)
        self._start = started
        self._wearing = wearing
        self._count = 0
        self._waiting: FunestraProgram | None = None

    def have_one_waiting(self) -> None:
        wearing = self._wearing()
        self._waiting = self._the_one_waiting_if_it_wears(wearing) or self._one_more(wearing)

    def take(self) -> FunestraProgram:
        wearing = self._wearing()
        waiting, self._waiting = self._the_one_waiting_if_it_wears(wearing), None
        return waiting or self._one_more(wearing)

    def _the_one_waiting_if_it_wears(self, wearing: Wearing) -> FunestraProgram | None:
        waiting = self._waiting
        if waiting is None or not waiting.running:
            return None
        if waiting.wearing != wearing:
            waiting.end()
            return None
        return waiting

    def _one_more(self, wearing: Wearing) -> FunestraProgram:
        if self._count == 0:
            shutil.rmtree(self._folder, ignore_errors=True)
        self._count += 1
        return (self._start or _started)(self._folder / str(self._count), wearing)

    def end_the_one_waiting(self) -> None:
        waiting, self._waiting = self._waiting, None
        if waiting is not None:
            waiting.end()
