from __future__ import annotations

from collections.abc import Callable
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

from origenerator.frame_hashes import (
    SAMPLE_FPS,
    Alignment,
    align,
    cut_from,
    frame_hashes,
    sample_frames,
)
from origenerator.gallery.non_ai import alternate_versions
from origenerator.item_params import first_video, keep_params, non_ai_videos_in
from origenerator.output_files import library_paths_in

FULL_VIDEOS_DECODED_PER_PASS = 4
LOOKED_IN_KEY = "full_videos_looked_in"
_CUT_RECORD = "clip"
_PERFORMER = "performer"

Sampler = Callable[[Path, float], np.ndarray]


@dataclass(frozen=True)
class _Found:
    full: str
    alignment: Alignment


@dataclass(frozen=True)
class _FullVideo:
    item: str
    best_named: Path
    cheapest: Path


def find_full_videos(db, places, *, sampler: Sampler = sample_frames, fps: float = SAMPLE_FPS,
                     allowance: int = FULL_VIDEOS_DECODED_PER_PASS) -> int:
    rows = non_ai_videos_in(db)
    performers = {row["prompt_id"]: performer for row in rows
                  if (performer := _performer_of(places.record_of(first_video(row)))) is not None}
    cuts = [row for row in rows if row["prompt_id"] in performers]
    fulls = _full_videos([row for row in rows if row["prompt_id"] not in performers])
    hashed = _hashed_once(sampler, fps)
    unlinked = [row for row in cuts if not full_video_item_of(row)]
    found = _best_full_video_of_each_cut(db, fulls, unlinked, performers, hashed, fps, allowance)
    by_item = {row["prompt_id"]: row for row in rows}
    for cut, where in found.items():
        link_to_full_video(db, by_item[cut], where.full, where.alignment.offset)
    cheapest = {full.item: full.cheapest for full in fulls}
    for cut, where in found.items():
        for other in alternate_versions(by_item[cut], cuts):
            if other["prompt_id"] not in found:
                _measure_against(db, other, where.full, cheapest[where.full], hashed, fps)
    return len(found)


def _measure_against(db, row: dict, full: str, video: Path, hashed, fps: float) -> None:
    own = align(hashed(first_video(row)), hashed(video), fps=fps)
    if own is not None:
        link_to_full_video(db, row, full, own.offset)
    elif full_video_item_of(row) == full:
        link_to_full_video(db, row, None, None)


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


def _hashed_once(sampler: Sampler, fps: float) -> Callable[[Path], np.ndarray]:
    hashes: dict[Path, np.ndarray] = {}

    def hashed(video: Path) -> np.ndarray:
        if video not in hashes:
            hashes[video] = frame_hashes(sampler(video, fps))
        return hashes[video]

    return hashed


def _best_full_video_of_each_cut(db, fulls, cuts, performers, hashed, fps, allowance) -> dict[str, _Found]:
    found: dict[str, _Found] = {}
    for full in fulls:
        looking = [row for row in cuts
                   if names_the_performer(full.best_named.stem, performers[row["prompt_id"]])
                   and full.item not in params_of(row).get(LOOKED_IN_KEY, [])]
        candidates = {first_video(row): row["prompt_id"] for row in looking}
        if not candidates:
            continue
        if allowance <= 0:
            break
        allowance -= 1
        aligned = cut_from(hashed(full.cheapest), {video: hashed(video) for video in candidates}, fps=fps)
        for row in looking:
            keep_params(db, row, {LOOKED_IN_KEY: [*params_of(row).get(LOOKED_IN_KEY, []), full.item]})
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
    return keep_params(db, row, {SECONDS_INTO_FULL_VIDEO_KEY: offset, LOOKED_IN_KEY: None}) or relinked
