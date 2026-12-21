from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from app_support.file_size import size_if_still_there
from app_support.gallery_records import (
    CUT_FROM,
    SECONDS_INTO_FULL_VIDEO_KEY,
    full_video_item_of,
    params_of,
    version_group_of,
)
from app_support.video_names import names_the_performer

from origenerator.frame_hashes import Alignment, align, cut_from
from origenerator.gallery.non_ai import alternate_versions
from origenerator.gallery.output import without_flicks
from origenerator.hashed_videos import HashedVideos
from origenerator.item_params import first_video, keep_params, non_ai_videos_in
from origenerator.output_files import library_paths_in

LOOKED_IN_KEY = "compared_with_full_videos"
_COMPARED_WITH_VIDEOS_PARTLY_READ = {"full_videos_compared": None, "full_videos_looked_in": None}
_CUT_RECORD = "clip"
_PERFORMER = "performer"


@dataclass(frozen=True)
class _Found:
    full: str
    alignment: Alignment


@dataclass(frozen=True)
class _FullVideo:
    item: str
    best_named: Path
    cheapest: Path


def find_full_videos(db, places, videos: HashedVideos) -> int:
    videos.forget_the_videos_gone()
    rows = non_ai_videos_in(db)
    performers = {row["prompt_id"]: performer for row in rows
                  if (performer := _performer_of(places.record_of(first_video(row)))) is not None}
    cuts = [row for row in rows if row["prompt_id"] in performers]
    fulls = _full_videos([row for row in without_flicks(rows) if row["prompt_id"] not in performers])
    unlinked = [row for row in cuts if not full_video_item_of(row)]
    found = _best_full_video_of_each_cut(db, fulls, unlinked, performers, videos)
    by_item = {row["prompt_id"]: row for row in rows}
    for cut, where in found.items():
        link_to_full_video(db, by_item[cut], where.full, where.alignment.offset)
    cheapest = {full.item: full.cheapest for full in fulls}
    for cut, where in found.items():
        for other in alternate_versions(by_item[cut], cuts):
            if other["prompt_id"] not in found:
                _measure_against(db, other, where.full, cheapest[where.full], videos)
    return len(found)


def _measure_against(db, row: dict, full: str, video: Path, videos: HashedVideos) -> None:
    own_hashes, full_hashes = videos.hashes_of(first_video(row)), videos.hashes_of(video)
    if not _both_read(own_hashes, full_hashes):
        return
    own = align(own_hashes, full_hashes, fps=videos.fps)
    if own is not None:
        link_to_full_video(db, row, full, own.offset)
    elif full_video_item_of(row) == full:
        link_to_full_video(db, row, None, None)


def _both_read(cut: np.ndarray | None, full: np.ndarray | None) -> bool:
    return cut is not None and full is not None and len(cut) > 0 and len(full) > 0


def _performer_of(record: dict) -> str | None:
    cut = record.get(_CUT_RECORD)
    if not isinstance(cut, dict):
        return None
    return str(cut.get(_PERFORMER, ""))


def _full_videos(rows: list[dict]) -> list[_FullVideo]:
    by_group: dict[str, list[dict]] = {}
    for row in rows:
        group = version_group_of(row) or f"\0{row['prompt_id']}"
        by_group.setdefault(group, []).append(row)
    fulls = []
    for rows_of_the_group in by_group.values():
        files = sorted(((size_if_still_there(Path(video)), video, row["prompt_id"]) for row in rows_of_the_group
                        for video in library_paths_in(row["output_files"])),
                       key=lambda each: (-each[0], each[1]))
        _size_of_it, cheapest, item = files[-1]
        fulls.append(_FullVideo(item, Path(files[0][1]), Path(cheapest)))
    return fulls


def _best_full_video_of_each_cut(db, fulls, cuts, performers, videos: HashedVideos) -> dict[str, _Found]:
    found: dict[str, _Found] = {}
    for full in fulls:
        looking = [row for row in cuts
                   if names_the_performer(full.best_named.stem, performers[row["prompt_id"]])
                   and full.item not in params_of(row).get(LOOKED_IN_KEY, [])]
        candidates = {first_video(row): row["prompt_id"] for row in looking}
        if not candidates:
            continue
        full_hashes = videos.hashes_of(full.cheapest)
        cut_hashes = {video: videos.hashes_of(video) for video in candidates}
        if full_hashes is None or any(hashes is None for hashes in cut_hashes.values()):
            break
        aligned = cut_from(full_hashes, cut_hashes, fps=videos.fps)
        for row in looking:
            if _both_read(cut_hashes[first_video(row)], full_hashes):
                keep_params(db, row, {LOOKED_IN_KEY: [*params_of(row).get(LOOKED_IN_KEY, []), full.item],
                                      **_COMPARED_WITH_VIDEOS_PARTLY_READ})
        for video, alignment in aligned.items():
            cut = candidates[video]
            held = found.get(cut)
            if held is None or held.alignment.score < alignment.score:
                found[cut] = _Found(full.item, alignment)
    return found


def link_to_full_video(db, row: dict, full: str | None, offset: float | None) -> bool:
    relinked = full_video_item_of(row) != full
    if relinked:
        db.set_cut_from(row["prompt_id"], full)
        row[CUT_FROM] = full
    return keep_params(db, row, {SECONDS_INTO_FULL_VIDEO_KEY: offset, LOOKED_IN_KEY: None,
                                 **_COMPARED_WITH_VIDEOS_PARTLY_READ}) or relinked
