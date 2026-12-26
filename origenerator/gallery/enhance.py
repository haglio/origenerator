from __future__ import annotations

import json
import logging
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from app_support import library_layout
from app_support.comfy_file_refs import frame_name

from origenerator.fix_switches import FixSwitch, switches_of
from origenerator.gallery.enhance_graph import graph_version_params
from origenerator.gallery.enhance_settings import (
    ENHANCE_SETTING_KEYS,
    ENHANCE_WORKFLOW,
    MATCH_SOURCE_MODEL,
    EnhanceSettings,
    describe_enhance_params,
    full_settings,
    version_settings,
)
from origenerator.gallery.groups import rows_under
from origenerator.gallery.moments import BEFORE_EVERY_RECORD, moment_of
from origenerator.gallery.output import (
    frame_names_of,
    is_a_flick,
    media_type_of_row,
    output_file_reference,
    place_of_its_own,
    row_output_files,
)
from origenerator.gallery.signatures import parse_params
from origenerator.gallery.source_image import source_image_id_for
from origenerator.generation_state import GenerationSource, made_by_no_model
from origenerator.kept_for_the_same_rows import KeptForTheSameRows
from origenerator.library_homes import is_an_enhanced_version
from origenerator.media import MediaType
from origenerator.output_files import parse_file_list, produced_output
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.detail_parts import (
    DEFAULT_FIX_DENOISE,
    FIX_MAX,
    FIX_STEP,
    detail_fixes_of,
    fixable_parts,
)

logger = logging.getLogger(__name__)

_ALWAYS_ENHANCED = ("sdxl_t2i",)

@dataclass(frozen=True)
class EnhanceVersion:
    index: int
    label: str
    file: dict
    params: dict = field(default_factory=dict)
    seed: int | None = None
    made_by_topaz: bool = False

    @property
    def settings(self) -> str:
        return describe_enhance_params(self.params)

    @property
    def is_original(self) -> bool:
        return self.index == 0

    @property
    def fixes(self) -> list[FixSwitch]:
        return switches_of(self.file)


def original_files_of(row: dict) -> list[dict]:
    stored = parse_file_list(row.get("original_files"))
    if stored:
        return stored
    return [f for f in row_output_files(row) if f.get("role") == "original"]


def enhancement_versions(row: dict) -> list[EnhanceVersion]:
    files = row_output_files(row)
    if not files:
        return []
    history = {
        entry.get("filename"): entry
        for entry in parse_file_list(row.get("enhance_history"))
        if isinstance(entry, dict)
    }
    inline = ({} if row.get("original_files")
              else version_settings(parse_params(row.get("params_json"))))

    def versions_of(enhanced: list[dict]) -> list[EnhanceVersion]:
        count = len(enhanced)
        return [version(count - i, count, f) for i, f in enumerate(enhanced)]

    def version(index: int, count: int, f: dict) -> EnhanceVersion:
        entry = history.get(f.get("filename")) or {}
        params = entry.get("params") if isinstance(entry.get("params"), dict) else inline
        return EnhanceVersion(index, f"Enhancement {index}/{count}", f, version_settings(params),
                              seed=entry.get("seed"))

    originals = original_files_of(row)
    if originals and len(files) > len(originals):
        versions = versions_of(files[:len(files) - len(originals)])
        versions.append(EnhanceVersion(0, "Original", originals[0]))
        return versions
    if not originals and history:
        enhanced = [f for f in files if f.get("filename") in history]
        if enhanced:
            return versions_of(enhanced)
    if is_enhanced_row(row):
        return versions_of(files[:1])
    return []


def enhanced_version_of(image_ref: str | None, image: dict) -> str | None:
    plain = {frame_name(f.get("filename")) for f in original_files_of(image)}
    enhanced = output_file_reference(row_output_files(image))
    if frame_name(image_ref) not in plain or frame_name(enhanced) in plain:
        return None
    return enhanced


def is_enhanced_row(row: dict) -> bool:
    if media_type_of_row(row) != MediaType.IMAGE:
        return _has_an_enhanced_copy(row)
    if original_files_of(row):
        return True
    if parse_file_list(row.get("enhance_history")):
        return True
    workflow = row.get("workflow_name") or ""
    if workflow == ENHANCE_WORKFLOW:
        return True
    params = parse_params(row.get("params_json"))
    if "enhance" in params:
        return bool(params["enhance"])
    return workflow in _ALWAYS_ENHANCED and "enhance_denoise" in params


def file_at(path: Path) -> dict:
    return {"filename": path.name, "path": str(path)}


