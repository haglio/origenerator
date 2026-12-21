from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from origenerator.gallery.output import parse_file_list
from origenerator.starting_frames import FrameFolders


def clear_files_no_item_names(db, folders: FrameFolders, *, saved_before: float) -> int:
    rows = [*db.list_generations(), *(record["row"] for record in db.list_trashed())]
    named = _names_of(rows, db.list_seed_uses())
    prompt_ids = {row["prompt_id"] for row in rows}
    cleared = 0
    for file in _files_saved_before(saved_before, (folders.thumb_dir, folders.frames_dir)):
        if file.name not in named and _item_named_for(file) not in prompt_ids:
            file.unlink(missing_ok=True)
            cleared += 1
    return cleared


def _names_of(rows: list[dict], seed_uses: list[dict]) -> set[str]:
    thumbnails = {Path(row["thumbnail_path"]).name for row in [*rows, *seed_uses]
                  if row.get("thumbnail_path")}
    files = {entry["filename"] for row in rows for entry in parse_file_list(row.get("output_files"))
             if isinstance(entry, dict) and entry.get("filename")}
    return thumbnails | files


def _item_named_for(file: Path) -> str:
    return file.name.split(".")[0].removesuffix("_anim")


def _files_saved_before(saved_before: float, folders: Iterable[Path]) -> list[Path]:
    return [file for folder in folders if folder.is_dir() for file in folder.iterdir()
            if file.is_file() and file.stat().st_mtime <= saved_before]
