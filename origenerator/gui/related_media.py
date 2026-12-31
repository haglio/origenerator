from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from itertools import chain
from typing import NamedTuple

from app_support.comfy_file_refs import frame_name
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget
from shared_ui.flow_layout import FlowLayout
from shared_ui.spacing import GAP_MEDIUM

from origenerator.content import as_sentence, item_words, non_ai_clip_heading
from origenerator.gallery import (
    can_be_linked_to,
    images_named_among,
    is_in_progress,
    item_type_of,
    media_type_of_row,
    parse_params,
    source_image_of,
    start_images_among,
    videos_from_source_image,
    was_made_from,
    was_taken_from,
)
from origenerator.gallery.frames_taken import frame_taken_from
from origenerator.gallery.non_ai import alternate_versions, started_from_no_image
from origenerator.gallery.output import frame_names_of, is_a_flick
from origenerator.gui.change_tip import change_tip
from origenerator.gui.collapsible_section import CollapsibleSection
from origenerator.gui.inflight import InFlightItem
from origenerator.gui.inflight_items import item_of_its_row_alone
from origenerator.gui.source_tile import SourceTile
from origenerator.gui.trash_box import TILE_GAP, place_tiles
from origenerator.kept_for_the_same_rows import KeptForTheSameRows
from origenerator.media import MediaType
from origenerator.row_readings import RowReadings
from origenerator.voice.dictation import words_of
from origenerator.workflows.krea2_add_person import ADD_PERSON
from origenerator.workflows.pose_transfer import STRUCTURE_IMAGE, is_on


def _is_request(record: dict | None) -> bool:
    return bool(words_of(record))


def _change_tip(record: dict, before: dict | None, after: dict | None) -> str:
    return change_tip((before or {}).get("thumbnail_path"), (after or {}).get("thumbnail_path"),
                      tuple(record.get(side) or "" for side in (
                          "old_positive", "old_negative", "new_positive", "new_negative")))


LINKS = "Links"
ANIMATED_FROM = "Animated from"
ANIMATED_FROM_STARTING_FRAME_OF = "Animated from starting frame of"
ANIMATED_FROM_A_FRAME_OF = "Animated from a frame of"
ANIMATED_INTO = "Animated into"
STARTING_FRAME_ANIMATED_INTO = "Starting frame animated into"
A_FRAME_ANIMATED_INTO = "A frame animated into"
PERSON_ADDED_TO = {
    ANIMATED_FROM: "Person added to",
    ANIMATED_FROM_STARTING_FRAME_OF: "Person added to starting frame of",
    ANIMATED_FROM_A_FRAME_OF: "Person added to a frame of",
}
PERSON_ADDED_IN = {
    ANIMATED_INTO: "Person added in",
    STARTING_FRAME_ANIMATED_INTO: "Person added to starting frame in",
    A_FRAME_ANIMATED_INTO: "Person added to a frame in",
}
FULL_VIDEO = "Full video"
ALTERNATE_VERSION_OF = "Alternate version of"
STRUCTURE_IMAGE_HEADING = "Structure image"
USED_AS_STRUCTURE_IMAGE_FOR = "Used as Structure image for"


def _has_a_person_added(row: dict) -> bool:
    return row.get("workflow_name") == ADD_PERSON


def _made_into(heading: str, item: dict) -> str:
    return PERSON_ADDED_IN[heading] if _has_a_person_added(item) else heading


_WITH_A_PERSON_ADDED: KeptForTheSameRows[list[dict], list[dict]] = KeptForTheSameRows(lists_kept=2)


def _with_a_person_added(images: list[dict]) -> list[dict]:
    return _WITH_A_PERSON_ADDED.of(
        images, lambda rows: [row for row in rows if _has_a_person_added(row)])


def structure_image_named_by(row: dict) -> str | None:
    params = parse_params(row.get("params_json"))
    return params.get(STRUCTURE_IMAGE) if is_on(params) else None


_BY_STRUCTURE_IMAGE: KeptForTheSameRows[list[dict], dict[str, list[dict]]] = (
    KeptForTheSameRows(lists_kept=4))

_HELD_BY_KIND: KeptForTheSameRows[list[dict], dict[MediaType | None, list[dict]]] = (
    KeptForTheSameRows())


def _by_kind(rows: list[dict]) -> dict[MediaType | None, list[dict]]:
    by_kind: dict[MediaType | None, list[dict]] = {}
    for row in rows:
        by_kind.setdefault(media_type_of_row(row), []).append(row)
    return {MediaType.IMAGE: [], MediaType.VIDEO: [], **by_kind}


