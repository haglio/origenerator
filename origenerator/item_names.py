from __future__ import annotations

from collections import defaultdict
from typing import NamedTuple

from origenerator import gallery
from origenerator.gallery.frames_taken import frame_taken_from
from origenerator.gallery.item_numbers import ItemNumber, item_name, number_items
from origenerator.gallery.non_ai import recorded_title
from origenerator.gallery.output import stems_made_as
from origenerator.gallery.tree import rows_with_a_folder
from origenerator.row_readings import RowReadings
from origenerator.trash_collection import trash_items


class Naming(NamedTuple):
    names: dict[str, str]
    wearing: dict[str, str]
    by_file: dict[str, str]
    numbers_to_record: dict
    version: int

    def of(self, prompt_id: str | None) -> str:
        return self.names.get(prompt_id, "")


class ItemNames:

    def __init__(self, numbers):
        self._numbers = numbers
        self._names: dict[str, str] = {}
        self._wearing: dict[str, str] = {}
        self.version = 0

    @classmethod
    def from_rows(cls, db, rows: list[dict]) -> ItemNames:
        names = cls(db)
        names.take(rows, trash_items(db.list_trashed()), gallery.start_frame_index(rows))
        return names

    def take(self, rows: list[dict], held_rows: list[dict], image_index: dict,
             readings: RowReadings | None = None) -> None:
        naming = self.work_out(rows, held_rows, image_index, readings)
        self.record(naming)
        self.adopt(naming)

    def work_out(self, rows: list[dict], held_rows: list[dict], image_index: dict,
                 readings: RowReadings | None = None, *, all_lists: list[dict] = ()) -> Naming:
        readings = readings or RowReadings()
        source_image_of = readings.looking_up("source image", gallery.source_image_id_in,
                                              image_index)
        video_of_frame = _videos_of_starting_frames(rows, held_rows, source_image_of)
        folder_of = readings.looking_up("settings folder", gallery.settings_folder_key,
                                        image_index)
        folders: dict[str, list[str]] = defaultdict(list)
        for row in _items_oldest_first(rows, held_rows):
            if row["prompt_id"] not in video_of_frame and recorded_title(row) is None:
                folders[folder_of(row)].append(row["prompt_id"])
        recorded = self._numbers.list_item_numbers()
        numbering = number_items(folders, recorded)
        changed = {prompt_id: item for prompt_id, item in numbering.items()
                   if recorded.get(prompt_id) != item}
        names = {prompt_id: item_name(item) for prompt_id, item in numbering.items()}
        names.update({row["prompt_id"]: title for row in rows
                      if (title := recorded_title(row)) is not None})
        wearing = {name: prompt_id for prompt_id, name in names.items()}
        names.update({frame: names[video] for frame, video in video_of_frame.items()
                      if video in names})
        named_before = self._names
        return Naming(names, wearing, _names_by_file(rows, names, all_lists), changed,
                      self.version if names == named_before else self.version + 1)

    def record(self, naming: Naming) -> None:
        if naming.numbers_to_record:
            self._numbers.record_item_numbers(naming.numbers_to_record)

    def adopt(self, naming: Naming) -> None:
        self._names = naming.names
        self._wearing = naming.wearing
        self.version = naming.version

    def of(self, prompt_id: str | None) -> str:
        return self._names.get(prompt_id, "")

    def prompt_id_of(self, name: str) -> str | None:
        return self._wearing.get(name)


def names_shown(db, rows: list[dict], items: list[dict]) -> dict[str, str]:
    recorded = db.list_item_numbers()
    names = {row["prompt_id"]: _name_kept_for_good(row, recorded) for row in items}
    if all(names.values()):
        return names
    worked_out = ItemNames.from_rows(db, rows)
    return {prompt_id: worked_out.of(prompt_id) for prompt_id in names}


def _name_kept_for_good(row: dict, recorded: dict[str, tuple[str, int]]) -> str | None:
    title, number = recorded_title(row), recorded.get(row["prompt_id"])
    return title or (item_name(ItemNumber(*number)) if number is not None else None)


def _names_by_file(rows: list[dict], names: dict[str, str], all_lists: list[dict]) -> dict[str, str]:
    stems_of = {row["prompt_id"]: stems_made_as(row) for row in rows}
    by_file = {stem: name for prompt_id, stems in stems_of.items() if (name := names.get(prompt_id))
               for stem in stems}
    in_the_order_all_lists = dict.fromkeys([*(row["prompt_id"] for row in all_lists), *stems_of])
    return {stem: by_file[stem] for prompt_id in in_the_order_all_lists
            for stem in stems_of.get(prompt_id, ()) if stem in by_file}


def _videos_of_starting_frames(rows: list[dict], held_rows: list[dict],
                               source_image_of) -> dict[str, str]:
    row_of = {row["prompt_id"]: row for row in rows}
    videos: dict[str, str] = {}
    for video in [*rows, *held_rows]:
        frame = row_of.get(source_image_of(video))
        if frame is not None and gallery.was_taken_from(frame, video):
            videos.setdefault(frame["prompt_id"], video["prompt_id"])
    for row in rows:
        taken = frame_taken_from(row)
        if taken is not None and taken[1] is not None and taken[0] in row_of:
            videos.setdefault(row["prompt_id"], taken[0])
    return videos


def _items_oldest_first(rows: list[dict], held_rows: list[dict]) -> list[dict]:
    items = [row for row in rows_with_a_folder([*reversed(rows), *held_rows])
             if gallery.produced_output(row) or gallery.is_in_progress(row)]
    return sorted(items, key=lambda row: (row.get("created_at") or "", row.get("id") or 0))
