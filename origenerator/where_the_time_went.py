from __future__ import annotations

import ctypes
import faulthandler
import re
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import astuple, dataclass
from pathlib import Path
from typing import NamedTuple

from app_support.computer_load import (
    FILETIME_TICKS_A_SECOND,
    ComputerSeconds,
    read_computer_seconds,
)

PACKAGE_DIR = str(Path(__file__).resolve().parent)
LOOK_EVERY_S = 0.1
MOST_NAMED = 25
INNERMOST_NAMED = 6
THREADS_PYTHON_LISTS = 100
_THREAD_HEADING = re.compile(r"^(?:current thread|thread) 0x([0-9a-f]+)", re.IGNORECASE)
_STOOD_AT = re.compile(r'^  File "(.*)", line (\d+) in (.*)$')


class StoodAt(NamedTuple):
    file: str
    function: str
    line: int


Stack = tuple[StoodAt, ...]


def stacks_from_dump(dump: str) -> dict[int, Stack]:
    stacks: dict[int, list[StoodAt]] = {}
    stack: list[StoodAt] = []
    for line in dump.splitlines():
        if heading := _THREAD_HEADING.match(line):
            stack = stacks.setdefault(int(heading[1], 16), [])
        elif stood := _STOOD_AT.match(line):
            stack.append(StoodAt(stood[1], stood[3], int(stood[2])))
    return {thread: tuple(stack) for thread, stack in stacks.items()}


def every_threads_stack() -> dict[int, Stack]:
    with tempfile.TemporaryFile(buffering=0) as dump:
        faulthandler.dump_traceback(dump, all_threads=True)
        dump.seek(0)
        return stacks_from_dump(dump.read().decode("utf-8", "replace"))


def _own(stack: Stack, under: str):
    return (stood for stood in stack if stood.file.startswith(under))


def _function_of(stood: StoodAt) -> str:
    return f"{Path(stood.file).stem}.{stood.function}"


def functions_stood_in(stack: Stack, under: str = PACKAGE_DIR) -> list[str]:
    return list(dict.fromkeys(_function_of(own) for own in _own(stack, under)))


def innermost_stood_at(stack: Stack, under: str = PACKAGE_DIR) -> str | None:
    innermost = next(_own(stack, under), None)
    return None if innermost is None else f"{_function_of(innermost)} line {innermost.line}"


def most_often_first(found: Counter, most: int, shown: str = "{}") -> str:
    in_order = sorted(found.items(), key=lambda each: -each[1])
    return ", ".join(f"{name} {shown.format(count)}" for name, count in in_order[:most])


def said_in_one_line(looks: int, stood_in: Counter, most: int = MOST_NAMED) -> str:
    return (f"{looks} looks at the thread, and how many found it inside each function: "
            f"{most_often_first(stood_in, most)}")


class LooksAtAThread:
    def __init__(self, thread_id: int, *,
                 stacks: Callable[[], dict[int, Stack]] = every_threads_stack,
                 every_s: float = LOOK_EVERY_S) -> None:
        self._thread_id = thread_id
        self._stacks = stacks
        self._every_s = every_s
        self._stood_in: Counter = Counter()
        self._innermost: Counter = Counter()
        self._looks = 0
        self._missed = 0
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
        stack = self._stacks().get(self._thread_id)
        if stack is None:
            self._missed += 1
            stack = ()
        self._stood_in.update(functions_stood_in(stack))
        innermost = innermost_stood_at(stack)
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
        if self._innermost:
            line += (f"; and at which line of its own code it stood innermost: "
                     f"{most_often_first(self._innermost, INNERMOST_NAMED)}")
        if self._missed:
            line += (f"; and {self._missed} of those looks did not find the thread, since "
                     f"Python lists only the newest {THREADS_PYTHON_LISTS} threads")
        return line

    def _keep_looking(self) -> None:
        while not self._done.wait(self._every_s):
            self.look()


class Seconds(NamedTuple):
    wall: float
    this_program: float
    computer_busy: float
    computer_all: float


_KERNEL32_KEEPING_THE_LOCK = ctypes.PyDLL("kernel32")


def _seconds_of(filetime: ctypes.c_uint64) -> float:
    return filetime.value / FILETIME_TICKS_A_SECOND


def read_seconds() -> Seconds:
    computer = read_computer_seconds()
    return Seconds(wall=time.perf_counter(), this_program=time.process_time(),
                   computer_busy=computer.busy, computer_all=computer.all)


_NO_TIME = ComputerSeconds(busy=0.0, all=0.0)


def _busy_share(computer_busy: float, computer_all: float) -> float:
    return ComputerSeconds(busy=computer_busy, all=computer_all).busy_share_since(_NO_TIME)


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
        computer = read_computer_seconds()
        return ProcessorTime(window_thread=_seconds_of(kernel) + _seconds_of(user),
                             program=time.process_time(), computer_busy=computer.busy,
                             computer_all=computer.all)
