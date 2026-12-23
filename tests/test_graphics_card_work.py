from __future__ import annotations

from app_support.process_activity import Program

from origenerator.graphics_card_work import EngineRunningTimes, graphics_card_work_between
from origenerator.who_held_the_processors import ProgramNames

_BROWSER = Program(pid=0xB0, parent=1, started=1, image="chrome.exe", priority=8, seconds=0.0)


def _named(worked) -> dict[str, float]:
    return {name: round(seconds, 2) for name, seconds in worked.seconds.items()}


def test_each_engine_a_program_ran_on_the_card_is_named_with_the_seconds_it_worked():
    worked = graphics_card_work_between({(0xB0, "3D"): 1.0, (0xB0, "Copy"): 2.0},
                                        {(0xB0, "3D"): 1.25, (0xB0, "Copy"): 2.0},
                                        {(0xB0, 1): _BROWSER}, ProgramNames())

    assert _named(worked) == {"chrome 3D": 0.25}


def test_work_by_a_program_gone_by_the_stalls_end_is_put_down_to_an_ended_program():
    worked = graphics_card_work_between({(0xD0, "VideoDecode"): 0.0},
                                        {(0xD0, "VideoDecode"): 0.5},
                                        {(0xB0, 1): _BROWSER}, ProgramNames())

    assert _named(worked) == {"an ended program VideoDecode": 0.5}


def test_a_reading_missing_at_either_end_tells_nothing_of_the_cards_work():
    assert _named(graphics_card_work_between({}, {(0xB0, "3D"): 9.0}, {(0xB0, 1): _BROWSER},
                                             ProgramNames())) == {}
    assert _named(graphics_card_work_between({(0xB0, "3D"): 9.0}, {}, {(0xB0, 1): _BROWSER},
                                             ProgramNames())) == {}


def test_windows_counts_each_programs_engine_time_on_the_card_forward():
    reading = EngineRunningTimes()

    first, second = reading(), reading()

    assert all(isinstance(pid, int) and engine for pid, engine in second)
    assert all(second[key] >= seconds for key, seconds in first.items() if key in second)
