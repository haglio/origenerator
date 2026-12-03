from __future__ import annotations

import os
import time

from app_support.process_identity import STAMP_FIELD

from origenerator.who_held_the_processors import Program, ProgramNames, held_between, read_programs


def _spin_for(seconds: float) -> None:
    until = time.process_time() + seconds
    while time.process_time() < until:
        pass


def test_a_reading_finds_this_program_its_parent_and_the_processor_time_it_has_had():
    before = read_programs()
    _spin_for(0.2)
    after = read_programs()

    [mine_before] = [each for each in before.values() if each.pid == os.getpid()]
    [mine_after] = [each for each in after.values() if each.pid == os.getpid()]
    assert mine_after.parent == os.getppid()
    assert mine_after.image.lower().startswith("python")
    assert mine_after.seconds - mine_before.seconds >= 0.15


_STARTED = 1_000


def _program(pid, image, *, parent=1, seconds=0.0, priority=8, started=_STARTED):
    return Program(pid=pid, parent=parent, started=started, image=image, priority=priority,
                   seconds=seconds)


def _table(*programs):
    return {(each.pid, each.started): each for each in programs}


def _no_exe(pid):
    raise OSError("access is denied")


def _stamped(*exes):
    def read_field(exe, field):
        return "made-up source" if field == STAMP_FIELD and str(exe) in exes else None
    return read_field


def test_python_under_a_launcher_app_support_named_is_named_for_the_launcher():
    exes = {20: r"C:\made-up\fun_time\.venv\Scripts\FunTime-MainFunestra.exe"}
    launcher = _program(20, "FunTime-MainFunestra.exe", priority=10)
    child = _program(21, "python.exe", parent=20, priority=10, started=_STARTED + 1)

    names = ProgramNames(exe_of=exes.__getitem__, read_field=_stamped(exes[20]))
    assert names.name(child, _table(launcher, child)) == "FunTime-MainFunestra, above normal"


def test_python_under_a_program_app_support_did_not_name_is_named_for_its_interpreter():
    exes = {22: r"C:\made-up\tools\made-up-converter.exe",
            23: r"C:\made-up\evolver\.venv\Scripts\python.exe"}
    tool = _program(22, "made-up-converter.exe")
    child = _program(23, "python.exe", parent=22, started=_STARTED + 1)

    names = ProgramNames(exe_of=exes.__getitem__, read_field=_stamped())
    assert names.name(child, _table(tool, child)) == "python of evolver"


def test_python_under_a_venvs_launcher_is_named_for_the_folder_holding_the_venv():
    exes = {30: r"C:\made-up\checkouts\fun_time\.venv\Scripts\python.exe"}
    launcher = _program(30, "python.exe", priority=6)
    child = _program(31, "python.exe", parent=30, priority=6, started=_STARTED + 1)

    assert ProgramNames(exe_of=exes.__getitem__).name(child, _table(launcher, child)) == (
        "python of fun_time, below normal")


def test_python_whose_interpreter_cannot_be_read_is_only_python():
    alone = _program(40, "pythonw.exe")

    assert ProgramNames(exe_of=_no_exe).name(alone, _table(alone)) == "python"


def test_a_parent_started_after_its_child_is_another_program_that_took_the_number():
    child = _program(51, "python.exe", parent=50)
    took_the_number = _program(50, "FunTime-Dashboard.exe", started=_STARTED + 5)

    assert ProgramNames(exe_of=_no_exe).name(child, _table(took_the_number, child)) == "python"


def test_any_other_program_is_named_by_its_image():
    assert ProgramNames(exe_of=_no_exe).name(_program(60, "chrome.exe"), {}) == "chrome"


def test_each_program_is_named_once_for_as_long_as_it_runs():
    asked = []

    def exe_of(pid):
        asked.append(pid)
        return r"C:\made-up\evolver\.venv\Scripts\python.exe"

    names = ProgramNames(exe_of=exe_of)
    alone = _program(70, "python.exe")
    for _ in range(3):
        names.name(alone, _table(alone))

    assert asked == [70]


def test_the_seconds_between_two_readings_are_summed_for_each_name_longest_first():
    before = _table(_program(80, "chrome.exe", seconds=1.0),
                    _program(81, "chrome.exe", seconds=2.0),
                    _program(82, "MsMpEng.exe", seconds=5.0),
                    _program(83, "gone.exe", seconds=9.0))
    after = _table(_program(80, "chrome.exe", seconds=1.5),
                   _program(81, "chrome.exe", seconds=2.25),
                   _program(82, "MsMpEng.exe", seconds=6.5),
                   _program(84, "new.exe", seconds=0.5, started=_STARTED + 9))

    held = held_between(before, after, ProgramNames(exe_of=_no_exe))

    assert held.said() == "MsMpEng 1.50 s, chrome (2 processes) 0.75 s, new 0.50 s"


def test_only_so_many_names_are_said_and_the_rest_are_summed():
    before = _table(*(_program(pid, f"made-up-{pid}.exe") for pid in range(100, 112)))
    after = _table(*(_program(pid, f"made-up-{pid}.exe", seconds=pid / 100)
                     for pid in range(100, 112)))

    said = held_between(before, after, ProgramNames(exe_of=_no_exe)).said(most=2)

    assert said == "made-up-111 1.11 s, made-up-110 1.10 s, and 10 more processes 10.45 s"


def test_held_seconds_add_up_across_stalls():
    names = ProgramNames(exe_of=_no_exe)
    one = held_between(_table(_program(90, "chrome.exe")),
                       _table(_program(90, "chrome.exe", seconds=0.25)), names)
    two = held_between(_table(_program(91, "chrome.exe")),
                       _table(_program(91, "chrome.exe", seconds=0.5)), names)

    assert (one + two).said() == "chrome (2 processes) 0.75 s"
