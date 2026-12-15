from __future__ import annotations

import contextlib
import functools
import json
import logging
import math
import shutil
import subprocess
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app_support.comfy_file_refs import TEMP_TAG, split_annotation
from app_support.gallery_rows import source_of
from app_support.subprocess_utils import hidden_subprocess_kwargs
from PIL import Image
from shared_ui.geometry import geometry_of_size

from origenerator.box_breaks import BOX_BREAK
from origenerator.comfy_graph import (
    audio_params,
    clip_prompt_nodes,
    conditioning_node,
    driving_video_params,
    empty_latent,
    follow,
    graph_model_params,
    guidance_params,
    input_image_name,
    texts_read,
)
from origenerator.db import Database, NewGeneration
from origenerator.gallery import (
    ENHANCE_WORKFLOW,
    media_type_of_row,
    output_file_path,
    parse_params,
    row_output_files,
    workflow_output_type,
)
from origenerator.gallery.moments import stored_stamp
from origenerator.gallery.output import place_of_its_own
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.library_filing import run_that_saved
from origenerator.media import MediaType, media_type_from_filename, sibling_of_type
from origenerator.one_look import is_file, looking_once
from origenerator.output_places import OutputPlaces
from origenerator.record_fold import file_key, fold_record_into, lanes_owed
from origenerator.thumbnail import animate_if_video, generate_thumbnail
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.base import SOURCE_MODEL_PREFIX, silent_copies_of
from origenerator.workflows.pose_transfer import POSE_TRANSFER, settings_the_graph_ran_with

logger = logging.getLogger(__name__)



def _workflow_name_by_filename_prefix() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for name, wf in WORKFLOW_REGISTRY.items():
        prefix = wf.default_params().get("filename_prefix", "")
        base = prefix.rsplit("/", 1)[-1]
        if base:
            mapping[base] = name
    return mapping


def infer_workflow_name(filename: str) -> str | None:
    best_prefix = ""
    best_name = None
    for prefix, name in _workflow_name_by_filename_prefix().items():
        if filename.startswith(prefix) and len(prefix) > len(best_prefix):
            best_prefix = prefix
            best_name = name
    return best_name


@looking_once
def import_comfyui_output(places: OutputPlaces, db: Database, thumb_dir: Path, *,
                          saved_before: float = math.inf) -> int:
    imported = 0
    existing, videos_held = _files_already_held(db)
    runs = db.prompt_ids() | db.deleted_prompt_ids()

    for fpath, subfolder in places.files():
        output_type = media_type_from_filename(fpath.name)
        if output_type is None:
            continue
        if (output_type == MediaType.VIDEO
                and sibling_of_type(fpath, MediaType.IMAGE) is not None):
            continue
        # ComfyUI's VHS_VideoCombine writes one sidecar image per video
        play_path = fpath
        if output_type == MediaType.IMAGE:
            sibling_video = sibling_of_type(fpath, MediaType.VIDEO)
            if sibling_video is not None:
                play_path = sibling_video

        entry = {"filename": play_path.name, "subfolder": subfolder, "type": "output"}
        if _record_key(entry) in existing or _sidecar_key(entry) in videos_held:
            continue

        saved_at = fpath.stat().st_mtime
        if saved_at > saved_before:
            continue
        graph = graph_in_file(fpath, fpath.suffix.lower())
        if run_that_saved(graph, places) in runs:
            continue
        metadata = _extract_metadata(fpath, graph, media_type_from_filename(play_path.name))
        prompt_id = str(uuid.uuid4())
        filed = datetime.fromtimestamp(saved_at, tz=UTC)

        thumb_path = None
        try:
            thumb_path = str(
                generate_thumbnail(fpath, output_type, thumb_dir, name=prompt_id)
            )
        except Exception as e:
            logger.warning("Thumbnail failed for %s: %s", fpath, e)
        animate_if_video(play_path, thumb_dir, name=prompt_id)

        db.insert_generation(NewGeneration(
            prompt_id=prompt_id,
            workflow_name=metadata.get("workflow_name", "unknown"),
            workflow_version=metadata.get("workflow_version", "imported"),
            positive_prompt=metadata.get("positive_prompt"),
            negative_prompt=metadata.get("negative_prompt"),
            seed=metadata.get("seed"),
            params_json=json.dumps(metadata.get("params", {})),
            workflow_json=json.dumps(metadata.get("prompt_data", {})),
            source=GenerationSource.IMPORTED,
            created_at=stored_stamp(filed),
        ))
        db.update_generation(
            prompt_id,
            status=GenerationStatus.COMPLETED,
            output_files=json.dumps([entry]),
            thumbnail_path=thumb_path,
            completed_at=filed.isoformat(),
        )
        existing.add(_record_key(entry))
        imported += 1

    return imported


