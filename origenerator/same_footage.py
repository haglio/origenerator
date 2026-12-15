from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

import numpy as np

from origenerator.frame_hashes import alike, frame_hashes, frames_at

SAME_LENGTH_TOLERANCE_SECONDS = 0.5

MOMENTS = 16
AGREEING_MOMENTS = 10


def fingerprint(
    video: Path, seconds: float, *,
    grab: Callable[[Path, list[float]], np.ndarray] = frames_at,
) -> list[str] | None:
    frames = grab(video, [seconds * (moment + 0.5) / MOMENTS for moment in range(MOMENTS)])
    if len(frames) != MOMENTS:
        return None
    return [f"{value:016x}" for value in frame_hashes(frames).tolist()]


def same_length(a: float, b: float) -> bool:
    return abs(a - b) <= SAME_LENGTH_TOLERANCE_SECONDS


def same_footage(a: Sequence[str], b: Sequence[str]) -> bool:
    return int(alike(_hashes(a), _hashes(b)).sum()) >= AGREEING_MOMENTS


def _hashes(written: Sequence[str]) -> np.ndarray:
    return np.array([int(value, 16) for value in written], dtype=np.uint64)


def join(ids: Mapping[str, str], pairs: Iterable[tuple[str, str]]) -> dict[str, str]:
    anchor: dict[str, str] = {}

    def root(family: str) -> str:
        while anchor.get(family, family) != family:
            family = anchor[family]
        return family

    for a, b in pairs:
        first, second = sorted((root(a), root(b)))
        if first != second:
            anchor[second] = first
    return {stem: root(family) for stem, family in ids.items()}
