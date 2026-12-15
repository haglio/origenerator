from __future__ import annotations

from app_support.gallery_records import library_file_of, title_of, version_group_of

from origenerator.gallery.signatures import parse_params
from origenerator.workflows.non_ai import (
    FOLDER_KEY,
    non_ai_folder,
    shown_inside,
)


def leaf_folder_label(row: dict) -> str:
    return shown_inside(parse_params(row.get("params_json")).get(FOLDER_KEY, ""))


def started_from_no_image(row: dict) -> bool:
    return non_ai_folder(row.get("workflow_name")) is not None


def video_kino_plays(row: dict) -> str | None:
    if not started_from_no_image(row):
        return None
    kept = library_file_of(row)
    return str(kept) if kept else None


def alternate_versions(row: dict, videos) -> list[dict]:
    group = _version_group(row)
    if group is None:
        return []
    return [other for other in videos
            if other.get("workflow_name") == row["workflow_name"]
            and other["prompt_id"] != row["prompt_id"] and _version_group(other) == group]


def _version_group(row: dict) -> str | None:
    if non_ai_folder(row.get("workflow_name")) is None:
        return None
    return version_group_of(row)


def recorded_title(row: dict) -> str | None:
    if non_ai_folder(row.get("workflow_name")) is None:
        return None
    return title_of(row)
