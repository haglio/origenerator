from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import astuple, dataclass
from pathlib import Path
from types import FrameType
from typing import NamedTuple

PACKAGE_DIR = str(Path(__file__).resolve().parent)
LOOK_EVERY_S = 0.1
MOST_NAMED = 25
INNERMOST_NAMED = 6

def _own_frames(frame: FrameType | None, under: str):
    while frame is not None:
        if frame.f_code.co_filename.startswith(under):
            yield frame
        frame = frame.f_back


def _function_of(frame: FrameType) -> str:
    return f"{Path(frame.f_code.co_filename).stem}.{frame.f_code.co_name}"


def functions_stood_in(frame: FrameType | None, under: str = PACKAGE_DIR) -> list[str]:
    return list(dict.fromkeys(_function_of(own) for own in _own_frames(frame, under)))


def innermost_stood_at(frame: FrameType | None, under: str = PACKAGE_DIR) -> str | None:
    innermost = next(_own_frames(frame, under), None)
    return None if innermost is None else f"{_function_of(innermost)} line {innermost.f_lineno}"


def most_often_first(found: Counter, most: int, shown: str = "{}") -> str:
    in_order = sorted(found.items(), key=lambda each: -each[1])
    return ", ".join(f"{name} {shown.format(count)}" for name, count in in_order[:most])


def said_in_one_line(looks: int, stood_in: Counter, most: int = MOST_NAMED) -> str:
    return (f"{looks} looks at the thread, and how many found it inside each function: "
            f"{most_often_first(stood_in, most)}")


class LooksAtAThread:
    def __init__(self, thread_id: int, *,
                 frames: Callable[[], dict[int, FrameType]] = sys._current_frames,
                 every_s: float = LOOK_EVERY_S) -> None:
        self._thread_id = thread_id
        self._frames = frames
        self._every_s = every_s
        self._stood_in: Counter = Counter()
        self._innermost: Counter = Counter()
        self._looks = 0
        self._done = threading.Event()
        self._looking = threading.Thread(target=self._keep_looking, daemon=True,
                                         name="where-the-time-went")

    def __enter__(self) -> LooksAtAThread:
        self._looking.start()
        return self

    def __exit__(self, *_raised) -> None:
        self._done.set()
        self._looking.join()

    def look(self) -> None:
        frame = self._frames().get(self._thread_id)
        self._stood_in.update(functions_stood_in(frame))
        innermost = innermost_stood_at(frame)
        if innermost is not None:
            self._innermost[innermost] += 1
        self._looks += 1

    def seconds_inside(self, lasted: float) -> tuple[Counter, Counter]:
        each_look = lasted / max(self._looks, 1)
        return (Counter({function: count * each_look
                         for function, count in self._stood_in.items()}),
                Counter({line: count * each_look for line, count in self._innermost.items()}))

    def said_in_one_line(self, most: int = MOST_NAMED) -> str:
        line = said_in_one_line(self._looks, self._stood_in, most)
        if not self._innermost:
            return line
        return (f"{line}; and at which line of its own code it stood innermost: "
                f"{most_often_first(self._innermost, INNERMOST_NAMED)}")

    def _keep_looking(self) -> None:
        while not self._done.wait(self._every_s):
            self.look()


class Seconds(NamedTuple):
    wall: float
    this_program: float
    computer_busy: float
    computer_all: float


_FILETIME_TICKS_A_SECOND = 10_000_000
_KERNEL32_KEEPING_THE_LOCK = ctypes.PyDLL("kernel32")


def _seconds_of(filetime: ctypes.c_uint64) -> float:
    return filetime.value / _FILETIME_TICKS_A_SECOND


def _computer_seconds() -> tuple[float, float]:
    idle, kernel_with_idle_in_it, user = ctypes.c_uint64(), ctypes.c_uint64(), ctypes.c_uint64()
    _KERNEL32_KEEPING_THE_LOCK.GetSystemTimes(
        ctypes.byref(idle), ctypes.byref(kernel_with_idle_in_it), ctypes.byref(user))
    computer_all = _seconds_of(kernel_with_idle_in_it) + _seconds_of(user)
    return computer_all - _seconds_of(idle), computer_all


def read_seconds() -> Seconds:
    computer_busy, computer_all = _computer_seconds()
    return Seconds(wall=time.perf_counter(), this_program=time.process_time(),
                   computer_busy=computer_busy, computer_all=computer_all)


def _busy_share(computer_busy: float, computer_all: float) -> float:
    return computer_busy / computer_all if computer_all else 0.0


def spent_between(before: Seconds, after: Seconds) -> str:
    busy = _busy_share(after.computer_busy - before.computer_busy,
                       after.computer_all - before.computer_all)
    return (f"{after.wall - before.wall:.1f} s passed, this program had a processor for "
            f"{after.this_program - before.this_program:.1f} s of them, "
            f"and the computer's processors were {busy:.0%} busy")


@dataclass(frozen=True)
class ProcessorTime:
    window_thread: float = 0.0
    program: float = 0.0
    computer_busy: float = 0.0
    computer_all: float = 0.0

    def __add__(self, other: ProcessorTime) -> ProcessorTime:
        return ProcessorTime(*(mine + theirs
                               for mine, theirs in zip(astuple(self), astuple(other), strict=True)))

    def __sub__(self, other: ProcessorTime) -> ProcessorTime:
        return ProcessorTime(*(mine - theirs
                               for mine, theirs in zip(astuple(self), astuple(other), strict=True)))

    def said(self) -> str:
        busy = _busy_share(self.computer_busy, self.computer_all)
        return (f"the window's thread had a processor for {self.window_thread:.2f} s, "
                f"the program's other threads for "
                f"{max(0.0, self.program - self.window_thread):.2f} s, "
                f"and the computer's processors were {busy:.0%} busy")


_THREAD_QUERY_LIMITED_INFORMATION = 0x0800
_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
_KERNEL32.OpenThread.restype = wintypes.HANDLE
_KERNEL32.OpenThread.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_KERNEL32_KEEPING_THE_LOCK.GetThreadTimes.argtypes = (
    wintypes.HANDLE, *(ctypes.POINTER(ctypes.c_uint64),) * 4)


class ThreadClock:
    def __init__(self, native_thread_id: int) -> None:
        self._thread = _KERNEL32.OpenThread(_THREAD_QUERY_LIMITED_INFORMATION, False,
                                            native_thread_id)
        if not self._thread:
            raise ctypes.WinError(ctypes.get_last_error())

    def read(self) -> ProcessorTime:
        created, ended, kernel, user = (ctypes.c_uint64() for _ in range(4))
        _KERNEL32_KEEPING_THE_LOCK.GetThreadTimes(
            self._thread, ctypes.byref(created), ctypes.byref(ended), ctypes.byref(kernel),
            ctypes.byref(user))
        computer_busy, computer_all = _computer_seconds()
        return ProcessorTime(window_thread=_seconds_of(kernel) + _seconds_of(user),
                             program=time.process_time(), computer_busy=computer_busy,
                             computer_all=computer_all)
