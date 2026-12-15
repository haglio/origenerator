from __future__ import annotations

import threading
from collections import Counter

from origenerator.where_the_time_went import (
    PACKAGE_DIR,
    LooksAtAThread,
    ProcessorTime,
    Seconds,
    StoodAt,
    ThreadClock,
    every_threads_stack,
    functions_stood_in,
    innermost_stood_at,
    read_seconds,
    said_in_one_line,
    spent_between,
)

_WATCHED = 0x1D34
_ANOTHER = 0x2294


def _stack(innermost_first: list[tuple]) -> tuple[StoodAt, ...]:
    return tuple(StoodAt(file, function, line[0] if line else 1)
                 for file, function, *line in innermost_first)


_BUILDING_THE_GALLERY = [
    (PACKAGE_DIR + "\\gui\\gallery_view.py", "_build_ui"),
    (PACKAGE_DIR + "\\gui\\core.py", "__init__"),
    ("C:\\made-up\\site-packages\\qt.py", "exec"),
]


def _every_threads_stacks() -> dict:
    return {_ANOTHER: _stack([(PACKAGE_DIR + "\\comfyui_client.py", "run")]),
            _WATCHED: _stack(_BUILDING_THE_GALLERY)}


def test_a_look_names_every_function_of_the_app_the_thread_stands_in_innermost_first():
    assert functions_stood_in(_stack(_BUILDING_THE_GALLERY)) == [
        "gallery_view._build_ui", "core.__init__"]


def test_a_look_says_at_which_line_of_the_apps_own_code_the_thread_stood_innermost():
    reading_an_image = [(r"C:\made-up\site-packages\imaging.py", "open", 40),
                        (PACKAGE_DIR + r"\gui\generate_tab.py", "_display_result", 812),
                        (PACKAGE_DIR + r"\gui\core.py", "__init__", 90)]

    assert innermost_stood_at(_stack(reading_an_image)) == "generate_tab._display_result line 812"


def test_a_thread_that_has_ended_stands_in_nothing():
    assert functions_stood_in(_every_threads_stacks().get(0x7777, ())) == []


def test_a_function_calling_itself_counts_once_a_look():
    walking = [(PACKAGE_DIR + "\\gallery\\tree.py", "walk")] * 2

    assert functions_stood_in(_stack(walking)) == ["tree.walk"]


def test_a_real_look_at_its_own_thread_finds_itself_looking():
    said = []

    def look_at_itself():
        looks = LooksAtAThread(threading.get_ident())
        looks.look()
        said.append(looks.said_in_one_line())

    looking = threading.Thread(target=look_at_itself)
    looking.start()
    looking.join()
    [line] = said

    assert line.startswith("1 looks at the thread, and how many found it inside each function: ")
    assert "where_the_time_went.look 1" in line


def test_a_real_look_at_another_thread_finds_where_it_waits():
    standing, move_on = threading.Event(), threading.Lock()
    move_on.acquire()

    def wait_here():
        standing.set()
        move_on.acquire()

    waiting = threading.Thread(target=wait_here, name="a made-up worker")
    waiting.start()
    standing.wait()
    stacks = every_threads_stack()
    move_on.release()
    waiting.join()

    assert stacks[waiting.ident][0].function == "wait_here"


def test_what_a_look_read_keeps_nothing_of_the_thread_alive_once_the_thread_moves_on():
    standing, move_on = threading.Event(), threading.Lock()
    move_on.acquire()
    freed_on = []

    class APainter:
        def __del__(self):
            freed_on.append(threading.get_ident())

    def paint():
        painter = APainter()
        standing.set()
        move_on.acquire()
        return painter

    painting = threading.Thread(target=paint)
    painting.start()
    standing.wait()
    read = every_threads_stack()
    move_on.release()
    painting.join()

    assert freed_on == [painting.ident]
    del read


def test_the_line_names_the_functions_found_most_often_first():
    line = said_in_one_line(4, Counter({"tree.walk": 1, "gallery_view._build_ui": 3,
                                        "core.__init__": 4}), most=2)

    assert line == ("4 looks at the thread, and how many found it inside each function: "
                    "core.__init__ 4, gallery_view._build_ui 3")


def test_functions_found_as_often_are_named_in_the_order_they_were_first_found():
    line = said_in_one_line(2, Counter({"gallery_view._build_ui": 2, "core.__init__": 2}))

    assert line.endswith(": gallery_view._build_ui 2, core.__init__ 2")


