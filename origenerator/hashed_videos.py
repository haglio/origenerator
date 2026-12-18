from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from origenerator.frame_hashes import SAMPLE_FPS, frame_hashes, sample_piece

PIECE_SECONDS = 30.0

Sampler = Callable[[Path, float, float, float], np.ndarray]


@dataclass(frozen=True)
class HashedVideos:
    folder: Path
    out_of_time: Callable[[], bool]
    sampler: Sampler = sample_piece
    fps: float = SAMPLE_FPS

    def hashes_of(self, video: Path) -> np.ndarray | None:
        hashes, whole = self._kept(video)
        frames_a_piece = round(PIECE_SECONDS * self.fps)
        while not whole:
            if self.out_of_time():
                return None
            frames = self.sampler(video, self.fps, len(hashes) / self.fps, PIECE_SECONDS)
            hashes = np.concatenate([hashes, frame_hashes(frames)])
            whole = len(frames) < frames_a_piece
            self._keep(video, hashes, whole)
        return hashes

    def forget_the_videos_gone(self) -> None:
        for kept in self.folder.glob("*.npz"):
            try:
                with np.load(kept) as hashes:
                    video = Path(str(hashes["video"]))
            except (OSError, KeyError, ValueError):
                video = None
            if video is None or not video.exists():
                kept.unlink(missing_ok=True)

    def _kept_at(self, video: Path) -> Path:
        return self.folder / f"{hashlib.sha1(str(video).encode()).hexdigest()}.npz"

    def _kept(self, video: Path) -> tuple[np.ndarray, bool]:
        try:
            with np.load(self._kept_at(video)) as kept:
                if kept["video_file"].tolist() == _file_as_it_is(video):
                    return kept["hashes"], bool(kept["whole"])
        except (OSError, KeyError, ValueError):
            pass
        return np.zeros(0, dtype=">u8"), False

    def _keep(self, video: Path, hashes: np.ndarray, whole: bool) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        partial = self._kept_at(video).with_suffix(".partial.npz")
        np.savez(partial, hashes=hashes, whole=whole, video=str(video), video_file=np.array(_file_as_it_is(video)))
        partial.replace(self._kept_at(video))


def _file_as_it_is(video: Path) -> list[int]:
    try:
        found = video.stat()
    except OSError:
        return [-1, -1]
    return [found.st_size, found.st_mtime_ns]
