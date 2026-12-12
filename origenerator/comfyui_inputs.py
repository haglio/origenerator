"""ComfyUI opens an image, video or sound only from its own input, output or temp
folder, resolved past any link into them, so a run names each file kept anywhere
else by a copy in ComfyUI's temp folder, which ComfyUI empties as it starts."""
from __future__ import annotations

import hashlib
import os
import shutil
import uuid
from collections.abc import Callable
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from app_support.comfy_file_refs import OUTPUT_TAG, TEMP_TAG, split_annotation

from origenerator.file_refs import reference_place
from origenerator.output_places import OutputPlaces

HANDED_OVER = "origenerator"
FILE_INPUTS = {"LoadImage": "image", "LoadVideo": "file", "LoadAudio": "audio"}


def _nothing_trashed(_place: Path) -> Path | None:
    return None


class ComfyFolders(NamedTuple):
    input: Path
    places: OutputPlaces
    temp: Path
    trashed: Callable[[Path], Path | None] = _nothing_trashed


def within_reach(payload: dict, folders: ComfyFolders) -> dict:
    return {node_id: _with_its_file_in_reach(node, folders) for node_id, node in payload.items()}


def _with_its_file_in_reach(node: dict, folders: ComfyFolders) -> dict:
    key = FILE_INPUTS.get(node.get("class_type"))
    ref = node.get("inputs", {}).get(key) if key else None
    if not isinstance(ref, str):
        return node
    return {**node, "inputs": {**node["inputs"], key: reachable(ref, folders)}}


def reachable(ref: str, folders: ComfyFolders) -> str:
    file = file_named_by(ref, folders)
    if file is None or _inside(file, _folder_named_by(ref, folders)):
        return ref
    copy = _copied_in(file, folders.temp / HANDED_OVER)
    return f"{copy.relative_to(folders.temp).as_posix()} {TEMP_TAG}"


class LibraryOriginals:
    def __init__(self, places: OutputPlaces) -> None:
        self._places = places

    @cached_property
    def _subfolders(self) -> dict[str, set[str]]:
        return self._places.subfolders_by_filename()

    def behind(self, ref: str) -> str:
        file, tag = split_annotation(ref)
        parts = PurePosixPath(file or "").parts
        if tag != TEMP_TAG or len(parts) != 3 or parts[0] != HANDED_OVER:
            return ref
        _, content, name = parts
        for subfolder in sorted(self._subfolders.get(name, ())):
            if _content_of(self._places.folder(subfolder) / name) == content:
                return f"{PurePosixPath(subfolder) / name} {OUTPUT_TAG}"
        return ref


def file_named_by(ref: str | None, folders: ComfyFolders) -> Path | None:
    place = reference_place(ref, places=folders.places, input_dir=folders.input, temp_dir=folders.temp)
    if place is None or place.is_file():
        return place
    return folders.trashed(place)


def _folder_named_by(ref: str, folders: ComfyFolders) -> Path:
    tag = split_annotation(ref)[1]
    return {OUTPUT_TAG: folders.places.comfyui, TEMP_TAG: folders.temp}.get(tag, folders.input)


def _inside(file: Path, folder: Path) -> bool:
    return file.resolve().is_relative_to(folder.resolve())


def _copied_in(file: Path, handed_over: Path) -> Path:
    copy = handed_over / _content_of(file) / file.name
    if not copy.is_file():
        copy.parent.mkdir(parents=True, exist_ok=True)
        partial = copy.with_name(f"{copy.stem}.partial.{uuid.uuid4().hex}")
        try:
            shutil.copyfile(file, partial)
            os.replace(partial, copy)
        finally:
            partial.unlink(missing_ok=True)
    return copy


def _content_of(file: Path) -> str:
    with file.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()[:12]
