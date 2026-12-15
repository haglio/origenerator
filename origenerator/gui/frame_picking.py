from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QDialog

from origenerator import starting_frames
from origenerator.config import OUTPUT_PLACES
from origenerator.gallery import media_type_of_row
from origenerator.gallery.frames_taken import frame_taken_from
from origenerator.gallery.output import output_file_path, row_output_files
from origenerator.gui.pick_a_frame_window import PickAFrameWindow
from origenerator.media import MediaType
from origenerator.video_frames import VideoFrames


def pick_a_frame(parent, db, video_id: str, name: str, *, at: int = 0, places=OUTPUT_PLACES,
                 folders=None, frames=VideoFrames, opens=PickAFrameWindow) -> dict | None:
    video = db.get_generation(video_id)
    files = row_output_files(video) if video is not None else []
    if not files:
        return None
    with frames(output_file_path(files[0], places)) as read:
        window = opens(read, name, at=at, parent=parent)
        if window.exec() != QDialog.DialogCode.Accepted:
            return None
        return starting_frames.keep_a_frame(db, video_id, window.index, read.frame_at,
                                            folders or starting_frames.kept_here())


def video_behind(row: dict | None, row_of: Callable[[str], dict | None]) -> str | None:
    if row is None:
        return None
    if media_type_of_row(row) == MediaType.VIDEO:
        return row["prompt_id"]
    taken = frame_taken_from(row)
    video = row_of(taken[0]) if taken is not None else None
    return video["prompt_id"] if video is not None and media_type_of_row(video) == MediaType.VIDEO else None


def frame_of(row: dict | None, video_id: str) -> int:
    taken = frame_taken_from(row) if row is not None else None
    if taken is None or taken[0] != video_id:
        return 0
    return taken[1] or 0
