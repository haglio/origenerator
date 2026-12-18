
from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from app_support.comfy_file_refs import frame_name

from origenerator.branch_session import is_branch_session
from origenerator.comfyui_folders import COMFYUI_FOLDERS
from origenerator.gallery.output import (
    is_in_progress,
    parse_file_list,
    resolve_preview,
    with_files_renamed,
)
from origenerator.gallery.signatures import parse_params
from origenerator.gallery.tree import settings_folder_key
from origenerator.generation_state import GenerationStatus
from origenerator.homes_of_a_row import follows, homes_of_a_rows_files
from origenerator.one_look import is_file, looking_once, one_look
from origenerator.output_places import OutputFolders, OutputPlaces
from origenerator.outside_videos import leave_out_for_good
from origenerator.regeneration import why_it_cannot_be_made_again
from origenerator.relocate import followed_in_a_rows_file_lists
from origenerator.thumbnail import generate_thumbnail
from origenerator.trash import Trash, TrashedBatch, nothing_noted
from origenerator.workflows import workflow_named

logger = logging.getLogger(__name__)

_SECONDS_PER_DAY = 86400
_WHAT_A_RUN_MADE = ("status", "output_files", "original_files", "enhance_history",
                    "thumbnail_path", "duration_seconds", "completed_at", "workflow_json",
                    "provenance")


def _now_in_sqlite_time() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _deleted_at(record: dict) -> datetime | None:
    stamp = (record.get("deleted_at") or "").strip()
    try:
        return datetime.fromisoformat(stamp)
    except ValueError:
        return None


