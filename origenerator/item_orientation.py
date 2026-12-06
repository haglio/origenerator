from __future__ import annotations

from collections.abc import Iterable, Iterator
from functools import lru_cache
from pathlib import Path

from app_support.gallery_rows import made_here
from app_support.written_file import ReadWhenChanged
from shared_ui.orientation import orientation_of_size

from origenerator import gallery
from origenerator.config import OUTPUT_PLACES
from origenerator.gallery.collection import ALL_ITEMS_KEY, folder_collection
from origenerator.gallery.orientations import LANDSCAPE, ORIENTATIONS_AND_BOTH, on_orientation
from origenerator.gallery.output import without_flicks
from origenerator.gallery.signatures import canonical_settings
from origenerator.generation_state import GenerationStatus
from origenerator.media import ItemType, MediaType, image_size
from origenerator.output_files import READINGS_KEPT
from origenerator.workflows.derived_size import resolve_input_image_path

_SEPARATOR = "::"
_INSIDE = ">"

_STILL_BEING_MADE = frozenset({GenerationStatus.PENDING, GenerationStatus.RUNNING})


def orientation_key(base_key: str, orientation: str, inside: tuple[str, ...] = ()) -> str:
    return f"{base_key}{_SEPARATOR}{orientation}" + "".join(_INSIDE + key for key in inside)


def key_holds(outer: str, inner: str) -> bool:
    outer_base, outer_side = split_key(outer)
    inner_base, inner_side = split_key(inner)
    if outer_side != inner_side or not outer_base or not inner_base:
        return False
    if outer_base in tuple(ItemType):
        return gallery.media_folder_holding(inner_base) == outer_base
    return inner_base == outer_base or inner_base.startswith(outer_base + "/")


def split_key(key: str | None) -> tuple[str | None, str | None]:
    if not key:
        return key, None
    base, _, placed = key.partition(_SEPARATOR)
    orientation = placed.partition(_INSIDE)[0]
    return (base, orientation) if orientation in ORIENTATIONS_AND_BOTH else (key, None)


def what_plays_at(key: str | None, rows: list[dict]) -> list[dict]:
    base = base_of(key)
    collection = folder_collection(base)
    whole_library = base == gallery.ALL_KEY or (
        collection is not None and collection.which == ALL_ITEMS_KEY
        and collection.folder == gallery.ALL_KEY)
    return [row for row in plays_in_a_slideshow(rows) if not whole_library or made_here(row)]


def plays_in_a_slideshow(rows: Iterable[dict]) -> list[dict]:
    return without_flicks(list(rows))


def together(rows: list[dict], more: list[dict]) -> list[dict]:
    return list({row["prompt_id"]: row for row in (*rows, *more)}.values())


def base_of(key: str | None) -> str | None:
    return split_key(key)[0]


def orientation_of(key: str | None) -> str | None:
    return split_key(key)[1]


UNMEASURABLE_ORIENTATION = LANDSCAPE


def row_orientation(row: dict) -> str:
    return row.get("shape") or orientation_its_files_say(row) or UNMEASURABLE_ORIENTATION


def orientation_its_files_say(row: dict) -> str | None:
    return (_asked_orientation(row.get("workflow_name"), row.get("params_json"))
            or _measure_any(_own_files(row))
            or _measure_any(_frame_candidate(gallery.parse_params(row.get("params_json")))))


def record_orientations(db) -> int:
    orientations = {row["prompt_id"]: orientation for row in db.list_generations()
              if not row.get("shape") and row["status"] not in _STILL_BEING_MADE
              and (orientation := orientation_its_files_say(row)) is not None}
    db.fill_in("shape", orientations)
    return len(orientations)


@lru_cache(maxsize=READINGS_KEPT)
def _asked_orientation(workflow_name: str | None, params_json: str | None) -> str | None:
    return requested_orientation(canonical_settings(workflow_name, gallery.parse_params(params_json)))


def _measure_any(candidates) -> str | None:
    return next((orientation for candidate in candidates
                 if (orientation := _measured(str(candidate))) is not None),
                None)


def _measured(path: str) -> str | None:
    try:
        return _measuring(path).latest()
    except ValueError:
        return None


@lru_cache(maxsize=READINGS_KEPT)
def _measuring(path: str) -> ReadWhenChanged[str | None]:
    return ReadWhenChanged(Path(path), _orientation_in)


def _orientation_in(path: Path) -> str | None:
    size = image_size(path)
    return None if size is None else orientation_of_size(*size)


def _own_files(row: dict) -> Iterator[Path]:
    thumb = row.get("thumbnail_path")
    if thumb:
        yield Path(thumb)
    resolved = gallery.resolve_preview(row, OUTPUT_PLACES)
    if resolved is not None and resolved[1] == MediaType.IMAGE:
        yield Path(resolved[0])


def _frame_candidate(params: dict) -> list[Path]:
    frame = resolve_input_image_path(params.get("input_image"))
    return [frame] if frame is not None else []


def requested_orientation(params: dict) -> str | None:
    try:
        width, height = int(params["width"]), int(params["height"])
    except (KeyError, TypeError, ValueError):
        return None
    return orientation_of_size(width, height)


def filter_rows(rows, orientation: str | None, orientation_of=row_orientation) -> list[dict]:
    return on_orientation(rows, orientation, orientation_of)
