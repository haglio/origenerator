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
from app_support.video_names import PARTIAL_MARK

from origenerator import config, content
from origenerator.media import VideoHeader, video_header
from origenerator.non_ai_videos import played_from
from origenerator.video_names_and_groups import names_and_groups

FILE_NAME = "gallery_records.json"
NAMES_AND_GROUPS_FILE = "video_names_and_groups.json"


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


def _as_text(entries: dict[str, dict]) -> str:
    return json.dumps(entries, indent=1, sort_keys=True) + "\n"


def _timer(seconds: float, work: Callable[[], object]) -> Callable[[], None]:
    return start_daemon_timer(seconds, work).cancel


class PhoneRecords:
    QUIET_SECONDS = 30.0

    def __init__(self, db, *, write_into: Path | None, library: Path,
                 later: Callable[[float, Callable], Callable[[], None]] = _timer,
                 measure: Callable[[Path], VideoHeader | None] = video_header) -> None:
        self._db, self._write_into, self._library = db, write_into, library
        self._later, self._measure = later, measure
        self._writing = threading.Lock()
        self._cancel_the_wait: Callable[[], None] = lambda: None
        self._partial = f"{PARTIAL_MARK}{uuid.uuid4().hex}.json"

    @classmethod
    def of_this_library(cls, db, *, preview: bool, **timing) -> PhoneRecords:
        warm_guns_data = Path(haglio_settings.value("warm_gun_journal_dir"))
        return cls(db, write_into=None if preview or not warm_guns_data.is_dir() else warm_guns_data,
                   library=config.LIBRARY_ROOT, **timing)

    def watch(self) -> None:
        if self._write_into is None:
            return
        self._db.when_changed(self._changed)
        self._later(0, self.write)

    def _changed(self) -> None:
        if self._writing.locked():
            return
        self._cancel_the_wait()
        self._cancel_the_wait = self._later(self.QUIET_SECONDS, self.write)

    def write(self) -> int:
        if self._write_into is None:
            return 0
        with self._writing:
            records = records_for_the_phone(self._db.list_generations(), self._library,
                                            measured=self._measured)
            self._write_into.mkdir(parents=True, exist_ok=True)
            self._swap_in(self._write_into / FILE_NAME, _as_text(records))
            self._write_the_names_and_groups(self._write_into / NAMES_AND_GROUPS_FILE)
        return len(records)

    def _write_the_names_and_groups(self, file: Path) -> None:
        text = _as_text(names_and_groups(self._db, self._library))
        if not file.is_file() or file.read_text(encoding="utf-8") != text:
            self._swap_in(file, text)

    def _swap_in(self, file: Path, text: str) -> None:
        partial = file.with_name(file.stem + self._partial)
        partial.write_text(text, encoding="utf-8", newline="\n")
        os.replace(partial, file)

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
