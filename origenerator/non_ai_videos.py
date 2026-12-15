from __future__ import annotations

import itertools
import json
import os
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path, PurePosixPath

from app_support import cut_sessions, favorites, library_layout, library_plays, video_ids
from app_support.mirrored_tree import filed_record
from app_support.video_names import (
    clip_title,
    could_be_finished,
    full_video_id_of,
    origin_stem,
)

from origenerator import config, content
from origenerator.full_videos import SECONDS_INTO_FULL_VIDEO_KEY
from origenerator.gallery.output import item_type_of
from origenerator.generation_state import GenerationSource, GenerationStatus, made_by_no_model
from origenerator.media import ItemType, MediaType, media_type_from_filename
from origenerator.one_at_a_time import WAIT_S
from origenerator.output_files import library_paths_in
from origenerator.outside_videos import (
    VIDEOS_PER_WRITE,
    Made,
    made_at,
    recorded_fields,
    turn_at,
)
from origenerator.published_actions import publish
from origenerator.record_fold import fold_record_into
from origenerator.scene_versions import group_the_versions
from origenerator.thumbnail import generate_animated_thumbnail, generate_thumbnail
from origenerator.workflows.non_ai import (
    FOLDER_KEY,
    TITLE_KEY,
    VERSION_GROUP_KEY,
    VIDEO_ID_KEY,
    NonAiWorkflow,
    folder_named,
    folder_of_what_is_filed_at,
    non_ai_workflow,
)


@dataclass(frozen=True)
class NonAiPlaces:
    library: Path
    thumb_dir: Path
    cut_sessions: Path

    @property
    def records(self) -> Path:
        return self.library / library_layout.METADATA

    def found(self) -> Iterator[tuple[Path, str]]:
        return ((video, folder_of_what_is_filed_at(filed)) for video, filed in played_from(self.library)
                if not filed.made_by_a_model)

    def record_of(self, video: Path) -> dict:
        return filed_record(video, self.records)


def played_from(library: Path) -> Iterator[tuple[Path, library_layout.Place]]:
    _one_flick, many_flicks = content.genau_flick_words()
    there = [video for item_type in (library_layout.VIDEOS, many_flicks)
             for stage in library_plays.folders_played(library, item_type) for video in finished_videos_under(stage)]
    for video in library_plays.played(there):
        filed = library_layout.place_filed_at(video)
        if filed is not None:
            yield video, filed


def vr_folders_in(library: Path) -> list[Path]:
    _one_flick, many_flicks = content.genau_flick_words()
    return [library_plays.folders_played(library, item_type)[1] / library_layout.VR
            for item_type in (library_layout.VIDEOS, many_flicks)]


def places_here() -> NonAiPlaces:
    return NonAiPlaces(config.LIBRARY_ROOT, config.THUMB_DIR,
                       cut_sessions.folder_in(config.project_dir("genaumacher")))


def scan_in_turn(db, places: NonAiPlaces, *, wait_s: float = WAIT_S) -> int:
    with turn_at(db, wait_s=wait_s).taken() as ours:
        return scan(db, places) if ours else 0


def scan(db, places: NonAiPlaces, *, videos_per_write: int = VIDEOS_PER_WRITE) -> int:
    follow_enhanced_copies(db)
    held = db.library_paths() | db.trashed_library_paths()
    new = ((video, folder) for video, folder in places.found() if str(video) not in held)
    brought_in = 0
    for batch in itertools.batched((row_bringing_in(video, folder, places.thumb_dir)
                                    for video, folder in new),
                                   videos_per_write):
        db.insert_rows(list(batch))
        brought_in += len(batch)
    _take_up_the_records(db, places)
    folded = _fold_moved_videos_into_their_items(db)
    if folded:
        _take_up_the_records(db, places)
    group_the_versions(db)
    name_the_videos(db, places)
    return brought_in - folded


def follow_enhanced_copies(db) -> int:
    enhanced_copies_in = cache(_enhanced_copies_in)
    rows = [row for row in db.list_generations() if made_by_no_model(row)]
    item_naming = {video: row for row in rows for video in library_paths_in(row["output_files"])}
    followed = folded = 0
    for row in rows:
        files = json.loads(row["output_files"] or "[]")
        now = json.dumps([_the_copy_that_plays(entry, enhanced_copies_in) for entry in files])
        if json.loads(now) == files:
            continue
        for already_its_own_item in _items_naming_only(library_paths_in(now), item_naming, row):
            _put_in_folder(db, row, json.loads(already_its_own_item["params_json"])[FOLDER_KEY])
            fold_record_into(db, rows, already_its_own_item, row)
            db.delete_generation(already_its_own_item["prompt_id"])
            folded += 1
        db.update_generation(row["prompt_id"], output_files=now)
        followed += 1
    if folded:
        publish(db)
    return followed


