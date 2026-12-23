from __future__ import annotations

import ctypes
import re
from ctypes import wintypes

from app_support.computer_load import FILETIME_TICKS_A_SECOND
from app_support.process_activity import Program

from origenerator.who_held_the_processors import Held, ProgramNames

_EVERY_ENGINES_RUNNING_TIME = r"\GPU Engine(*)\Running Time"
_ENGINE_OF_A_PROCESS = re.compile(r"pid_(\d+)_.*engtype_(.+)$")
_MORE_DATA = 0x800007D2
_ENDED = "an ended program"

_PDH = ctypes.WinDLL("pdh")


class _RawCounter(ctypes.Structure):
    _fields_ = (("status", wintypes.DWORD), ("stamp", wintypes.FILETIME),
                ("first", ctypes.c_longlong), ("second", ctypes.c_longlong),
                ("count", wintypes.DWORD))


class _RawItem(ctypes.Structure):
    _fields_ = (("name", wintypes.LPWSTR), ("value", _RawCounter))


def _checked(status: int, doing: str) -> None:
    if status & 0xFFFFFFFF:
        raise OSError(f"{doing} failed ({status & 0xFFFFFFFF:#x})")


class EngineRunningTimes:
    def __init__(self) -> None:
        self._query: ctypes.c_void_p | None = None
        self._counter = ctypes.c_void_p()

    def __call__(self) -> dict[tuple[int, str], float]:
        if self._query is None:
            query = ctypes.c_void_p()
            _checked(_PDH.PdhOpenQueryW(None, None, ctypes.byref(query)), "PdhOpenQueryW")
            _checked(_PDH.PdhAddEnglishCounterW(query, _EVERY_ENGINES_RUNNING_TIME, None,
                                                ctypes.byref(self._counter)),
                     "PdhAddEnglishCounterW")
            self._query = query
        _checked(_PDH.PdhCollectQueryData(self._query), "PdhCollectQueryData")
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        status = _PDH.PdhGetRawCounterArrayW(self._counter, ctypes.byref(size),
                                             ctypes.byref(count), None)
        if status & 0xFFFFFFFF != _MORE_DATA:
            _checked(status, "PdhGetRawCounterArrayW")
            return {}
        table = (ctypes.c_byte * size.value)()
        _checked(_PDH.PdhGetRawCounterArrayW(self._counter, ctypes.byref(size),
                                             ctypes.byref(count), table),
                 "PdhGetRawCounterArrayW")
        items = ctypes.cast(table, ctypes.POINTER(_RawItem))
        seconds: dict[tuple[int, str], float] = {}
        for item in items[:count.value]:
            engine = _ENGINE_OF_A_PROCESS.search(item.name or "")
            if engine:
                key = int(engine.group(1)), engine.group(2)
                seconds[key] = seconds.get(key, 0.0) + item.value.first / FILETIME_TICKS_A_SECOND
        return seconds


read_graphics_card_work = EngineRunningTimes()


def graphics_card_work_between(before: dict[tuple[int, str], float],
                               after: dict[tuple[int, str], float],
                               programs: dict[tuple[int, int], Program],
                               names: ProgramNames) -> Held:
    worked = Held()
    if not before or not after:
        return worked
    by_pid = {program.pid: program for program in programs.values()}
    for (pid, engine), seconds in after.items():
        spent = seconds - before.get((pid, engine), 0.0)
        if spent <= 0:
            continue
        program = by_pid.get(pid)
        name = f"{names.name(program, programs) if program is not None else _ENDED} {engine}"
        worked.seconds[name] += spent
        worked.processes.setdefault(name, set()).add(pid)
    return worked
