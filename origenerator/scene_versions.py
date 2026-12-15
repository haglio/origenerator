from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from itertools import combinations
from pathlib import Path

from app_support.gallery_records import (
    VERSION_GROUP_KEY,
    full_video_item_of,
    params_of,
    version_group_of,
)
from app_support.video_names import SEPARATORS, strip_processing_suffixes

from origenerator import same_footage
from origenerator.item_params import first_video, keep_params, non_ai_videos_in

_HAND_ADDED_VERSION_WORDS = frozenset({"trimmed"})
FOOTAGE_KEY = "footage"
MEASURED_PER_PASS = 8

Fingerprint = Callable[[Path, float], list[str] | None]


def group_the_versions(db) -> int:
    return sum(_group_one_folder(db, rows) for rows in _videos_by_folder(db).values())


def join_versions_by_footage(db, *, fingerprint: Fingerprint = same_footage.fingerprint,
                             allowance: int = MEASURED_PER_PASS) -> int:
    measure = _Allowance(db, fingerprint, allowance)
    joined = 0
    for rows in _videos_by_folder(db).values():
        families: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            if full_video_item_of(row) is None and (group := version_group_of(row)) is not None:
                families[group].append(row)
        lengths = {group: _running_time(rows_of_the_group) for group, rows_of_the_group in families.items()}
        pairs = [(a, b) for a, b in combinations(sorted(families), 2)
                 if lengths[a] is not None and lengths[b] is not None
                 and same_footage.same_length(lengths[a], lengths[b])]
        prints = {group: _family_fingerprint(families[group], lengths[group], measure)
                  for group in sorted({group for pair in pairs for group in pair})}
        merged = same_footage.join({group: group for group in families},
                                   [(a, b) for a, b in pairs if prints[a] and prints[b]
                                    and same_footage.same_footage(prints[a], prints[b])])
        for group, rows_of_the_group in families.items():
            if merged[group] != group:
                for row in rows_of_the_group:
                    keep_params(db, row, {VERSION_GROUP_KEY: merged[group]})
                    joined += 1
    return joined


def _videos_by_folder(db) -> dict[str, list[dict]]:
    in_a_folder: dict[str, list[dict]] = defaultdict(list)
    for row in non_ai_videos_in(db):
        in_a_folder[row["workflow_name"]].append(row)
    return in_a_folder


class _Allowance:
    def __init__(self, db, fingerprint: Fingerprint, allowance: int) -> None:
        self._db, self._fingerprint, self._left = db, fingerprint, allowance

    def __call__(self, row: dict, seconds: float) -> list[str] | None:
        if self._left <= 0:
            return None
        self._left -= 1
        measured = self._fingerprint(first_video(row), seconds)
        if measured is not None:
            keep_params(self._db, row, {FOOTAGE_KEY: measured})
        return measured


def _running_time(rows_of_the_group: list[dict]) -> float | None:
    return next((row["video_seconds"] for row in rows_of_the_group if row.get("video_seconds")), None)


def _family_fingerprint(rows_of_the_group: list[dict], seconds: float, measure: _Allowance) -> list[str] | None:
    kept = next((footage for row in rows_of_the_group
                 if isinstance(footage := params_of(row).get(FOOTAGE_KEY), list)), None)
    if kept is not None:
        return kept
    return measure(min(rows_of_the_group, key=first_video), seconds)


def _group_one_folder(db, rows: list[dict]) -> int:
    stem_of = {row["prompt_id"]: first_video(row).stem for row in rows}
    families = name_families(list(stem_of.values()))
    rows_of_the_group: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        rows_of_the_group[families[stem_of[row["prompt_id"]]]].append(row)
    grouped = 0
    for family, family_rows in rows_of_the_group.items():
        kept = next((group for row in family_rows if (group := version_group_of(row))), family)
        for row in family_rows:
            if version_group_of(row) is None:
                keep_params(db, row, {VERSION_GROUP_KEY: kept})
                grouped += 1
    return grouped


def name_tokens(stem: str) -> tuple[str, ...]:
    return tuple(token for token in SEPARATORS.split(strip_processing_suffixes(stem).lower()) if token)


def name_families(stems: list[str]) -> dict[str, str]:
    order = {stem: i for i, stem in enumerate(stems)}
    tokens = {stem: name_tokens(stem) for stem in stems}
    anchors: list[str] = []
    family_of: dict[str, str] = {}
    for stem in sorted(stems, key=lambda s: (len(tokens[s]), order[s])):
        anchor = next((anchor for anchor in anchors
                       if tokens[stem] and _a_version_of(tokens[anchor], tokens[stem])), None)
        if anchor is None:
            anchors.append(stem)
            family_of[stem] = strip_processing_suffixes(stem)
        else:
            family_of[stem] = family_of[anchor]
    return family_of


def _a_version_of(anchor: tuple[str, ...], stem: tuple[str, ...]) -> bool:
    return (bool(anchor) and len(anchor) <= len(stem) and stem[:len(anchor)] == anchor
            and all(_is_version_marker(token) for token in stem[len(anchor):]))


def _is_version_marker(token: str) -> bool:
    return token.isdigit() or token in _HAND_ADDED_VERSION_WORDS
