from __future__ import annotations

import json
import logging
from collections.abc import Callable
from functools import cache, lru_cache
from pathlib import Path

from app_support.comfy_file_refs import frame_name
from app_support.video_names import stem_as_made, stem_of_either_copy

from origenerator.content import item_words
from origenerator.gallery.signatures import workflow_output_type
from origenerator.generation_state import GenerationStatus
from origenerator.media import ItemType, MediaType, media_type_from_filename, sibling_of_type
from origenerator.one_look import is_file
from origenerator.output_files import READINGS_KEPT, parse_file_list
from origenerator.output_places import OutputPlaces
from origenerator.thumbnail import animated_thumbnail_path, generate_animated_thumbnail
from origenerator.workflows import workflow_named

logger = logging.getLogger(__name__)

def row_output_files(row: dict) -> list[dict]:
    return parse_file_list(row.get("output_files"))


_FILE_LISTS = ("output_files", "original_files", "enhance_history")


def with_files_renamed(row: dict, renamed: dict[str, str]) -> dict:
    if not renamed:
        return row
    return {**row, **{column: json.dumps([_renamed(entry, renamed)
                                          for entry in parse_file_list(row[column])])
                      for column in _FILE_LISTS if row.get(column)}}


def _renamed(entry, renamed: dict[str, str]):
    if not isinstance(entry, dict) or entry.get("filename") not in renamed:
        return entry
    return {**entry, "filename": renamed[entry["filename"]]}


@lru_cache(maxsize=READINGS_KEPT)
def frame_names_of(output_files: str | None) -> tuple[str, ...]:
    names = (frame_name(f.get("filename")) for f in parse_file_list(output_files))
    return tuple(name for name in names if name)


def is_in_progress(row: dict) -> bool:
    return row.get("status") in (GenerationStatus.RUNNING, GenerationStatus.PENDING)


def workflow_name_of(row: dict) -> str:
    return row.get("workflow_name") or "unknown"


def media_type_of_row(row: dict) -> MediaType:
    return _media_type_of(row.get("output_files"), row.get("workflow_name"))


def item_type_of(row: dict) -> ItemType:
    return ItemType.FLICK if is_a_flick(row) else ItemType(media_type_of_row(row))


def makes_flicks(workflow_name: str | None) -> bool:
    workflow = workflow_named(workflow_name)
    return workflow is not None and workflow.item_type is ItemType.FLICK


def is_a_flick(row: dict) -> bool:
    return _a_flick(row, makes_flicks)


def without_flicks(rows: list[dict]) -> list[dict]:
    makes = cache(makes_flicks)
    return [row for row in rows if not _a_flick(row, makes)]


def _a_flick(row: dict, makes: Callable[[str | None], bool]) -> bool:
    return makes(row.get("workflow_name")) and media_type_of_row(row) is MediaType.VIDEO


def counted(rows) -> str:
    kinds = {item_type_of(row) for row in rows}
    return counted_of(len(rows), kinds.pop() if len(kinds) == 1 else None)


def counted_of(count: int, kind: str | None) -> str:
    one, many = item_words(kind) if kind else ("item", "items")
    return f"{count} {one if count == 1 else many}"


def _media_type_of(output_files: str | None, workflow_name: str | None) -> MediaType:
    return (_media_type_of_files(output_files) or workflow_output_type(workflow_name)
            or MediaType.IMAGE)


@lru_cache(maxsize=READINGS_KEPT)
def _media_type_of_files(output_files: str | None) -> MediaType | None:
    for f in parse_file_list(output_files):
        inferred = media_type_from_filename(f.get("filename", ""))
        if inferred:
            return inferred
    return None


def output_file_path(file: dict, places: OutputPlaces) -> Path:
    placed = place_of_its_own(file)
    if placed:
        return Path(placed)
    return places.folder(file.get("subfolder") or "") / (file.get("filename") or "")


def key_of_its_own_place(file: dict) -> str | None:
    return next((key for key in ("path", "library_path") if file.get(key)), None)


def place_of_its_own(file: dict) -> str | None:
    key = key_of_its_own_place(file)
    return file[key] if key else None


def stems_made_as(row: dict) -> frozenset[str]:
    return _stems_in(row.get("output_files"))


