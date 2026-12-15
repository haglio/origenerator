from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path

from app_support import library_layout
from app_support.gallery_rows import place_of_its_own

from origenerator.gallery.output import parse_file_list
from origenerator.output_places import OutputPlaces

logger = logging.getLogger(__name__)

FILE_LISTS = ("output_files", "original_files")


def _followed(files: list, index: dict[str, set[str]], places: OutputPlaces) -> int:
    moved = 0
    for record in files:
        if not isinstance(record, dict) or place_of_its_own(record):
            continue
        name = record.get("filename") or ""
        holders = index.get(name, set())
        was = record.get("subfolder") or ""
        if len(holders) != 1 or was in holders:
            continue
        record["subfolder"] = next(iter(holders))
        _move_script(places.folder(was) / name, places.folder(record["subfolder"]) / name)
        moved += 1
    return moved


def _move_script(was: Path, now: Path) -> None:
    script, destination = library_layout.funscript_of(was), library_layout.funscript_of(now)
    if script is not None and destination is not None and script.is_file() and not destination.exists():
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            script.rename(destination)
        except OSError as e:
            logger.warning("A moved video's script stayed at %s: %s", script, e)


def followed_in_a_rows_file_lists(row: dict, followed_in: Callable[[list], int]) -> tuple[dict[str, str], int]:
    updates, moved = {}, 0
    for column in FILE_LISTS:
        files = parse_file_list(row.get(column))
        followed = followed_in(files) if files else 0
        if followed:
            updates[column] = json.dumps(files)
            moved += followed
    return updates, moved


def relocate_moved_outputs(db, places: OutputPlaces) -> int:
    index = places.subfolders_by_filename()
    moved = 0
    for row in db.list_generations():
        updates, followed = followed_in_a_rows_file_lists(row, lambda files: _followed(files, index, places))
        if updates:
            db.update_generation(row["prompt_id"], **updates)
            moved += followed
    return moved