def is_the_full_video_of(source: dict, cut: dict) -> bool:
    return started_from_no_image(source) and not is_a_flick(cut)


def trimmed_from(source: dict, cut: dict) -> str:
    return (FULL_VIDEO if is_the_full_video_of(source, cut)
            else f"Trimmed from {item_words(item_type_of(source))[0]}")


def trimmed_into(source: dict, cut: dict) -> str:
    return (non_ai_clip_heading() if is_the_full_video_of(source, cut)
            else f"Trimmed into {item_words(item_type_of(cut))[0]}")


def animated_using_settings_of(lender: dict) -> str:
    return f"Animated using {item_words(item_type_of(lender))[0]} settings of"


def settings_used_for_animation_of(lender: dict) -> str:
    return f"{as_sentence(item_words(item_type_of(lender))[0])} settings used for animation of"


class _Link(NamedTuple):
    heading: str
    row: dict
    name: str
    tip: str
    movie: str | None
    in_trash: bool


class _LinkRow(QWidget):
    activated = Signal(str)

    def __init__(self, movie_of: Callable[[dict], str | None]):
        super().__init__()
        self._movie_of = movie_of
        self._drawn: list[_Link] = []
        self._in_flight: Mapping[str, InFlightItem] = {}
        self._flow = FlowLayout(self, spacing=TILE_GAP)
        self.hide()

    def show_links(self, links: list[tuple[str, dict]], name_of: Callable[[str], str],
                   in_trash: frozenset[str] = frozenset(),
                   tips: dict[str, str] | None = None) -> None:
        wanted = [_Link(heading, row, name_of(row["prompt_id"]),
                        (tips or {}).get(row["prompt_id"], ""), self._movie_of(row),
                        row["prompt_id"] in in_trash)
                  for heading, row in links]
        if wanted == self._drawn:
            return
        self._drawn = wanted
        while self._flow.count():
            placed = self._flow.takeAt(0).widget()
            placed.setParent(None)
            placed.deleteLater()
        tiles = [(self._tile(link), link.in_trash) for link in wanted]
        place_tiles(tiles, self._flow.addWidget)
        for tile, _held in tiles:
            tile.show()
        self._show_the_runs()
        self.setVisible(bool(links))

    def note_in_flight(self, items: Mapping[str, InFlightItem]) -> None:
        self._in_flight = items
        self._show_the_runs()

    def _show_the_runs(self) -> None:
        being_made = {link.row["prompt_id"]: link.row for link in self._drawn
                      if is_in_progress(link.row)}
        if not being_made:
            return
        for tile in self.findChildren(SourceTile):
            row = being_made.get(tile.prompt_id)
            item = self._in_flight.get(tile.prompt_id)
            if row is not None and (item is not None or tile.run is None):
                tile.show_run(item or item_of_its_row_alone(row))

    def _tile(self, link: _Link) -> SourceTile:
        tile = SourceTile(self)
        tile.change_mark.show_change(link.tip)
        tile.activated.connect(self.activated)
        tile.show_source(link.row, link.name, heading=link.heading,
                         item_type=item_type_of(link.row), movie=link.movie,
                         gray=link.heading == animated_using_settings_of(link.row))
        return tile


@dataclass(frozen=True, kw_only=True)
class RelatedLookups:
    row_of: Callable[[str], dict | None]
    name_of: Callable[[str], str]
    animated_preview: Callable[[dict], str | None]
    request_of: Callable[[str], dict | None]
    requests_about: Callable[[str], list[dict]]
    video_rows: Callable[[], list[dict]] = list
    held_rows: Callable[[], list[dict]] = list
    readings: Callable[[], RowReadings] = RowReadings


