from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from app_support.comfy_file_refs import frame_name
from app_support.gallery_rows import made_here, source_of

from origenerator.gallery.output import (
    frame_names_of,
    input_image_reference,
    media_type_of_row,
    workflow_name_of,
)
from origenerator.gallery.signatures import (
    _registered,
    parse_params,
    settings_signature,
)
from origenerator.generation_state import GenerationSource, in_sight, made_by_no_model
from origenerator.kept_for_the_same_rows import KeptForTheSameRows
from origenerator.media import MediaType
from origenerator.output_files import READINGS_KEPT


@dataclass
class _ImageConfig:
    prompt_id: str
    signature: str
    rebuildable: bool


def source_image_id_for(input_image: str | None, image_rows: list[dict]) -> str | None:
    image = _image_named(input_image, image_rows)
    return image["prompt_id"] if image is not None else None


def _image_named(input_image: str | None, image_rows: list[dict]) -> dict | None:
    return images_named_among(image_rows)(input_image)


def source_image_of(row: dict, image_rows: list[dict]) -> dict | None:
    return _image_named(_start_frame_of(row), image_rows)


_LAST_IMAGES_BY_FRAME: KeptForTheSameRows[
    list[dict], Callable[[str | None], dict | None]] = KeptForTheSameRows(lists_kept=2)


def images_named_among(image_rows: list[dict]) -> Callable[[str | None], dict | None]:
    return _LAST_IMAGES_BY_FRAME.of(image_rows, _images_by_frame)


def start_images_among(image_rows: list[dict]) -> Callable[[dict], dict | None]:
    image_named = images_named_among(image_rows)
    return lambda row: image_named(_start_frame_of(row))


def _images_by_frame(image_rows: list[dict]) -> Callable[[str | None], dict | None]:
    by_frame: dict[str, dict] = {}
    for image in image_rows:
        for name in frame_names_of(image.get("output_files")):
            by_frame.setdefault(name, image)
    return lambda input_image: by_frame.get(frame_name(input_image)) if input_image else None


def rebuildable_source_image(row: dict, image_rows: list[dict]) -> dict | None:
    source = source_image_of(row, image_rows)
    return source if source is not None and _rebuildable(source) else None


def _rebuildable(image: dict) -> bool:
    return _registered(image.get("workflow_name")) is not None


def find_source_image_id(row: dict, image_rows: list[dict]) -> str | None:
    image = source_image_of(row, image_rows)
    return image["prompt_id"] if image is not None else None


def source_image_id_in(row: dict, image_index: dict) -> str | None:
    return source_image_id_of(_start_frame_of(row), image_index)


def start_frame_name_of(row: dict) -> str | None:
    return frame_name(_start_frame_of(row)) or None


def source_image_id_of(input_image: str | None, image_index: dict) -> str | None:
    entry = image_index.get(frame_name(input_image))
    return (entry.prompt_id or None) if entry is not None else None


def rebuildable_source_image_id_in(row: dict, image_index: dict) -> str | None:
    entry = image_index.get(frame_name(_start_frame_of(row)))
    return (entry.prompt_id or None) if entry is not None and entry.rebuildable else None


@lru_cache(maxsize=READINGS_KEPT)
def _input_image_in(params_json: str | None) -> str | None:
    return parse_params(params_json).get("input_image")


def _start_frame_of(row: dict) -> str | None:
    given = _input_image_in(row.get("params_json"))
    if given or not keeps_its_own_starting_frame(row):
        return given
    return starting_frame_name(row["prompt_id"])


def keeps_its_own_starting_frame(row: dict) -> bool:
    if made_by_no_model(row):
        return True
    workflow = _registered(row.get("workflow_name"))
    return (made_here(row) and workflow is not None and workflow.output_type == MediaType.VIDEO
            and not workflow.starts_from_an_image())


def starting_frame_name(video_id: str) -> str:
    return f"{video_id}.jpg"


def image_lent_by(prompt_id: str, row_of: Callable[[str], dict | None],
                  image_index: dict) -> dict | None:
    row = row_of(prompt_id)
    if row is not None and media_type_of_row(row) == MediaType.VIDEO:
        source = source_image_id_in(row, image_index)
        row = row_of(source) if source else None
    return row if input_image_reference(row) is not None else None


def landing_for(prompt_id: str, rows: list[dict], image_index: dict) -> str:
    row = next((r for r in rows if r.get("prompt_id") == prompt_id), None)
    if row is None:
        return prompt_id
    return next((video["prompt_id"] for video in rows
                 if was_taken_from(row, video)
                 and source_image_id_in(video, image_index) == prompt_id), prompt_id)


def image_config_index_of(rows: list[dict]) -> dict:
    return build_image_config_index(
        [row for row in rows if media_type_of_row(row) == MediaType.IMAGE])


def build_image_config_index(image_rows: list[dict]) -> dict[str, _ImageConfig]:
    index: dict[str, _ImageConfig] = {}
    for image in image_rows:
        workflow_name = workflow_name_of(image)
        signature = settings_signature(workflow_name, image.get("params_json"),
                                       workflow_version=image.get("workflow_version"))
        config = _ImageConfig(prompt_id=image.get("prompt_id") or "", signature=signature,
                              rebuildable=_rebuildable(image))
        for name in frame_names_of(image.get("output_files")):
            index.setdefault(name, config)
    return index


_LAST_VIDEOS_BY_START_FRAME: KeptForTheSameRows[
    list[dict], dict[str, list[tuple[int, dict]]]] = KeptForTheSameRows(lists_kept=4)


def videos_from_source_image(image_row: dict, video_rows: list[dict]) -> list[dict]:
    if image_row.get("prompt_id") is None:
        return []
    by_frame = _LAST_VIDEOS_BY_START_FRAME.of(video_rows, _videos_by_start_frame)
    started_here = sorted(
        (placed for frame in set(frame_names_of(image_row.get("output_files")))
         for placed in by_frame.get(frame, ())), key=lambda placed: placed[0])
    return [video for _place, video in started_here if was_made_from(video, image_row)]


def _videos_by_start_frame(video_rows: list[dict]) -> dict[str, list[tuple[int, dict]]]:
    by_frame: dict[str, list[tuple[int, dict]]] = {}
    for place, video in enumerate(video_rows):
        by_frame.setdefault(frame_name(_start_frame_of(video)), []).append((place, video))
    return by_frame


def was_made_from(video: dict, image: dict) -> bool:
    return made_here(video) or in_sight(image)


def was_taken_from(frame: dict, video: dict) -> bool:
    return (source_of(frame) == GenerationSource.STARTING_FRAME
            and (source_of(video) == GenerationSource.OUTSIDE
                 or keeps_its_own_starting_frame(video)))


def inherits_image_actions(video: dict, start_image: dict | None) -> bool:
    return start_image is not None and not was_taken_from(start_image, video)


def image_actions_row(video: dict, start_image: dict | None) -> dict:
    return video if start_image is None else start_image
