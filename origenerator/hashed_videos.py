from __future__ import annotations

import hashlib
import io
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from app_support import video_probe
from app_support.file_channel import publish_whole
from app_support.file_stamp import stamp_of

from origenerator.frame_hashes import SAMPLE_FPS, frame_hashes, sample_piece

log = logging.getLogger(__name__)

PIECE_SECONDS = 30.0
LAST_FRAME_WITHIN_SECONDS = 1.0
NONE_READ = np.zeros(0, dtype=">u8")

Sampler = Callable[[Path, float, float, float], np.ndarray]


@dataclass(frozen=True)
class HashedVideos:
    folder: Path
    out_of_time: Callable[[], bool]
    sampler: Sampler = sample_piece
    fps: float = SAMPLE_FPS
    seconds_of: Callable[[Path], float | None] = video_probe.BEHIND_HIM.duration_seconds

    def hashes_of(self, video: Path) -> np.ndarray | None:
        hashes, whole = self._kept(video)
        frames_a_piece = round(PIECE_SECONDS * self.fps)
        while not whole:
            if self.out_of_time():
                return None
            frames = self.sampler(video, self.fps, len(hashes) / self.fps, PIECE_SECONDS)
            hashes = np.concatenate([hashes, frame_hashes(frames)])
            whole = len(frames) < frames_a_piece
            if whole and not self._ends_with(video, hashes):
                log.warning("could read only part of %s", video.name)
                return NONE_READ
            if len(hashes):
                self._keep(video, hashes, whole)
        return hashes

    def _ends_with(self, video: Path, hashes: np.ndarray) -> bool:
        seconds = self.seconds_of(video)
        return seconds is not None and len(hashes) / self.fps >= seconds - LAST_FRAME_WITHIN_SECONDS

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
                if kept["video_file"].tolist() == stamp_of(video):
                    return kept["hashes"], bool(kept["read_to_its_end"])
        except (OSError, KeyError, ValueError):
            pass
        return NONE_READ, False

    def _keep(self, video: Path, hashes: np.ndarray, whole: bool) -> None:
        stamp = stamp_of(video)
        if stamp is None:
            return
        kept = io.BytesIO()
        np.savez(kept, hashes=hashes, read_to_its_end=whole, video=str(video), video_file=np.array(stamp))
        publish_whole(self._kept_at(video), kept.getvalue())
