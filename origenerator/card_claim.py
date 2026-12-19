from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from pathlib import Path

CLAIM = Path.home() / ".haglio" / "graphics_card_claim.json"
_STILL_ACTIVE = 259
_QUERY_LIMITED_INFORMATION = 0x1000


def alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == _STILL_ACTIVE
    finally:
        kernel.CloseHandle(handle)


def _read(path: Path) -> dict | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        read = json.loads(text)
    except ValueError:
        return {}
    return read if isinstance(read, dict) else {}


def take(holder: str, pid: int, path: Path | None = None) -> bool:
    path = path or CLAIM
    path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            opened = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            existing = _read(path)
            if existing is None:
                continue
            if existing.get("pid") == pid and existing.get("holder") == holder:
                return True
            if alive(existing.get("pid")):
                return False
            path.unlink(missing_ok=True)
            continue
        with os.fdopen(opened, "w", encoding="utf-8") as claim:
            json.dump({"holder": holder, "pid": pid, "since": time.time()}, claim)
        return True


def holder_other_than(pid: int, path: Path | None = None, *, holder: str | None = None) -> str | None:
    existing = _read(path or CLAIM)
    if existing is None or _held_by(existing, pid, holder) or not alive(existing.get("pid")):
        return None
    return str(existing.get("holder") or "another program")


def held_by_another(pid: int, path: Path | None = None, *, holder: str | None = None) -> bool:
    return holder_other_than(pid, path, holder=holder) is not None


def release(pid: int, path: Path | None = None, *, holder: str | None = None) -> None:
    path = path or CLAIM
    existing = _read(path)
    if existing is not None and _held_by(existing, pid, holder):
        path.unlink(missing_ok=True)


def _held_by(existing: dict, pid: int, holder: str | None) -> bool:
    return existing.get("pid") == pid and holder in (None, existing.get("holder"))


def main(argv: list[str]) -> int:
    verb, *words = argv
    if verb == "take":
        holder, pid, *path = words
        return 0 if take(holder, int(pid), *map(Path, path)) else 1
    pid, *path = words
    if verb == "held-by-another":
        return 0 if held_by_another(int(pid), *map(Path, path)) else 1
    release(int(pid), *map(Path, path))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
