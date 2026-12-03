from __future__ import annotations

from app_support.testing import StandInWindows

from origenerator.gui.windows_together import WindowsTogether

CORE, SLIDESHOW, STRANGER = 1, 2, 99


_MADE: list[_Watch] = []


class _Watch:

    def __init__(self, on_foreground) -> None:
        self.on_foreground = on_foreground
        self.running = False
        _MADE.append(self)

    def start(self) -> None:
        self.running = True

    def stop(self) -> None:
        self.running = False


def _together(windows: StandInWindows, slideshow=(SLIDESHOW,)) -> WindowsTogether:
    return WindowsTogether(lambda: CORE, lambda: list(slideshow), windows=windows, watch=_Watch)


def test_starting_keeps_the_slideshow_out_of_alt_tab_and_core_in(qapp):
    windows = StandInWindows(out_of_alt_tab={CORE})
    _together(windows).start()
    assert windows.out_of_alt_tab == {SLIDESHOW}


def test_picking_core_brings_the_slideshow_with_it(qapp):
    windows = StandInWindows(minimized={SLIDESHOW})
    together = _together(windows)
    together.start()
    together._bring_forward(CORE)
    assert windows.done[-2:] == [("restore", SLIDESHOW), ("under", SLIDESHOW, CORE)]


def test_the_log_says_what_became_of_the_slideshow_when_core_is_picked(qapp, caplog):
    windows = StandInWindows(minimized={SLIDESHOW})
    with caplog.at_level("INFO", logger="origenerator.gui.windows_together"):
        _together(windows)._bring_forward(CORE)
    assert "You picked Origenerator Core; the slideshow was brought back and brought forward" in (
        caplog.text)


def test_the_log_says_which_window_came_to_the_front_when_it_is_not_this_apps(qapp, caplog):
    with caplog.at_level("INFO", logger="origenerator.gui.windows_together"):
        _together(StandInWindows(), slideshow=())._bring_forward(STRANGER)
    assert (f"Another program's window came to the front: window {STRANGER}; Origenerator Core "
            f"is window {CORE}, and no slideshow window is counted") in caplog.text


def test_picking_another_program_moves_nothing(qapp):
    windows = StandInWindows()
    together = _together(windows)
    together._bring_forward(STRANGER)
    assert windows.done == []


def test_a_foreground_seen_by_the_watch_brings_the_windows_forward(qapp):
    windows = StandInWindows()
    together = _together(windows)
    together.start()
    _MADE[-1].on_foreground(CORE)
    assert ("under", SLIDESHOW, CORE) in windows.done


def test_stopping_lets_the_slideshow_back_into_alt_tab_and_stops_watching(qapp):
    windows = StandInWindows()
    together = _together(windows)
    together.start()
    watch = _MADE[-1]
    together.stop()
    together.stop()
    assert windows.out_of_alt_tab == set()
    assert not watch.running


def test_starting_twice_watches_once(qapp):
    together = _together(StandInWindows())
    before = len(_MADE)
    together.start()
    together.start()
    assert len(_MADE) == before + 1


def test_with_no_slideshow_up_core_stands_alone(qapp):
    windows = StandInWindows()
    together = _together(windows, slideshow=())
    together.start()
    together._bring_forward(CORE)
    assert windows.done == []


def test_core_coming_to_the_front_over_another_program_brings_the_slideshow_with_it(qapp):
    windows = StandInWindows(stacked=[CORE, STRANGER, SLIDESHOW])
    together = _together(windows)
    together.start()
    together.core_came_to_the_front()
    assert ("under", SLIDESHOW, CORE) in windows.done


def test_core_coming_to_the_front_with_nothing_among_its_windows_moves_nothing(qapp):
    windows = StandInWindows(stacked=[STRANGER, CORE, SLIDESHOW])
    together = _together(windows)
    together.start()
    together.core_came_to_the_front()
    assert windows.stacking() == []


def test_core_coming_to_the_front_inside_fun_time_moves_nothing(qapp):
    windows = StandInWindows(stacked=[CORE, STRANGER, SLIDESHOW])
    _together(windows).core_came_to_the_front()
    assert windows.stacking() == []
