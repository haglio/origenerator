from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from app_support.process_activity import Program
from app_support.process_identity import STAMP_FIELD, read_version_field
from app_support.processes import exe_of as _exe_of

NAMED_IN_A_LINE = 8
_PYTHONS = frozenset({"python.exe", "pythonw.exe"})
_VENV_FOLDERS = frozenset({".venv", "venv"})
_PRIORITIES = {4: "idle", 6: "below normal", 10: "above normal", 13: "high", 24: "realtime"}


def _venv_owner(exe: str) -> str | None:
    folders = [part.lower() for part in PureWindowsPath(exe).parts]
    for at, folder in enumerate(folders[1:], start=1):
        if folder in _VENV_FOLDERS:
            return PureWindowsPath(exe).parts[at - 1]
    return None


class ProgramNames:
    def __init__(self, *, exe_of: Callable[[int], str] = _exe_of,
                 read_field: Callable[[Path, str], str | None] = read_version_field) -> None:
        self._exe_of = exe_of
        self._read_field = read_field
        self._named: dict[tuple[int, int], str] = {}

    def name(self, program: Program, programs: dict[tuple[int, int], Program]) -> str:
        key = program.pid, program.started
        if key not in self._named:
            self._named[key] = self._worked_out(program, programs)
        return self._named[key]

    def _worked_out(self, program: Program, programs: dict[tuple[int, int], Program]) -> str:
        name = self._which_program(program, programs)
        priority = _PRIORITIES.get(program.priority)
        return f"{name}, {priority}" if priority else name

    def _which_program(self, program: Program, programs: dict[tuple[int, int], Program]) -> str:
        if program.image.lower() not in _PYTHONS:
            return PureWindowsPath(program.image).stem
        parent = _parent_of(program, programs)
        if parent is not None and self._app_support_named(parent):
            return PureWindowsPath(parent.image).stem
        interpreter = parent if parent is not None and parent.image.lower() in _PYTHONS else program
        try:
            owner = _venv_owner(self._exe_of(interpreter.pid))
        except OSError:
            owner = None
        return f"python of {owner}" if owner else "python"

    def _app_support_named(self, launcher: Program) -> bool:
        if launcher.image.lower() in _PYTHONS:
            return False
        try:
            return self._read_field(Path(self._exe_of(launcher.pid)), STAMP_FIELD) is not None
        except OSError:
            return False


def _parent_of(program: Program, programs: dict[tuple[int, int], Program]) -> Program | None:
    return next((each for each in programs.values()
                 if each.pid == program.parent and each.started <= program.started), None)


@dataclass
class Held:
    seconds: Counter = field(default_factory=Counter)
    processes: dict[str, set] = field(default_factory=dict)

    def __add__(self, other: Held) -> Held:
        processes = {name: set(keys) for name, keys in self.processes.items()}
        for name, keys in other.processes.items():
            processes.setdefault(name, set()).update(keys)
        return Held(self.seconds + other.seconds, processes)

    def said(self, most: int = NAMED_IN_A_LINE) -> str:
        longest_first = self.seconds.most_common()
        said = [self._one(name, seconds) for name, seconds in longest_first[:most]]
        rest = longest_first[most:]
        if rest:
            how_many = sum(len(self.processes[name]) for name, _ in rest)
            said.append(f"and {how_many} more processes "
                        f"{sum(seconds for _, seconds in rest):.2f} s")
        return ", ".join(said)

    def _one(self, name: str, seconds: float) -> str:
        how_many = len(self.processes[name])
        return f"{name} ({how_many} processes) {seconds:.2f} s" if how_many > 1 else (
            f"{name} {seconds:.2f} s")


def held_between(before: dict[tuple[int, int], Program], after: dict[tuple[int, int], Program],
                 names: ProgramNames) -> Held:
    held = Held()
    for key, program in after.items():
        earlier = before.get(key)
        seconds = program.seconds - (earlier.seconds if earlier is not None else 0.0)
        if seconds <= 0:
            continue
        name = names.name(program, after)
        held.seconds[name] += seconds
        held.processes.setdefault(name, set()).add(key)
    return held
