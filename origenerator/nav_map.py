from __future__ import annotations

import json
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import NamedTuple

from app_support.gallery_rows import made_here, source_of
from funestra.video_families import actions_line
from funestra.video_groups import normalize_path_key

from origenerator import gallery
from origenerator.gallery.signatures import canonical_settings, parse_params
from origenerator.generation_state import GenerationSource, in_sight
from origenerator.media import MediaType
from origenerator.published_actions import published
from origenerator.search import content_stems

WIDEN_ADDITIONS = 6

SOURCE_IMAGE = "Source image"


def _others(current: dict, rows) -> list[dict]:
    workflow = current.get("workflow_name")
    return [row for row in rows
            if row["prompt_id"] != current["prompt_id"]
            and row.get("workflow_name") == workflow]


def seed_group(current: dict, rows, *, image_index) -> list[dict]:
    return NavIndex(rows, image_index).seed_group(current)


def config_family(current: dict, rows, *, image_index) -> list[dict]:
    return NavIndex(rows, image_index).config_family(current)


def _likeness(one: frozenset[str], other: frozenset[str]) -> float:
    if not one or not other:
        return 0.0
    return len(one & other) / len(one | other)


@dataclass(frozen=True)
class Surroundings:
    label: str = ""
    seeds: tuple[dict, ...] = ()
    configs: tuple[tuple[dict, str], ...] = ()
    actions: tuple[tuple[dict, str], ...] = ()
    group: tuple[dict, ...] = ()


def _start_image_key(video: dict, image_index) -> str:
    return (gallery.source_image_id_in(video, image_index)
            or gallery.start_frame_name_of(video) or video["prompt_id"])


class _Animations:
    def __init__(self, rows, image_index) -> None:
        self._images: dict[str, dict] = {}
        self._key_of: dict[str, str] = {}
        self._videos_from: dict[str, list[dict]] = {}
        for row in rows:
            if gallery.media_type_of_row(row) == MediaType.VIDEO:
                key = self._key_of[row["prompt_id"]] = _start_image_key(row, image_index)
                self._videos_from.setdefault(key, []).append(row)
            else:
                self._images[row["prompt_id"]] = row

    def group_key(self, row: dict) -> str:
        return self._key_of.get(row["prompt_id"], row["prompt_id"])

    def image_of(self, video: dict) -> dict | None:
        return self._images.get(self._key_of.get(video["prompt_id"], ""))

    def videos_of(self, image: dict) -> list[dict]:
        return self._videos_from.get(image["prompt_id"], [])

    def actions_of_row(self, row: dict) -> tuple[str, ...]:
        return published(row, self.image_of(row) or row)

    def actions_line_of(self, row: dict) -> str:
        source = (SOURCE_IMAGE,) if self.videos_of(row) else ()
        return actions_line((*source, *self.actions_of_row(row)))

    def take_of(self, row: dict) -> Hashable:
        workflow = row.get("workflow_name")
        settings = canonical_settings(workflow, parse_params(row.get("params_json")))
        return (workflow, json.dumps(settings, sort_keys=True, default=str),
                self.actions_line_of(row))

    def group_of(self, row: dict) -> list[dict]:
        key = self.group_key(row)
        image = [self._images[key]] if key in self._images else []
        return [*image, *self._videos_from.get(key, [])]


def actions_lines(rows, *, image_index) -> dict[str, str]:
    animations = _Animations(rows, image_index)
    return {row["prompt_id"]: animations.actions_line_of(row) for row in rows}


class FiledRows(NamedTuple):
    actions: tuple[dict, ...] = ()
    seeds: tuple[dict, ...] = ()
    more_seeds: tuple[dict, ...] = ()


class _Workflow(NamedTuple):
    settings_of: dict[str, str]
    in_settings: dict[str, list[dict]]
    in_family: dict[tuple, list[dict]]


