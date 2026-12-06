from __future__ import annotations

from collections.abc import Callable, KeysView
from typing import NamedTuple

from origenerator import gallery, trash_collection
from origenerator.gallery.output import is_in_progress
from origenerator.gallery.tree import is_an_enhance_being_made
from origenerator.item_names import Naming
from origenerator.job_rows import JobRows
from origenerator.kept_for_the_same_rows import KeptForTheSameRows
from origenerator.library_views import LibrarySnapshot, LibraryViews, carried_over
from origenerator.one_look import Look


class Read(NamedTuple):
    rows: list[dict]
    meta: dict
    requests: list[dict]
    fingerprint: tuple[int, int]
    version: int | None = None
    prepared: Prepared | None = None
    job_rows: JobRows | None = None


def read_whole(db, last: Read | None = None, *, held: list[dict] = ()) -> Read:
    version = db.library_version()
    if last is not None and last.version == version:
        return last
    rows = carried_over(db.list_generations(), held)
    meta = db.folder_meta_map()
    return Read(rows, meta, db.list_requests(), _fingerprint(rows, meta), version,
                job_rows=JobRows(rows))


class Prepared(NamedTuple):
    library: LibrarySnapshot
    names: _NamesOnceWorkedOut
    over: LibrarySnapshot
    state: tuple[int, int]
    orientations: tuple
    customs_by_orientation: dict[str, list]
    requests: list[dict]
    arrived: list[dict]
    searched: object = None
    look: Look | None = None

    def name_of(self, prompt_id: str | None) -> str:
        return self.names.of(prompt_id)

    def named_folders(self) -> list:
        return gallery.named_folders(
            [folder for orientation in self.orientations for folder in self.library.tree(orientation)],
            self.library.folder_meta, every_custom_collection(self.customs_by_orientation))


class _NamesOnceWorkedOut:
    def __init__(self, item_names) -> None:
        self._item_names = item_names
        self.naming: Naming | None = None

    def of(self, prompt_id: str | None) -> str:
        return (self.naming or self._item_names).of(prompt_id)

    def version(self) -> int:
        return (self.naming or self._item_names).version


