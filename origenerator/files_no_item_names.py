from __future__ import annotations

from app_support.comfy_file_refs import frame_name

from origenerator.gallery.output import frame_names_of
from origenerator.gallery_and_trash import rows_in_gallery_and_trash
from origenerator.output_places import files_in
from origenerator.starting_frames import FrameFolders
from origenerator.thumbnail import item_named_by
from origenerator.unnamed_and_settled import unnamed_and_settled


def clear_files_no_item_names(db, folders: FrameFolders, *, saved_before: float) -> int:
    rows = rows_in_gallery_and_trash(db)
    named = _names_of(rows, db.list_seed_uses())
    prompt_ids = {row["prompt_id"] for row in rows}
    unnamed = unnamed_and_settled(
        [*files_in(folders.thumb_dir), *files_in(folders.frames_dir)],
        lambda file: frame_name(file.name) in named or item_named_by(file) in prompt_ids,
        settled_before=saved_before)
    for file in unnamed:
        file.unlink(missing_ok=True)
    return len(unnamed)


def _names_of(rows: list[dict], seed_uses: list[dict]) -> set[str]:
    thumbnails = {frame_name(row["thumbnail_path"]) for row in [*rows, *seed_uses]
                  if row.get("thumbnail_path")}
    files = {name for row in rows for name in frame_names_of(row.get("output_files"))}
    return thumbnails | files
