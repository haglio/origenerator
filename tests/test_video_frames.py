from __future__ import annotations

from origenerator.video_frames import VideoFrames
from tests.media_files import write_mp4_of_shades


def _shade(image) -> int:
    return image.convert("L").getpixel((8, 8))


def test_any_frame_of_a_video_is_read_by_its_number(tmp_path):
    video = write_mp4_of_shades(tmp_path / "video one.mp4", [20, 60, 100, 140, 180, 220])

    with VideoFrames(video) as frames:
        assert frames.count == 6
        assert abs(_shade(frames.frame_at(4)) - 180) < 12
        assert abs(_shade(frames.frame_at(1)) - 60) < 12


def test_a_frame_past_the_end_is_none(tmp_path):
    video = write_mp4_of_shades(tmp_path / "video one.mp4", [20, 60])

    with VideoFrames(video) as frames:
        assert frames.frame_at(9) is None


def test_a_file_that_is_no_video_has_no_frames(tmp_path):
    not_a_video = tmp_path / "video one.mp4"
    not_a_video.write_bytes(b"not really a video")

    with VideoFrames(not_a_video) as frames:
        assert frames.count == 0
        assert frames.frame_at(0) is None
