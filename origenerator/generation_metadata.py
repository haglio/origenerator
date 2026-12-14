from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app_support.local_time import when_words

from origenerator import config, gallery
from origenerator.deleter import Deleter
from origenerator.generation_config import merge_denormalized
from origenerator.output_places import OutputPlaces
from origenerator.provenance import BASIS, FILE_DATE, WORKFLOW_VERSION
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.frame_rate import frames_filled_in


@dataclass
class MetadataItem:
    label: str
    value: str
    copy: str | None = None
    reveal: str | None = None
    tooltip: str = ""
    note: str = ""


METADATA_TITLE = "Metadata"


@dataclass
class MetadataFacts:
    title: str
    items: list[MetadataItem]


def _output_path(file: dict) -> str:
    subfolder = file.get("subfolder") or ""
    filename = file.get("filename") or ""
    return f"{subfolder}/{filename}" if subfolder else filename


_NAMED_ON_SCREEN = {
    Deleter.PERSON: "you",
    Deleter.CLAUDE: "a Claude session",
    Deleter.ORIGENERATOR: "Origenerator",
}


@dataclass(frozen=True)
class Held:
    days: int
    deleted_by: str | None = None

    @classmethod
    def in_the_trash(cls, row: dict) -> Held | None:
        days = row.get("days_in_trash")
        return None if days is None else cls(days, row.get("deleted_by"))

    def __str__(self) -> str:
        by = f" by {_NAMED_ON_SCREEN[Deleter(self.deleted_by)]}" if self.deleted_by else ""
        if self.days <= 0:
            return f"deleted today{by}"
        waited = f"{self.days} day{'s' if self.days != 1 else ''} in trash"
        return f"{waited}, deleted{by}" if by else waited


def _places(given: OutputPlaces | None) -> OutputPlaces:
    return config.OUTPUT_PLACES if given is None else given


@dataclass(frozen=True)
class Dating:
    created_fallback: str = ""
    held: Held | None = None

    @classmethod
    def of(cls, row: dict) -> Dating:
        return cls(str(row.get("created_at", "")), Held.in_the_trash(row))


UNDATED = Dating()


def file_item(file: dict, label: str = "File", *,
              held: Held | None = None, places: OutputPlaces | None = None) -> MetadataItem:
    filename = file.get("filename") or ""
    full = gallery.output_file_path(file, _places(places))
    return MetadataItem(label, _output_path(file), copy=filename, reveal=str(full),
                        note=f"({held})" if held else "")


def created_item(file: dict, fallback: str = "", *,
                 places: OutputPlaces | None = None) -> MetadataItem:
    full = gallery.output_file_path(file, _places(places))
    try:
        stamp = datetime.fromtimestamp(full.stat().st_mtime).astimezone()
    except OSError:
        return MetadataItem("Created", when_words(str(fallback)))
    return MetadataItem("Created", when_words(stamp))


def metadata_facts(row: dict, upscale: Path | None = None, *,
                  name: str = "") -> MetadataFacts | None:
    versions = gallery.displayed_versions(row, upscale)
    listed = {version.file.get("filename") for version in versions if not version.is_original}
    originals = [version.file for version in versions if version.is_original]
    files = [f for f in gallery.row_output_files(row)
             if f.get("filename") and f.get("filename") not in listed
             and f not in originals]
    items = [MetadataItem("Name", name, copy=name)] if name else []
    held = Held.in_the_trash(row)
    items += [file_item(f, held=held) for f in originals]
    if files:
        items += [file_item(f, held=held) for f in files]
        items.append(MetadataItem("Created", when_words(row.get("created_at") or "")))
    items += _frame_items(row)
    if row.get("provenance") and row.get("workflow_name") in WORKFLOW_REGISTRY:
        items.append(_version_line(json.loads(row["provenance"])))
    return MetadataFacts(METADATA_TITLE, items) if items else None


_LENGTH_KEYS = {"frame_count", "scene_frames"}


def _frames_tip(workflow) -> str:
    fps = f"{workflow.native_fps:g} frames a second"
    return (
        f"Frames from model: the frames {workflow.video_model} made itself. It was trained on videos at {fps}, "
        f"so each frame it makes moves the scene 1/{workflow.native_fps:g} of a second forward: asking it "
        "for more frames would only make the motion last longer, never smoother.\n\n"
        f"Total frames: the frames in the file. Above {fps}, the frames between the model's own "
        "are filled in afterward (interpolated), as many as the Frame rate setting asks for.")


def _knows_its_frames(workflow, recorded: dict) -> bool:
    return (workflow is not None and "frame_rate" in workflow.default_params()
            and bool(_LENGTH_KEYS & recorded.keys()))


def _frame_items(row: dict) -> list[MetadataItem]:
    workflow = WORKFLOW_REGISTRY.get(row.get("workflow_name"))
    recorded = merge_denormalized(row)
    if not _knows_its_frames(workflow, recorded):
        return []
    params = {**workflow.default_params(), **recorded}
    made = workflow.video_frames(workflow.scene_plan(params))
    tip = _frames_tip(workflow)
    filled = frames_filled_in(made, params["frame_rate"], workflow.native_fps)
    return [MetadataItem("Frames from model", str(made), tooltip=tip),
            MetadataItem("Total frames", str(filled), tooltip=tip)]


def _version_line(block: dict) -> MetadataItem:
    return MetadataItem("Workflow version", _version_text(block))


def _version_text(block: dict) -> str:
    version = block.get(WORKFLOW_VERSION)
    if not version:
        return "unknown"
    if block.get(BASIS) == FILE_DATE:
        return f"{version} (going by the file's date)"
    commit = block.get("app_commit")
    if not commit:
        return version
    edits = ", plus uncommitted edits" if block.get("app_dirty") else ""
    return f"{version} (app build {commit[:7]}{edits})"