def merge_video_sidecar_rows(db: Database) -> int:
    rows = db.list_generations()
    video_by_key: dict[tuple[str, str], dict] = {}
    for row in rows:
        if video := _first_file_if(row_output_files(row), MediaType.VIDEO):
            video_by_key[_sidecar_key(video)] = row

    merged = 0
    for row in rows:
        image = _first_file_if(row_output_files(row), MediaType.IMAGE)
        if image is None:
            continue
        video = video_by_key.pop(_sidecar_key(image), None)
        if video is None:
            continue
        db.update_generation(row["prompt_id"], output_files=video["output_files"])
        db.delete_generation(video["prompt_id"])
        merged += 1
    return merged


def first_frames_filed_apart_from_their_videos(rows: list[dict]) -> list[dict]:
    graphs_by_video_stem: dict[str, list[dict]] = {}
    for row in rows:
        video = _first_file_if(row_output_files(row), MediaType.VIDEO)
        if video and (graph := graph_of(row)):
            graphs_by_video_stem.setdefault(Path(video["filename"]).stem, []).append(graph)
    return [
        row for row in rows
        if source_of(row) == GenerationSource.IMPORTED
        and len(files := row_output_files(row)) == 1
        and (image := _first_file_if(files, MediaType.IMAGE))
        and graph_of(row) in graphs_by_video_stem.get(Path(image["filename"]).stem, [])
    ]


def _first_file_if(files: list[dict], media_type: MediaType) -> dict | None:
    if files and media_type_from_filename(files[0].get("filename", "")) == media_type:
        return files[0]
    return None


def _sidecar_key(file_entry: dict) -> tuple[str, str]:
    placed = place_of_its_own(file_entry)
    if placed:
        return str(Path(placed).parent), Path(placed).stem
    return (file_entry.get("subfolder", ""), Path(file_entry.get("filename", "")).stem)


def merge_silent_copy_rows(db: Database, *, send_down) -> int:
    rows = db.list_generations()
    video_by_copy_key: dict[tuple[str, str], dict] = {}
    for row in rows:
        files = row_output_files(row)
        if row.get("source") != GenerationSource.IMPORTED and files:
            for copy in silent_copies_of(files[:1]):
                video_by_copy_key[_sidecar_key(copy)] = row

    merged = 0
    for row in rows:
        files = row_output_files(row)
        if row.get("source") != GenerationSource.IMPORTED or len(files) != 1:
            continue
        video = video_by_copy_key.get(_sidecar_key(files[0]))
        if video is None:
            continue
        try:
            for lane in lanes_owed(row, video):
                send_down(video, lane)
        except Exception:
            logger.warning("Could not send %s where its soundless copy had gone; "
                           "the copy waits for the next upkeep",
                           video["prompt_id"], exc_info=True)
            continue
        _fold_silent_copy(db, row, video, rows)
        merged += 1
    return merged


def _each_audio_version_and_the_videos_of_its_name(rows: list[dict]):
    videos: dict[str, list[dict]] = {}
    for row in rows:
        if graph_of(row) and (video := _first_file_if(row_output_files(row), MediaType.VIDEO)):
            videos.setdefault(video["filename"], []).append(row)
    for row in rows:
        files = row_output_files(row)
        if source_of(row) != GenerationSource.IMPORTED or len(files) != 1 or graph_of(row):
            continue
        for silent in silent_copies_of(files):
            yield row, silent, videos.get(silent["filename"], [])