class RelatedMedia(QWidget):
    link_clicked = Signal(str)

    def __init__(self, lookups: RelatedLookups, parent=None):
        super().__init__(parent)
        self._video_rows = lookups.video_rows
        self._row_of = lookups.row_of
        self._name_of = lookups.name_of
        self._held_rows = lookups.held_rows
        self._readings = lookups.readings
        self._animated_preview = lookups.animated_preview
        self._request_of = lookups.request_of
        self._requests_about = lookups.requests_about
        self._shown: dict | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._section = CollapsibleSection(LINKS)
        layout.addWidget(self._section)
        rows_host = QWidget()
        rows = QVBoxLayout(rows_host)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(GAP_MEDIUM)
        self._section.content_form().addRow(rows_host)
        self._requests = _LinkRow(self._movie_of)
        self._batch_modified = _LinkRow(self._movie_of)
        self._animations = _LinkRow(self._movie_of)
        self._trims = _LinkRow(self._movie_of)
        self._versions = _LinkRow(self._movie_of)
        self._structures = _LinkRow(self._movie_of)
        for row in self._rows():
            row.activated.connect(self.link_clicked)
            rows.addWidget(row)
        self._follow_the_rows()

    def _movie_of(self, row: dict) -> str | None:
        return self._animated_preview(row) if media_type_of_row(row) == MediaType.VIDEO else None

    def _follow_the_rows(self) -> None:
        self.setVisible(any(not row.isHidden() for row in self._rows()))

    def note_in_flight(self, items: Mapping[str, InFlightItem]) -> None:
        for row in self._rows():
            row.note_in_flight(items)

    def reread(self, image_rows: list[dict]) -> None:
        if self._shown is not None:
            self.show_row(self._shown, image_rows)

    def show_row(self, row: dict, image_rows: list[dict]) -> None:
        self._shown = row
        in_the_library = start_images_among(image_rows)
        held = self._held_of_kind(MediaType.IMAGE)

        def start_image_of(item: dict) -> dict | None:
            return in_the_library(item) or source_image_of(item, held)
        in_the_library_and_held = (self._video_rows(), self._held_of_kind(MediaType.VIDEO))
        made_from_images = (*in_the_library_and_held, *map(_with_a_person_added, (image_rows, held)))
        videos = [video for video in chain(*in_the_library_and_held) if can_be_linked_to(video)]
        prompt_id = row.get("prompt_id")
        self.show_requests_and_batch_modified(prompt_id)
        cut_from, animated_from = self._made_from(row, start_image_of, videos)
        into = (STARTING_FRAME_ANIMATED_INTO if media_type_of_row(row) == MediaType.VIDEO
                else ANIMATED_INTO)
        self._animations.show_links(
            [(PERSON_ADDED_TO[heading] if _has_a_person_added(row) else heading, source)
             for heading, source in animated_from] + self._settings_from(row)
            + [(_made_into(into, item), item) for item in
               self._animated_videos(row, start_image_of, made_from_images)]
            + [(_made_into(A_FRAME_ANIMATED_INTO, item), item)
               for frame in self._frames_picked_from(row, [*image_rows, *held])
               for item in self._animated_from(frame, start_image_of, made_from_images)]
            + self._made_with_settings_of(row, videos),
            self._name_of, self._trashed())
        alternates = alternate_versions(row, videos) if prompt_id else []
        cut_from_here = {prompt_id, *(version["prompt_id"] for version in alternates)} - {None}
        self._trims.show_links(
            cut_from + [(trimmed_into(row, video), video) for video in videos
                            if video.get("trimmed_from") in cut_from_here],
            self._name_of, self._trashed())
        self._versions.show_links([(ALTERNATE_VERSION_OF, version) for version in alternates],
                                  self._name_of, self._trashed())
        self._structures.show_links(
            self._structure_links(row, (image_rows, held, *in_the_library_and_held)),
            self._name_of, self._trashed())
        self._follow_the_rows()

    def _by_structure_image(self, items: list[dict]) -> dict[str, list[dict]]:
        named_by = self._readings().of("structure image", structure_image_named_by)
        by_name: dict[str, list[dict]] = {}
        for item in items:
            named = named_by(item)
            if named:
                by_name.setdefault(frame_name(named), []).append(item)
        return by_name

    def _structure_links(self, row: dict, lists: tuple[list[dict], ...]) -> list[tuple[str, dict]]:
        images, held_images = lists[:2]
        named = structure_image_named_by(row)
        structure = images_named_among(images)(named) or images_named_among(held_images)(named)
        here = [(STRUCTURE_IMAGE_HEADING, structure)] if structure is not None else []
        if media_type_of_row(row) != MediaType.IMAGE:
            return here
        return here + [(USED_AS_STRUCTURE_IMAGE_FOR, item)
                       for items in lists
                       for name in frame_names_of(row.get("output_files"))
                       for item in _BY_STRUCTURE_IMAGE.of(items, self._by_structure_image).get(name, [])
                       if can_be_linked_to(item)]

    def folds(self) -> dict[str, bool]:
        return {LINKS: self._section.is_collapsed()}

    def set_folds(self, saved: dict) -> None:
        folded = saved.get(LINKS)
        if isinstance(folded, bool):
            self._section.set_collapsed(folded)

    def _rows(self) -> tuple[_LinkRow, ...]:
        return (self._requests, self._batch_modified, self._animations, self._trims,
                self._versions, self._structures)

    def clear(self) -> None:
        self._shown = None
        for row in self._rows():
            row.show_links([], self._name_of)
        self._follow_the_rows()

    def _trimmed_from(self, row: dict) -> dict | None:
        return self._item(row["trimmed_from"]) if row.get("trimmed_from") else None

    def _source_of(self, row: dict, start_image_of) -> dict | None:
        trimmed = self._trimmed_from(row)
        if trimmed is not None:
            return trimmed
        frame = start_image_of(row)
        return (frame if frame is not None and was_made_from(row, frame)
                and not was_taken_from(frame, row) else None)

    def _made_from(self, row: dict, start_image_of, videos: list[dict]):
        trimmed = self._trimmed_from(row)
        if trimmed is not None:
            return [(trimmed_from(version, row), version)
                    for version in (trimmed, *alternate_versions(trimmed, videos))], []
        frame = self._source_of(row, start_image_of)
        if frame is None:
            return [], []
        picked_from = self._video_picked_from(frame, videos)
        if picked_from is not None:
            return [], [(ANIMATED_FROM_A_FRAME_OF, picked_from)]
        taken_from = next((video for video in videos if was_taken_from(frame, video)
                           and start_image_of(video) == frame), None)
        if taken_from is not None:
            return [], [(ANIMATED_FROM_STARTING_FRAME_OF, taken_from)]
        return [], [(ANIMATED_FROM, frame)]

    def _settings_from(self, row: dict) -> list[tuple[str, dict]]:
        video_id = row.get("source_video")
        video = self._item(video_id) if video_id else None
        return [(animated_using_settings_of(video), video)] if video is not None else []

    def _made_with_settings_of(self, lender: dict, videos: list[dict]) -> list:
        prompt_id = lender.get("prompt_id")
        return [(settings_used_for_animation_of(lender), video) for video in videos
                if prompt_id and video.get("source_video") == prompt_id]

    def show_requests_and_batch_modified(self, prompt_id: str | None) -> None:
        request = self._request_of(prompt_id) if prompt_id else None
        made_from = self._item(request["source_prompt_id"]) if request else None
        made_into = [(record, made)
                     for record in (self._requests_about(prompt_id) if prompt_id else [])
                     if (made := self._item(record["prompt_id"])) is not None]
        shown = self._item(prompt_id) if made_from is not None or made_into else None
        for links, is_request, from_heading, into_heading in (
                (self._requests, True, "Requested from", "Requested into"),
                (self._batch_modified, False, "Batch-modified from", "Batch-modified into")):
            here = ([(from_heading, made_from, request, (made_from, shown))]
                    if made_from is not None and _is_request(request) == is_request else [])
            here += [(into_heading, made, record, (shown, made)) for record, made in made_into
                     if _is_request(record) == is_request]
            links.show_links(
                [(heading, row) for heading, row, _record, _pair in here],
                self._name_of, self._trashed(),
                tips={row["prompt_id"]: _change_tip(record, *pair)
                      for _heading, row, record, pair in here})
        self._follow_the_rows()

    def _trashed(self) -> frozenset[str]:
        return frozenset(held["prompt_id"] for held in self._held_rows())

    def _held_of_kind(self, kind: MediaType) -> list[dict]:
        return _HELD_BY_KIND.of(self._held_rows(), _by_kind)[kind]

    def _item(self, prompt_id: str) -> dict | None:
        row = self._row_of(prompt_id) or next(
            (held for held in self._held_rows() if held["prompt_id"] == prompt_id), None)
        return row if row is not None and can_be_linked_to(row) else None

    def _animated_videos(self, row: dict, start_image_of, among: tuple[list[dict], ...]
                         ) -> list[dict]:
        image = row
        if media_type_of_row(row) != MediaType.IMAGE:
            image = start_image_of(row)
            if image is None or not was_taken_from(image, row):
                return []
        return self._animated_from(image, start_image_of, among)

    @staticmethod
    def _frames_picked_from(row: dict, images: list[dict]) -> list[dict]:
        if media_type_of_row(row) != MediaType.VIDEO:
            return []
        return [image for image in images
                if (taken := frame_taken_from(image)) is not None
                and taken[0] == row.get("prompt_id") and taken[1] is not None]

    @staticmethod
    def _video_picked_from(frame: dict, videos: list[dict]) -> dict | None:
        taken = frame_taken_from(frame)
        if taken is None or taken[1] is None:
            return None
        return next((video for video in videos if video.get("prompt_id") == taken[0]), None)

    def _animated_from(self, image: dict, start_image_of, among: tuple[list[dict], ...]
                       ) -> list[dict]:
        could_name_it = [video for videos in among
                         for video in videos_from_source_image(image, videos)
                         if can_be_linked_to(video)]
        return [video for video in could_name_it
                if (self._source_of(video, start_image_of) or {}).get("prompt_id")
                == image["prompt_id"]]
