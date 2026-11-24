from __future__ import annotations

import json
import math
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple

from app_support.gallery_rows import source_of
from funestra.first_frames import first_frame_of
from PIL import Image

from origenerator import config
from origenerator.gallery.enhance import original_files_of
from origenerator.gallery.output import frame_names_of, output_file_path, parse_file_list
from origenerator.gallery.source_image import keeps_its_own_starting_frame, starting_frame_name
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.media import MediaType
from origenerator.thumbnail import generate_thumbnail

FRAME_PIXELS = 2_000_000

NO_WORKFLOW_MADE_IT = "starting frame"

_TAKEN_FROM_THE_VIDEO = ("workflow_version", "params_json", "positive_prompt", "negative_prompt",
                         "seed", "created_at", "completed_at")


class FrameFolders(NamedTuple):
    frames_dir: Path
    thumb_dir: Path


def give_starting_frames(db, places, folders: FrameFolders, *,
                         grab: Callable[[Path], Image.Image | None] = first_frame_of) -> int:
    rows = db.list_generations()
    kept = {name for row in rows if source_of(row) == GenerationSource.STARTING_FRAME
            for name in frame_names_of(row.get("output_files"))}
    frames = [frame for video in rows
              if _owes_one(video) and starting_frame_name(video["prompt_id"]) not in kept
              and (frame := starting_frame_row(video, places, folders, grab=grab)) is not None]
    db.insert_rows(frames)
    return len(frames)


def give_starting_frame(db, video_id: str, places, folders: FrameFolders, *,
                        grab: Callable[[Path], Image.Image | None] = first_frame_of) -> bool:
    video = db.get_generation(video_id)
    frame = (starting_frame_row(video, places, folders, grab=grab)
             if video is not None and _owes_one(video) else None)
    if frame is not None:
        db.insert_rows([frame])
    return frame is not None


def kept_here() -> FrameFolders:
    return FrameFolders(config.STARTING_FRAMES_DIR, config.THUMB_DIR)


def starting_frame_row(video: dict, places, folders: FrameFolders, *,
                       grab: Callable[[Path], Image.Image | None] = first_frame_of) -> dict | None:
    files = parse_file_list(video.get("output_files"))
    frame = grab(output_file_path(files[0], places))
    if frame is None:
        return None
    _, filed = filed_frame(frame, str(uuid.uuid4()), starting_frame_name(video["prompt_id"]),
                           folders)
    return {**{key: video.get(key) for key in _TAKEN_FROM_THE_VIDEO},
            "source": GenerationSource.STARTING_FRAME, "workflow_name": NO_WORKFLOW_MADE_IT,
            **filed}


def filed_frame(frame: Image.Image, frame_id: str, file_name: str,
                folders: FrameFolders) -> tuple[Path, dict]:
    frame_path = saved_frame(frame, folders.frames_dir / file_name)
    return frame_path, {
        "status": GenerationStatus.COMPLETED,
        "workflow_json": "{}",
        "prompt_id": frame_id,
        "output_files": json.dumps([{"filename": frame_path.name, "path": str(frame_path)}]),
        "thumbnail_path": str(generate_thumbnail(frame_path, MediaType.IMAGE,
                                                 folders.thumb_dir, name=frame_id))}


def workflows_that_made(rows: list[dict], rows_of: Callable[[list[str]], Mapping[str, dict]]) -> list[str]:
    taken_from = [_video_it_was_taken_from(row) for row in rows]
    videos = rows_of([video for video in taken_from if video is not None])
    return [(row if video is None else videos.get(video, row))["workflow_name"]
            for row, video in zip(rows, taken_from, strict=True)]


def _video_it_was_taken_from(row: dict) -> str | None:
    if row["workflow_name"] != NO_WORKFLOW_MADE_IT:
        return None
    files = original_files_of(row) or parse_file_list(row["output_files"])
    return Path(files[0]["filename"]).stem


def _owes_one(video: dict) -> bool:
    return (keeps_its_own_starting_frame(video)
            and video.get("status") == GenerationStatus.COMPLETED
            and bool(parse_file_list(video.get("output_files"))))


def saved_frame(frame: Image.Image, dest: Path) -> Path:
    scale = math.sqrt(FRAME_PIXELS / (frame.width * frame.height))
    if scale < 1:
        frame = frame.resize((round(frame.width * scale), round(frame.height * scale)))
    dest.parent.mkdir(parents=True, exist_ok=True)
    frame.convert("RGB").save(dest, "JPEG", quality=90)
    return dest
