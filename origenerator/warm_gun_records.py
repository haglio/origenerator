from __future__ import annotations

import json
import os
import threading
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

from app_support import haglio_settings, library_plays
from app_support.gallery_records import GalleryReading, size_labels
from app_support.gallery_rows import made_here
from app_support.threading_utils import start_daemon_timer

from origenerator import config, content
from origenerator.evolver_export import PARTIAL_MARKER
from origenerator.media import VideoHeader, video_header
from origenerator.non_ai_videos import played_from

FILE_NAME = "gallery_records.json"


def ai_videos_played_from(library: Path) -> Iterator[tuple[Path, bool]]:
    _one_flick, many_flicks = content.genau_flick_words()
    for video, filed in played_from(library):
        if not library_plays.plays_as_it_was_made(filed):
            yield video, filed.item_type == many_flicks


def records_for_the_phone(rows: list[dict], library: Path, *,
                          measured: Callable[[Path, dict, bool], dict]) -> dict[str, dict]:
    reading = GalleryReading(rows)
    records, measured_rows = {}, {}
    for video, genau in ai_videos_played_from(library):
        row = reading.row_of(video)
        if row is None:
            continue
        row = measured_rows[row["prompt_id"]] = measured(
            video, measured_rows.get(row["prompt_id"], row), genau)
        records[video.relative_to(library).as_posix()] = reading.record_of(
            row, where=video, genau=genau)
    return records


def _timer(seconds: float, work: Callable[[], object]) -> Callable[[], None]:
    return start_daemon_timer(seconds, work).cancel


class PhoneRecords:
    QUIET_SECONDS = 30.0

    def __init__(self, db, *, write_to: Path | None, library: Path,
                 later: Callable[[float, Callable], Callable[[], None]] = _timer,
                 measure: Callable[[Path], VideoHeader | None] = video_header) -> None:
        self._db, self._write_to, self._library = db, write_to, library
        self._later, self._measure = later, measure
        self._writing = threading.Lock()
        self._cancel_the_wait: Callable[[], None] = lambda: None
        self._partial = f"{PARTIAL_MARKER}{uuid.uuid4().hex}.json"

    @classmethod
    def of_this_library(cls, db, *, preview: bool, **timing) -> PhoneRecords:
        warm_guns_data = Path(haglio_settings.value("warm_gun_journal_dir"))
        return cls(db, write_to=None if preview or not warm_guns_data.is_dir() else warm_guns_data / FILE_NAME,
                   library=config.LIBRARY_ROOT, **timing)

    def watch(self) -> None:
        if self._write_to is None:
            return
        self._db.when_changed(self._changed)
        self._later(0, self.write)

    def _changed(self) -> None:
        if self._writing.locked():
            return
        self._cancel_the_wait()
        self._cancel_the_wait = self._later(self.QUIET_SECONDS, self.write)

    def write(self) -> int:
        if self._write_to is None:
            return 0
        with self._writing:
            records = records_for_the_phone(self._db.list_generations(), self._library,
                                            measured=self._measured)
            self._write_to.parent.mkdir(parents=True, exist_ok=True)
            partial = self._write_to.with_name(self._write_to.stem + self._partial)
            partial.write_text(json.dumps(records, indent=1, sort_keys=True) + "\n",
                               encoding="utf-8", newline="\n")
            os.replace(partial, self._write_to)
        return len(records)

    def _measured(self, video: Path, row: dict, genau: bool) -> dict:
        wants_seconds = not genau and row.get("video_seconds") is None
        wants_size = made_here(row) and not row.get("video_resolution")
        header = self._measure(video) if wants_seconds or wants_size else None
        if header is None:
            return row
        found = {"video_seconds": header.seconds, **size_labels(header.width, header.height)}
        kept = {column: value for column, value in found.items() if row.get(column) in (None, "")}
        self._db.set_library_record(row["prompt_id"], **kept)
        return {**row, **kept}
