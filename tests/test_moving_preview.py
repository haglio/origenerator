from __future__ import annotations

import io

from PIL import Image

from origenerator.moving_preview import MovingPreview, moves
from tests.moving_previews import jpeg_of, moving_frame, sent_at_a_moment

RED, GREEN, BLUE = (220, 20, 20), (20, 200, 20), (20, 20, 220)


def _shown(frame: bytes) -> list[str]:
    opened = Image.open(io.BytesIO(frame))
    names = []
    for at in range(opened.n_frames):
        opened.seek(at)
        red, green, blue = opened.convert("RGB").getpixel((3, 5))
        names.append(max((red, "red"), (green, "green"), (blue, "blue"))[1])
    return names


def test_the_moments_of_a_video_play_in_order_at_the_speed_it_will_play():
    frame = moving_frame([RED, GREEN, BLUE], moments_a_second=4)

    opened = Image.open(io.BytesIO(frame))
    opened.load()
    assert _shown(frame) == ["red", "green", "blue"]
    assert (opened.info["duration"], opened.info["loop"]) == (250, 0)


def test_a_step_that_sends_only_some_moments_keeps_the_rest_from_the_step_before():
    preview = MovingPreview()
    preview.begins(4)
    for moment, color in enumerate([RED, RED, RED]):
        preview.take(sent_at_a_moment(moment, jpeg_of(color)))
    preview.taken_this_step()

    preview.take(sent_at_a_moment(1, jpeg_of(BLUE)))

    assert _shown(preview.taken_this_step()) == ["red", "blue", "red"]


def test_a_step_that_sent_nothing_has_nothing_new_to_show():
    preview = MovingPreview()
    preview.begins(4)
    preview.take(sent_at_a_moment(0, jpeg_of(RED)))
    preview.taken_this_step()

    assert preview.taken_this_step() is None


def test_the_next_part_of_a_video_starts_afresh():
    preview = MovingPreview()
    preview.begins(4)
    for moment in range(3):
        preview.take(sent_at_a_moment(moment, jpeg_of(RED)))
    preview.taken_this_step()

    preview.begins(4)
    for moment, color in enumerate([GREEN, BLUE]):
        preview.take(sent_at_a_moment(moment, jpeg_of(color)))

    assert _shown(preview.taken_this_step()) == ["green", "blue"]


def test_an_ordinary_preview_is_none_of_a_videos_moments():
    ordinary = sent_at_a_moment(0, b"")[:8] + jpeg_of(RED)

    assert MovingPreview().take(ordinary) is False


def test_a_moving_frame_is_told_from_a_still_one():
    assert moves(moving_frame([RED, BLUE]))
    assert not moves(jpeg_of(RED))
