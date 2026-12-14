from __future__ import annotations

import itertools
import json
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path, PurePosixPath

from app_support import favorites, library_layout, library_plays, video_ids
from app_support.mirrored_tree import filed_record, record_path
from app_support.video_names import (
    UPSCALE_SUFFIX,
    full_video_id_of,
    origin_stem,
    title_while_playing,
    version_group_of,
)

from origenerator import config, content
from origenerator.evolver_export import could_be_a_finished_video
from origenerator.generation_state import GenerationSource, GenerationStatus, made_by_no_model
from origenerator.media import MediaType, media_type_from_filename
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
    where_genaus_flicks_are_named_from,
)


@dataclass(frozen=True)
class Kept:
    folder: Path
    named_from: Path


@dataclass(frozen=True)
class NonAiPlaces:
    videos: Path
    thumb_dir: Path
    records: Path
    more: tuple[Kept, ...] = ()
    reorganized_library: Path | None = None

    @classmethod
    def in_a_reorganized_library(cls, library: Path, thumb_dir: Path) -> NonAiPlaces:
        return cls(videos=library / library_layout.ITEMS, thumb_dir=thumb_dir,
                   records=library / library_layout.METADATA, reorganized_library=library)

    @property
    def kept(self) -> tuple[Kept, ...]:
        return (Kept(self.videos, named_from=self.videos), *self.more)

    def found(self) -> Iterator[tuple[Path, str]]:
        if self.reorganized_library is not None:
            return _played_from_a_reorganized_library(self.reorganized_library)
        return ((video, video.parent.relative_to(kept.named_from).as_posix())
                for kept in self.kept for video in finished_videos_under(kept.folder))

    @property
    def libraries_elsewhere(self) -> tuple[Path, ...]:
        return tuple(kept.named_from for kept in self.more)

    def record_of(self, video: Path) -> dict:
        return filed_record(video, self.records, more_roots=self.libraries_elsewhere)


def _played_from_a_reorganized_library(library: Path) -> Iterator[tuple[Path, str]]:
    return ((video, folder_of_what_is_filed_at(filed)) for video, filed in played_from_a_reorganized_library(library)
            if not filed.made_by_a_model)


def played_from_a_reorganized_library(library: Path) -> Iterator[tuple[Path, library_layout.Place]]:
    _one_flick, many_flicks = content.genau_flick_words()
    there = [video for item_type in (library_layout.VIDEOS, many_flicks)
             for stage in library_plays.folders_played(library, item_type) for video in finished_videos_under(stage)]
    for video in library_plays.played(there):
        filed = library_layout.place_filed_at(video)
        if filed is not None:
            yield video, filed


def places_here() -> NonAiPlaces:
    if config.OUTPUT_PLACES.reorganized_library is not None:
        return NonAiPlaces.in_a_reorganized_library(config.OUTPUT_PLACES.reorganized_library, config.THUMB_DIR)
    return NonAiPlaces(videos=config.NON_AI_DIR, thumb_dir=config.THUMB_DIR,
                       records=config.VIDEO_RECORDS_DIR, more=more_places_here())


def more_places_here() -> tuple[Kept, ...]:
    vr = [] if config.VR_DIR is None else [Kept(config.VR_DIR, named_from=config.VR_DIR.parent.parent)]
    return (*vr, *(Kept(folder, named_from=where_genaus_flicks_are_named_from())
                   for folder in config.GENAU_FLICKS_NO_MODEL_MADE))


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
        names |= {("made as", origin_stem(Path(video).stem)) for video in files}
        for name in names:
            side[name].append(row)
    return _named_once(gone), _named_once(there)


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


def put_in_the_folders_their_homes_name(db, homes: Iterable[Path]) -> int:
    folder_at = {home: folder_of_what_is_filed_at(filed) for home in homes
                 if (filed := library_layout.place_filed_at(home)) is not None}
    return sum(_put_in_folder(db, row, folder_at[Path(video)])
               for row in db.list_generations() if made_by_no_model(row)
               for video in library_paths_in(row["output_files"]) if Path(video) in folder_at)


