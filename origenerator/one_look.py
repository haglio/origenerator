from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path


class Look(dict):
    def __init__(self, ahead: Look | None = None):
        self._ahead = {} if ahead is None else dict(ahead)

    def __missing__(self, question):
        asked, args = question
        self[question] = (self._ahead[question] if question in self._ahead else asked(*args))
        return self[question]


_LOOK: ContextVar[Look | None] = ContextVar("look", default=None)


@contextmanager
def one_look(ahead: Look | None = None) -> Iterator[Look]:
    look = _LOOK.get() if _LOOK.get() is not None else Look(ahead)
    token = _LOOK.set(look)
    try:
        yield look
    finally:
        _LOOK.reset(token)


def folders_listed_in(look: Look) -> list[Path]:
    return [args[0] for asked, args in look if asked is _listing.__wrapped__]


def a_look_in(folders) -> Look:
    with one_look() as look:
        for folder in folders:
            entries_in(folder)
    return look


def looking_once(asked):
    @wraps(asked)
    def answered(*args, **kwargs):
        with one_look():
            return asked(*args, **kwargs)
    return answered


def once_a_look(asked):
    @wraps(asked)
    def answered(*args):
        look = _LOOK.get()
        return asked(*args) if look is None else look[asked, args]
    return answered


def is_file(path) -> bool:
    path = Path(path)
    if _LOOK.get() is None:
        return _asked_of_its_drive(path, lambda: os.path.isfile(path), lambda: False)
    entry = entries_in(path.parent).get(os.path.normcase(path.name))
    return entry is not None and entry.is_file()


def stat_of(path) -> os.stat_result:
    path = Path(path)
    if _LOOK.get() is None:
        return _asked_of_its_drive(path, path.stat, _not_found(path))
    entry = entries_in(path.parent).get(os.path.normcase(path.name))
    if entry is None:
        raise FileNotFoundError(path)
    return entry.stat()


def entries_in(folder) -> dict[str, os.DirEntry]:
    return _listing(Path(folder))


@once_a_look
def _listing(folder: Path) -> dict[str, os.DirEntry]:
    return _asked_of_its_drive(folder, lambda: _entries_listed(folder), dict)


def _entries_listed(folder: Path) -> dict[str, os.DirEntry]:
    try:
        with os.scandir(folder) as entries:
            return {os.path.normcase(entry.name): entry for entry in entries}
    except OSError:
        return {}


ANSWER_WITHIN_S = 0.5
_WINDOWS_DRIVE = os.path.normcase(os.environ.get("SYSTEMDRIVE", "C:"))
_drives_not_answering: set[str] = set()


def drive_answers(drive: str) -> bool:
    return os.path.normcase(drive) not in _drives_not_answering


def _not_found(path: Path):
    def raised():
        raise FileNotFoundError(path)
    return raised


def _asked_of_its_drive(path: Path, ask, unanswered):
    drive = os.path.normcase(path.drive)
    if not drive or drive == _WINDOWS_DRIVE:
        return ask()
    if not drive_answers(drive):
        return unanswered()
    answer = Future()

    def asking():
        try:
            answer.set_result(ask())
        except OSError as failed:
            answer.set_exception(failed)
        _drives_not_answering.discard(drive)

    threading.Thread(target=asking, name=f"asking {drive}", daemon=True).start()
    try:
        return answer.result(ANSWER_WITHIN_S)
    except TimeoutError:
        _drives_not_answering.add(drive)
    if answer.done():
        _drives_not_answering.discard(drive)
        return answer.result()
    return unanswered()
