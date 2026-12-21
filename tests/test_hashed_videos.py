from __future__ import annotations

from pathlib import Path

import numpy as np
from app_support.file_stamp import stamp_of

from origenerator.frame_hashes import SAMPLE_HEIGHT, SAMPLE_WIDTH, frame_hashes
from origenerator.hashed_videos import PIECE_SECONDS, HashedVideos

FPS = 8.0


def _frames(count: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(count, SAMPLE_HEIGHT, SAMPLE_WIDTH), dtype=np.uint8)


class _Video:
    def __init__(self, tmp_path: Path, frames: np.ndarray, name: str = "Jane-Doe_540-video-one.mp4") -> None:
        self.path = tmp_path / name
        self.path.write_bytes(b"x" * 10)
        self.frames = frames
        self.pieces_decoded = 0
        self.seconds = len(frames) / FPS

    def seconds_of(self, video: Path) -> float:
        assert video == self.path
        return self.seconds

    def sampler(self, video: Path, fps: float, start: float, seconds: float) -> np.ndarray:
        assert video == self.path
        self.pieces_decoded += 1
        first = round(start * fps)
        return self.frames[first:first + round(seconds * fps)]


def _hashed(tmp_path: Path, video: _Video, out_of_time=lambda: False) -> HashedVideos:
    return HashedVideos(tmp_path / "hashes", out_of_time, video.sampler, FPS, video.seconds_of)


def _out_of_time_after(pieces: int, video: _Video):
    return lambda: video.pieces_decoded >= pieces


def test_a_video_longer_than_the_time_left_is_hashed_on_from_where_the_last_pass_stopped(tmp_path):
    video = _Video(tmp_path, _frames(round(PIECE_SECONDS * FPS * 3.5), seed=1))

    stopped = _hashed(tmp_path, video, _out_of_time_after(2, video))
    assert stopped.hashes_of(video.path) is None

    went_on = _hashed(tmp_path, video)
    assert np.array_equal(went_on.hashes_of(video.path), frame_hashes(video.frames))
    assert video.pieces_decoded == 4


def test_a_video_hashed_whole_is_never_decoded_again(tmp_path):
    video = _Video(tmp_path, _frames(round(PIECE_SECONDS * FPS * 1.5), seed=2))
    _hashed(tmp_path, video).hashes_of(video.path)
    decoded_once = video.pieces_decoded

    again = _hashed(tmp_path, video, lambda: True).hashes_of(video.path)

    assert (video.pieces_decoded, np.array_equal(again, frame_hashes(video.frames))) == (decoded_once, True)


def test_a_video_whose_file_changed_since_it_was_hashed_is_hashed_again(tmp_path):
    video = _Video(tmp_path, _frames(40, seed=3))
    _hashed(tmp_path, video).hashes_of(video.path)
    video.path.write_bytes(b"y" * 20)
    video.frames = _frames(40, seed=4)

    again = _hashed(tmp_path, video).hashes_of(video.path)

    assert np.array_equal(again, frame_hashes(video.frames))


def test_a_video_read_only_partway_gives_no_hashes_and_is_read_on_the_next_time(tmp_path):
    video = _Video(tmp_path, _frames(round(PIECE_SECONDS * FPS * 1.5), seed=7))
    whole, video.frames = video.frames, video.frames[:3]

    cut_short = _hashed(tmp_path, video).hashes_of(video.path)
    video.frames = whole
    read = _hashed(tmp_path, video).hashes_of(video.path)

    assert (len(cut_short), np.array_equal(read, frame_hashes(whole))) == (0, True)


def test_hashes_kept_before_a_video_read_only_partway_was_told_apart_are_taken_again(tmp_path):
    video = _Video(tmp_path, _frames(40, seed=8))
    hashed = _hashed(tmp_path, video)
    hashed.hashes_of(video.path)
    [kept] = (tmp_path / "hashes").iterdir()
    np.savez(kept, hashes=frame_hashes(video.frames[:3]), whole=True, video=str(video.path),
             video_file=np.array(stamp_of(video.path)))

    assert np.array_equal(hashed.hashes_of(video.path), frame_hashes(video.frames))


def test_the_hashes_of_a_video_no_longer_there_are_forgotten(tmp_path):
    kept, gone = _Video(tmp_path, _frames(40, seed=5)), _Video(tmp_path, _frames(40, seed=6), name="video two.mp4")
    for video in (kept, gone):
        _hashed(tmp_path, video).hashes_of(video.path)
    gone.path.unlink()

    _hashed(tmp_path, kept).forget_the_videos_gone()

    assert len(list((tmp_path / "hashes").iterdir())) == 1