def days_held(record: dict, now: datetime | None = None) -> int:
    when = _deleted_at(record)
    if when is None:
        return 0
    elapsed = ((now or _now_in_sqlite_time()) - when).total_seconds()
    return max(0, int(elapsed // _SECONDS_PER_DAY))


def trash_items(records, now: datetime | None = None) -> list[dict]:
    now = now or _now_in_sqlite_time()
    return [_trash_item(record, now) for record in records
            if not (record.get("batch") or {}).get("regenerating_as")]


def _trash_item(record: dict, now: datetime) -> dict:
    row = dict(record.get("row") or {})
    row["prompt_id"] = record["prompt_id"]
    thumbnail = row.get("thumbnail_path")
    if thumbnail:
        row["thumbnail_path"] = _trashed_path(record, thumbnail)
    row["output_files"] = _trashed_output_files(record, row)
    row["deleted_at"] = record.get("deleted_at")
    row["deleted_by"] = record.get("deleted_by")
    row["days_in_trash"] = days_held(record, now)
    row["emptied"] = is_emptied(record)
    return row


def _trashed_output_files(record: dict, row: dict) -> str:
    moved = {Path(moved_from).name: moved_to
             for moved_from, moved_to in (record.get("batch") or {}).get("moves") or []}
    files = []
    for f in parse_file_list(row.get("output_files")):
        trashed = moved.get(f.get("filename") or "")
        files.append({**f, "path": trashed} if trashed else f)
    return json.dumps(files)


def _trashed_path(record: dict, original: str) -> str:
    held = TrashedBatch.from_record(record.get("batch") or {}).holding(Path(original))
    return str(held) if held is not None else original


def restore(db, record: dict, *, where_it_would_be_made_today: OutputFolders | None = None) -> str:
    row, batch = record["row"], TrashedBatch.from_record(record.get("batch") or {})
    if where_it_would_be_made_today is not None:
        row = _headed_for_the_home_it_would_be_made_in(row, batch, where_it_would_be_made_today)
    db.restore_generation(with_files_renamed(row, batch.restore()))
    db.forget_trashed(record["prompt_id"])
    return record["prompt_id"]


def _headed_for_the_home_it_would_be_made_in(row: dict, batch: TrashedBatch, today: OutputFolders) -> dict:
    home_of = {saved: home for _record, saved, home in homes_of_a_rows_files(
        row, today, held_at=lambda saved: batch.holding(saved) or saved)
        if home is not None}
    batch.moves = [(_beside_its_items_file_at_home(original, home_of), trashed) for original, trashed in batch.moves]
    followed, _how_many = followed_in_a_rows_file_lists(row, lambda files: sum(
        follows(record, home_of, today.places) for record in files))
    return {**row, **followed}


def _beside_its_items_file_at_home(original: Path, home_of: dict[Path, Path]) -> Path:
    return next((home.with_name(original.name) for saved, home in home_of.items()
                 if (original.parent, original.stem) == (saved.parent, saved.stem)), original)


def purge(db, record: dict) -> None:
    TrashedBatch.from_record(record.get("batch") or {}).purge()
    db.forget_trashed(record["prompt_id"])
    leave_out_for_good(db, record["row"])


def is_emptied(record: dict) -> bool:
    return bool((record.get("batch") or {}).get("emptied"))


def empty_what_has_waited_a_day(db, places: OutputPlaces, now: datetime | None = None, *,
                                worked_on: Callable[..., None] = nothing_noted) -> int:
    now = now or _now_in_sqlite_time()
    emptied = 0
    still_needed = _start_images_in_the_library(db)
    for record in db.list_trashed():
        moves = (record.get("batch") or {}).get("moves")
        if (is_emptied(record) or days_held(record, now) < 1 or not moves
                or any(frame_name(original) in still_needed for original, _held in moves)):
            continue
        try:
            _empty(db, record, places, now, worked_on)
            emptied += 1
        except OSError as e:
            logger.warning("Could not empty %s in the Trash: %s", record["prompt_id"], e)
    return emptied


def _start_images_in_the_library(db) -> set[str]:
    names = set()
    for row in db.list_generations():
        workflow = workflow_named(row.get("workflow_name"))
        params = parse_params(row.get("params_json"))
        for key in [key for key, _label in workflow.input_params] if workflow else ["input_image"]:
            names.add(frame_name(params.get(key)))
    return names - {""}


def _empty(db, record: dict, places: OutputPlaces, now: datetime, worked_on: Callable[..., None]) -> None:
    batch = TrashedBatch.from_record(record["batch"])
    worked_on(*batch.trashed_files())
    item = _trash_item(record, now)
    row = record["row"]
    kept = item.get("thumbnail_path")
    if not (kept and is_file(kept)):
        kept = _thumbnail_made_from(item, batch, places)
        row = {**row, "thumbnail_path": kept}
    batch.empty(keeping=Path(kept) if kept else None)
    db.record_trashed(record["prompt_id"], row, {**record["batch"], "emptied": True},
                       deleted_at=record["deleted_at"])


def _thumbnail_made_from(item: dict, batch: TrashedBatch, places: OutputPlaces) -> str | None:
    shown = resolve_preview(item, places)
    if shown is None:
        return None
    source, rendered_as = shown
    return str(generate_thumbnail(source, rendered_as, batch.subdir, name="thumbnail"))


def start_regenerating(db, record: dict, job_prompt_id: str) -> None:
    db.record_trashed(record["prompt_id"], record["row"],
                       {**record["batch"], "regenerating_as": job_prompt_id},
                       deleted_at=record["deleted_at"])


def settle_regenerations(db) -> int:
    settled = 0
    for record in db.list_trashed():
        job_prompt_id = (record.get("batch") or {}).get("regenerating_as")
        if job_prompt_id is None:
            continue
        job_row = db.get_generation(job_prompt_id)
        if job_row is not None and is_in_progress(job_row):
            continue
        settled += 1
        if job_row is not None and job_row.get("status") == GenerationStatus.COMPLETED:
            _bring_back_with_the_files_of(db, record, job_row)
        else:
            _back_in_the_trash(db, record, job_row)
    return settled


def _bring_back_with_the_files_of(db, record: dict, job_row: dict) -> None:
    db.delete_generation(job_row["prompt_id"])
    db.restore_generation({**record["row"], **{column: job_row.get(column)
                                               for column in _WHAT_A_RUN_MADE}})
    TrashedBatch.from_record(record["batch"]).purge()
    db.forget_trashed(record["prompt_id"])


def _back_in_the_trash(db, record: dict, job_row: dict | None) -> None:
    if job_row is not None:
        db.delete_generation(job_row["prompt_id"])
    batch = {key: value for key, value in record["batch"].items() if key != "regenerating_as"}
    db.record_trashed(record["prompt_id"], record["row"], batch, deleted_at=record["deleted_at"])


def why_it_cannot_be_restored(item: dict) -> str | None:
    return why_it_cannot_be_made_again(item, COMFYUI_FOLDERS) if item.get("emptied") else None


def restore_action_on(menu, label: str, items: list[dict]):
    action = menu.addAction(label)
    with one_look():
        reasons = [why_it_cannot_be_restored(item) for item in items]
    if items and all(reasons):
        menu.setToolTipsVisible(True)
        action.setEnabled(False)
        action.setToolTip(reasons[0])
    return action


def restore_from_trash(db, jobs, prompt_ids, restore_with_files, image_index: dict) -> str | None:
    records = [db.get_trashed(prompt_id) for prompt_id in prompt_ids]
    emptied = [record for record in records if record is not None and is_emptied(record)]
    leaving_as_jobs = {record["prompt_id"] for record in emptied}
    restored = restore_with_files([pid for pid in prompt_ids if pid not in leaving_as_jobs])
    return _regenerate(db, jobs, emptied, image_index) or restored


@looking_once
def _regenerate(db, jobs, records: list[dict], image_index: dict) -> str | None:
    landing = None
    for record in records:
        row = record["row"]
        if why_it_cannot_be_made_again(row, COMFYUI_FOLDERS) is not None:
            continue
        job_prompt_id = jobs.regenerate(settings_folder_key(row, image_index), row)
        if job_prompt_id is not None:
            start_regenerating(db, record, job_prompt_id)
            landing = job_prompt_id
    return landing


def tend_the_trash(db, places: OutputPlaces, *, environ=os.environ,
                   worked_on: Callable[..., None] = nothing_noted) -> int:
    reclaimed = reclaim_orphans(db, Trash.of(places), worked_on=worked_on)
    if reclaimed:
        logger.info("Trash: reclaimed %d unreachable batch folder(s)", reclaimed)
    settle_regenerations(db)
    return 0 if is_branch_session(environ) else empty_what_has_waited_a_day(db, places, worked_on=worked_on)


def reclaim_orphans(db, trash, *, worked_on: Callable[..., None] = nothing_noted) -> int:
    return trash.purge_orphans([
        (record.get("batch") or {}).get("subdir") for record in db.list_trashed()
    ], worked_on=worked_on)