def fold_audio_versions_into_their_videos(db: Database) -> int:
    rows = db.list_generations()
    folded = 0
    for row, silent, videos in _each_audio_version_and_the_videos_of_its_name(rows):
        beside_it = [v for v in videos if file_key(row_output_files(v)[0]) == file_key(silent)]
        if not beside_it or len(row_output_files(beside_it[-1])) != 1:
            continue
        video = beside_it[-1]
        db.update_generation(video["prompt_id"],
                             output_files=json.dumps([*row_output_files(row), silent]))
        fold_record_into(db, rows, row, video)
        db.delete_generation(row["prompt_id"])
        folded += 1
    return folded


def _fold_silent_copy(db: Database, copy: dict, video: dict, rows: list[dict]) -> None:
    listed = row_output_files(video)
    listed_names = {f.get("filename") for f in listed}
    unlisted = [c for c in silent_copies_of(listed[:1]) if c["filename"] not in listed_names]
    db.update_generation(video["prompt_id"], output_files=json.dumps(listed + unlisted))
    fold_record_into(db, rows, copy, video)
    db.delete_generation(copy["prompt_id"])


@looking_once
def backfill_shared_thumbnails(db: Database, places: OutputPlaces, thumb_dir: Path) -> int:
    rows = db.list_generations()
    owners = Counter(r["thumbnail_path"] for r in rows if r.get("thumbnail_path"))
    repaired = 0
    for row in rows:
        thumb = row.get("thumbnail_path")
        if not thumb:
            continue
        if owners[thumb] == 1 and is_file(thumb):
            continue
        fresh = _render_row_thumbnail(row, places, thumb_dir)
        if fresh is not None:
            db.update_generation(row["prompt_id"], thumbnail_path=str(fresh))
            repaired += 1
    return repaired


def _render_row_thumbnail(row: dict, places: OutputPlaces, thumb_dir: Path) -> Path | None:
    files = row_output_files(row)
    if not files:
        return None
    first = files[0]
    media = media_type_from_filename(first.get("filename", ""))
    if media is None:
        return None
    source = output_file_path(first, places)
    if not source.exists():
        return None
    try:
        return generate_thumbnail(source, media, thumb_dir, name=row["prompt_id"])
    except Exception as e:
        logger.warning("Thumbnail repair failed for %s: %s", source, e)
        return None


def backfill_import_workflows(db: Database) -> int:
    updated = 0
    for row in db.list_generations():
        filed = row.get("workflow_name")
        kind = media_type_of_row(row)
        if filed != "unknown" and (source_of(row) != GenerationSource.IMPORTED
                                   or _could_have_made(filed, kind)):
            continue
        files = row_output_files(row)
        name = _workflow_that_made(files[0].get("filename", "") if files else "",
                                   graph_of(row), kind)
        if name != filed:
            db.set_workflow_name(row["prompt_id"], name)
            updated += 1
    return updated


def refile_enhancements_another_workflow_made(db: Database) -> int:
    refiled = 0
    for row in db.list_generations():
        if row.get("workflow_name") != ENHANCE_WORKFLOW:
            continue
        graph = graph_of(row)
        name = _reconciled(ENHANCE_WORKFLOW, _workflow_from_nodes(graph) if graph else None,
                           media_type_of_row(row))
        if name != ENHANCE_WORKFLOW:
            db.set_workflow_name(row["prompt_id"], name)
            refiled += 1
    return refiled


def _settings_of_the_video_each_audio_version_is_of(rows: list[dict]) -> dict[str, dict]:
    settings = {}
    for row, _silent, videos in _each_audio_version_and_the_videos_of_its_name(rows):
        of_its_workflow = [v for v in videos if v["workflow_name"] == row["workflow_name"]]
        if len(of_its_workflow) == 1:
            settings[row["prompt_id"]] = parse_params(of_its_workflow[0].get("params_json"))
    return settings


