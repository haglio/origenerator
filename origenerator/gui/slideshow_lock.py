from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from funestra.watch_stats import record_watch_event, watch_stats_path

from origenerator import gallery
from origenerator.media import MediaType
from origenerator.osr2 import SHARED_STATE_DIR

WATCH_STATS = watch_stats_path(SHARED_STATE_DIR)


def count_the_lock(video: str | Path) -> None:
    record_watch_event(WATCH_STATS, str(video), "lock")


class LockedOn(NamedTuple):
    row_for: Callable[[str], dict | None]
    show: Callable[[str], None]
    favorite: Callable[[str], None]
    count: Callable[[str], None] = count_the_lock


def lock_held(here: LockedOn, played: Callable[[list], list],
              tell_the_session: Callable[[object], bool], prompt_id: str) -> None:
    row = here.row_for(prompt_id)
    if row is None:
        return
    video = _video_played(row, played)
    if video is not None:
        here.favorite(prompt_id)
        if tell_the_session(video):
            return
        here.count(video)
    here.show(prompt_id)


def _video_played(row: dict, played: Callable[[list], list]):
    if gallery.media_type_of_row(row) != MediaType.VIDEO:
        return None
    return next((item[0] for item in played([row])), None)
