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


def _sent(preview, colors, *, size=(6, 10)) -> list[str]:
    for moment, color in enumerate(colors):
        preview.take(sent_at_a_moment(moment, jpeg_of(color, size)))
    return _shown(preview.taken_this_step())


def test_a_later_part_plays_after_the_parts_already_made_without_the_frame_they_share():
    preview = MovingPreview()
    preview.begins(4, job="p1", part=0)
    _sent(preview, [RED, GREEN, BLUE])

    preview.begins(4, job="p1", part=1)

    assert _sent(preview, [BLUE, RED, GREEN]) == ["red", "green", "blue", "red", "green"]


def test_a_second_pass_over_a_part_replaces_what_its_first_pass_showed():
    preview = MovingPreview()
    preview.begins(4, job="p1", part=0)
    _sent(preview, [RED, RED, RED])

    preview.begins(4, job="p1", part=0)

    assert _sent(preview, [GREEN, BLUE]) == ["green", "blue"]


def test_another_job_never_plays_what_the_job_before_it_made():
    preview = MovingPreview()
    preview.begins(4, job="p1", part=0)
    _sent(preview, [RED, RED, RED])

    preview.begins(4, job="p2", part=1)

    assert _sent(preview, [GREEN, BLUE]) == ["green", "blue"]


def test_a_part_previewed_smaller_than_the_one_before_it_plays_at_that_ones_size():
    preview = MovingPreview()
    preview.begins(4, job="p1", part=0)
    _sent(preview, [RED, GREEN], size=(12, 20))

    preview.begins(4, job="p1", part=1)
    preview.take(sent_at_a_moment(1, jpeg_of(BLUE, (6, 10))))
    frame = preview.taken_this_step()

    assert Image.open(io.BytesIO(frame)).size == (12, 20)
    assert _shown(frame) == ["red", "green", "blue"]


def test_an_ordinary_preview_is_none_of_a_videos_moments():
    ordinary = sent_at_a_moment(0, b"")[:8] + jpeg_of(RED)

    assert MovingPreview().take(ordinary) is False


def test_a_moving_frame_is_told_from_a_still_one():
    assert moves(moving_frame([RED, BLUE]))
    assert not moves(jpeg_of(RED))