def backfill_import_params(db: Database, places: OutputPlaces) -> int:
    updated = 0
    rows = db.list_generations()
    from_its_video = _settings_of_the_video_each_audio_version_is_of(rows)
    for row in rows:
        if source_of(row) != GenerationSource.IMPORTED:
            continue
        params = parse_params(row.get("params_json"))
        stated = _graph_params(graph_of(row))
        if not (_states_its_size(params) or _states_its_size(stated)):
            stated.update(_size_from_its_own_file(_first_output_path(row, places),
                                    row.get("workflow_name") or ""))
        stated = {**from_its_video.get(row["prompt_id"], {}), **stated}
        read = {**stated, **params}
        if stated.get(POSE_TRANSFER):
            read.pop("input_image", None)
        if read == params:
            continue
        db.set_params_json(row["prompt_id"], json.dumps(read))
        updated += 1
    return updated


def say_geometry_in_every_import(db: Database) -> int:
    moved = 0
    for row in db.list_generations():
        params = parse_params(row.get("params_json"))
        if row.get("source") != GenerationSource.IMPORTED or _RECORDED_BEFORE_ITS_NAME not in params:
            continue
        geometry = params.pop(_RECORDED_BEFORE_ITS_NAME)
        db.set_params_json(row["prompt_id"], json.dumps({RECORDED_GEOMETRY: geometry, **params}))
        moved += 1
    return moved


def backfill_imported_video_seeds(db: Database) -> int:
    updated = 0
    for row in db.list_generations():
        params = parse_params(row.get("params_json"))
        if row.get("source") != GenerationSource.IMPORTED or "noise_seed" not in params:
            continue
        graph = graph_of(row)
        seed = _sampler_settings(graph)[0] if graph else None
        if seed is None or params["noise_seed"] == seed:
            continue
        params["noise_seed"] = seed
        db.set_params_json(row["prompt_id"], json.dumps(params))
        updated += 1
    return updated


def _first_output_path(row: dict, places: OutputPlaces) -> Path:
    files = row_output_files(row)
    return output_file_path(files[0] if files else {}, places)


def _files_already_held(db: Database) -> tuple[set[str], set[tuple[str, str]]]:
    held, videos = set(), set()
    for files_json in db.output_files_of_every_row():
        with contextlib.suppress(json.JSONDecodeError, KeyError):
            files = json.loads(files_json)
            held.update(_record_key(f) for f in files)
            if video := _first_file_if(files, MediaType.VIDEO):
                videos.add(_sidecar_key(video))
    return held, videos


def _record_key(entry: dict) -> str:
    sub, name = entry.get("subfolder", ""), entry.get("filename", "")
    return f"{sub}/{name}" if sub else name


def graph_of(row: dict) -> dict:
    return graph_from_text(row.get("workflow_json") or "")


def graph_from_text(text: str) -> dict:
    # ComfyUI's VHS_VideoCombine stores the graph as a JSON string of the object, so decode until a dict
    try:
        data = json.loads(text)
        if isinstance(data, str):
            data = json.loads(data)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _probe_video(fpath: Path) -> dict:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", str(fpath)],
            capture_output=True, text=True, timeout=30, check=False,
            **hidden_subprocess_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    return graph_from_text(proc.stdout)


def _video_prompt_graph(fpath: Path) -> dict:
    tags = (_probe_video(fpath).get("format", {}) or {}).get("tags", {})
    prompt = tags.get("prompt")
    return graph_from_text(prompt) if prompt else {}


def _media_size(fpath: Path) -> tuple[int, int] | None:
    if media_type_from_filename(fpath.name) == MediaType.VIDEO:
        frames = next((stream for stream in _probe_video(fpath).get("streams", [])
                       if stream.get("codec_type") == "video"), {})
        width, height = frames.get("width"), frames.get("height")
        return (width, height) if isinstance(width, int) and isinstance(height, int) else None
    try:
        with Image.open(fpath) as image:
            return image.size
    except (OSError, ValueError):
        return None


