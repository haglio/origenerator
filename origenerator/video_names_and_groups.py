from __future__ import annotations

import hashlib
from pathlib import Path

from app_support.gallery_records import GalleryReading
from funestra.video_groups import action_group_items, build_group_index, seed_group_items

from origenerator.item_names import names_shown
from origenerator.non_ai_videos import every_copy_with_the_one_that_plays


def names_and_groups(db, library: Path) -> dict[str, dict]:
    rows = db.list_generations()
    reading = GalleryReading(rows)
    copies = list(every_copy_with_the_one_that_plays(library))
    row_of = {str(plays): reading.row_of(plays) for _video, plays in copies}
    names = names_shown(db, rows, [row for row in row_of.values() if row is not None])
    index = build_group_index(row_of, lambda video: _record(reading, row_of[video]))
    answers = {video: _found(name=names.get(row["prompt_id"]) if row is not None else None,
                             action_group=_id_of(action_group_items(index, video)),
                             seed_group=_id_of(seed_group_items(index, video)))
               for video, row in row_of.items()}
    return {video.relative_to(library).as_posix(): answers[str(plays)] for video, plays in copies}


def _record(reading: GalleryReading, row: dict | None) -> dict:
    return reading.record_of(row) if row is not None else {}


def _id_of(videos_grouped: list[str]) -> str | None:
    return hashlib.sha256(videos_grouped[0].encode()).hexdigest()[:16] if videos_grouped else None


def _found(**answers: str | None) -> dict[str, str]:
    return {key: answer for key, answer in answers.items() if answer}
