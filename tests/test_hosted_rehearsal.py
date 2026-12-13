from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Signal

from origenerator import fun_time_mode as contract
from origenerator import hosted_rehearsal
from origenerator.gui.off_the_machine import DeafHearing
from origenerator.voice.hearing import Hearing
from tests.children import run_python

A_REHEARSAL_S = hosted_rehearsal.REHEARSAL_BUDGET_S + 60


def a_hosted_launch_in(folder: Path) -> list[str]:
    def rect(prefix: str, x: int) -> list[str]:
        return [word for field, value in zip(contract.RECT_FIELDS, (x, 0, 1440, 1720), strict=True)
                for word in (f"--{prefix}{field}", str(value))]

    return [
        contract.MODE_FLAG,
        *rect(contract.MAIN_RECT_PREFIX, 0),
        *(word for orientation, prefix in contract.REGION_RECT_PREFIXES.items()
          for word in rect(prefix, 2560 if orientation == "portrait" else 4000)),
        contract.TASKBAR_IDENTITY_FLAG, "Invented.Session.Identity",
        *(word for name in contract.SESSION_FILES
          for word in (f"--{name}", str(folder / f"{name}.txt"))),
        *(word for orientation in contract.ORIENTATIONS
          for flag in (*contract.funestra_flags(orientation), *contract.message_flags(orientation))
          for word in (flag, str(folder / f"{flag.removeprefix('--')}.txt"))),
    ]


def test_a_rehearsed_hosted_start_hands_both_satellites_a_slideshow(tmp_path):
    ran = run_python(["-m", "origenerator", *a_hosted_launch_in(tmp_path),
                      contract.REHEARSE_FLAG], timeout=A_REHEARSAL_S)

    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert hosted_rehearsal.BOTH_HANDED in ran.stdout


def test_a_rehearsal_that_meets_an_error_filling_a_satellite_fails_with_its_last_line(
        tmp_path, capfd):
    breaking = [sys.executable, "-m", "tests.rehearsal_that_breaks_filling"]

    failed = hosted_rehearsal.rehearse(a_hosted_launch_in(tmp_path), child=breaking)

    said = capfd.readouterr().err
    assert failed != 0
    assert any(f"TypeError: an invented fault filling the {orientation} Satellite" in said
               for orientation in contract.ORIENTATIONS), said


def test_the_deaf_microphone_of_a_rehearsal_has_every_signal_the_real_one_has():
    def signals_of(kind) -> set[str]:
        return {name for name, value in vars(kind).items() if isinstance(value, Signal)}

    assert signals_of(DeafHearing) == signals_of(Hearing)