def graph_in_file(fpath: Path, suffix: str) -> dict:
    if suffix == ".png":
        try:
            prompt_str = Image.open(fpath).info.get("prompt")
        except Exception:
            return {}
        return graph_from_text(prompt_str) if prompt_str else {}
    if media_type_from_filename(fpath.name) == MediaType.VIDEO:
        return _video_prompt_graph(fpath)
    return {}


def _prompt_texts(graph: dict) -> tuple[str | None, str | None]:
    def text_of(node):
        texts = texts_read(graph, node)
        return BOX_BREAK.join(texts) if texts else None

    positive, negative = clip_prompt_nodes(graph)
    return text_of(positive), text_of(negative)


def _size_params(graph: dict) -> dict:
    conditioning = conditioning_node(graph)
    if conditioning is not None:
        inputs = conditioning.get("inputs", {})
        return {
            dst: inputs[src]
            for src, dst in (("width", "width"), ("height", "height"),
                             ("length", "frame_count"))
            if isinstance(inputs.get(src), int)
        }
    latent = empty_latent(graph)
    return {} if latent is None else _scalars(latent["inputs"])


def _input_image_params(graph: dict) -> dict:
    name = input_image_name(graph)
    return {} if name is None else {"input_image": name}


def _sampler_settings(graph: dict) -> tuple[int | None, dict]:
    skip = {id(node) for node in _refine_passes(graph)}
    seed = None
    params: dict = {}
    for node in graph.values():
        class_type = node.get("class_type", "")
        inputs = node.get("inputs", {})

        if class_type == "KSampler":
            if id(node) in skip:
                continue
            if isinstance(inputs.get("seed"), int):
                seed = inputs["seed"]
            params.update(_scalars(inputs))

        if class_type == "KSamplerAdvanced":
            noise_seed = inputs.get("noise_seed")
            if isinstance(noise_seed, int) and (
                    seed is None or inputs.get("add_noise") == "enable"):
                seed = noise_seed
            params.update(_scalars(inputs))
    if seed is not None and "noise_seed" in params:
        params["noise_seed"] = seed
    return seed, params


def _refine_passes(graph: dict) -> list[dict]:
    def is_refinement(node: dict) -> bool:
        source = follow(graph, node.get("inputs", {}).get("latent_image"))
        return bool(source) and source.get("class_type") == "VAEEncode"

    samplers = [n for n in graph.values() if n.get("class_type") == "KSampler"]
    refinements = [n for n in samplers if is_refinement(n)]
    return refinements if len(refinements) < len(samplers) else []


def _scalars(inputs: dict) -> dict:
    return {k: v for k, v in inputs.items() if isinstance(v, (int, float, str, bool))}


_GRAPH_SIGNATURES = (
    ("minimax_h3_i2v", (frozenset({"MiniMaxH3ImageToVideo", "LoadImage"}),)),
    ("minimax_h3_t2v", (frozenset({"MiniMaxH3ImageToVideo"}),)),
    ("ltx25_i2v", (frozenset({"LTXVImgToVideoInplace", "LoadImage"}),)),
    ("ltx25_t2v", (frozenset({"EmptyLTXVLatentVideo"}),)),
    ("wan22_t2v", (frozenset({"EmptyHunyuanLatentVideo", "VHS_VideoCombine"}),)),
    ("wan22_animate", (frozenset({"WanAnimateToVideo"}),)),
    ("wan22_flf2v_loop", (frozenset({"WanFirstLastFrameToVideo"}),)),
    ("wan22_i2v", (frozenset({"WanImageToVideo"}),)),
    ("wan22_t2i", (frozenset({"EmptyHunyuanLatentVideo", "SaveImage"}),)),
    ("flux_t2i_upscaled", (frozenset({"FluxGuidance"}),
                           frozenset({"UnetLoaderGGUF", "DualCLIPLoader"}))),
    ("krea2_t2i", (frozenset({"CLIPLoader", "EmptyLatentImage"}),)),
    ("sdxl_t2i", (frozenset({"CheckpointLoaderSimple"}),)),
)