@lru_cache(maxsize=READINGS_KEPT)
def _stems_in(output_files: str | None) -> frozenset[str]:
    return frozenset(stem_of_either_copy(name)
                     for file in parse_file_list(output_files) if isinstance(file, dict)
                     for name in (file.get("filename"), file.get("library_path")) if name)


def generations_by_stem(rows: list[dict]) -> dict[str, str]:
    return {stem: prompt_id for stem, (_rank, prompt_id) in FilesMade.of(rows).by_stem.items()}


class FilesMade:
    def __init__(self) -> None:
        self.kept_at: dict[Path, tuple[int, str]] = {}
        self.by_stem: dict[str, tuple[int, str]] = {}

    @classmethod
    def of(cls, newest_first: list[dict]) -> FilesMade:
        made = cls()
        made.add(newest_first)
        return made

    def add(self, newest_first: list[dict]) -> None:
        for position, row in enumerate(newest_first):
            rank = row.get("id", -position)
            for file in row_output_files(row):
                if kept := place_of_its_own(file):
                    _keep_the_newest(self.kept_at, Path(kept), rank, row["prompt_id"])
                if stem := Path(frame_name(file.get("filename"))).stem:
                    _keep_the_newest(self.by_stem, stem, rank, row["prompt_id"])

    def generation_of(self, path) -> str | None:
        found = self.kept_at.get(Path(path)) or self.by_stem.get(stem_as_made(path))
        return None if found is None else found[1]


def _keep_the_newest(made: dict, key, rank: int, prompt_id: str) -> None:
    held = made.get(key)
    if held is None or rank > held[0] or held[1] == prompt_id:
        made[key] = (rank, prompt_id)


def resolve_preview(row: dict, places: OutputPlaces) -> tuple[Path, str] | None:
    for f in row_output_files(row):
        filename = f.get("filename")
        if not filename:
            continue
        full = output_file_path(f, places)
        rendered_as = media_type_from_filename(filename)
        if rendered_as is not None and is_file(full):
            return full, rendered_as
        break

    thumb = row.get("thumbnail_path")
    if thumb and is_file(thumb):
        return Path(thumb), MediaType.IMAGE

    return None


def make_animated_preview(row: dict, places: OutputPlaces, thumb_dir: Path, *,
                          again: bool = False) -> str | None:
    video = video_file_of(row, places)
    if video is None:
        return None
    result = generate_animated_thumbnail(video, thumb_dir, name=row["prompt_id"], again=again)
    return str(result) if result is not None else None


def animated_preview_if_made(row: dict, places: OutputPlaces, thumb_dir: Path) -> str | None:
    if video_file_of(row, places) is None:
        return None
    made = animated_thumbnail_path(thumb_dir, row["prompt_id"])
    return str(made) if made.exists() else None


def video_file_of(row: dict, places: OutputPlaces) -> Path | None:
    preview = resolve_preview(row, places)
    return preview[0] if preview is not None and preview[1] == MediaType.VIDEO else None


def output_disk_files(row: dict, places: OutputPlaces,
                      names: set[str] | None = None) -> list[Path]:
    paths: list[Path] = []
    for f in row_output_files(row):
        filename = f.get("filename")
        if not filename or f.get("library_path") or (names is not None and filename not in names):
            continue
        full = output_file_path(f, places)
        if not full.exists():
            continue
        paths.append(full)
        other = (MediaType.VIDEO if media_type_from_filename(filename) == MediaType.IMAGE
                 else MediaType.IMAGE)
        sidecar = sibling_of_type(full, other)
        if sidecar is not None:
            paths.append(sidecar)
    return paths


def output_file_reference(files: list[dict]) -> str | None:
    for f in files:
        filename = f.get("filename")
        if not filename:
            continue
        if f.get("path"):
            return f["path"]
        subfolder = f.get("subfolder") or ""
        path = f"{subfolder}/{filename}" if subfolder else filename
        return f"{path} [{f.get('type') or 'output'}]"
    return None


def input_image_reference(row: dict | None) -> str | None:
    if not row or media_type_of_row(row) != MediaType.IMAGE:
        return None
    return output_file_reference(row_output_files(row))