def _put_in_folder(db, row: dict, folder: str) -> bool:
    params, workflow_name = json.loads(row["params_json"]), non_ai_workflow(folder_named(folder))
    if row["workflow_name"] == workflow_name and PurePosixPath(params.get(FOLDER_KEY, "")).is_relative_to(folder):
        return False
    db.set_workflow_name(row["prompt_id"], workflow_name)
    db.set_params_json(row["prompt_id"], json.dumps({**params, FOLDER_KEY: folder}))
    return True


def _the_copy_that_plays(entry: dict, enhanced_copies_in: Callable[[Path], dict[Path, Path]]) -> dict:
    enhanced = _enhanced_version_that_plays_in_place_of(Path(entry["library_path"]), enhanced_copies_in)
    if enhanced is None:
        return entry
    return {**entry, "filename": enhanced.name, "library_path": str(enhanced)}


def _enhanced_version_that_plays_in_place_of(video: Path,
                                             enhanced_copies_in: Callable[[Path], dict[Path, Path]]) -> Path | None:
    filed = library_layout.place_filed_at(video)
    if filed is None:
        enhanced = video.with_name(f"{video.stem}{UPSCALE_SUFFIX}{video.suffix}")
        return enhanced if not video.exists() and enhanced.is_file() else None
    if filed.stage != library_layout.ORIGINALS:
        return None
    among_the_enhanced = library_layout.filed_again(video, stage=library_layout.ENHANCED).parent
    return enhanced_copies_in(among_the_enhanced).get(video.with_suffix(""))


def _enhanced_copies_in(folder: Path) -> dict[Path, Path]:
    copies = sorted(copy for copy in folder.iterdir() if copy.is_file()) if folder.is_dir() else []
    return {original.with_suffix(""): copy for copy in copies
            if (original := library_layout.original_of(copy)) is not None}


def _take_up_the_records(db, places: NonAiPlaces) -> int:
    recorded = [(row, Path(video), places.record_of(Path(video)))
                for row in db.list_generations() if made_by_no_model(row)
                for video in library_paths_in(row["output_files"])]
    item_of = {given: row["prompt_id"] for row, _video, record in recorded
               if (given := video_ids.recorded_id(record)) is not None}
    return sum(_take_up(db, row, video, record, item_of) for row, video, record in recorded)


def _take_up(db, row: dict, video: Path, record: dict, item_of: dict[str, str]) -> bool:
    cut_from = item_of.get(full_video_id_of(record))
    relinked = row.get("trimmed_from") != cut_from
    if relinked:
        db.set_cut_from(row["prompt_id"], cut_from)
    return _take_up_its_name_and_favorite(db, row, video, record) or relinked


def _take_up_its_name_and_favorite(db, row: dict, video: Path, record: dict) -> bool:
    params = json.loads(row["params_json"])
    given = video_ids.recorded_id(record)
    recorded = {**params, TITLE_KEY: title_while_playing(record, video),
                VERSION_GROUP_KEY: version_group_of(record),
                **({VIDEO_ID_KEY: given} if given is not None else {})}
    renamed = recorded != params
    if renamed:
        db.set_params_json(row["prompt_id"], json.dumps(recorded))
    favorite = favorites.is_favorite(record)
    favorite_changed = bool(row["favorite"]) != favorite
    if favorite_changed:
        db.set_generation_favorite(row["prompt_id"], favorite)
    return renamed or favorite_changed


def tell_fun_time_of_favorites(rows, favorite: bool, records: Path, *,
                               libraries_elsewhere: tuple[Path, ...] = ()) -> None:
    for row in rows:
        if made_by_no_model(row):
            for video in library_paths_in(row["output_files"]):
                favorites.mark(record_path(Path(video), records, more_roots=libraries_elsewhere),
                               favorite)


def finished_videos_under(folder: Path) -> list[Path]:
    return sorted(path for path in (folder.rglob("*") if folder.is_dir() else ())
                  if path.is_file() and could_be_a_finished_video(path.name)
                  and media_type_from_filename(path.name) == MediaType.VIDEO)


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