class LibraryReadings:
    def __init__(self, db, item_names, publish_names: Callable[[dict[str, str]], None], *,
                 populating: Callable[[], frozenset[str]] = frozenset) -> None:
        self._db = db
        self._populating = populating
        self._item_names = item_names
        self._publish_names = publish_names
        self.reading = LibrarySnapshot([])
        self.folder_meta: dict[str, dict] = {}
        self.requests: list[dict] = []
        self.customs_by_orientation: dict[str, list] = {}
        self._orientations: tuple = ()
        self.drawn_version = 0
        self._fingerprint: tuple = (None, None)
        self._read_at = None
        self._fingerprinted_at = None
        self._lists_built_from = None
        self._fingerprinted: KeptForTheSameRows[list[dict], int] = KeptForTheSameRows()
        self.drawn_from: Prepared | None = None
        self._superseded: list[Prepared | None] = []
        self._before_drawn: LibraryViews | None = None

    @property
    def customs(self) -> list:
        return every_custom_collection(self.customs_by_orientation)

    @property
    def just_arrived(self) -> list[dict]:
        return self.drawn_from.arrived

    @property
    def live_ids(self) -> KeysView[str]:
        return self.reading.rows_by_id.keys()

    def now(self) -> LibrarySnapshot:
        if self.drawn_version:
            return self.reading
        if self._before_drawn is None:
            self._before_drawn = LibraryViews(self._db)
        return self._before_drawn.now()

    def read(self) -> tuple[list[dict], dict]:
        self._read_at = self._db.library_version()
        return self._db.list_generations(), self._db.folder_meta_map()

    def unmoved_since_read(self) -> bool:
        return self._fingerprinted_at == self._db.library_version()

    def moved_to(self, rows, meta) -> bool:
        self._fingerprinted_at = self._read_at
        return self._moved_to(self._fingerprint_of(rows, meta))

    def moved_to_read(self, read: Read) -> bool:
        self._fingerprinted.keep(read.rows, read.fingerprint[0])
        self._fingerprinted_at = read.version
        return self._moved_to(read.fingerprint)

    def _moved_to(self, fingerprint) -> bool:
        moved = fingerprint != self._fingerprint
        self._fingerprint = fingerprint
        return moved

    def is_news(self, read: Read, read_at: int) -> bool:
        self._fingerprinted.keep(read.rows, read.fingerprint[0])
        if read_at != self.drawn_version:
            return False
        self._fingerprinted_at = read.version
        if read.fingerprint == self._fingerprint:
            return False
        self._fingerprint = read.fingerprint
        return True

    def read_and_prepare(self, last: Read | None, orientations, *, even_unmoved: bool = False) -> Read:
        self._superseded.clear()
        read = read_whole(self._db, last, held=self.reading.rows)
        if read.fingerprint == self._fingerprint and not even_unmoved:
            return read
        return read._replace(prepared=self.prepare(read.rows, read.meta, orientations, read.fingerprint))

    def take(self, rows, meta, orientations, prepared: Prepared | None = None) -> LibrarySnapshot:
        if prepared is None or not self.still_over(prepared, orientations):
            prepared = self.prepare(rows, meta, orientations, self._fingerprint_of(rows, meta))
        self.folder_meta = meta
        self.drawn_version += 1
        self._superseded[:] = [self.drawn_from]
        self.drawn_from = prepared
        library = self.reading = prepared.library
        if prepared.names.naming is not None:
            self._lists_built_from = prepared.state
            self._item_names.adopt(prepared.names.naming)
            self._publish_names(prepared.names.naming.by_file)
        self._orientations = tuple(orientations)
        self.customs_by_orientation = prepared.customs_by_orientation
        self.requests = prepared.requests
        return library

    def as_it_stands(self) -> LibrarySnapshot:
        before, drawn_from = self.reading, self.drawn_from
        return LibrarySnapshot(self._db.list_generations(), before.held_rows,
                               folder_meta=self.folder_meta, name_of=drawn_from.name_of,
                               previous=before, names_version=drawn_from.names.version,
                               populating=self._populating)

    def show_sides(self, orientations) -> None:
        self._orientations = tuple(orientations)
        self.customs_by_orientation = _customs_by_orientation(self.reading, orientations)

    def prepare(self, rows, meta, orientations, state: tuple[int, int]) -> Prepared:
        before = self.reading
        moved = state != self._lists_built_from
        names = _NamesOnceWorkedOut(self._item_names)
        library = LibrarySnapshot(rows, trash_collection.trash_items(self._db.list_trashed()),
                                  folder_meta=meta, name_of=names.of,
                                  custom_collections=self._db.list_custom_collections(),
                                  previous=before, names_version=names.version,
                                  populating=self._populating)
        if moved:
            names.naming = self._item_names.work_out(
                library.rows, library.held_rows, library.image_index, library.readings)
            self._item_names.record(names.naming)
        for orientation in orientations:
            library.collection_counts(orientation)
        library.recently_worked(orientations)
        library.make_ready_what_was_asked_of(before)
        _ = (library.files_made, library.job_rows, library.animations_made, library.recency,
             library.rows_by_id, library.image_rows)
        return Prepared(library, names, before, state, tuple(orientations),
                        _customs_by_orientation(library, orientations),
                        self._db.list_requests(), _arrived(library.rows, before.rows))

    def still_over(self, prepared: Prepared, orientations) -> bool:
        return prepared.over is self.reading and prepared.orientations == tuple(orientations)

    def _fingerprint_of(self, rows, meta) -> tuple[int, int]:
        return self._fingerprinted.of(rows, _rows_fingerprint), _folder_meta_fingerprint(meta)

    def folder_key_of(self, row: dict) -> str:
        return gallery.settings_folder_key(row, self.reading.image_index)

    def folder_keys(self) -> Callable[[dict], str]:
        if self.drawn_version:
            return self.folder_key_of
        image_index = gallery.image_config_index_of(self._db.list_generations())
        return lambda row: gallery.settings_folder_key(row, image_index)

    def folder_key_for(self, workflow_name: str, params: dict,
                       workflow_version: str | None = None) -> str:
        return gallery.folder_key_for(workflow_name, params, self.reading.image_index,
                                      workflow_version)

    def leaf_folders(self, keys) -> dict[str, list[dict]]:
        return self.reading.leaf_folders(self._orientations, keys)

    def folder_meta_edited(self) -> None:
        self._fingerprint = (self._fingerprint[0], _folder_meta_fingerprint(self.folder_meta))
        self.drawn_version += 1

    def row_for(self, prompt_id: str) -> dict | None:
        row = self._db.get_generation(prompt_id)
        if row:
            return row
        return next((held for held in self.reading.held_rows
                     if held["prompt_id"] == prompt_id), None)


def _customs_by_orientation(library: LibrarySnapshot, orientations) -> dict[str, list]:
    return {orientation: library.custom_collections(orientation) for orientation in orientations}


def every_custom_collection(customs_by_orientation: dict[str, list]) -> list:
    return [folder for folders in customs_by_orientation.values() for folder in folders]


def _arrived(rows, before) -> list[dict]:
    upscale_before = {row["prompt_id"]: row.get("evolver_upscale") for row in before}
    return [row for row in rows if row["prompt_id"] not in upscale_before
            or upscale_before[row["prompt_id"]] != row.get("evolver_upscale")]


def _fingerprint(rows, meta) -> tuple[int, int]:
    return _rows_fingerprint(rows), _folder_meta_fingerprint(meta)


def _rows_fingerprint(rows) -> int:
    return hash(tuple(_where_it_is_drawn(r) if is_in_progress(r) else _all_it_shows(r)
                      for r in rows if not is_an_enhance_being_made(r)))


def _where_it_is_drawn(row) -> tuple:
    return row.get("prompt_id"), row.get("workflow_name"), row.get("params_json")


def _all_it_shows(row) -> tuple:
    return (row.get("prompt_id"), row.get("status"), row.get("thumbnail_path"),
            row.get("workflow_name"), row.get("params_json"), row.get("output_files"),
            row.get("evolver_upscale"), row.get("evolver_upscaled_at"))


def _folder_meta_fingerprint(meta) -> int:
    return hash(tuple(sorted(
        (k, v.get("custom_name"), v.get("favorite")) for k, v in meta.items()
    )))