def _workflow_from_nodes(graph: dict) -> str | None:
    if any(str(node_id).startswith(SOURCE_MODEL_PREFIX) for node_id in graph):
        return ENHANCE_WORKFLOW
    node_types = {n.get("class_type") for n in graph.values()}
    return next(
        (name for name, signatures in _GRAPH_SIGNATURES
         if any(signature <= node_types for signature in signatures)),
        None,
    )


@functools.cache
def _own_graph_reads_as(name: str) -> str | None:
    workflow = WORKFLOW_REGISTRY[name]
    return _workflow_from_nodes(workflow.build_api_payload(dict(workflow.default_params())))


def _could_have_made(workflow_name: str | None, kind: MediaType | None) -> bool:
    return workflow_name is not None and not (
        kind == MediaType.VIDEO and workflow_output_type(workflow_name) == MediaType.IMAGE)


def _workflow_that_made(filename: str, graph: dict, kind: MediaType | None) -> str:
    guess = infer_workflow_name(filename)
    filed = guess if _could_have_made(guess, kind) else "unknown"
    return _reconciled(filed, _workflow_from_nodes(graph), kind) if graph else filed


def _reconciled(filename_guess: str, graph_read: str | None, kind: MediaType | None) -> str:
    if not _could_have_made(graph_read, kind):
        return filename_guess
    if filename_guess in WORKFLOW_REGISTRY and _own_graph_reads_as(filename_guess) == graph_read:
        return filename_guess
    return graph_read


def _extract_metadata(fpath: Path, graph: dict, kind: MediaType | None = None) -> dict:
    kind = kind or media_type_from_filename(fpath.name)
    workflow_name = _workflow_that_made(fpath.name, graph, kind)
    result: dict = {
        "workflow_name": workflow_name,
        "workflow_version": "imported",
        "positive_prompt": None,
        "negative_prompt": None,
        "seed": None,
        "params": {},
        "prompt_data": {},
    }

    if not graph:
        result["params"] = _size_from_its_own_file(fpath, workflow_name)
        return result

    params = _graph_params(graph)
    if "width" not in params:
        params = {**_size_from_its_own_file(fpath, workflow_name), **params}
    result.update(
        prompt_data=graph,
        positive_prompt=params.get("positive_prompt"),
        negative_prompt=params.get("negative_prompt"),
        seed=params.get("seed"),
        params=params,
    )
    return result


RECORDED_GEOMETRY = "geometry"
_RECORDED_BEFORE_ITS_NAME = "orientation"


def _states_its_size(params: dict) -> bool:
    return "width" in params or RECORDED_GEOMETRY in params


def _size_from_its_own_file(fpath: Path, workflow_name: str) -> dict:
    workflow = WORKFLOW_REGISTRY.get(workflow_name)
    if workflow is not None and "width" not in workflow.default_params():
        return {}
    size = _media_size(fpath)
    if size is None:
        return {}
    width, height = size
    if workflow is None:
        return {RECORDED_GEOMETRY: geometry_of_size(width, height)}
    return {"width": width, "height": height}


def _graph_params(graph: dict) -> dict:
    seed, sampler_params = _sampler_settings(graph)
    positive, negative = _prompt_texts(graph)
    stated = (("positive_prompt", positive), ("negative_prompt", negative), ("seed", seed))
    read = {
        **_size_params(graph),
        **(settings_the_graph_ran_with(graph) or _input_image_params(graph)),
        **driving_video_params(graph),
        **sampler_params,
        **guidance_params(graph),
        **graph_model_params(graph),
        **audio_params(graph),
        **{key: value for key, value in stated if value is not None},
    }
    return {key: value for key, value in read.items() if not _names_comfyuis_own_copy(value)}


def _names_comfyuis_own_copy(value) -> bool:
    return isinstance(value, str) and split_annotation(value)[1] == TEMP_TAG
