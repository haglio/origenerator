from __future__ import annotations

import pytest

from origenerator.gui.funestra_playhead import FunestraPlayhead
from origenerator.gui.keeping_step import KeepingStep


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class _Player:
    def __init__(self, *, duration: int = 5_000, position: int = 0) -> None:
        self._duration, self._position = duration, position
        self.rate = 1.0
        self.sought: list[int] = []

    def duration(self) -> int:
        return self._duration

    def position(self) -> int:
        return self._position

    def setPosition(self, position: int) -> None:
        self.sought.append(position)
        self._position = position

    def playbackRate(self) -> float:
        return self.rate

    def setPlaybackRate(self, rate: float) -> None:
        self.rate = rate


def _playhead(position_ms: int, *, clock=None, paused: bool = False, speed: float = 1.0):
    clock = clock or _Clock()
    playhead = FunestraPlayhead(clock)
    playhead.heard({"position_ms": str(position_ms), "read_at": str(clock.now),
                    "paused": str(int(paused)), "speed": str(speed)})
    return playhead


def test_a_video_far_from_where_the_slideshow_has_it_goes_there():
    player = _Player(position=0)

    KeepingStep(player).keep(_playhead(1_700))

    assert (player.sought, player.rate) == ([1_700], 1.0)


def test_where_the_slideshow_has_it_is_counted_on_from_when_its_funestra_said():
    clock, player = _Clock(), _Player(position=0)
    playhead = _playhead(1_700, clock=clock)
    clock.now += 0.1

    KeepingStep(player).keep(playhead)

    assert player.sought == [1_800]


@pytest.mark.parametrize(("behind_by", "rate"), [(100, 1.1), (-100, 0.9), (0, 1.0)])
def test_a_video_a_little_out_of_step_is_played_faster_or_slower_until_it_is_in_step(behind_by, rate):
    player = _Player(position=2_000)

    KeepingStep(player).keep(_playhead(2_000 + behind_by))

    assert (player.sought, player.rate) == ([], pytest.approx(rate))


def test_a_video_the_slideshow_plays_faster_plays_as_fast():
    player = _Player(position=2_000)

    KeepingStep(player).keep(_playhead(2_000, speed=1.5))

    assert player.rate == pytest.approx(1.5)


def test_the_end_of_a_loop_is_a_moment_from_its_start():
    player = _Player(duration=5_000, position=4_950)

    KeepingStep(player).keep(_playhead(50))

    assert (player.sought, player.rate) == ([], pytest.approx(1.1))


def test_a_funestra_that_last_spoke_before_its_loop_came_round_is_followed_round():
    clock, player = _Clock(), _Player(duration=5_000, position=0)
    playhead = _playhead(4_900, clock=clock)
    clock.now += 0.5

    KeepingStep(player).keep(playhead)

    assert player.sought == [400]


def test_a_video_the_slideshow_has_paused_stands_on_the_same_moment_and_is_sent_there_once():
    player = _Player(position=1_950)
    step, playhead = KeepingStep(player), _playhead(2_000, paused=True)

    step.keep(playhead)
    player._position = 1_937
    step.keep(playhead)

    assert (player.sought, player.rate) == ([2_000], 1.0)


def test_a_video_the_slideshow_no_longer_plays_goes_back_to_its_own_speed():
    player = _Player(position=2_000)
    step = KeepingStep(player)
    step.keep(_playhead(2_100, speed=1.5))

    step.keep(None)

    assert player.rate == 1.0


def test_a_video_still_opening_is_left_alone():
    player = _Player(duration=0)

    KeepingStep(player).keep(_playhead(2_000))

    assert player.sought == []


def test_a_video_already_in_step_is_not_told_its_speed_again():
    player = _Player(position=2_000)
    step = KeepingStep(player)
    told = []
    player.setPlaybackRate = told.append

    step.keep(_playhead(2_002))

    assert told == []


def test_a_video_shown_by_seeking_is_sent_to_each_frame_the_playhead_moves_to_backward_too():
    clock, player = _Clock(), _Player(position=3_000)
    playhead = FunestraPlayhead(clock, shown_by_seeking=True)
    playhead.heard({"position_ms": "3000", "read_at": str(clock.now), "speed": "-1.0"})
    step = KeepingStep(player)

    step.keep(playhead)
    clock.now += 0.1
    step.keep(playhead)

    assert (player.sought, player.rate, playhead.paused) == ([2_900], 1.0, True)
