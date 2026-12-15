from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from origenerator.frame_hashes import (
    SAMPLE_FPS,
    Alignment,
    align,
    cut_from,
    frame_hashes,
    sample_frames,
)
from origenerator.generation_state import made_by_no_model
from origenerator.output_files import library_paths_in
from origenerator.workflows.non_ai import VERSION_GROUP_KEY

SECONDS_INTO_FULL_VIDEO_KEY = "seconds_into_full_video"
FULL_VIDEOS_DECODED_PER_PASS = 4
LOOKED_IN_KEY = "full_videos_looked_in"
_CUT_RECORD = "clip"
_PERFORMER = "performer"
_TOKEN = re.compile(r"[a-z0-9]+")
_REPEATED_CHARACTER = re.compile(r"(.)\1+")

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
    rows = [row for row in db.list_generations()
            if made_by_no_model(row) and library_paths_in(row["output_files"])]
    performers = {row["prompt_id"]: performer for row in rows
                  if (performer := _performer_of(places.record_of(_first_video(row)))) is not None}
    cuts = [row for row in rows if row["prompt_id"] in performers]
    fulls = _full_videos([row for row in rows if row["prompt_id"] not in performers])
    hashed = _hashed_once(sampler, fps)
    unlinked = [row for row in cuts if not row.get("trimmed_from")]
    found = _best_full_video_of_each_cut(db, fulls, unlinked, performers, hashed, fps, allowance)
    by_item = {row["prompt_id"]: row for row in rows}
    for cut, where in found.items():
        _link(db, by_item[cut], where.full, where.alignment.offset)
    cheapest = {full.item: full.cheapest for full in fulls}
    for cut, where in found.items():
        for other in _versions_of(by_item[cut], cuts):
            if other["prompt_id"] not in found:
                _measure_against(db, other, where.full, cheapest[where.full], hashed, fps)
    return len(found)


def _versions_of(row: dict, cuts: list[dict]) -> list[dict]:
    group = _params(row).get(VERSION_GROUP_KEY)
    return [other for other in cuts if other is not row and group
            and _params(other).get(VERSION_GROUP_KEY) == group]


def _measure_against(db, row: dict, full: str, video: Path, hashed, fps: float) -> None:
    own = align(hashed(_first_video(row)), hashed(video), fps=fps)
    if own is not None:
        _link(db, row, full, own.offset)
    elif row.get("trimmed_from") == full:
        _link(db, row, None, None)


def _performer_of(record: dict) -> set[str] | None:
    cut = record.get(_CUT_RECORD)
    if not isinstance(cut, dict):
        return None
    return _undoubled_tokens(str(cut.get(_PERFORMER, "")))


def _first_video(row: dict) -> Path:
    return Path(min(library_paths_in(row["output_files"])))


def _full_videos(rows: list[dict]) -> list[_FullVideo]:
    by_group: dict[str, list[dict]] = {}
    for row in rows:
        group = _params(row).get(VERSION_GROUP_KEY) or f"\0{row['prompt_id']}"
        by_group.setdefault(group, []).append(row)
    fulls = []
    for rows_of_the_group in by_group.values():
        files = sorted(((_size(Path(video)), video, row["prompt_id"]) for row in rows_of_the_group
                        for video in library_paths_in(row["output_files"])),
                       key=lambda each: (-each[0], each[1]))
        _size_of_it, cheapest, item = files[-1]
        fulls.append(_FullVideo(item, Path(files[0][1]), Path(cheapest)))
    return fulls


def _size(video: Path) -> int:
    try:
        return video.stat().st_size
    except OSError:
        return 0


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
        named = _undoubled_tokens(full.best_named.stem)
        looking = [row for row in cuts
                   if performers[row["prompt_id"]] and performers[row["prompt_id"]] <= named
                   and full.item not in _params(row).get(LOOKED_IN_KEY, [])]
        candidates = {_first_video(row): row["prompt_id"] for row in looking}
        if not candidates:
            continue
        if allowance <= 0:
            break
        allowance -= 1
        aligned = cut_from(hashed(full.cheapest), {video: hashed(video) for video in candidates}, fps=fps)
        for row in looking:
            _keep_params(db, row, {LOOKED_IN_KEY: [*_params(row).get(LOOKED_IN_KEY, []), full.item]})
        for video, alignment in aligned.items():
            cut = candidates[video]
            held = found.get(cut)
            if held is None or held.alignment.score < alignment.score:
                found[cut] = _Found(full.item, alignment)
    return found


def _link(db, row: dict, full: str | None, offset: float | None) -> None:
    if row.get("trimmed_from") != full:
        db.set_cut_from(row["prompt_id"], full)
        row["trimmed_from"] = full
    _keep_params(db, row, {SECONDS_INTO_FULL_VIDEO_KEY: offset, LOOKED_IN_KEY: None})


def _params(row: dict) -> dict:
    return json.loads(row["params_json"])


def _keep_params(db, row: dict, changes: dict) -> None:
    params = _params(row)
    kept = {**params, **changes}
    kept = {key: value for key, value in kept.items() if value is not None}
    if kept != params:
        row["params_json"] = json.dumps(kept)
        db.set_params_json(row["prompt_id"], row["params_json"])


def _undoubled_tokens(text: str) -> set[str]:
    return {_REPEATED_CHARACTER.sub(r"\1", token) for token in _TOKEN.findall(text.lower())}
