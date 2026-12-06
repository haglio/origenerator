from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import NamedTuple

from app_support import kino_folder, library_layout
from app_support.media_renditions import original_rendition

from origenerator import combine_runs, gallery, points_of_interest, trash_collection
from origenerator.config import EVOLVER_AI_DIR, EVOLVER_SOURCE, KINO_UPSCALES_DIR, OUTPUT_PLACES
from origenerator.evolver_upscales import EvolverUpscales, original_stem
from origenerator.gallery.collection import (
    FolderCollection,
    all_collections,
    collection,
    folder_collection,
)
from origenerator.gallery.custom import index_folders
from origenerator.gallery.enhance import (
    EnhanceVersion,
    file_at,
    recency_part,
    upscale_and_original,
)
from origenerator.gallery.orientations import LANDSCAPE, orientation_covers
from origenerator.gallery.output import FilesMade
from origenerator.gallery.placement import Placement
from origenerator.gallery.tree import ALL_KEY, KeptFolders, all_the_same, freshest_row_in
from origenerator.generation_state import on_the_map
from origenerator.item_orientation import filter_rows, row_orientation, split_key
from origenerator.job_rows import JobRows
from origenerator.media import MediaType
from origenerator.nav_map import NavIndex, group_keys, one_per_stretch
from origenerator.one_look import one_look
from origenerator.row_readings import RowReadings
from origenerator.workflows.detail_parts import parts_framed_together


@dataclass(frozen=True)
class TabViews:
    heights: object = None
    names: object = None
    animated_preview: Callable[[dict], str | None] | None = None
    library: object = None
    requests: object = None
    request_aims: object = None


NO_VIEWS = TabViews()


