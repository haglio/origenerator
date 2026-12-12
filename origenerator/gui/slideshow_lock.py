from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from funestra.lock_held import WhereALockLeads, a_lock_holds
from funestra.watch_stats import watch_stats_path

from origenerator import gallery
from origenerator.media import MediaType
from origenerator.osr2 import SHARED_STATE_DIR

WATCH_STATS = watch_stats_path(SHARED_STATE_DIR)


class LockedOn(NamedTuple):
    row_for: Callable[[str], dict | None]
    show: Callable[[str], None]
    favorite: Callable[[str], None]


def lock_held(here: LockedOn, played: Callable[[list], list],
              tell_the_session: Callable[[object], bool], prompt_id: str) -> None:
    row = here.row_for(prompt_id)
    if row is None:
        return
    file = next((item[0] for item in played([row])), None)
    if file is None:
        here.show(prompt_id)
    elif gallery.media_type_of_row(row) != MediaType.VIDEO or not tell_the_session(file):
        a_lock_holds(str(file), WhereALockLeads(
            favorite=lambda _file: here.favorite(prompt_id),
            show=lambda _file: here.show(prompt_id),
            stats_file=WATCH_STATS))
