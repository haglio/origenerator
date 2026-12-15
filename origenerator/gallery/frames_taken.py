from __future__ import annotations

from pathlib import Path

from app_support.gallery_rows import source_of

from origenerator.gallery.enhance import original_files_of
from origenerator.gallery.output import parse_file_list
from origenerator.generation_state import GenerationSource

NO_WORKFLOW_MADE_IT = "starting frame"
_PICKED_AT = " frame "


def picked_frame_name(video_id: str, index: int) -> str:
    return f"{video_id}{_PICKED_AT}{index}.jpg"


def frame_taken_from(row: dict) -> tuple[str, int | None] | None:
    if source_of(row) != GenerationSource.STARTING_FRAME:
        return None
    files = original_files_of(row) or parse_file_list(row.get("output_files"))
    if not files:
        return None
    video_id, picked, index = Path(files[0]["filename"]).stem.rpartition(_PICKED_AT)
    if picked and index.isdigit():
        return video_id, int(index)
    return index, None