def upscale_and_original(upscale: dict, original: dict) -> list[EnhanceVersion]:
    return [EnhanceVersion(1, "Evolved", upscale, made_by_topaz=True),
            EnhanceVersion(0, "Original", original)]


def evolved_or_original(file: dict) -> list[EnhanceVersion]:
    shown = Path(place_of_its_own(file) or "")
    if not is_an_enhanced_version(shown):
        return [EnhanceVersion(0, "Original", file)]
    original = library_layout.original_on_disk(shown)
    if original is None:
        return [EnhanceVersion(1, "Evolved", file, made_by_topaz=True)]
    return upscale_and_original(file, file_at(original))


def displayed_versions(row: dict, upscale: Path | None = None) -> list[EnhanceVersion]:
    files = row_output_files(row)
    if not files:
        return []
    if media_type_of_row(row) != MediaType.IMAGE:
        if upscale is None:
            return evolved_or_original(files[0])
        return upscale_and_original(file_at(upscale), files[0])
    return enhancement_versions(row) or [EnhanceVersion(0, "Original", files[0])]


def remove_versions(row: dict, filenames) -> dict:
    doomed = {name for name in filenames if name}
    files = row_output_files(row)
    kept = [f for f in files if f.get("filename") not in doomed]
    if len(kept) == len(files) or not kept:
        return {}
    originals = [f for f in parse_file_list(row.get("original_files"))
                 if f.get("filename") not in doomed]
    history = [e for e in parse_file_list(row.get("enhance_history"))
               if isinstance(e, dict) and e.get("filename") not in doomed]
    original_names = {f.get("filename") for f in original_files_of(row)}
    if not [f for f in kept if f.get("filename") not in original_names]:
        originals, history = [], []
        kept = [{k: v for k, v in f.items() if k != "role"} for f in kept]
    return {
        "output_files": json.dumps(kept),
        "original_files": json.dumps(originals) if originals else None,
        "enhance_history": json.dumps(history) if history else None,
    }


def is_enhanceable_row(row: dict) -> bool:
    if not produced_output(row):
        return False
    if media_type_of_row(row) == MediaType.IMAGE:
        return True
    return not made_by_no_model(row) and not is_enhanced_row(row)


def enhanced_copy_of_row(row: dict) -> Path | None:
    recorded = row.get("evolver_upscale")
    return Path(recorded) if recorded else None


def _has_an_enhanced_copy(row: dict) -> bool:
    return enhanced_copy_of_row(row) is not None or any(
        (filed := library_layout.place_filed_at(_where_kept(file))) is not None
        and filed.stage == library_layout.ENHANCED
        for file in row_output_files(row))


def _where_kept(file: dict) -> Path:
    return Path(file.get("path") or file.get("library_path")
                or f"{file.get('subfolder') or ''}/{file.get('filename') or ''}")


def enhance_target_id(enhance_row: dict, image_rows) -> str | None:
    # ComfyUI numbers saved files per prefix, one past the highest it finds,
    # so a deleted newest file's number is given out again.
    stamped = enhance_row.get("enhance_of")
    if stamped:
        return stamped if any(r.get("prompt_id") == stamped for r in image_rows) else None
    input_image = parse_params(enhance_row.get("params_json")).get("input_image")
    candidates = [r for r in image_rows if r.get("prompt_id") != enhance_row.get("prompt_id")]
    return source_image_id_for(input_image, candidates)


def enhance_run_targets_row(enhance_of: str | None, input_image: str | None,
                            row: dict) -> bool:
    return bool(rows_an_enhance_run_targets(enhance_of, input_image, [row],
                                            {row.get("prompt_id"): row}))


def rows_an_enhance_run_targets(enhance_of: str | None, input_image: str | None,
                                rows, rows_by_id) -> list[dict]:
    if enhance_of:
        return [rows_by_id[enhance_of]] if enhance_of in rows_by_id else []
    return list(filter(holds_the_file(input_image), rows))


def holds_the_file(reference: str | None) -> Callable[[dict], bool]:
    name = frame_name(reference)
    return lambda row: bool(name) and name in frame_names_of(row.get("output_files"))


_LAST_ENHANCES_IN_FLIGHT: KeptForTheSameRows[list[dict], tuple[set[str], set[str]]] = (
    KeptForTheSameRows())


def _enhances_in_flight(rows) -> tuple[set[str], set[str]]:
    ids, names = set(), set()
    for row in rows:
        if (row.get("workflow_name") or "") != ENHANCE_WORKFLOW:
            continue
        if row.get("enhance_of"):
            ids.add(row["enhance_of"])
            continue
        name = frame_name(parse_params(row.get("params_json")).get("input_image"))
        if name:
            names.add(name)
    return ids, names


