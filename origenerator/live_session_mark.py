from __future__ import annotations

import ctypes
import os
import time
from collections.abc import Callable

LIVE_SESSION = "Local\\Haglio.LiveSession"
_SYNCHRONIZE = 0x00100000
BEGAN_BELLS = tuple(r"Local\Haglio_haglio_livesession_began" + ("" if listener == 0 else f"_{listener}")
                    for listener in range(4))
_ERROR_ALREADY_EXISTS = 183
_WAIT_OBJECT_0 = 0
_INFINITE = 0xFFFFFFFF


def is_live() -> bool:
    if os.name != "nt" or not hasattr(ctypes, "WinDLL"):
        return False
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    kernel32.OpenMutexW.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_wchar_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenMutexW(_SYNCHRONIZE, False, LIVE_SESSION)
    if not handle:
        return False
    kernel32.CloseHandle(handle)
    return True


class SessionNews:
    def __init__(self, sleep: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep
        self._bell = None
        if os.name != "nt" or not hasattr(ctypes, "WinDLL"):
            return
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.CreateEventW.restype = ctypes.c_void_p
        self._kernel32.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
        self._kernel32.WaitForSingleObject.restype = ctypes.c_ulong
        self._kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self._kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._bell = next(filter(None, map(self._taken, BEGAN_BELLS)), None)

    def _taken(self, name: str) -> int | None:
        ctypes.set_last_error(0)
        handle = self._kernel32.CreateEventW(None, False, False, name)
        if handle and ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            self._kernel32.CloseHandle(handle)
            return None
        return handle

    def began_within(self, seconds: float | None) -> bool:
        if self._bell is None:
            self._sleep(seconds)
            return is_live()
        wait = _INFINITE if seconds is None else int(seconds * 1000)
        return self._kernel32.WaitForSingleObject(self._bell, wait) == _WAIT_OBJECT_0 and is_live()

    def close(self) -> None:
        if self._bell is not None:
            self._kernel32.CloseHandle(self._bell)
            self._bell = None
