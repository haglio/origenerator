from __future__ import annotations

from shared_ui.testing import appending_to

from origenerator.gui.slideshow_clip_seconds import (
    DEFAULT_S,
    MAX_S,
    MIN_S,
    STEP_S,
    SlideshowClipSeconds,
)


def test_clip_seconds_start_at_the_default_unless_handed_a_number_of_seconds():
    assert SlideshowClipSeconds().seconds == DEFAULT_S
    assert SlideshowClipSeconds(seconds=9).seconds == 9


def test_clip_seconds_cannot_be_set_past_either_end():
    clip_seconds = SlideshowClipSeconds()
    clip_seconds.set_seconds(MAX_S + 100)
    assert clip_seconds.seconds == MAX_S
    clip_seconds.set_seconds(MIN_S - 100)
    assert clip_seconds.seconds == MIN_S


def test_clip_seconds_handed_too_many_seconds_at_the_start_is_held_to_the_longest():
    assert SlideshowClipSeconds(seconds=MAX_S + 5).seconds == MAX_S


def test_stepping_walks_the_clip_seconds_by_the_given_amount_and_stops_at_the_ends():
    clip_seconds = SlideshowClipSeconds(seconds=MAX_S - STEP_S)
    clip_seconds.step(STEP_S)
    clip_seconds.step(STEP_S)
    assert clip_seconds.seconds == MAX_S


def test_a_change_is_announced_with_the_new_seconds_and_a_repeat_is_not():
    clip_seconds = SlideshowClipSeconds(seconds=5)
    heard = []
    clip_seconds.changed.connect(appending_to(heard))

    clip_seconds.set_seconds(7)
    clip_seconds.set_seconds(7)

    assert heard == [7]