def version_matching_settings(row: dict, settings: EnhanceSettings | None) -> int | None:
    return version_matching_params(row, enhance_params_for(row, settings))


def version_matching_params(row: dict, wanted: dict | None) -> int | None:
    if wanted is None:
        return None
    for position, version in enumerate(enhancement_versions(row)):
        if version.params and same_enhancement(version.params, wanted):
            return position
    return None


def same_enhancement(params: dict, other: dict) -> bool:
    return full_settings(params) == full_settings(other)


def most_used_enhancements(rows, count: int) -> list[dict]:
    uses = Counter(json.dumps(_settings_as_offered(row, version.params), sort_keys=True)
                   for row in rows for version in enhancement_versions(row) if version.params)
    return [json.loads(settings) for settings, _uses in uses.most_common(count)]


def _settings_as_offered(row: dict, params: dict) -> dict:
    held_on_the_pane = full_settings(params)
    if held_on_the_pane["checkpoint"] == model_matching_the_source(row):
        held_on_the_pane["checkpoint"] = MATCH_SOURCE_MODEL
    return full_settings(held_on_the_pane)


_SAMPLING_OF_THE_SOURCE = ("cfg", "sampler_name", "scheduler")


def _source_model_of(row: dict) -> dict | None:
    form = WORKFLOW_REGISTRY.get(row.get("workflow_name") or "")
    return form.source_model_of(parse_params(row.get("params_json"))) if form else None


def model_matching_the_source(row: dict) -> str:
    source_model = _source_model_of(row)
    if source_model:
        return source_model["model"]
    checkpoint = parse_params(row.get("params_json")).get("checkpoint")
    if isinstance(checkpoint, str) and checkpoint:
        return checkpoint
    return WORKFLOW_REGISTRY[ENHANCE_WORKFLOW].default_params()["checkpoint"]


def _takes_the_settings(row: dict) -> bool:
    return media_type_of_row(row) == MediaType.IMAGE and is_enhanceable_row(row)


def models_matching_the_sources(rows) -> frozenset[str]:
    return frozenset(model_matching_the_source(row) for row in rows if _takes_the_settings(row))


def models_matching_a_folders_sources(folder) -> frozenset[str] | None:
    if folder is None:
        return None
    models: set[str] = set()
    for row in rows_under(folder):
        if _takes_the_settings(row):
            models.add(model_matching_the_source(row))
            if len(models) > 1:
                return None
    return frozenset(models)


class RecencyPart(NamedTuple):
    prompt_id: str | None
    frames_held: tuple[str, ...]
    asked: tuple[int, str] | None
    enhances: str | None
    enhances_the_holder_of: str | None
    finished: str | None
    run_id: object
    enhanced_before: tuple[tuple[object, object], ...]


def recency_part(row: dict) -> RecencyPart:
    enhances = enhances_the_holder_of = None
    if (row.get("workflow_name") or "") == ENHANCE_WORKFLOW:
        enhances = row.get("enhance_of") or None
        if enhances is None:
            enhances_the_holder_of = frame_name(
                parse_params(row.get("params_json")).get("input_image")) or None
    return RecencyPart(
        row.get("prompt_id"),
        (frame_names_of(row.get("output_files"))
         if media_type_of_row(row) == MediaType.IMAGE else ()),
        ((row["id"], row["created_at"])
         if isinstance(row.get("id"), int) and row.get("created_at") else None),
        enhances, enhances_the_holder_of, row.get("completed_at"), row.get("id"),
        tuple((entry.get("finished_at"), entry.get("run_id"))
              for entry in parse_file_list(row.get("enhance_history"))
              if isinstance(entry, dict)),
    )


def enhancement_recency(rows, part_of=recency_part) -> dict[str, tuple[datetime, int]]:
    parts = [part_of(row) for row in rows]
    holders: dict[str, str] = {}
    for part in parts:
        for name in part.frames_held:
            holders.setdefault(name, part.prompt_id)
    recency: dict[str, tuple[datetime, int]] = {}
    asked: list[tuple[int, str]] = []

    def asked_around(run_id):
        if not asked:
            asked.extend(sorted(part.asked for part in parts if part.asked is not None))
        if not asked:
            return None
        return asked[min(bisect_left(asked, (run_id,)), len(asked) - 1)][1]

    def note(prompt_id, finished, run_id):
        if isinstance(run_id, int):
            recency[prompt_id] = max(recency.get(prompt_id, (BEFORE_EVERY_RECORD, 0)),
                                     (moment_of(finished or asked_around(run_id)), run_id))

    for part in parts:
        target = part.enhances or (holders.get(part.enhances_the_holder_of)
                                   if part.enhances_the_holder_of else None)
        if target is not None and target != part.prompt_id:
            note(target, part.finished, part.run_id)
        for finished_at, run_id in part.enhanced_before:
            note(part.prompt_id, finished_at, run_id)
    return recency



