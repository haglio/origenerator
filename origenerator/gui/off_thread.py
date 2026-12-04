from __future__ import annotations

import logging
import queue
import threading

import shiboken6
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

logger = logging.getLogger(__name__)

awaiting_answers = set()
LONG_WAIT_THREAD = "off-thread wait"
STARTER_THREAD = "off-thread starter"


class _Result(QObject):
    ready = Signal(object)


class _Task(QRunnable):
    def __init__(self, work, result: _Result):
        super().__init__()
        self._work = work
        self._result = result

    def run(self) -> None:
        try:
            value = self._work()
        except Exception:
            logger.warning("Off-thread call failed", exc_info=True)
            value = None
        try:
            self._result.ready.emit(value)
        except RuntimeError:
            logger.info("An off-thread answer came back after the app let go of it")


def run_off_thread(work, done, *, owner: QObject,
                   waits_long: bool = False) -> _LongWait | None:
    result = _Result()
    awaiting_answers.add(result)

    def deliver(value):
        awaiting_answers.discard(result)
        result.ready.disconnect(deliver)
        if not shiboken6.isValid(owner):
            logger.info("An off-thread answer came back after the %s that asked "
                        "for it was gone", type(owner).__name__)
            return
        done(value)

    result.ready.connect(deliver)
    task = _Task(work, result)
    if not waits_long:
        QThreadPool.globalInstance().start(task)
        return None
    waiting = _LongWait(task)
    _to_start.put(waiting)
    return waiting


class _LongWait:
    def __init__(self, task: _Task) -> None:
        self._task = task
        self._ended = threading.Event()

    def run(self) -> None:
        try:
            self._task.run()
        finally:
            self._ended.set()

    def join(self) -> None:
        self._ended.wait()


def _start_each_long_wait() -> None:
    while True:
        waiting = _to_start.get()
        threading.Thread(target=waiting.run, name=LONG_WAIT_THREAD, daemon=True).start()


_to_start: queue.SimpleQueue[_LongWait] = queue.SimpleQueue()
threading.Thread(target=_start_each_long_wait, name=STARTER_THREAD, daemon=True).start()
