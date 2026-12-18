from __future__ import annotations

import logging
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from app_support.black_margins import ShownPart, shown_part_of
from app_support.subprocess_utils import hidden_subprocess_kwargs

log = logging.getLogger(__name__)

_ROWS, _COLS = 8, 9
SAMPLE_HEIGHT, SAMPLE_WIDTH = _ROWS * 4, _COLS * 4

_WORST_MATCH_MISALIGNMENT_SECONDS = 0.0625
SAMPLE_FPS = 1 / (2 * _WORST_MATCH_MISALIGNMENT_SECONDS)

TOLERANCE = 8

JITTER = 1

MIN_SHARE_OF_THE_CUT_AT_ONE_OFFSET = 0.25


def sample_piece(video: Path, fps: float, start: float, seconds: float) -> np.ndarray:
    filters = ",".join([f"fps={fps}", *_content_filters(shown_part_of(video))])
    return _thumbnails(_decode(video, ["-ss", f"{start:.3f}", "-i", str(video), "-an", "-vf", filters,
                                       "-frames:v", str(round(seconds * fps))]))


def frames_at(video: Path, seconds: Iterable[float]) -> np.ndarray:
    filters = ",".join(_content_filters(shown_part_of(video)))
    moments = [
        _thumbnails(_decode(video, ["-ss", f"{at:.3f}", "-i", str(video), "-an",
                                    "-frames:v", "1", "-vf", filters]))
        for at in seconds
    ]
    return np.concatenate([_thumbnails(b""), *moments])


def _content_filters(shown: ShownPart | None) -> list[str]:
    bars = [] if shown is None else [shown.as_ffmpeg_crop]
    # ffmpeg's area scaler averages whole source blocks: a 4K upscale shrinks like its 540p original.
    return [*bars, f"scale={SAMPLE_WIDTH}:{SAMPLE_HEIGHT}:flags=area"]


def _decode(video: Path, arguments: list[str]) -> bytes:
    command = ["ffmpeg", "-v", "error", *arguments, "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    try:
        return subprocess.run(
            command, capture_output=True, check=True,
            **hidden_subprocess_kwargs(creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS),
        ).stdout
    except subprocess.CalledProcessError as exc:
        log.warning("could not sample %s: %s", video.name, exc.stderr.decode(errors="replace"))
    except OSError as exc:
        log.warning("could not sample %s: %s", video.name, exc)
    return b""


def _thumbnails(raw: bytes) -> np.ndarray:
    pixels = SAMPLE_HEIGHT * SAMPLE_WIDTH
    count = len(raw) // pixels
    return np.frombuffer(raw[: count * pixels], dtype=np.uint8).reshape(
        count, SAMPLE_HEIGHT, SAMPLE_WIDTH
    )


def frame_hashes(frames: np.ndarray) -> np.ndarray:
    pooled = _pool(frames)
    bits = pooled[:, :, 1:] > pooled[:, :, :-1]
    return np.packbits(bits.reshape(len(frames), 64), axis=1).view(">u8").ravel()


def _pool(frames: np.ndarray) -> np.ndarray:
    count, height, width = frames.shape
    return frames.reshape(
        count, _ROWS, height // _ROWS, _COLS, width // _COLS,
    ).mean(axis=(2, 4))


@dataclass(frozen=True)
class Alignment:
    offset: float
    score: float


def align(cut: np.ndarray, scene: np.ndarray, *, fps: float) -> Alignment | None:
    close = alike(cut[:, None], scene[None, :])
    if not close.any():
        return None
    cut_frame, scene_frame = np.nonzero(close)
    shift = scene_frame - cut_frame
    best = _peak(shift)
    backers = np.unique(cut_frame[np.abs(shift - best) <= JITTER])
    score = len(backers) / len(cut)
    return Alignment(offset=best / fps, score=score) if score >= MIN_SHARE_OF_THE_CUT_AT_ONE_OFFSET else None


def _peak(shift: np.ndarray) -> int:
    low = int(shift.min())
    counts = np.bincount(shift - low)
    window = np.convolve(counts, np.ones(2 * JITTER + 1, dtype=int), mode="same")
    return int(window.argmax()) + low


def alike(some: np.ndarray, others: np.ndarray) -> np.ndarray:
    return np.bitwise_count(some ^ others) <= TOLERANCE


def cut_from(
    scene: np.ndarray, candidates: dict[Path, np.ndarray], *, fps: float,
) -> dict[Path, Alignment]:
    return {
        cut: alignment
        for cut, hashes in candidates.items()
        if (alignment := align(hashes, scene, fps=fps)) is not None
    }