class NavIndex:
    def __init__(self, rows, image_index) -> None:
        self.rows = rows
        self.image_index = image_index
        self.animations = _Animations(rows, image_index)
        self._workflows: dict[str | None, _Workflow] = {}

    def make_ready_where(self, other: NavIndex) -> None:
        for workflow in list(other._workflows):
            self._of_workflow(workflow)

    def _of_workflow(self, workflow: str | None) -> _Workflow:
        if workflow not in self._workflows:
            indexed = _Workflow({}, {}, {})
            for row in self.rows:
                if row.get("workflow_name") != workflow:
                    continue
                settings = gallery.settings_folder_key(row, self.image_index)
                indexed.settings_of[row["prompt_id"]] = settings
                indexed.in_settings.setdefault(settings, []).append(row)
                seed = gallery.generation_seed(row)
                if seed is not None:
                    model = gallery.folder_key_at_level(row, "model", self.image_index)
                    indexed.in_family.setdefault((seed, model), []).append(row)
            self._workflows[workflow] = indexed
        return self._workflows[workflow]

    def _settings(self, row: dict, indexed: _Workflow) -> str:
        known = indexed.settings_of.get(row["prompt_id"])
        return known if known is not None else gallery.settings_folder_key(row, self.image_index)

    def seed_group(self, current: dict) -> list[dict]:
        indexed = self._of_workflow(current.get("workflow_name"))
        return [current, *_others(current, indexed.in_settings.get(
            self._settings(current, indexed), ()))]

    def config_family(self, current: dict) -> list[dict]:
        seed = gallery.generation_seed(current)
        if seed is None:
            return [current]
        indexed = self._of_workflow(current.get("workflow_name"))
        model = gallery.folder_key_at_level(current, "model", self.image_index)
        settings = self._settings(current, indexed)
        return [current, *(row for row in _others(current, indexed.in_family.get((seed, model), ()))
                           if indexed.settings_of[row["prompt_id"]] != settings)]

    def surroundings(self, current: dict, filed: FiledRows | None = None) -> Surroundings:
        return _surroundings(current, self, filed)


def surroundings(current: dict, rows, *, image_index,
                 filed: FiledRows | None = None) -> Surroundings:
    return NavIndex(rows, image_index).surroundings(current, filed)


def _surroundings(current: dict, index: NavIndex,
                  filed: FiledRows | None = None) -> Surroundings:
    animations = index.animations
    seeds, configs, group = _made_here_around(current, index)
    if filed is not None:
        seeds, group = (*filed.seeds, *seeds), _each_once((*group, *filed.actions))
    seeds = tuple(seeds)
    in_the_row = {row["prompt_id"] for row in seeds}
    return Surroundings(
        label=animations.actions_line_of(current),
        seeds=seeds,
        configs=tuple((row, animations.actions_line_of(row)) for row in configs),
        actions=_one_per_other_take(
            animations.take_of(current),
            ((row, animations.actions_line_of(row), animations.take_of(row))
             for row in group if row["prompt_id"] not in in_the_row)),
        group=tuple(group),
    )


def _one_per_other_take(own: Hashable, keyed) -> tuple[tuple[dict, str], ...]:
    first: dict[Hashable, tuple[dict, str]] = {}
    for row, label, key in keyed:
        if key != own:
            first.setdefault(key, (row, label))
    return tuple(first.values())


def _each_once(rows) -> tuple[dict, ...]:
    return tuple({row["prompt_id"]: row for row in rows}.values())


def _alike_in_origin(current: dict) -> Callable[[dict], bool]:
    if made_here(current) or gallery.media_type_of_row(current) == MediaType.VIDEO:
        return made_here
    return lambda row: not made_here(row)


def _made_here_around(current: dict, index: NavIndex):
    animations = index.animations
    alike = _alike_in_origin(current)
    image = animations.image_of(current)
    if image is None:
        seeds = index.seed_group(current)[1:]
        configs = index.config_family(current)[1:]
    else:
        take = animations.take_of(current)
        seeds = [video
                 for sibling in index.seed_group(image)
                 for video in animations.videos_of(sibling)
                 if video["prompt_id"] != current["prompt_id"]
                 and animations.take_of(video) == take]
        configs = []
    group = [row for row in animations.group_of(current)
             if row["prompt_id"] != current["prompt_id"] and in_sight(row)]
    return filter(alike, seeds), filter(alike, configs), group


def group_keys(rows, *, image_index, by_seed_group: bool = False) -> dict[str, Hashable]:
    animations = _Animations(rows, image_index)

    def by_its_image(row: dict) -> Hashable:
        return animations.group_key(row)

    def by_its_seed_group(row: dict) -> Hashable:
        image = animations.image_of(row)
        if image is None:
            return (row.get("workflow_name"), gallery.settings_folder_key(row, image_index))
        return (image.get("workflow_name"), gallery.settings_folder_key(image, image_index),
                animations.take_of(row))

    def the_video_a_hidden_frame_came_from(row: dict) -> bool:
        image = animations.image_of(row)
        return (not by_seed_group and image is not None
                and source_of(image) == GenerationSource.STARTING_FRAME)

    key_of = by_its_seed_group if by_seed_group else by_its_image
    return {row["prompt_id"]: key_of(row) for row in rows
            if made_here(row) or the_video_a_hidden_frame_came_from(row)}


