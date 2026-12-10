from __future__ import annotations

import logging
import time
from contextlib import nullcontext
from pathlib import Path

from app_support.file_channel import CommandInbox
from funestra.file_channel import (
    append_command,
    publish_whole,
    read_paused_state,
)
from PySide6.QtCore import QCoreApplication, QObject, Signal
from shared_ui.message_shape import answering_his_command

from origenerator.config import RADIO_FOLDERS
from origenerator.deferred import defer
from origenerator.fun_time_mode import (
    CLOSE_SLIDESHOWS,
    CORE_READY,
    GO_TO,
    HAND_OVER,
    HEARD,
    LOCK_HELD,
    OPEN_SLIDESHOW,
    ORIENTATIONS,
    RELEASE,
    REQUEST_CLOSED,
    REQUEST_OPEN,
    SAID_AT,
    SAY,
    START_FAILED,
    TAKE_BACK,
    TRASH_FILE,
    UP,
    FunTimeSession,
)
from origenerator.osr2_controls_commands import (
    orientation_press,
    orientation_spoken_to,
    spelled_for,
)
from origenerator.radio import deal_to_the_funestras
from origenerator.slideshow_buttons import HUD_FACTS, STEPS, answer_pressed_over

logger = logging.getLogger(__name__)

ORIGENERATOR_MODE = "origenerator_activate"


def ask_for_omnipause(dashboard_cmd_file) -> None:
    append_command(dashboard_cmd_file, "omnipause_toggle")


def ask_for_origenerator_mode(dashboard_cmd_file) -> None:
    if dashboard_cmd_file is not None:
        append_command(dashboard_cmd_file, ORIGENERATOR_MODE)


PLAY_IN_KINO = "kino_play"
PLAY_IN_GENAU = "genau_play"


def ask_the_main_funestra_to_play(dashboard_cmd_file, video, *, in_genau: bool) -> bool:
    return dashboard_cmd_file is not None and append_command(
        dashboard_cmd_file, f"{PLAY_IN_GENAU if in_genau else PLAY_IN_KINO}|{video}")


def tell_of_a_lock(dashboard_cmd_file, orientation: str, file) -> bool:
    return dashboard_cmd_file is not None and append_command(
        dashboard_cmd_file, f"{spelled_for(orientation, LOCK_HELD)}|{file}")


def _split_argument(line: str) -> tuple[str, str, str]:
    cuts = [line.find(mark) for mark in ":|" if mark in line]
    if not cuts:
        return line, "", ""
    cut = min(cuts)
    return line[:cut], line[cut], line[cut + 1:]


def _without_when_said(said: str) -> tuple[str, float | None]:
    words, marked, stamp = said.rpartition(SAID_AT)
    try:
        said_at_epoch_seconds = float(stamp) if marked else None
    except ValueError:
        said_at_epoch_seconds = None
    if said_at_epoch_seconds is None:
        return said, None
    return words, time.monotonic() - (time.time() - said_at_epoch_seconds)


def _the_last_line_of(error: Exception) -> str:
    said = " ".join(str(error).split())
    return f"{type(error).__name__}: {said}" if said else type(error).__name__


def _stop_listening_to(inboxes) -> None:
    for inbox in inboxes:
        inbox.close()


def _the_room_paused(paused_flag: Path) -> list[bool]:
    return [read_paused_state(paused_flag, logger=logger)]


def _read(line: str) -> tuple[str, str, str, float | None, bool]:
    keyword, marker, argument = _split_argument(line)
    said_at, heard = None, False
    if marker == ":":
        argument, said_at = _without_when_said(argument)
    elif not marker:
        heard = keyword.endswith(HEARD)
        keyword, said_at = _without_when_said(keyword.removesuffix(HEARD))
    return keyword.upper(), marker, argument, said_at, heard


