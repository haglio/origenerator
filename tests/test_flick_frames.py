from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from funestra.osr2_beat import FlickShowing

from origenerator.gui import flick_frames
from origenerator.gui.flick_frames import FlickFrames

_FLICK = "C:/flicks/flick one.mp4"


class _Genau:
    def __init__(self, frame: int = 0, flick: str = _FLICK) -> None:
        self.shows(frame, flick)

    def shows(self, frame: int, flick: str = _FLICK) -> None:
        self._showing = FlickShowing(flick, frame, 8, 4.0, False)

    def shows_nothing(self) -> None:
        self._showing = None

    def showing(self) -> FlickShowing | None:
        return self._showing


def _eight_frames(flick: Path) -> list:
    return [np.full((4, 6, 3), 10 * index, dtype=np.uint8) for index in range(8)]


@pytest.fixture
def later(monkeypatch):
    asked: list = []
    monkeypatch.setattr(flick_frames, "run_off_thread",
                        lambda work, done, *, owner: asked.append(lambda: done(work())))
    return asked


class _Built:
    def __init__(self, qapp, load=_eight_frames) -> None:
        self.drawn: list[int] = []
        self.at_ms: list[int] = []
        self.readied = 0
        self.frames = FlickFrames(
            lambda frame: self.drawn.append(frame.toImage().pixelColor(2, 2).red() // 10),
            moved=self.at_ms.append, ready=self._ready, parent=qapp, load=load)

    def _ready(self) -> None:
        self.readied += 1


def test_each_frame_genau_shows_is_the_frame_drawn(qapp):
    built, genau = _Built(qapp), _Genau(frame=2)
    built.frames.follow(genau)

    for frame in (3, 7, 5, 5):
        genau.shows(frame)
        built.frames.draw_what_genau_shows()

    assert (built.drawn, built.at_ms) == ([2, 3, 7, 5], [500, 750, 1_750, 1_250])


def test_a_flick_is_read_once_and_is_in_step_only_once_it_has_been(qapp, later):
    built, genau = _Built(qapp), _Genau()
    built.frames.follow(genau)
    built.frames.follow(genau)
    before = (built.frames.in_step, built.readied)

    (answer,) = later
    answer()

    assert (before, built.frames.in_step, built.readied) == ((False, 0), True, 1)


def test_a_flick_read_after_genau_went_on_to_another_is_not_drawn(qapp, later):
    built, genau = _Built(qapp), _Genau()
    built.frames.follow(genau)
    genau.shows(4, "C:/flicks/flick two.mp4")
    built.frames.follow(genau)

    later[0]()

    assert (built.frames.in_step, built.drawn) == (False, [])


@pytest.mark.parametrize("gone", ["nothing shown", "another item"])
def test_once_genau_shows_the_flick_no_more_its_frames_are_let_go_of(qapp, gone):
    built, genau = _Built(qapp), _Genau()
    built.frames.follow(genau)

    if gone == "nothing shown":
        genau.shows_nothing()
    built.frames.follow(genau if gone == "nothing shown" else None)

    assert built.frames.in_step is False


def test_between_two_looks_a_flick_genau_left_keeps_the_frame_it_had(qapp):
    built, genau = _Built(qapp), _Genau(frame=2)
    built.frames.follow(genau)

    genau.shows_nothing()
    built.frames.draw_what_genau_shows()
    genau.shows(6, "C:/flicks/flick two.mp4")
    built.frames.draw_what_genau_shows()

    assert built.drawn == [2]


def test_a_flick_that_cannot_be_read_is_never_in_step(qapp):
    built = _Built(qapp, load=lambda _flick: None)

    built.frames.follow(_Genau())

    assert (built.frames.in_step, built.readied) == (False, 0)


def test_a_drag_draws_the_moment_under_the_pointer_until_it_is_let_go(qapp):
    built, genau = _Built(qapp), _Genau(frame=1)
    built.frames.follow(genau)

    built.frames.scrub_to_ms(1_500)
    built.frames.draw_what_genau_shows()
    while_held = list(built.drawn)
    genau.shows(7)
    built.frames.let_go()
    built.frames.draw_what_genau_shows()

    assert (while_held, built.drawn) == ([1, 6], [1, 6, 7])


def test_a_drag_to_the_end_draws_the_last_frame(qapp):
    built = _Built(qapp)
    built.frames.follow(_Genau())

    built.frames.scrub_to_ms(2_000)

    assert built.drawn[-1] == 7