def beyond_the_row(current: dict, rows, *, image_index, additions: int = WIDEN_ADDITIONS,
                   filed: FiledRows | None = None) -> list[dict]:
    if filed is not None:
        made_here_beyond = beyond_the_row(current, rows, image_index=image_index,
                                          additions=additions)
        return [*filed.more_seeds, *made_here_beyond][:max(additions, 0)]
    index = NavIndex(rows, image_index)
    animations = index.animations
    around = _surroundings(current, index)
    kept = {current["prompt_id"], *(row["prompt_id"] for row in around.seeds)}
    model = gallery.folder_key_at_level(current, "model", image_index)
    lora = gallery.folder_key_at_level(current, "lora", image_index)
    image = animations.image_of(current)
    if image is None:
        candidates = [row for row in _others(current, rows)
                      if gallery.folder_key_at_level(row, "model", image_index) == model]
    else:
        candidates = [row for row in rows
                      if gallery.media_type_of_row(row) == MediaType.VIDEO
                      and animations.actions_line_of(row) == around.label]
    subject = content_stems(image or current)
    ranked = sorted(
        (
            (gallery.folder_key_at_level(row, "model", image_index) != model,
             gallery.folder_key_at_level(row, "lora", image_index) != lora,
             -_likeness(subject, content_stems(animations.image_of(row) or row)),
             row["prompt_id"],
             row)
            for row in candidates if row["prompt_id"] not in kept and made_here(row)
        ),
        key=lambda scored: scored[:4],
    )
    return [scored[-1] for scored in ranked[:max(additions, 0)]]


def one_per_stretch(rows, *, settings_of: Callable[[dict], str]) -> list[dict]:
    made = sorted(rows, key=lambda row: row.get("id") or 0, reverse=True)
    stands_for_the_stretch: list[str] = []
    folder_of_the_stretch = object()
    for row in made:
        folder = settings_of(row) if made_here(row) else object()
        if folder != folder_of_the_stretch:
            stands_for_the_stretch.append(row["prompt_id"])
            folder_of_the_stretch = folder
    kept = set(stands_for_the_stretch)
    return [row for row in rows if row["prompt_id"] in kept]


_MADE_HERE, _FILED, _PLAYED = "made here", "filed", "played"


class _PlayedFromAnotherSite(NamedTuple):
    file_of: dict[str, str]
    row_at: dict[str, dict]


class SlideGroups:
    def __init__(self, *, library: Callable[[], object], sources) -> None:
        self._library = library
        self._record_group_of = sources.record_group_of
        self._record_loops_of = sources.record_loops_of
        self.learn = sources.learn_weights
        self._read = None
        self._found: dict = {}

    def _kept(self, key, work_out):
        reading = self._library()
        if reading is not self._read:
            self._read, self._found = reading, {}
        if key not in self._found:
            self._found[key] = work_out()
        return self._found[key]

    def loops_filed_for(self, row: dict, *, orientation: str, items_of) -> FiledRows | None:
        if source_of(row) != GenerationSource.OUTSIDE or self._record_loops_of is None:
            return None
        played = self._kept((_PLAYED, orientation), lambda: self._played_from_another_site(
            orientation, items_of))
        file = played.file_of.get(row["prompt_id"])
        if file is None:
            return None
        return FiledRows(*(
            tuple(played.row_at[key] for key in map(normalize_path_key, files)
                  if key in played.row_at)
            for files in self._record_loops_of(file)))

    def _played_from_another_site(self, orientation: str, items_of) -> _PlayedFromAnotherSite:
        rows = {row["prompt_id"]: row for row in self._library().on_the_map(orientation)
                if source_of(row) == GenerationSource.OUTSIDE}
        played = [(str(path), rows[prompt_id])
                  for path, media_type, prompt_id, _thumb in items_of(list(rows.values()))
                  if media_type == MediaType.VIDEO]
        self.learn([path for path, _row in played])
        return _PlayedFromAnotherSite(
            file_of={row["prompt_id"]: path for path, row in played},
            row_at={normalize_path_key(path): row for path, row in played})

    def __call__(self, slide, by_seed_group: bool, *, orientation: str) -> Hashable | None:
        made_here = self._library().group_keys(orientation, by_seed_group=by_seed_group)
        if slide.prompt_id in made_here:
            return (_MADE_HERE, made_here[slide.prompt_id])
        filed = (self._record_group_of(slide.path, by_seed_group)
                 if self._record_group_of is not None else None)
        return (_FILED, filed) if filed is not None else None