def _items_naming_only(videos: set[str], item_naming: dict[str, dict], keeper: dict) -> list[dict]:
    others = {item_naming[video]["prompt_id"]: item_naming[video] for video in videos
              if video in item_naming and item_naming[video]["prompt_id"] != keeper["prompt_id"]}
    return [other for other in others.values() if library_paths_in(other["output_files"]) <= videos]


def _fold_moved_videos_into_their_items(db) -> int:
    rows = db.list_generations()
    gone, there = _items_by_what_names_their_video(rows)
    moved = _one_to_one((gone[name], folded) for name, folded in there.items() if name in gone)
    for keeper, folded in moved:
        _take_the_place_of(db, keeper, folded)
        fold_record_into(db, rows, folded, keeper)
        db.delete_generation(folded["prompt_id"])
    if moved:
        publish(db)
    return len(moved)


def _items_by_what_names_their_video(rows) -> tuple[dict, dict]:
    gone, there = defaultdict(list), defaultdict(list)
    for row in rows:
        if not made_by_no_model(row):
            continue
        files = library_paths_in(row["output_files"])
        side = there if any(Path(video).exists() for video in files) else gone
        given = json.loads(row["params_json"]).get(VIDEO_ID_KEY)
        names = {("id", given)} if given else set()
        names |= {("made as", _kept_among(video), origin_stem(Path(video).stem)) for video in files}
        for name in names:
            side[name].append(row)
    return _named_once(gone), _named_once(there)


def _kept_among(video: str) -> str | None:
    filed = library_layout.place_filed_at(Path(video))
    return filed.item_type if filed else None


def _one_to_one(pairs) -> list[tuple[dict, dict]]:
    keepers, folding, kept = set(), set(), []
    for keeper, folded in pairs:
        if keeper["prompt_id"] not in keepers and folded["prompt_id"] not in folding:
            keepers.add(keeper["prompt_id"])
            folding.add(folded["prompt_id"])
            kept.append((keeper, folded))
    return kept


def _named_once(items: dict) -> dict:
    return {name: rows[0] for name, rows in items.items() if len(rows) == 1}


def _take_the_place_of(db, keeper: dict, folded: dict) -> None:
    db.update_generation(keeper["prompt_id"], output_files=folded["output_files"])
    _put_in_folder(db, keeper, json.loads(folded["params_json"])[FOLDER_KEY])


def _put_in_folder(db, row: dict, folder: str) -> None:
    params, workflow_name = json.loads(row["params_json"]), non_ai_workflow(folder_named(folder))
    if row["workflow_name"] == workflow_name and PurePosixPath(params.get(FOLDER_KEY, "")).is_relative_to(folder):
        return
    db.set_workflow_name(row["prompt_id"], workflow_name)
    db.set_params_json(row["prompt_id"], json.dumps({**params, FOLDER_KEY: folder}))


def _the_copy_that_plays(entry: dict, enhanced_copies_in: Callable[[Path], dict[Path, Path]]) -> dict:
    enhanced = _enhanced_version_that_plays_in_place_of(Path(entry["library_path"]), enhanced_copies_in)
    if enhanced is None:
        return entry
    return {**entry, "filename": enhanced.name, "library_path": str(enhanced)}


def _enhanced_version_that_plays_in_place_of(video: Path,
                                             enhanced_copies_in: Callable[[Path], dict[Path, Path]]) -> Path | None:
    filed = library_layout.place_filed_at(video)
    if filed is None or filed.stage != library_layout.ORIGINALS:
        return None
    among_the_enhanced = library_layout.filed_again(video, stage=library_layout.ENHANCED).parent
    return enhanced_copies_in(among_the_enhanced).get(video.with_suffix(""))


def _enhanced_copies_in(folder: Path) -> dict[Path, Path]:
    copies = sorted(copy for copy in folder.iterdir() if copy.is_file()) if folder.is_dir() else []
    return {original.with_suffix(""): copy for copy in copies
            if (original := library_layout.original_of(copy)) is not None}


def _take_up_the_records(db, places: NonAiPlaces) -> int:
    rows = db.list_generations()
    recorded = [(row, Path(video), places.record_of(Path(video)))
                for row in rows if made_by_no_model(row)
                for video in library_paths_in(row["output_files"])]
    item_of = {given: row["prompt_id"] for row, _video, record in recorded
               if (given := video_ids.recorded_id(record)) is not None}
    videos_cut_from = _VideosCutFrom(rows, item_of, places.cut_sessions)
    return sum(_take_up(db, row, record, videos_cut_from.item_of(row, video, record))
               for row, video, record in recorded)