class LibrarySnapshot:
    def __init__(self, rows: list[dict], held_rows: list[dict] = (), *,
                 folder_meta: dict | None = None,
                 name_of: Callable[[str], str] | None = None,
                 custom_collections: list[dict] = (),
                 previous: LibrarySnapshot | None = None,
                 names_version: Callable[[], object] = lambda: None,
                 evolvers_folder: Path = EVOLVER_AI_DIR,
                 populating: Callable[[], frozenset[str]] = frozenset):
        self.rows = carried_over(rows, previous.rows if previous else ())
        self.held_rows = carried_over(held_rows, previous.held_rows if previous else ())
        self.folder_meta = _carried_over_whole(folder_meta or {},
                                               previous.folder_meta if previous else None)
        self._name_of = name_of
        self._names_version = names_version
        self.populating = populating
        self._custom_records = custom_collections
        self._evolvers_folder = evolvers_folder
        self._customs: dict[str, list] = {}
        self._ids_at: dict[str | None, frozenset[str]] = {}
        self._slides: dict[tuple, tuple | None] = {}
        self._versions: dict[tuple, tuple | None] = {}
        self._in_settings: dict[tuple[str, str], list[dict]] = {}
        self._on_the_map: dict[str | None, list[dict]] = {}
        self.readings = RowReadings(previous.readings if previous else None)
        self._drawn_before = previous.drawn() if previous else {}
        self._image_index_before = previous.image_index if previous else None
        self._upscales_before = vars(previous).get("upscales") if previous else None
        self._recency_before = vars(previous).get("recency") if previous else None
        self._unmoved = (previous is not None and all_the_same(self.rows, previous.rows)
                         and self.folder_meta is previous.folder_meta)
        self._drawn: dict[str, tuple[KeptFolders, list]] = {}
        self._image_index: dict | None = None
        self._nav_indexes: dict[str, NavIndex] = {}
        self._group_keys: dict[tuple[str, bool], dict[str, Hashable]] = {}
        self._recently_worked: dict[tuple, set[tuple[str, str]]] = {}
        self._placements: dict[str | None, Placement] = {}
        self._on_orientation: dict[tuple[str | None, str | None], list[dict]] = {}
        self._in_collection: dict[tuple[str, str | None, str], list[dict]] = {}
        self._lists_asked_for: set[tuple[str, str | None, str]] = set()

    @property
    def image_index(self) -> dict:
        if self._image_index is None:
            before = self._image_index_before
            self._image_index = before if self._unmoved else _carried_over_whole(
                self._start_frames(), before)
        return self._image_index

    def tree(self, orientation: str) -> list:
        if orientation not in self._drawn:
            before = self._drawn_before.get(orientation)
            drawn_with, named_with = (self.folder_meta,), self._names_version()
            if (self._unmoved and before is not None
                    and all_the_same(before[0].drawn_with, drawn_with)
                    and before[0].named_with == named_with):
                self._drawn[orientation] = before
            else:
                kept = KeptFolders(before[0] if before else None, drawn_with=drawn_with,
                                   named_with=named_with)
                self._drawn[orientation] = (kept, gallery.build_gallery_tree(
                    self._on_the_orientation(self.rows, orientation), self.folder_meta,
                    image_index=self.image_index, name_of=self._name_of, kept=kept,
                    readings=self.readings))
        return self._drawn[orientation][1]

    def leaf_folders(self, orientations, keys) -> dict[str, list[dict]]:
        held: dict[str, dict[str, dict]] = {}
        for orientation in orientations:
            for leaf in gallery.leaf_folders(self.tree(orientation), keys):
                held.setdefault(leaf.key, {}).update(
                    (row["prompt_id"], row) for row in leaf.rows)
        return {key: list(rows.values()) for key, rows in held.items()}

    def drawn(self) -> dict[str, tuple[KeptFolders, list]]:
        return {**(self._drawn_before if self._unmoved else {}), **self._drawn}

    @cached_property
    def rows_by_id(self) -> dict[str, dict]:
        return {row["prompt_id"]: row for row in self.rows}

    def row_for(self, prompt_id: str) -> dict | None:
        row = self.rows_by_id.get(prompt_id)
        if row is not None:
            return row
        return next((held for held in self.held_rows if held["prompt_id"] == prompt_id), None)

    def recently_worked(self, orientations) -> set[tuple[str, str]]:
        orientations = tuple(orientations)
        if orientations not in self._recently_worked:
            bumped = self.recency
            self._recently_worked[orientations] = gallery.recently_worked_folders(
                {orientation: self.tree(orientation) for orientation in orientations}, self.rows, bumped=bumped,
                freshest_in=self.readings.of(
                    "freshest in a leaf folder",
                    lambda leaf: freshest_row_in(leaf, bumped), depends_on=bumped))
        return self._recently_worked[orientations]

    @cached_property
    def animations_made(self) -> list[dict]:
        return combine_runs.one_of_each_animation(combine_runs.rebuildable_videos(self.rows))

    @cached_property
    def job_rows(self) -> JobRows:
        return JobRows(self.rows)

    @cached_property
    def highest_id(self) -> int:
        return max((row["id"] for row in self.rows), default=0)

    def is_favorite(self, prompt_id: str) -> bool:
        row = self.row_for(prompt_id)
        return row is not None and bool(row.get("favorite"))

    @cached_property
    def image_rows(self) -> list[dict]:
        return self._of_kind(MediaType.IMAGE)

    @cached_property
    def video_rows(self) -> list[dict]:
        return self._of_kind(MediaType.VIDEO)

    @cached_property
    def videos_made(self) -> FilesMade:
        return FilesMade.of(self.video_rows)

    @cached_property
    def files_made(self) -> FilesMade:
        return FilesMade.of(self.rows)

    @cached_property
    def recency(self) -> dict:
        return _carried_over_whole(
            gallery.enhancement_recency(self.rows, self.readings.of("recency part", recency_part)),
            self._recency_before)

    @cached_property
    def recent_rows(self) -> list[dict]:
        return gallery.recent_generations(self.rows, bumped=self.recency)

    @cached_property
    def enhanced_rows(self) -> list[dict]:
        with one_look():
            return self._each_alone(
                lambda rows: gallery.enhanced_generations(rows, self.is_enhanced), "enhanced",
                depends_on=self.upscales)

    def populating_rows(self, rows: list[dict]) -> list[dict]:
        populating = self.populating()
        return gallery.recent_generations([row for row in rows if row["prompt_id"] in populating],
                                          bumped=self.recency)

    @cached_property
    def experiment_rows(self) -> list[dict]:
        return self._each_alone(gallery.unreviewed_experiments, "experiment")

    def _each_alone(self, keep, reading: str, depends_on: object = None) -> list[dict]:
        kept = self.readings.of(reading, lambda row: bool(keep([row])), depends_on=depends_on)
        return [row for row in self.rows if kept(row)]

    def _on_the_orientation(self, rows, orientation: str | None) -> list[dict]:
        return filter_rows(rows, orientation, self.readings.of("orientation", row_orientation))

    def _start_frames(self) -> dict:
        frames_of = self.readings.of("start frames", lambda row: gallery.start_frame_index([row]))
        index: dict = {}
        for row in self.rows:
            for name, frame in frames_of(row).items():
                index.setdefault(name, frame)
        return index

    def on_orientation(self, orientation: str | None, listing: str | None = None) -> list[dict]:
        picked = collection(listing).picked_fresh if listing is not None else None
        if picked is not None:
            return picked(self, self.on_orientation(orientation))
        if (listing, orientation) not in self._on_orientation:
            self._on_orientation[(listing, orientation)] = self._on_the_orientation(self._listing(listing), orientation)
        return self._on_orientation[(listing, orientation)]

    def _listing(self, which: str | None) -> list[dict]:
        return self.rows if which is None else collection(which).rows(self)

    def placement(self, orientation: str | None) -> Placement:
        if orientation not in self._placements:
            self._placements[orientation] = Placement(gallery.all_group(self.tree(orientation)),
                                                self.image_index)
        return self._placements[orientation]

    def custom_collections(self, orientation: str) -> list:
        if orientation not in self._customs:
            self._customs[orientation] = gallery.build_custom_collections(
                self.tree(orientation), [record for record in self._custom_records
                                   if orientation_covers(orientation, record["side"] or LANDSCAPE)])
        return self._customs[orientation]

    def folder(self, key: str | None):
        base, orientation = split_key(key)
        placed = self.placement(orientation).folder(base)
        if placed is not None:
            return placed
        return index_folders(self.custom_collections(orientation)).get(base) if orientation else None

    def rows_at(self, key: str | None) -> list[dict]:
        base, orientation = split_key(key)
        in_folder = folder_collection(base)
        if in_folder is not None:
            return self.in_collection(in_folder.which, orientation, in_folder.folder)
        folder = self.folder(key)
        return gallery.rows_under(folder) if folder is not None else []

    @cached_property
    def upscales(self) -> EvolverUpscales:
        scanned = EvolverUpscales.of_the_library(OUTPUT_PLACES, KINO_UPSCALES_DIR, EVOLVER_SOURCE)
        return self._upscales_before if scanned == self._upscales_before else scanned

    def slides_of(self, rows) -> list[tuple]:
        with one_look():
            slides = [self._once(self._slides, row, self._slide_of) for row in rows]
        return [slide for slide in slides if slide is not None]

    def is_enhanced_id(self, prompt_id: str) -> bool:
        row = self.row_for(prompt_id)
        return row is not None and self.readings.of(
            "enhanced", self.is_enhanced, depends_on=self.upscales)(row)

    def is_enhanced(self, row: dict) -> bool:
        if gallery.is_enhanced_row(row):
            return True
        if gallery.media_type_of_row(row) != MediaType.VIDEO:
            return False
        slide = self._once(self._slides, row, self._slide_of)
        return slide is not None and original_stem(slide[0]) is not None

    def versions_of(self, rows) -> dict[str, list]:
        with one_look():
            playlists = [self._once(self._versions, row, self._versions_of_one) for row in rows]
        return dict(playlist for playlist in playlists if playlist is not None)

    @staticmethod
    def _once(kept: dict, row: dict, work_out):
        key = (row["prompt_id"], row.get("output_files"), row.get("thumbnail_path"))
        if key not in kept:
            kept[key] = work_out(row)
        return kept[key]

    def _slide_of(self, row: dict) -> tuple | None:
        resolved = gallery.resolve_preview(row, OUTPUT_PLACES)
        if resolved is None:
            return None
        path, media_type = resolved
        return (self.upscales.upscale_of(path) or path, media_type, row["prompt_id"],
                row.get("thumbnail_path"))

    def upscale_of_row(self, row: dict) -> Path | None:
        return self._upscale_at(gallery.resolve_preview(row, OUTPUT_PLACES))

    def _upscale_at(self, resolved) -> Path | None:
        return self.upscales.upscale_of(resolved[0]) if resolved is not None else None

    def _versions_of_one(self, row: dict) -> tuple | None:
        media_type = gallery.media_type_of_row(row)
        resolved = (gallery.resolve_preview(row, OUTPUT_PLACES)
                    if media_type == MediaType.VIDEO else None)
        upscale = self._upscale_at(resolved)
        versions = gallery.displayed_versions(row, upscale)
        if len(versions) <= 1:
            versions = self._beside_its_original(resolved)
        if len(versions) <= 1:
            return None
        framed_together = parts_framed_together()
        entries = [Version(gallery.output_file_path(version.file, OUTPUT_PLACES), media_type,
                           version.label,
                           points_of_interest.boxes_of(version.file, framed_together=framed_together))
                   for version in versions]
        return str(entries[0].path), entries

    @cached_property
    def _kinos_upscales(self) -> Path:
        return kino_folder.upscales_in(kino_folder.kino_dir())

    def _is_an_enhanced_version(self, video: Path) -> bool:
        filed = library_layout.place_filed_at(video)
        if filed is not None:
            return filed.stage == library_layout.ENHANCED
        return video.is_relative_to(self._kinos_upscales)

    def _beside_its_original(self, resolved) -> list[EnhanceVersion]:
        original = (original_rendition(resolved[0], self._evolvers_folder)
                    if resolved is not None and self._is_an_enhanced_version(Path(resolved[0])) else "")
        if not original:
            return []
        return upscale_and_original(file_at(Path(resolved[0])), file_at(Path(original)))

    def ids_at(self, key: str | None) -> frozenset[str]:
        if key not in self._ids_at:
            self._ids_at[key] = frozenset(row["prompt_id"] for row in self.rows_at(key))
        return self._ids_at[key]

    def in_collection(self, which: str, orientation: str | None, folder: str) -> list[dict]:
        self._lists_asked_for.add((which, orientation, folder))
        return self._listed(which, orientation, folder)

    def _listed(self, which: str, orientation: str | None, folder: str) -> list[dict]:
        if collection(which).picked_fresh is not None:
            return self._gathered(which, orientation, folder)
        if (which, orientation, folder) not in self._in_collection:
            self._in_collection[which, orientation, folder] = self._gathered(which, orientation, folder)
        return self._in_collection[which, orientation, folder]

    def _gathered(self, which: str, orientation: str | None, folder: str) -> list[dict]:
        return self.placement(orientation).held_by(folder, self.on_orientation(orientation, which))

    def collection_counts(self, orientation: str) -> dict[str, int]:
        placement = self.placement(orientation)
        tallies = {counted.key: placement.tally(self._listed(counted.key, orientation, ALL_KEY))
                   for counted in all_collections() if counted.counted}
        return {FolderCollection(which, folder).key: count
                for which, tally in tallies.items() for folder, count in tally.items()}

    @cached_property
    def image_config_index(self) -> dict:
        return gallery.build_image_config_index(self.image_rows)

    def in_settings(self, key: tuple[str, str] | None) -> list[dict]:
        if key is None:
            return []
        if key not in self._in_settings:
            self._in_settings[key] = gallery.rows_in_settings(
                self.rows, key, self.image_config_index)
        return self._in_settings[key]

    def on_the_map(self, orientation: str | None) -> list[dict]:
        if orientation not in self._on_the_map:
            self._on_the_map[orientation] = self._on_the_orientation(
                [row for row in self.rows if on_the_map(row)], orientation)
        return self._on_the_map[orientation]

    def nav_index(self, orientation: str) -> NavIndex:
        rows = self.on_the_map(orientation)
        index = self._nav_indexes.get(orientation)
        if index is None or index.rows is not rows:
            index = self._nav_indexes[orientation] = NavIndex(rows, self.image_index)
        return index

    def group_keys(self, orientation: str, *, by_seed_group: bool) -> dict[str, Hashable]:
        asked = orientation, by_seed_group
        if asked not in self._group_keys:
            self._group_keys[asked] = group_keys(self.on_the_map(orientation),
                                                 image_index=self.image_index,
                                                 by_seed_group=by_seed_group)
        return self._group_keys[asked]

    def one_per_stretch(self, rows: list[dict]) -> list[dict]:
        return one_per_stretch(rows, settings_of=self.readings.looking_up(
            "settings folder", gallery.settings_folder_key, self.image_index))

    def make_ready_what_was_asked_of(self, before: LibrarySnapshot) -> None:
        for which, orientation, folder in list(before._lists_asked_for):
            self._listed(which, orientation, folder)
        for orientation, index in list(before._nav_indexes.items()):
            self.nav_index(orientation).make_ready_where(index)
        for orientation, by_seed_group in list(before._group_keys):
            self.group_keys(orientation, by_seed_group=by_seed_group)
        if "image_config_index" in vars(before):
            _ = self.image_config_index
        self.slides_of(self._rows_of(list(before._slides)))
        self.versions_of(self._rows_of(list(before._versions)))

    def _rows_of(self, keys) -> list[dict]:
        ids = {prompt_id for prompt_id, *_files in keys}
        return [row for row in self.rows if row["prompt_id"] in ids]

    def _of_kind(self, kind: MediaType) -> list[dict]:
        return [row for row in self.rows if gallery.media_type_of_row(row) == kind]


class Version(NamedTuple):
    path: object
    media_type: str
    label: str = ""
    points_of_interest: tuple = ()


def carried_over(rows, before) -> list[dict]:
    if not before:
        return rows
    read_before = {row["prompt_id"]: row for row in before}
    return [kept if (kept := read_before.get(row["prompt_id"])) is not None
            and (kept is row or kept == row) else row for row in rows]


def _carried_over_whole(reading, before):
    return before if before is not None and before == reading else reading


class KeptUntilTheLibraryChanges:
    def __init__(self, db, work_out: Callable[[], object]):
        self._db = db
        self._work_out = work_out
        self._kept: tuple[int, object] | None = None

    def __call__(self):
        version = self._db.library_version()
        if self._kept is None or self._kept[0] != version:
            self._kept = (version, self._work_out())
        return self._kept[1]


class LibraryViews:
    def __init__(self, db):
        self.now = KeptUntilTheLibraryChanges(db, lambda: LibrarySnapshot(
            db.list_generations(), trash_collection.trash_items(db.list_trashed())))
