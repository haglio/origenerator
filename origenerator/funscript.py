from __future__ import annotations

from pathlib import Path

from app_support import library_layout
from funestra.funscript import Funscript
from funestra.heatmap import build_heatmap

from origenerator.media import video_header
from origenerator.one_look import is_file


def funscript_of(video_path) -> Path | None:
    script = library_layout.funscript_of(Path(video_path))
    return script if script is not None and is_file(script) else None


def heatmap_colors(actions: list[dict], buckets: int) -> list[tuple[int, int, int]]:
    if not actions or buckets <= 0 or actions[-1]["at"] <= 0:
        return []
    script = Funscript(actions=[(action["at"], action["pos"]) for action in actions])
    return build_heatmap(script, buckets, start_ms=0, end_ms=actions[-1]["at"])


def video_duration_seconds(video_path) -> float | None:
    header = video_header(video_path)
    return header.seconds if header else None