class _VideosCutFrom:
    def __init__(self, rows: list[dict], item_of: dict[str, str], sessions: Path) -> None:
        self._item_of = item_of
        self._sessions = sessions
        videos = [(row["prompt_id"], Path(path)) for row in rows if item_type_of(row) is ItemType.VIDEO
                  for path in library_paths_in(row["output_files"])]
        given_of = {prompt_id: given for given, prompt_id in item_of.items()}
        self._videos = cut_sessions.VideosCutFrom.among(
            (prompt_id, path, given_of.get(prompt_id)) for prompt_id, path in videos)

    def item_of(self, row: dict, video: Path, record: dict) -> str | None:
        recorded = self._item_of.get(full_video_id_of(record))
        if recorded is not None or item_type_of(row) is not ItemType.FLICK:
            return recorded
        cut_from, _found = self._videos.named_by(cut_sessions.video_cut_into(video, self._sessions))
        return cut_from


def _take_up(db, row: dict, record: dict, cut_from: str | None) -> bool:
    linked = cut_from is not None and _take_up_the_link(db, row, record, cut_from)
    return _take_up_its_id_and_favorite(db, row, record) or linked


def _take_up_the_link(db, row: dict, record: dict, cut_from: str) -> bool:
    if row.get("trimmed_from") not in (None, "", cut_from):
        return False
    newly_linked = not row.get("trimmed_from")
    if newly_linked:
        db.set_cut_from(row["prompt_id"], cut_from)
    params = json.loads(row["params_json"])
    offset = (record.get("clip") or {}).get("scene_offset")
    start_unknown = SECONDS_INTO_FULL_VIDEO_KEY not in params and isinstance(offset, (int, float))
    if start_unknown:
        row["params_json"] = json.dumps({**params, SECONDS_INTO_FULL_VIDEO_KEY: offset})
        db.set_params_json(row["prompt_id"], row["params_json"])
    return newly_linked or start_unknown


def name_the_videos(db, places: NonAiPlaces) -> int:
    rows = [row for row in db.list_generations()
            if made_by_no_model(row) and library_paths_in(row["output_files"])]
    first_video = {row["prompt_id"]: Path(min(library_paths_in(row["output_files"]))) for row in rows}
    cuts_name = {row["prompt_id"]: clip_title(places.record_of(first_video[row["prompt_id"]])) for row in rows}
    group_of = {row["prompt_id"]: json.loads(row["params_json"]).get(VERSION_GROUP_KEY) or "" for row in rows}
    named_by_a_cut = {group_of[full]: cuts_name[row["prompt_id"]] for row in rows
                       if (full := row.get("trimmed_from")) in group_of and cuts_name[row["prompt_id"]]
                       and group_of[full]}
    renamed = 0
    for row in rows:
        group = group_of[row["prompt_id"]]
        name = (cuts_name[row["prompt_id"]] or named_by_a_cut.get(group) or group
                or first_video[row["prompt_id"]].stem)
        params = json.loads(row["params_json"])
        if params.get(TITLE_KEY) != name:
            db.set_params_json(row["prompt_id"], json.dumps({**params, TITLE_KEY: name}))
            renamed += 1
    return renamed


FAVORITE_TAKEN_UP_KEY = "favorite_taken_up"


def _take_up_its_id_and_favorite(db, row: dict, record: dict) -> bool:
    params = json.loads(row["params_json"])
    given = video_ids.recorded_id(record)
    new_favorite = favorites.is_favorite(record) and not params.get(FAVORITE_TAKEN_UP_KEY)
    recorded = {**params, **({VIDEO_ID_KEY: given} if given is not None else {}),
                **({FAVORITE_TAKEN_UP_KEY: True} if new_favorite else {})}
    changed = recorded != params
    if changed:
        row["params_json"] = json.dumps(recorded)
        db.set_params_json(row["prompt_id"], row["params_json"])
    if new_favorite:
        db.set_generation_favorite(row["prompt_id"], True)
    return changed


def finished_videos_under(folder: Path) -> list[Path]:
    return sorted(Path(where, name) for where, _folders, names in os.walk(folder) for name in names
                  if could_be_finished(name) and media_type_from_filename(name) == MediaType.VIDEO)


def row_bringing_in(video: Path, folder: str, thumb_dir: Path) -> dict:
    filed = datetime.fromtimestamp(video.stat().st_mtime, tz=UTC)
    prompt_id = str(uuid.uuid4())
    generate_animated_thumbnail(video, thumb_dir, name=prompt_id)
    return {
        **recorded_fields(GenerationSource.NON_AI,
                          non_ai_workflow(folder_named(folder)), {FOLDER_KEY: folder},
                          (made_at(Made(), filed), filed), action=None),
        "workflow_version": NonAiWorkflow.version, "status": GenerationStatus.COMPLETED,
        "workflow_json": "{}", "prompt_id": prompt_id,
        "output_files": json.dumps([{"filename": video.name, "library_path": str(video)}]),
        "thumbnail_path": str(generate_thumbnail(video, MediaType.VIDEO, thumb_dir,
                                                 name=prompt_id)),
    }