def test_each_look_reads_the_thread_it_was_given():
    looks = LooksAtAThread(_WATCHED, stacks=_every_threads_stacks)

    looks.look()
    looks.look()

    assert looks.said_in_one_line() == (
        "2 looks at the thread, and how many found it inside each function: "
        "gallery_view._build_ui 2, core.__init__ 2; and at which line of its own code it "
        "stood innermost: gallery_view._build_ui line 1 2")


def test_it_goes_on_looking_until_the_work_it_watches_is_over():
    looked_twice = threading.Event()
    seen = []

    def stacks():
        seen.append(1)
        if len(seen) == 2:
            looked_twice.set()
        return {}

    with LooksAtAThread(_WATCHED, stacks=stacks, every_s=0.001) as looks:
        assert looked_twice.wait()

    assert looks.said_in_one_line().startswith(f"{len(seen)} looks at the thread")


def test_the_seconds_spent_say_how_long_the_program_had_a_processor_and_how_busy_the_computer_was():
    before = Seconds(wall=100.0, this_program=2.0, computer_busy=1000.0, computer_all=4000.0)
    after = Seconds(wall=108.0, this_program=3.5, computer_busy=1120.0, computer_all=4128.0)

    assert spent_between(before, after) == (
        "8.0 s passed, this program had a processor for 1.5 s of them, "
        "and the computer's processors were 94% busy")


def test_no_time_on_the_computers_clocks_reads_as_no_share_rather_than_dividing_by_nothing():
    at_once = Seconds(wall=1.0, this_program=1.0, computer_busy=5.0, computer_all=9.0)

    assert spent_between(at_once, at_once).endswith("were 0% busy")


def test_the_computers_clocks_never_run_backwards_and_busy_is_part_of_all():
    first, second = read_seconds(), read_seconds()

    assert second.wall >= first.wall
    assert second.computer_all >= first.computer_all
    assert 0 <= second.computer_busy <= second.computer_all


def test_what_a_stretch_cost_says_how_long_each_had_a_processor_and_how_busy_the_computer_was():
    before = ProcessorTime(window_thread=1.0, program=3.0, computer_busy=100.0, computer_all=400.0)
    after = ProcessorTime(window_thread=1.25, program=4.0, computer_busy=130.0, computer_all=440.0)

    assert (after - before).said() == (
        "the window's thread had a processor for 0.25 s, the program's other threads for "
        "0.75 s, and the computer's processors were 75% busy")


def test_what_several_stretches_cost_adds_up():
    one = ProcessorTime(window_thread=0.1, program=0.3, computer_busy=1.0, computer_all=4.0)

    assert one + one == ProcessorTime(window_thread=0.2, program=0.6, computer_busy=2.0,
                                      computer_all=8.0)


def test_a_stretch_with_no_time_on_the_computers_clocks_reads_as_no_share():
    assert ProcessorTime().said().endswith("were 0% busy")


def test_a_thread_that_works_moves_its_own_clock_and_the_programs_with_it():
    read = ThreadClock(threading.get_native_id()).read
    before = read()
    spent = ProcessorTime()
    while spent.window_thread == 0 or spent.program == 0:
        spent = read() - before

    assert 0 <= spent.computer_busy <= spent.computer_all


def test_a_programs_clock_read_a_tick_behind_its_threads_gives_the_other_threads_no_time():
    behind = ProcessorTime(window_thread=0.0625, program=0.046875, computer_busy=1.0,
                           computer_all=2.0)

    assert "the program's other threads for 0.00 s" in behind.said()


def test_a_stretch_shares_its_seconds_among_the_functions_and_lines_each_look_found():
    looks = LooksAtAThread(_WATCHED, stacks=_every_threads_stacks)
    for _ in range(4):
        looks.look()

    inside, innermost = looks.seconds_inside(0.8)

    assert inside == Counter({"gallery_view._build_ui": 0.8, "core.__init__": 0.8})
    assert innermost == Counter({"gallery_view._build_ui line 1": 0.8})


def test_looks_that_did_not_find_the_thread_among_those_python_lists_are_counted():
    looks = LooksAtAThread(_WATCHED, stacks=dict)

    looks.look()
    looks.look()

    assert looks.said_in_one_line() == (
        "2 looks at the thread, and how many found it inside each function: ; and 2 of "
        "those looks did not find the thread, since Python lists only the newest 100 threads")