class FunTimeBridge(QObject):
    released = Signal()
    hand_over_asked = Signal(Path, Path)
    take_back_asked = Signal()
    _news = Signal()

    def __init__(self, session: FunTimeSession, gallery, parent=None, *, radio_folders=RADIO_FOLDERS,
                 core_ready: bool = True, core_built: bool = True):
        super().__init__(parent)
        self._session = session
        self._radio_folders = radio_folders
        self._radio: list[Path] | None = None
        self._gallery = gallery
        self._paused = False
        self._news.connect(self._tick)
        self._commands = (None if session.command_file is None
                          else CommandInbox(session.command_file, on_news=self._news.emit))
        self._paused_flag = (None if session.paused_file is None
                             else CommandInbox(session.paused_file, consume=_the_room_paused,
                                               on_news=self._news.emit))
        self._core_ready = core_ready
        self._start_failed: str | None = None
        self._waiting_for_core: list[str] | None = None if core_built else []
        self._published: str | None = None
        self._session_verbs = {
            CLOSE_SLIDESHOWS: self._close_the_slideshows,
            RELEASE: self._release,
            TAKE_BACK: self.take_back_asked.emit,
        }
        self._orientation_verbs = {
            OPEN_SLIDESHOW: self._gallery.fill_the_region,
        }
        self._request_orientation: str | None = None
        self._released = False
        application = QCoreApplication.instance()
        if application is not None:
            application.aboutToQuit.connect(self.take_the_radio_back)
            application.aboutToQuit.connect(self.stop_listening)
        listening = tuple(inbox for inbox in (self._commands, self._paused_flag)
                          if inbox is not None)
        self._listening = listening
        self.destroyed.connect(lambda *_: _stop_listening_to(listening))
        defer(self, self._tick)

    def stop_listening(self) -> None:
        _stop_listening_to(self._listening)

    def _tick(self) -> None:
        self._drain_commands()
        if self._released:
            return
        self._deal_the_radio_once()
        self._apply_paused()
        self._publish_status()

    def _deal_the_radio_once(self) -> None:
        if self._radio is not None:
            return
        playlists = {orientation: channel.playlist for orientation in ORIENTATIONS
                     if (channel := self._session.funestra(orientation)) is not None}
        self._radio = deal_to_the_funestras(playlists, folders=self._radio_folders)

    def take_the_radio_back(self) -> None:
        for path in self._radio or ():
            try:
                path.unlink(missing_ok=True)
            except OSError as refused:
                logger.warning("Could not take back the radio dealt in %s: %s", path, refused)
        self._radio = []

    def _drain_commands(self) -> None:
        if self._commands is None:
            return
        for verb in self._commands.take(logger=logger, uppercase=False):
            if self._released:
                return
            self._apply(verb.strip())

    def _apply(self, line: str) -> None:
        if not line:
            return
        keyword, marker, argument, said_at, heard = _read(line)
        if self._waiting_for_core is not None and (
                self._waiting_for_core
                or not self._the_satellites_answer_alone(keyword, marker, argument)):
            self._waiting_for_core.append(line)
            return
        with answering_his_command() if heard else nullcontext():
            self._answer(line, keyword, marker, argument, said_at)

    def _answer(self, line: str, keyword: str, marker: str, argument: str,
                said_at: float | None) -> None:
        if keyword == HAND_OVER and marker == "|":
            frames, _, taken = argument.partition("|")
            self.hand_over_asked.emit(Path(frames), Path(taken))
            return
        if not marker and keyword in self._session_verbs:
            self._session_verbs[keyword]()
            return
        if keyword == GO_TO and marker == "|":
            self._gallery.go_to_file(argument)
            return
        if keyword == SAY.upper() and marker == ":":
            self._gallery.run_spoken_command(argument, said_at)
            return
        if keyword == TRASH_FILE and marker == "|":
            played, _, already_at = argument.partition("|")
            self._gallery.trash_file(played, already_at or None)
            return

        self._apply_to_a_orientation(line, keyword, marker, argument, said_at)

    def _the_satellites_answer_alone(self, keyword: str, marker: str, argument: str) -> bool:
        orientation = orientation_spoken_to(keyword, ORIENTATIONS)
        if orientation is None:
            return False
        action, _argument = orientation_press(orientation, keyword.lower(), argument)
        return (not marker and action in self._orientation_verbs) or action in HUD_FACTS or action in STEPS

    def core_is_built(self) -> None:
        if self._waiting_for_core is None:
            return
        waited, self._waiting_for_core = self._waiting_for_core, None
        for line in waited:
            if self._released:
                return
            self._apply(line)

    def _apply_to_a_orientation(self, line: str, keyword: str, marker: str, argument: str, said_at: float | None) -> None:
        orientation = orientation_spoken_to(keyword, ORIENTATIONS)
        if orientation is None:
            logger.warning("Unknown Fun Time verb dropped: %s", line)
            return
        action, argument = orientation_press(orientation, keyword.lower(), argument)
        if not marker and action in self._orientation_verbs:
            self._answer_the_session(self._orientation_verbs[action], orientation)
            return
        if action in HUD_FACTS:
            self._gallery.tell_the_hud(orientation, action, argument)
            return
        if action == SAY and marker == ":":
            self._run_what_was_said(orientation, argument, said_at)
            return
        self._apply_orientation(orientation, action, argument, line, said_at)

    def _answer_the_session(self, verb, orientation: str) -> None:
        try:
            verb(orientation)
        except Exception as error:
            self._start_failed = _the_last_line_of(error)
            self._publish_status()
            raise

    def _run_what_was_said(self, orientation: str, words: str, said_at: float | None) -> None:
        was_taking_a_request = self._gallery.taking_a_request()
        self._gallery.run_spoken_command(f"{orientation} {words}", said_at)
        taking_a_request = self._gallery.taking_a_request()
        if taking_a_request == was_taking_a_request:
            return
        self._request_orientation = orientation if taking_a_request else None
        logger.info("Request %s on the %s Satellite, %s",
                    "opened" if taking_a_request else "closed", orientation,
                    "when said is unknown" if said_at is None
                    else f"{time.time() - said_at:.1f} s after it was said")
        self._tell_the_room(spelled_for(orientation, REQUEST_OPEN if taking_a_request
                                        else REQUEST_CLOSED))

    def _close_the_slideshows(self) -> None:
        self._drop_the_request_said_to(self._request_orientation)
        self._gallery.close_the_slideshows()

    def _drop_the_request_said_to(self, orientation: str | None) -> None:
        if orientation is None or orientation != self._request_orientation:
            return
        self._gallery.drop_the_request()
        self._request_orientation = None
        self._tell_the_room(spelled_for(orientation, REQUEST_CLOSED))

    def _tell_the_room(self, line: str) -> None:
        if self._session.dashboard_cmd_file is not None:
            append_command(self._session.dashboard_cmd_file, line)

    def _release(self) -> None:
        self._drop_the_request_said_to(self._request_orientation)
        self._released = True
        self.stop_listening()
        self.take_the_radio_back()
        self.released.emit()

    def _apply_orientation(self, orientation: str, action: str, argument: str, line: str,
                    said_at: float | None) -> None:
        slideshow = self._gallery.region_slideshow(orientation)
        if slideshow is None:
            return
        if not answer_pressed_over(slideshow, action, argument, said_at):
            logger.warning("Unanswered press for the %s slideshow dropped: %s", orientation, line)

    def _apply_paused(self) -> None:
        if self._paused_flag is None:
            return
        for paused in self._paused_flag.take():
            self._take_the_pause(paused)

    def _take_the_pause(self, paused: bool) -> None:
        if paused == self._paused:
            return
        self._paused = paused
        self._gallery.set_room_paused(paused)

    def core_is_ready(self) -> None:
        self._core_ready = True
        self._publish_status()

    def _status(self) -> str:
        said = ((START_FAILED, self._start_failed),) if self._start_failed else ()
        return "".join(f"{key}={value}\n" for key, value in (
            (UP, "1"), (CORE_READY, "1" if self._core_ready else "0"), *said))

    def _publish_status(self) -> None:
        if self._session.status_file is None:
            return
        status = self._status()
        if self._published == status and self._session.status_file.exists():
            return
        if publish_whole(self._session.status_file, status):
            if self._published != status:
                logger.info("Told Fun Time: %s", " ".join(status.split()))
            self._published = status