def rows_awaiting_enhancement(folder_rows, enhance_rows) -> list[dict]:
    in_flight_ids, in_flight_names = _LAST_ENHANCES_IN_FLIGHT.of(enhance_rows, _enhances_in_flight)
    awaiting = []
    for row in folder_rows:
        if not _takes_the_settings(row) or is_enhanced_row(row):
            continue
        if row.get("prompt_id") in in_flight_ids:
            continue
        if in_flight_names.intersection(frame_names_of(row.get("output_files"))):
            continue
        awaiting.append(row)
    return awaiting


def enhance_params_for(row: dict, settings: EnhanceSettings | None = None) -> dict | None:
    if media_type_of_row(row) != MediaType.IMAGE:
        return _video_enhance_params(row)
    files = original_files_of(row) or row_output_files(row)
    input_ref = output_file_reference(files)
    if input_ref is None:
        return None
    params = dict(WORKFLOW_REGISTRY[ENHANCE_WORKFLOW].default_params())
    src = parse_params(row.get("params_json"))
    params["input_image"] = input_ref
    params["positive_prompt"] = src.get("positive_prompt") or row.get("positive_prompt") or ""
    params["negative_prompt"] = src.get("negative_prompt") or row.get("negative_prompt") or ""
    chosen = settings.params if settings else {}
    source_model = _source_model_of(row)
    if chosen.get("checkpoint", MATCH_SOURCE_MODEL) == MATCH_SOURCE_MODEL:
        params["checkpoint"] = model_matching_the_source(row)
        if source_model:
            params["source_model"] = source_model
            params.update({key: source_model["params"][key] for key in _SAMPLING_OF_THE_SOURCE})
    params.update({key: value for key, value in chosen.items() if key in ENHANCE_SETTING_KEYS
                   and not (key == "checkpoint" and value == MATCH_SOURCE_MODEL)})
    return params


def _video_enhance_params(row: dict) -> dict | None:
    files = row_output_files(row)
    if not files:
        return None
    return {"video_file": files[0], "made_by_workflow": row.get("workflow_name") or "",
            "flick": is_a_flick(row)}


def fix_params_for(row: dict, parts, settings: EnhanceSettings | None = None) -> dict | None:
    wanted = fixable_parts(parts)
    if not wanted:
        return None
    newest = next((lvl for lvl in enhancement_versions(row)
                   if not lvl.is_original and lvl.params), None)
    base = EnhanceSettings(params=dict(newest.params)) if newest is not None else settings
    params = enhance_params_for(row, base)
    if params is None:
        return None
    configured = detail_fixes_of(settings.params if settings else {})
    already = detail_fixes_of(newest.params) if newest is not None else {}
    params["enhance_detail_fixes"] = dict(already, **{
        part.name: (min(round(already[part.name] + FIX_STEP, 2), FIX_MAX)
                    if part.name in already
                    else configured.get(part.name, DEFAULT_FIX_DENOISE))
        for part in wanted})
    asked = {part.name for part in wanted}
    carried = (newest.params.get("enhance_fix_prompts") if newest is not None else None) or {}
    given = (settings.params.get("enhance_fix_prompts") if settings else None) or {}
    params["enhance_fix_prompts"] = {
        **{name: prompts for name, prompts in carried.items() if name not in asked},
        **{name: prompts for name, prompts in given.items() if name in asked},
    }
    return params


def enhance_file_stem() -> str:
    prefix = WORKFLOW_REGISTRY[ENHANCE_WORKFLOW].default_params().get(
        "filename_prefix", "")
    return str(prefix).rsplit("/", 1)[-1]


def is_enhance_product_row(row: dict) -> bool:
    if row.get("source") == GenerationSource.BASE_RENDER:
        return False
    if original_files_of(row) or parse_file_list(row.get("enhance_history")):
        return False
    files = row_output_files(row)
    if not files:
        return False
    stem = enhance_file_stem()
    return all((f.get("filename") or "").startswith(f"{stem}_") for f in files)


def enhance_version_params(row: dict) -> dict:
    params = parse_params(row.get("params_json"))
    version = version_settings(params)
    for key, value in graph_version_params(row, ENHANCE_SETTING_KEYS).items():
        version.setdefault(key, value)
    return version
