from __future__ import annotations

import logging
import sys

from PySide6.QtCore import QtMsgType, qInstallMessageHandler
from shared_ui.qt_messages import silence_the_ffmpeg_format_dump

_LEVELS = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.CRITICAL,
}

logger = logging.getLogger("qt")

_VIDEO_PLAYER_TAKEN_APART = "wildcard call disconnects from destroyed signal of QFFmpeg::"
_RESCALED_WITH_WINDOWS_OPEN = "QHighDpiScaling::setFactor: Should only be called when no windows exist."
_SHOWN_AGAIN_AFTER_RESCALING = "The cached device pixel ratio value was stale on window expose."
_NOTES_ON_WHAT_THIS_APP_DOES_ON_PURPOSE = (
    _VIDEO_PLAYER_TAKEN_APART, _RESCALED_WITH_WINDOWS_OPEN, _SHOWN_AGAIN_AFTER_RESCALING)


def _level_of(kind, message: str) -> int:
    if any(note in message for note in _NOTES_ON_WHAT_THIS_APP_DOES_ON_PURPOSE):
        return logging.DEBUG
    return _LEVELS.get(kind, logging.WARNING)


_FIRST_ROUND_NUMBER = 10


def _a_round_number(count: int) -> bool:
    return count >= _FIRST_ROUND_NUMBER and 10 ** (len(str(count)) - 1) == count


class RepeatCollapser:
    def __init__(self, say) -> None:
        self._say = say
        self._last: tuple[int, str] | None = None
        self._repeats = 0

    def __call__(self, level: int, message: str) -> None:
        if (level, message) == self._last:
            self._repeats += 1
            if _a_round_number(self._repeats):
                self._say(level, f"{message} ({self._repeats} more of these so far)")
            return
        self.flush()
        self._last = (level, message)
        self._say(level, message)

    def flush(self) -> None:
        if self._last is not None and self._repeats:
            level, message = self._last
            self._say(level, f"{message} ({self._repeats + 1} of these in all)")
        self._last, self._repeats = None, 0


_HAGLIO_PACKAGES = frozenset({"origenerator", "shared_ui", "app_support", "funestra",
                              "player_core", "voice_core"})


def _where_the_app_set_it_off() -> str:
    frame = sys._getframe(1).f_back
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if module.partition(".")[0] in _HAGLIO_PACKAGES and module != __name__:
            return f" (set off at {module} line {frame.f_lineno}, in {frame.f_code.co_name})"
        frame = frame.f_back
    return ""


def install_qt_message_logging():
    silence_the_ffmpeg_format_dump()
    collapse = RepeatCollapser(lambda level, message: logger.log(level, "%s", message))

    def log_qt_message(kind, _context, message: str) -> None:
        level = _level_of(kind, message)
        if level >= logging.WARNING:
            message += _where_the_app_set_it_off()
        collapse(level, message)

    return qInstallMessageHandler(log_qt_message)
