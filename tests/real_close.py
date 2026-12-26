from __future__ import annotations

import collections
import gc
import json
import sys
from pathlib import Path

import tests.conftest as suite
from tests.children import say_where_it_hangs

# isort: split
import shiboken6
from PySide6.QtCore import QCoreApplication, QObject, QThread, QTimer
from shared_ui import application

from origenerator import app, landed_while_away
from origenerator.gui.off_the_machine import EVERYTHING_OFF_THE_MACHINE


def _leave_no_watcher_behind(setattr) -> None:
    setattr(landed_while_away, "_start_a_watcher", lambda _identity: None)


def _owned_by_python() -> dict[str, int]:
    gc.unfreeze()
    kinds = collections.Counter()
    for found in gc.get_objects():
        try:
            if not isinstance(found, QObject) or isinstance(found, QCoreApplication):
                continue
        except ReferenceError:
            continue
        if shiboken6.isValid(found) and shiboken6.ownedByPython(found):
            kinds[type(found).__name__] += 1
    return dict(sorted(kinds.items()))


def _say_what_the_cleanup_leaves(said: Path) -> None:
    clean_up = application.delete_what_python_still_owns

    def clean_up_then_say(app) -> None:
        clean_up(app)
        said.write_text(json.dumps(_owned_by_python()), encoding="utf-8")

    application.delete_what_python_still_owns = clean_up_then_say


def _close_once_its_loop_runs(window) -> None:
    if QThread.currentThread().loopLevel():
        window.close()
    else:
        QTimer.singleShot(0, lambda: _close_once_its_loop_runs(window))


def open_and_close(built) -> int:
    say_where_it_hangs()
    for keep_off in (*EVERYTHING_OFF_THE_MACHINE, suite.keep_the_microphone_shut,
                     suite.keep_off_the_device, suite.stand_on_his_two_monitors, _leave_no_watcher_behind):
        keep_off(setattr)
    build = app._build_window

    def build_then_close(*args, **kwargs):
        window = build(*args, **kwargs)
        built(window)
        _close_once_its_loop_runs(window)
        return window

    app._build_window = build_then_close
    return app.main([])


if __name__ == "__main__":
    _say_what_the_cleanup_leaves(Path(sys.argv[1]))
    raise SystemExit(open_and_close(lambda _window: None))
