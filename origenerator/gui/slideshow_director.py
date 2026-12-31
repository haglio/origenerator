from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, replace
from functools import cached_property, partial
from pathlib import Path
from random import randrange
from typing import NamedTuple, Protocol

from app_support.gallery_rows import source_of
from funestra.hud_place import HudPlace
from funestra.hud_placement import HudCorner
from funestra.hud_title import (
    IN_ORDER_LABELS,
    LATEST_LABEL,
    LONGEST_LABEL,
    OLDEST_LABEL,
    SHORTEST_LABEL,
    SHUFFLE_LABEL,
)
from funestra.omnipause import TOGGLE, turn
from funestra.volume import VolumeHud
from PySide6.QtCore import QObject, QRect, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget
from shared_ui.foreground import bring_to_front
from shared_ui.geometry import LANDSCAPE, PORTRAIT
from shared_ui.message_shape import FAVORITE, INFO, WARNING

from origenerator import gallery
from origenerator.config import FRAMES_BEING_MADE_DIR, OUTPUT_PLACES, STATE_DIR
from origenerator.fun_time_bridge import (
    MainFunestrasColumn,
    ask_for_omnipause,
    ask_the_main_funestra_to_play,
    tell_of_a_lock,
    tell_the_main_funestras_map,
)
from origenerator.fun_time_mode import majority_geometry, region_for_items
from origenerator.funscript import funscript_of
from origenerator.gallery import sort_order
from origenerator.gallery.collection import ALL_COLLECTIONS, folder_collection
from origenerator.gallery.collection import (
    ALL_ITEMS_KEY as _ALL_ITEMS_KEY,
)
from origenerator.gallery.collection import (
    ALL_ITEMS_LABEL as _ALL_ITEMS_LABEL,
)
from origenerator.gallery.collection import (
    FAVORITES_KEY as _FAVORITES_KEY,
)
from origenerator.gallery.collection import collection as _collection
from origenerator.gallery.geometries import (
    GEOMETRIES as _GEOMETRIES,
)
from origenerator.gallery.geometries import (
    geometry_covers,
    geometry_holds,
    the_geometry_of,
    the_one_geometry_on,
)
from origenerator.gallery.non_ai import started_from_no_image, video_kino_plays
from origenerator.genau_flicks import AS_GENAU_STARTS, GenauLeft
from origenerator.genau_flicks import restored as genau_restored
from origenerator.genau_flicks import saved as genau_saved
from origenerator.generation_state import GenerationSource
from origenerator.gui import omnipause
from origenerator.gui.action_presses import striking
from origenerator.gui.frame_files import FrameFiles
from origenerator.gui.funestra_asks import AsksFromTheFunestra
from origenerator.gui.funestra_program import OwnFunestras
from origenerator.gui.funestra_slideshow import (
    FunestraSlideshow,
    Hosting,
    Playing,
    Seat,
)
from origenerator.gui.genau_on_screen import GenauOnScreen
from origenerator.gui.hud_nav_map import NavMapNeighbors, NavMapRow
from origenerator.gui.main_funestras_map import main_funestras_column, main_funestras_map
from origenerator.gui.on_its_own_funestra import HudWear, OnItsOwnFunestra, OwnWiring
from origenerator.gui.region_openings import RegionOpening, RegionOpenings
from origenerator.gui.regions_left import RegionLeft, restored_regions, saved_regions
from origenerator.gui.slideshow_lock import LockedOn, lock_held
from origenerator.gui.slideshow_wiring import (
    NOTHING_CARRIED,
    Carrying,
    DirectorSources,
    DirectorSurroundings,
    HudFacts,
    Listing,
    Showing,
    SlideshowActions,
)
from origenerator.gui.standalone_genau import GenauSources, StandaloneGenau
from origenerator.gui.two_screens import TwoScreens
from origenerator.gui.what_can_play import WhatCanPlay
from origenerator.item_geometry import (
    filter_rows,
    geometry_key,
    plays_in_a_slideshow,
    row_geometry,
    together,
    what_plays_at,
)
from origenerator.item_geometry import (
    split_key as _split_collection_key,
)
from origenerator.media import MediaType
from origenerator.nav_map import (
    SlideGroups,
    Surroundings,
    actions_lines,
    beyond_the_row,
)
from origenerator.one_look import looking_once
from origenerator.slideshow import (
    Slide,
    SlideshowFilters,
    SlideshowState,
    in_order,
)
from origenerator.slideshow_buttons import HAS_THE_OSR2
from origenerator.voice.app_commands import AppCommand
from origenerator.voice.dictation import words_of
from origenerator.voice.slideshow_commands import SlideshowCommand

logger = logging.getLogger(__name__)

_ABOUT_THE_SLIDE_SAID_OVER = frozenset({AppCommand.CULL, AppCommand.FAVORITE, AppCommand.LOCK})

_OPENINGS_KEPT_FRESH_MS = 10 * 60 * 1000



_ORDER_LABELS = {sort_order.LATEST: LATEST_LABEL, sort_order.OLDEST: OLDEST_LABEL,
                 sort_order.LONGEST: LONGEST_LABEL, sort_order.SHORTEST: SHORTEST_LABEL}


class SlideshowHost(Protocol):
    def refresh(self) -> None: ...

    def off_thread(self, work, done) -> None: ...

    def window(self): ...

    def follow_link(self, prompt_id: str) -> None: ...

    def follow_a_lock(self, prompt_id: str) -> None: ...

    def reveal(self, prompt_id: str) -> bool: ...

    def trash_generation(self, prompt_id: str) -> None: ...

    def favorite_generation(self, prompt_id: str, favorite: bool = True) -> None: ...

    def set_room_paused(self, paused: bool) -> None: ...

    def relieve(self) -> None: ...

    def accept_what_the_mic_was_not_sure_of(self) -> bool: ...


class _PlayedFrom(NamedTuple):
    location: object
    geometry: str | None
    switch: str | None = None
    collection_location: object = None


class _LibraryInOrder(NamedTuple):
    key: str
    rows: list[dict]
    items: list
    order_label: str


@dataclass(frozen=True)
class HeldSlideshow:
    items: tuple
    geometry: str | None
    order_label: str
    state: SlideshowState
    filters: SlideshowFilters


def _still_up(slideshow):
    return slideshow if slideshow is not None and slideshow.is_showing() else None


def _place_of(prompt_id: str, items) -> int | None:
    return next((index for index, item in enumerate(items) if item[2] == prompt_id), None)


def _place_among(kept, state: SlideshowState) -> SlideshowState:
    order = tuple(prompt_id for prompt_id in state.order if prompt_id in kept)
    if state.current in kept:
        return replace(state, order=order)
    after = state.order.index(state.current) + 1 if state.current in state.order else 0
    following = next((prompt_id for prompt_id in (*state.order[after:], *state.order[:after])
                      if prompt_id in kept), None)
    return replace(state, order=order, current=following, locked=False, version_index=0)


def _item_opened_on(items, start: int | None, resume: SlideshowState | None) -> str | None:
    if start is not None:
        return items[start][2]
    return resume.current if resume is not None else None


def _narrowed_to(held: HeldSlideshow, geometry: str, ids) -> HeldSlideshow:
    return replace(held, geometry=geometry,
                   items=tuple(slide for slide in held.items if slide.prompt_id in ids),
                   state=_place_among(ids, held.state))


def _geometries_in(rows, items) -> list[str]:
    ids = {item[2] for item in items}
    return [row_geometry(row) for row in rows if row["prompt_id"] in ids]


def _one_geometry_of_the_set(rows, items) -> str | None:
    return the_geometry_of(_geometries_in(rows, items))


def _geometry_of_the_set(rows, items) -> str:
    geometries = _geometries_in(rows, items)
    return majority_geometry(geometries) if geometries else region_for_items(items)


def _geometry_it_opens_on(geometry: str, rows, items, opened_on: str | None) -> str:
    if (row := next((row for row in rows if row["prompt_id"] == opened_on), None)) is not None:
        return row_geometry(row)
    if (geometry := the_one_geometry_on(geometry)) is not None:
        return geometry
    return _geometry_of_the_set(rows, items)


def _every(interval_ms: int, then, *, lasting_as_long_as) -> QTimer:
    timer = QTimer(lasting_as_long_as if isinstance(lasting_as_long_as, QObject) else None)
    timer.setInterval(interval_ms)
    timer.timeout.connect(then)
    return timer


def _looped_with(around: Surroundings) -> tuple[dict, ...]:
    return (*(row for row, _label in around.configs), *around.group)


class SlideshowDirector:
    def __init__(self, host: SlideshowHost, sources: DirectorSources,
                 surroundings: DirectorSurroundings):
        self._host = host
        self._take_the_sources(sources)
        self._radio = surroundings.radio
        self._turn_the_radio_on, self._slideshows_moved = (surroundings.turn_the_radio_on,
                                                           surroundings.slideshows_moved)
        self._enhancing_of = surroundings.enhancing_of
        self._volume_left_at: VolumeHud | None = None
        self._runs_being_made: dict[str, dict] = {}
        self._clip_seconds = surroundings.clip_seconds
        self._clip_seconds.changed.connect(self._tell_the_main_funestra_if_its_column_changed)
        self._robot_hand = surroundings.robot_hand
        self._osr2 = surroundings.osr2
        self._job_queue = surroundings.job_queue
        fun_time = self._fun_time = surroundings.fun_time
        self._genau_of_the_session = self._genau_told_through(fun_time)
        self.two_screens = surroundings.two_screens or TwoScreens()
        self._own_funestras = surroundings.own_funestras or OwnFunestras(STATE_DIR / "funestras")
        application = QGuiApplication.instance()
        if application is not None:
            application.aboutToQuit.connect(self._own_funestras.end_the_one_waiting)
        self._asked_for_by_him = True
        self.two_screens.switched.connect(self._keep_the_slideshow_off_cores_monitor)
        self.two_screens.core_is_up.connect(self._have_a_funestra_waiting)
        self.two_screens.core_is_up.connect(self._keep_a_slideshow_up)
        self._slideshow = None
        self._standalone_geometry: str | None = None
        self._standalone_slideshow_geometry: str | None = None
        self._standalone_showing: str | None = None
        self._huds: dict[str, HudPlace] = {}
        self._has_osr2: dict[str, bool] = {}
        self._live_slideshows: list[tuple] = []
        self._regions_wanted: set[str] = set()
        self._openings = RegionOpenings(self._rows_it_opens_on, self._opening_of,
                                        self._with_its_lead_on_the_map,
                                        made=self._opening_made)
        self._opening_at: dict[str, tuple[str, float]] = {}
        self._openings_kept_fresh = _every(_OPENINGS_KEPT_FRESH_MS, self.make_the_openings_ready,
                                           lasting_as_long_as=host)
        self._asked_for: dict[str, partial] = {}
        self._region_slideshows: dict[str, QWidget | None] = (
            dict.fromkeys(_GEOMETRIES) if fun_time is not None else {}
        )
        self._slideshow_state = SlideshowState()
        self._told_the_main_funestra: MainFunestrasColumn | None = None
        self._picked_as_the_slideshow_up_opened: tuple[str, ...] = ()
        self._filters, self._genau_left = SlideshowFilters(), AS_GENAU_STARTS
        self._enhance_status: dict[str, str] = {}
        self._groups = SlideGroups(library=self._library, sources=sources)
        self._taken_into_the_session: dict[str, HeldSlideshow] = {}
        self._regions_left: dict[str, RegionLeft] = {}
        self._giving_them_back = False
        self._have_a_funestra_waiting()

    def _take_the_sources(self, sources: DirectorSources) -> None:
        self._db, self._library = sources.db, sources.library
        self._names, self._listing = sources.names, sources.listing
        self._chosen_sort, self._weight_of, self._jobs = (
            sources.chosen_sort, sources.weight_of, sources.jobs)

    def become_hosted(self, session) -> None:
        self._taken_into_the_session = self._held_for_the_session()
        if self._slideshow is not None:
            self._slideshow.close()
        self._fun_time = session
        self._genau_of_the_session = self._genau_told_through(session)
        self._robot_hand = None
        self._region_slideshows = dict.fromkeys(_GEOMETRIES)
        self.make_the_openings_ready()

    def become_standalone(self, robot_hand) -> None:
        self._taken_into_the_session = {}
        self.close_the_slideshows()
        self._fun_time = None
        self._genau_of_the_session = None
        self._robot_hand = robot_hand
        self._region_slideshows = {}

    @property
    def showing(self):
        return self._slideshow

    def surfaces(self) -> list:
        candidates = [self._slideshow, *self._region_slideshows.values()]
        surfaces, seen = [], set()
        for surface in candidates:
            if surface is None or id(surface) in seen:
                continue
            seen.add(id(surface))
            surfaces.append(surface)
        return surfaces

    def playing(self, prompt_id: str):
        surface = next((surface for surface in self.surfaces() if surface.plays(prompt_id)), None)
        return surface if surface is not None else self._genau_playing(prompt_id)

    def _genau_playing(self, prompt_id: str):
        if self._fun_time is not None:
            genau = self._genau_of_the_session
            return genau if genau is not None and genau.plays(prompt_id) else None
        up = self._window_up()
        return None if up is None else up.shown.genau_playing(prompt_id)

    def _genau_told_through(self, session) -> GenauOnScreen | None:
        if session is None or session.genau_cmd_file is None:
            return None
        return GenauOnScreen(session.genau_cmd_file,
                             prompt_id_of=self._db.generation_of_file)

    def where_its_windows_show(self) -> list[QRect]:
        up = self._window_up() if self._fun_time is None else None
        place = None if up is None else up.shown.where_it_shows()
        return [] if place is None else [place]

    def any_up(self) -> bool:
        return any(surface.is_showing() for surface in self.surfaces())

    def locked_prompt_ids(self) -> set[str]:
        return {slideshow.locked_on for slideshow in self.surfaces()
                if slideshow.is_showing() and slideshow.locked_on is not None}

    def surface_for(self, geometry: str | None):
        if geometry is not None and self._fun_time is not None:
            return self.region_slideshow(geometry)
        return self._slideshow

    def region_slideshow(self, geometry: str):
        return _still_up(self._region_slideshows.get(geometry))

    def _window_up(self):
        return _still_up(self._slideshow)

    def standalone_windows(self) -> list[int]:
        up = self._window_up() if self._fun_time is None else None
        window = getattr(up.shown, "window", 0) if up is not None else 0
        return [window] if window else []

    @cached_property
    def _what_can_play(self) -> WhatCanPlay:
        return WhatCanPlay(lambda row: gallery.resolve_preview(row, OUTPUT_PLACES))

    def anything_to_play(self, listing: Listing) -> bool:
        return self._what_can_play.anything_in(listing.rows)

    def is_playing(self, listing: Listing) -> bool:
        played = self._where_it_would_play(listing.location, None, listing.geometry)
        switches = {played.switch} - {None}
        return any(where == played.location and _collection_switches_on(slideshow.filters)
                   == switches and slideshow.is_showing()
                   for slideshow, where in self._live_slideshows)

    @staticmethod
    def _where_it_would_play(location, geometry: str | None, listed_geometry: str | None) -> _PlayedFrom:
        base, located_on = _split_collection_key(location)
        collection = folder_collection(base)
        geometry = geometry or located_on
        switch = _collection(collection.which).slideshow_filter if collection is not None else None
        if switch is None:
            return _PlayedFrom(location, geometry)
        geometry = geometry or listed_geometry
        return _PlayedFrom(geometry_key(collection.folder, geometry), geometry, switch,
                           geometry_key(collection.key, geometry))

    def start(self, *, geometry: str | None = None) -> bool:
        return self._start_on(self._listing(), geometry)

    def _all_of_the_listed_geometry(self, listing: Listing) -> Listing:
        location = (geometry_key(_ALL_ITEMS_KEY, listing.geometry) if listing.geometry
                    else _ALL_ITEMS_KEY)
        return Listing(location=location, rows=tuple(self.rows_at(location)),
                       subject=_ALL_ITEMS_LABEL, geometry=listing.geometry, latest=True)

    def _start_on(self, listing: Listing, geometry: str | None) -> bool:
        location, geometry, switch, collection_location = self._where_it_would_play(
            listing.location, geometry, listing.geometry)
        if switch is not None:
            rows = together(self.rows_at(location), self.rows_at(collection_location))
        else:
            rows = self._one_per_run_where_the_order_is_newest_first(location, listing.rows)
        latest = _plays_newest_first(location)
        if latest:
            rows = self._in_the_gallerys_order(rows)
        items = self.items_of(rows)
        if not items:
            return False
        if self._asked_for_by_him:
            self._filters = _with_no_collection_switch(self._filters)
        picked = [] if latest else self._picked_since_the_slideshow_up_opened()
        one_picked = picked[0] if len(picked) == 1 else None
        resume = None if latest else self._place_coming_back_to(location, items)
        start = _place_of(one_picked, items) if one_picked is not None else None
        picked_elsewhere = (start is not None and resume is not None
                            and resume.current != one_picked)
        self.open(items, rows=rows, location=location, geometry=geometry, start=start,
                  carrying=Carrying(
                      resume=None if picked_elsewhere else resume,
                      filters=replace(self._filters, **{switch: True}) if switch else None),
                  **self._order(latest, rows))
        logger.info("Slideshow of %s: %d items, %s",
                    listing.subject, len(items),
                    "latest" if latest else "shuffled")
        return True

    def _open_each_geometry_on_its_satellite(self, items, rows, location, filters, kwargs):
        opened_on = _item_opened_on(items, kwargs.pop("start", None), None)
        opened = None
        for geometry in _GEOMETRIES:
            ids = {row["prompt_id"] for row in filter_rows(rows, geometry)}
            its_items = [item for item in items if item[2] in ids]
            if its_items:
                opened = self.open(
                    its_items, rows=[row for row in rows if row["prompt_id"] in ids],
                    location=location, geometry=geometry, start=_place_of(opened_on, its_items),
                    carrying=Carrying(filters=filters), **kwargs) or opened
        return opened

    def _picked_since_the_slideshow_up_opened(self) -> list[str]:
        picked = self._listing().picked
        if (_still_up(self._slideshow) is not None
                and picked == self._picked_as_the_slideshow_up_opened):
            return []
        return list(picked)

    def _order(self, latest: bool, rows: list[dict]) -> dict:
        return {"shuffle": in_order if latest else None,
                "hud": HudFacts(order_label=self._order_label(latest, rows))}

    def _order_label(self, latest: bool, rows: list[dict]) -> str:
        if not latest:
            return SHUFFLE_LABEL
        return _ORDER_LABELS[sort_order.applied(self._chosen_sort(), rows)]

    def _in_the_gallerys_order(self, rows: list[dict]) -> list[dict]:
        sort = sort_order.applied(self._chosen_sort(), rows)
        return sort_order.in_order(rows, [None] * len(rows), sort)[0]

    @looking_once
    def open_on_preview(self, media, generation):
        row = self._row_for(generation) if media is not None else None
        if self._plays_on_the_main_funestra(row):
            return None
        if (up := self._already_beside(row)) is not None:
            return up
        if self._plays_in_genau(row):
            return self._show_genau_on(row, media[0])
        hud = HudFacts(order_label=LATEST_LABEL)
        if media is None:
            location = self._location_of(self._row_for(generation)) if generation else None
            listed = self.rows_at(location) if location else self._listed_rows()
            run = self._run_being_made_at(location)
            slideshow = self.open([], rows=listed, start=0, shuffle=in_order, location=location,
                                  carrying=Carrying(folder_items=self.items_of(listed)), hud=hud)
            logger.info("Slideshow of the frame being made, run %s, at %s: %d items, "
                        "run being made there %s, opened on %s", generation, location,
                        len(listed), run["prompt_id"] if run else None,
                        slideshow.hud_prompt_id if slideshow is not None else None)
            return slideshow
        logger.info("Slideshow of the preview's finished item, run %s, file %s",
                    generation, Path(media[0]).name)
        rows = [row for row in [self._row_for(generation)] if row]
        items = self.items_of(rows) or [(media[0], media[1], generation, None)]
        return self.open(items[:1], rows=rows, start=0, shuffle=in_order, hud=hud,
                         locked=True)

    def can_open_on(self, prompt_ids: list[str]) -> bool:
        rows = self._rows_for(prompt_ids)
        return self._being_made_alone(rows) or bool(self.items_of(rows))

    def open_on(self, prompt_ids: list[str]):
        rows = self._rows_for(prompt_ids)
        if self._being_made_alone(rows):
            return self.open_on_preview(None, rows[0]["prompt_id"])
        if len(rows) == 1:
            return self.open_on_tile(rows[0]["prompt_id"])
        return self.open(self.items_of(rows), rows=rows, start=0, shuffle=in_order,
                         hud=HudFacts(order_label=LATEST_LABEL))

    def _rows_for(self, prompt_ids: list[str]) -> list[dict]:
        return [row for pid in prompt_ids if (row := self._row_for(pid)) is not None]

    @staticmethod
    def _being_made_alone(rows: list[dict]) -> bool:
        return len(rows) == 1 and gallery.is_in_progress(rows[0])

    def _slides_on_tile(self, row: dict | None) -> list:
        return self.items_of([row]) if row is not None else []

    @looking_once
    def open_on_tile(self, generation):
        row = self._row_for(generation)
        if self._plays_on_the_main_funestra(row):
            return None
        if (up := self._already_beside(row)) is not None:
            return up
        items = self._slides_on_tile(row)
        if not items:
            return None
        if self._plays_in_genau(row):
            return self._show_genau_on(row, items[0][0])
        return self.open_in_its_folder(items[0][:2], generation)

    def _plays_on_the_main_funestra(self, row: dict | None) -> bool:
        kinos = video_kino_plays(row) if row is not None else None
        return kinos is not None and (
            self._ask_the_main_funestra_to_play(row, kinos)
            or self._fun_time is not None)

    def play_on_the_main_funestra(self, path: str, *, held: bool) -> None:
        row = self._row_for(self._db.generation_of_file(path))
        if row is not None:
            self._ask_the_main_funestra_to_play(row, path, held=held)

    @looking_once
    def _ask_the_main_funestra_to_play(self, row: dict, path, *, held: bool = False) -> bool:
        if self._session_channel is None:
            return False
        if not started_from_no_image(row):
            self._tell_the_main_funestra(self._map_and_column_around(row))
        return ask_the_main_funestra_to_play(
            self._session_channel, path, in_genau=self._plays_in_genau(row), held=held)

    def _tell_the_main_funestra(self, told: MainFunestrasColumn) -> None:
        self._told_the_main_funestra = told
        tell_the_main_funestras_map(self._session_channel, told)

    @looking_once
    def _tell_the_main_funestra_if_its_column_changed(self) -> None:
        if self._session_channel is None or self._told_the_main_funestra is None:
            return
        left = next(filter(None, (self._row_for(self._db.generation_of_file(item.path))
                                  for item in self._told_the_main_funestra.items)), None)
        if left is not None and (now := self._map_and_column_around(left)) != self._told_the_main_funestra:
            self._tell_the_main_funestra(now)

    def _map_and_column_around(self, row: dict) -> MainFunestrasColumn:
        geometry = row_geometry(row)
        first = self._library().nav_index(geometry).animations.image_of(row) or row
        rows = [first, *_looped_with(self._around(first, geometry))]
        column = self._cells_of(rows)
        return MainFunestrasColumn(
            main_funestras_map(column, neighbors_of=partial(self.neighbors_of, geometry=geometry),
                               name_of=lambda prompt_id: self._names.of(prompt_id) or ""),
            main_funestras_column(column, versions=self.versions_of(rows),
                                  plays_in_genau=self._an_item_genau_plays),
            clip_seconds=self._clip_seconds.of(geometry).seconds)

    def _already_beside(self, row: dict | None):
        up = self._window_up() if self._fun_time is None else None
        if row is None or up is None or not up.play_from_beside(row["prompt_id"]):
            return None
        self._show_on_its_monitor(up)
        return up

    def _an_item_genau_plays(self, prompt_id: str) -> bool:
        return self._plays_in_genau(self._row_for(prompt_id))

    def _a_flick_to_the_main_funestra(self, slide) -> bool:
        row = self._row_for(slide.prompt_id)
        return self._plays_in_genau(row) and self._ask_the_main_funestra_to_play(row, slide.path)

    @staticmethod
    def _plays_in_genau(row: dict | None) -> bool:
        return row is not None and gallery.is_a_flick(row)

    def _show_genau_on(self, row: dict, path):
        if self._fun_time is not None:
            self._ask_the_main_funestra_to_play(row, path)
            return None
        return self._show_genau(row_geometry(row), Path(path))

    def _show_genau(self, geometry: str, path: Path | None = None):
        up = self._window_up()
        if up is None:
            up = self._now_live(self._hand_to_the_apps_own_funestra(
                [], geometry, Showing(self._slideshow_actions(geometry),
                                   HudFacts(enhancing=self._enhance_status), {}, None),
                slideshow_geometry=geometry), None)
        else:
            self._standalone_slideshow_geometry = geometry
            self._show_on_its_monitor(up)
            up.leave_the_loop()
        up.shown.show_genau(path)
        return up

    @looking_once
    def open_in_its_folder(self, media, generation):
        listed = self._listed_rows()
        hud = HudFacts(order_label=LATEST_LABEL)
        if any(row["prompt_id"] == generation for row in listed):
            location, rows = self._listing().location, listed
        else:
            location = self._location_of(self._row_for(generation))
            rows = self.rows_at(location)
        opened_on = [row for row in rows if row["prompt_id"] == generation]
        items = self.items_of(opened_on)
        if not items:
            return self.open([(media[0], media[1], generation, None)], start=0, shuffle=in_order,
                             rows=[row for row in [self._row_for(generation)] if row],
                             location=location, hud=hud)
        geometry = majority_geometry(map(row_geometry, rows))
        slideshow = self.open(items, rows=opened_on, location=location, start=0, geometry=geometry,
                              shuffle=in_order, hud=hud)

        def fill_in(folder) -> None:
            if folder is None or slideshow is not self._slideshow or _still_up(slideshow) is None:
                return
            folder_items, versions = folder
            start = _place_of(generation, folder_items)
            if start is not None:
                self.open(folder_items, rows=rows, location=location, start=start, geometry=geometry,
                          shuffle=in_order, hud=hud, carrying=Carrying(versions=versions))

        if slideshow is not None and len(rows) > 1:
            self._host.off_thread(
                lambda: (self.items_of(rows), self.versions_of(rows)), fill_in)
        return slideshow

    def _listed_rows(self) -> list[dict]:
        rows = map(self._row_for, self._listing().shown)
        return self._what_a_slideshow_may_hold(row for row in rows if row is not None)

    def _row_for(self, prompt_id: str) -> dict | None:
        return self._library().row_for(prompt_id) or self._db.get_generation(prompt_id)

    def _location_of(self, row: dict | None) -> str | None:
        if row is None:
            return None
        key = gallery.settings_folder_key(row, self._library().image_index)
        return geometry_key(key, row_geometry(row))

    @looking_once
    def open(self, items, *, rows=(), location=None, geometry=None,
             carrying: Carrying = NOTHING_CARRIED, **kwargs):
        run = self._run_being_made_at(location) if not items else None
        where = geometry or (row_geometry(run) if run is not None
                         else _geometry_of_the_set(rows, items or carrying.folder_items or []))
        if self._fun_time is not None and items and the_one_geometry_on(where) is None:
            return self._open_each_geometry_on_its_satellite(
                items, rows, location, carrying.filters, kwargs)
        channel = self._fun_time.funestra(where) if self._fun_time is not None else None
        follows_a_run = not items
        if follows_a_run and not carrying.folder_items and run is None:
            return None
        if (channel is not None and where not in self._regions_wanted
                and self._session_channel is not None):
            self._asked_for[where] = partial(
                self.open, items, rows=rows, location=location, geometry=where,
                carrying=replace(carrying, versions=None), **kwargs)
            return None
        if follows_a_run:
            items, kwargs["start"] = carrying.folder_items or [], None
        opening = kwargs.pop("opening", None)
        hud = replace(kwargs.pop("hud", HudFacts()), enhancing=self._enhance_status)
        versions = self.versions_of(rows) if carrying.versions is None else carrying.versions
        showing = Showing(self._slideshow_actions(where), hud, versions, opening)
        keep_the_slide = kwargs.get("start") is not None
        if channel is not None:
            slideshow = self._hand_to_the_funestra(items, where, channel, showing, **kwargs)
        elif self._fun_time is not None:
            logger.warning("The session handed this app no %s Funestra, so nothing opens there",
                           where)
            return None
        else:
            geometry = _geometry_it_opens_on(where, rows, items,
                                       _item_opened_on(items, kwargs.get("start"), carrying.resume))
            slideshow = self._hand_to_the_apps_own_funestra(
                items, where, showing, slideshow_geometry=geometry, **kwargs)
            self._standalone_showing = _one_geometry_of_the_set(rows, items) or geometry
        self._now_live(slideshow, location)
        filters = carrying.filters
        if filters is None:
            filters = self._filters
        slideshow.take_up(filters, keep_the_slide=keep_the_slide)
        self._slideshows_moved()
        if carrying.resume is not None:
            slideshow.resume(carrying.resume, opened_on_it=keep_the_slide)
        if not keep_the_slide:
            self._lead_with_what_is_being_made(slideshow, location,
                                               following=run if follows_a_run else None)
        self._osr2.reconcile()
        return slideshow

    def _now_live(self, slideshow, location):
        already_live = any(live is slideshow for live, _where in self._live_slideshows)
        self._slideshow = slideshow
        self._picked_as_the_slideshow_up_opened = self._listing().picked
        self._live_slideshows = [entry for entry in self._live_slideshows
                                 if entry[0] is not slideshow]
        self._live_slideshows.append((slideshow, location))
        self._slideshows_moved()
        if not already_live:
            slideshow.open_requested.connect(self._pick_where_it_played)
            slideshow.closed.connect(self._on_closed)
            slideshow.media_changed.connect(self._osr2.reconcile)
            slideshow.osr2_turn_heard.connect(self._osr2.reconcile)
        return slideshow

    def _enhance_from_slideshow(self, prompt_id: str) -> bool:
        return self._enhancing_of().enhance_from_slideshow(prompt_id)

    def _lead_with_what_is_being_made(self, slideshow, location, *, following) -> None:
        if following is not None:
            slideshow.watch(following["prompt_id"])
        self._offer_the_frames(slideshow, location, self._job_queue.now()[0])
        if following is not None:
            slideshow.follow_what_is_being_made()
        else:
            slideshow.lead_with_what_is_being_made()

    def _slideshow_actions(self, geometry: str) -> SlideshowActions:
        def at_its_base(slideshow) -> bool:
            shown_on = self._base_side(slideshow)
            where = next((where for live, where in self._live_slideshows if live is slideshow), None)
            return shown_on is None or where == self.base_location(shown_on)

        def of_what_it_plays(answer):
            return lambda *asked: answer(*asked, geometry=(
                geometry if self._fun_time is not None else self._standalone_geometry))

        return SlideshowActions(
            queue_now=self._job_queue.now,
            delete=self._host.trash_generation,
            enhance=self._enhance_from_slideshow,
            favorite=self._host.favorite_generation,
            is_favorite=self._is_favorite,
            is_enhanced=self._is_enhanced,
            plays_in_genau=self._an_item_genau_plays,
            geometry_of=self._geometry_of_item,
            kind_being_made=self._kind_being_made,
            geometries_chosen=self._play_the_geometries_chosen if self._fun_time is None else None,
            unfavorite=partial(self._host.favorite_generation, favorite=False),
            lock=partial(lock_held, LockedOn(self._row_for, self._host.follow_a_lock,
                                             self._host.favorite_generation), self.items_of,
                         partial(tell_of_a_lock, self._session_channel, geometry)),
            reset=self.reset_region,
            at_base=at_its_base,
            reorder=self.reorder_slideshow,
            browse_all=self.browse_it_all,
            move=self._jobs.move,
            clear_queue=self._job_queue.clear_foreign,
            start_now=self._job_queue.start_now,
            cancel_all=self._job_queue.cancel_all,
            cancel_below=self._job_queue.cancel_below,
            core_window=self._host.window,
            robot_hand_drives=self._osr2.robot_hand_drives,
            omnipause=self._ask_the_room_to_pause(),
            relief=self._host.relieve if self._fun_time is None else None,
            accept=(self._host.accept_what_the_mic_was_not_sure_of
                    if self._fun_time is None else None),
            neighbors=of_what_it_plays(self.neighbors_of),
            widen=of_what_it_plays(self.beyond_the_row_of),
            actions_of=of_what_it_plays(self.actions_of),
            strike_action=striking(self._db, self._host),
            weight_of=self._weight_of,
            group_of=of_what_it_plays(self._groups),
            slides=self.slides_for,
            move_hud=partial(self.move_the_hud, geometry=geometry),
            filters_changed=self._note_filters,
            volume_moved=self._volume_moved if self._fun_time is None else None,
            name_of=self._names.of,
            start_slideshow=self.start if self._fun_time is None else None,
        )

    def _genau_sources(self) -> GenauSources:
        return GenauSources(
            library=self._library, is_favorite=self._is_favorite,
            unfavorite=partial(self._host.favorite_generation, favorite=False),
            trash=self._host.trash_generation, flip=self._flip_on_its_item,
            name_of=self._names.of, generation_of_file=self._db.generation_of_file,
            robot_hand=self._robot_hand, starts_with=self._genau_left)

    def _where_genau_stands(self) -> GenauLeft:
        up = self._window_up() if self._fun_time is None else None
        return self._genau_left if up is None else up.shown.genau_left()

    def _flip_on_its_item(self, prompt_id: str, flipped: bool) -> None:
        self._db.set_library_record(prompt_id, genau_flipped=int(flipped))

    def _the_audio_standing_on_its_own(self) -> dict:
        if self._fun_time is not None:
            return {}
        return {"radio": self._radio, "volume": self._volume_left_at}

    def _volume_moved(self, volume: VolumeHud) -> None:
        self._volume_left_at = volume
        if self._turn_the_radio_on is not None:
            self._turn_the_radio_on()


    def _note_filters(self, filters: SlideshowFilters) -> None:
        self._filters = filters
        self._slideshows_moved()
        if self._fun_time is None and filters.portrait != filters.landscape:
            self.two_screens.put_the_slideshow_on(PORTRAIT if filters.portrait else LANDSCAPE)

    def pause_or_play_the_room(self) -> None:
        if self._fun_time is None:
            self._host.set_room_paused(turn(TOGGLE, paused=omnipause.frozen()).paused)
        elif self._session_channel is not None:
            ask_for_omnipause(self._session_channel)

    def set_the_room_paused(self, paused: bool) -> None:
        if paused != omnipause.frozen():
            self.pause_or_play_the_room()

    def _ask_the_room_to_pause(self):
        if self._fun_time is None:
            return self._pause_or_play_the_room_while_a_slideshow_is_up
        if self._session_channel is None:
            return None
        return self.pause_or_play_the_room

    def _pause_or_play_the_room_while_a_slideshow_is_up(self) -> None:
        if self._window_up() is not None:
            self.pause_or_play_the_room()

    def _hand_to_the_funestra(self, items, geometry: str, channel, showing: Showing, **kwargs):
        occupant = self.region_slideshow(geometry)
        if occupant is not None:
            occupant.play(Playing(items, hud=showing.hud, versions=showing.versions, **kwargs))
            return occupant
        slideshow = FunestraSlideshow(
            Playing(items, actions=showing.actions, hud=showing.hud, versions=showing.versions,
                    opening=showing.opening, **kwargs),
            Seat(geometry, channel, FrameFiles(FRAMES_BEING_MADE_DIR / geometry)),
            Hosting(clip_seconds=self._clip_seconds.of(geometry), elsewhere=self._a_flick_to_the_main_funestra))
        self._region_slideshows[geometry] = slideshow
        if omnipause.frozen():
            slideshow.set_paused(True)
        slideshow.transport.set_has_osr2(self._has_osr2.get(geometry, False))
        return slideshow

    def _a_funestra_of_the_apps_own(self, items, geometry: str, showing: Showing, **kwargs):
        program = self._own_funestras.take()
        asks = AsksFromTheFunestra(program.asks_file)
        self.two_screens.on_top.keep_on_top_too(program)
        genau = StandaloneGenau(program, self._genau_sources())
        genau.get_going()
        shown = OnItsOwnFunestra(
            program, geometry, showing.actions,
            OwnWiring(robot_hand=self._robot_hand, **self._the_audio_standing_on_its_own()),
            asks=asks, genau=genau)
        slideshow = FunestraSlideshow(
            Playing(items, actions=showing.actions, hud=showing.hud, versions=showing.versions,
                    **kwargs),
            Seat(geometry, shown.channel, FrameFiles(FRAMES_BEING_MADE_DIR / "fullscreen")),
            Hosting(clip_seconds=self._clip_seconds.of(self._standalone_slideshow_geometry),
                    shown=shown.shown_for))
        shown.setParent(slideshow)
        asks.setParent(shown)
        asks.start()
        return slideshow

    def _hand_to_the_apps_own_funestra(self, items, geometry: str, showing: Showing, *,
                                       slideshow_geometry: str, **kwargs):
        self._standalone_geometry = geometry
        self._standalone_slideshow_geometry = slideshow_geometry
        up = self._window_up()
        if up is not None:
            up.play(Playing(items, actions=showing.actions, hud=showing.hud,
                            versions=showing.versions, **kwargs))
            self._show_on_its_monitor(up)
            up.shown.show_kino()
            return up
        slideshow = self._a_funestra_of_the_apps_own(items, geometry, showing, **kwargs)
        self._show_on_its_monitor(slideshow)
        self._wear_the_hud(slideshow.shown, geometry)
        return slideshow

    def _show_on_its_monitor(self, slideshow) -> None:
        if self._asked_for_by_him:
            self.two_screens.put_the_slideshow_on(self._standalone_slideshow_geometry)
        slideshow.wear_the_clip_seconds(self._clip_seconds.of(self._standalone_slideshow_geometry))
        slideshow.shown.show_on(self.two_screens.slideshows_monitor())

    def _have_a_funestra_waiting(self) -> None:
        if self._fun_time is None:
            self._own_funestras.have_one_waiting()

    def _keep_a_slideshow_up(self) -> None:
        if self._fun_time is None and self._window_up() is None:
            self._asked_for_by_him = False
            try:
                if not self.start():
                    self._start_on(self._all_of_the_listed_geometry(self._listing()), None)
                if self._genau_left.showing:
                    self._show_genau(self.two_screens.slideshow_on())
            finally:
                self._asked_for_by_him = True

    def take_key(self, event) -> bool:
        up = self._window_up() if self._fun_time is None else None
        if up is None:
            return False
        return up.shown.take_key(event)

    def _leave_for_core(self, prompt_id: str | None) -> bool:
        if self._fun_time is not None:
            return False
        if prompt_id:
            self._show_in_core(prompt_id)
        bring_to_front(self._host.window())
        return True

    def _show_in_core(self, prompt_id: str) -> None:
        if not self._host.reveal(prompt_id):
            self._host.follow_link(prompt_id)

    def step_the_playback_speed(self, faster: bool) -> None:
        up = self._window_up() if self._fun_time is None else None
        if up is not None:
            up.shown.step_the_playback_speed(faster)

    def switch_sides(self) -> None:
        if self._fun_time is None:
            self.two_screens.switch()

    def _keep_the_slideshow_off_cores_monitor(self) -> None:
        up = self._window_up() if self._fun_time is None else None
        if up is not None:
            self._standalone_slideshow_geometry = self.two_screens.slideshow_on()
            self._show_on_its_monitor(up)

    def items_of(self, rows) -> list:
        return self._library().slides_of(rows)

    def versions_of(self, rows) -> dict:
        return self._library().versions_of(rows)

    def _slides_of(self, rows) -> tuple[Slide, ...]:
        return self._cells_of(plays_in_a_slideshow(rows))

    def _loops_over(self, rows) -> tuple[Slide, ...]:
        return self._cells_of(rows) if self._fun_time is None else self._slides_of(rows)

    def _cells_of(self, rows) -> tuple[Slide, ...]:
        return tuple(Slide.of(item) for item in self.items_of(list(rows)))

    def _around(self, row: dict, geometry: str) -> Surroundings:
        return self._library().nav_index(geometry).surroundings(
            row, self._groups.loops_filed_for(row, geometry=geometry, items_of=self.items_of))

    @looking_once
    def neighbors_of(self, prompt_id: str, *, geometry: str) -> NavMapNeighbors:
        row = self._row_for(prompt_id) if prompt_id else None
        if row is None:
            return NavMapNeighbors()
        around = self._around(row, geometry)
        named = [(generation, label, True) for generation, label in around.configs]
        named += [(generation, label, False) for generation, label in around.actions]
        return NavMapNeighbors(
            seeds=self._slides_of(around.seeds),
            column=tuple(NavMapRow(slide, label, configuration)
                         for generation, label, configuration in named
                         for slide in self._cells_of([generation])),
            label=around.label,
            group=self._loops_over(_looped_with(around)),
        )

    def beyond_the_row_of(self, prompt_id: str, *, geometry: str) -> tuple[Slide, ...]:
        row = self._row_for(prompt_id) if prompt_id else None
        if row is None:
            return ()
        return self._slides_of(beyond_the_row(
            row, self._library().on_the_map(geometry), image_index=self._library().image_index,
            filed=self._groups.loops_filed_for(row, geometry=geometry, items_of=self.items_of)))

    def actions_of(self, prompt_ids, *, geometry: str) -> dict[str, str]:
        named_for = actions_lines(self._library().on_the_map(geometry),
                               image_index=self._library().image_index)
        return {prompt_id: named_for[prompt_id] for prompt_id in prompt_ids
                if prompt_id in named_for}

    def slides_for(self, prompt_ids) -> tuple[Slide, ...]:
        return self._loops_over(row for row in map(self._db.get_generation, prompt_ids)
                                if row is not None)

    def rows_at(self, location) -> list[dict]:
        if not location:
            return []
        return self._one_per_run_where_the_order_is_newest_first(
            location, self._what_a_slideshow_may_hold(
                what_plays_at(location, self._library().rows_at(location))))

    def _what_a_slideshow_may_hold(self, rows) -> list[dict]:
        if self._fun_time is None:
            return list(rows)
        return [row for row in rows if video_kino_plays(row) is None]

    def _one_per_run_where_the_order_is_newest_first(self, location, rows) -> list[dict]:
        if not _plays_newest_first(location):
            return rows
        return self._library().one_per_stretch(rows)

    def hud_place(self, geometry: str) -> HudPlace:
        return self._huds.get(geometry, HudPlace())

    def tell_the_hud(self, geometry: str, action: str, argument: str) -> None:
        if action == HAS_THE_OSR2:
            self._has_osr2[geometry] = argument == "1"
        self._place_the_hud(geometry, self.hud_place(geometry).told(action, argument))

    def move_the_hud(self, direction: str, *, geometry: str) -> None:
        self._place_the_hud(geometry, self.hud_place(geometry).moved(direction))

    def collapse_the_hud(self, minimized: bool, *, geometry: str) -> None:
        self._place_the_hud(geometry, replace(self.hud_place(geometry), minimized=minimized))

    def press_on_the_slideshow(self, verb: str, geometry: str | None,
                               said_at: float | None = None) -> bool:
        up = self._window_up()
        shown = getattr(up, "shown", None)
        wearing = getattr(shown, "hud_geometry", "")
        if not wearing or (geometry is not None and not geometry_holds(wearing, geometry)):
            return False
        return shown.press(verb, said_at)

    def put_the_hud_in(self, corner: HudCorner, *, geometry: str) -> None:
        self._place_the_hud(geometry, self.hud_place(geometry).put_in(corner))

    def open_the_hud_at(self, word: str, *, geometry: str) -> None:
        self._place_the_hud(geometry, self.hud_place(geometry).opened_at(word))

    def _place_the_hud(self, geometry: str, place: HudPlace) -> None:
        self._huds[geometry] = place
        self._tell_the_slideshow_wearing_it(geometry)

    def _tell_the_slideshow_wearing_it(self, geometry: str) -> None:
        for surface in self.surfaces():
            if getattr(surface.shown, "hud_geometry", "") == geometry:
                surface.shown.set_hud_place(self.hud_place(geometry))
        slideshow = self.region_slideshow(geometry)
        if slideshow is not None:
            slideshow.transport.set_has_osr2(self._has_osr2.get(geometry, False))

    def _wear_the_hud(self, shown, geometry: str) -> None:
        shown.wear_the_hud(geometry, HudWear(
            place=self.hud_place(geometry),
            collapse=partial(self.collapse_the_hud, geometry=geometry),
            open_at=partial(self.open_the_hud_at, geometry=geometry),
            put_in=partial(self.put_the_hud_in, geometry=geometry)))

    @property
    def _session_channel(self):
        return None if self._fun_time is None else self._fun_time.dashboard_cmd_file

    def _on_closed(self, slideshow=None):
        geometry = self._geometry_of(slideshow) if slideshow is not None else None
        if slideshow is not None:
            self._slideshow_state = self._where_it_stands(slideshow)
            if self._fun_time is None:
                self._genau_left = slideshow.shown.genau_left()
        if geometry is not None:
            self._regions_left[geometry] = self._left_on(slideshow)
        self._live_slideshows = [entry for entry in self._live_slideshows
                            if entry[0] is not slideshow]
        if slideshow is None or self._slideshow is slideshow:
            self._slideshow = next((s for s, _loc in reversed(self._live_slideshows)), None)
        self._slideshows_moved()
        self._osr2.reconcile()
        if geometry is not None:
            self._region_slideshows[geometry] = None
            self._refill_region(geometry)
        self._have_a_funestra_waiting()

    def _where_it_stands(self, slideshow) -> SlideshowState:
        return replace(slideshow.state(),
                       location=next((where for live, where in self._live_slideshows
                                      if live is slideshow), None))

    def _left_on(self, slideshow) -> RegionLeft:
        return RegionLeft(self._where_it_stands(slideshow), slideshow.filters)

    def remembered_regions(self) -> dict:
        live = {geometry: self._left_on(slideshow) for geometry in _GEOMETRIES
                if (slideshow := self.region_slideshow(geometry)) is not None}
        return saved_regions({**self._regions_left, **live})

    def remember_regions(self, saved) -> None:
        self._regions_left = restored_regions(saved, _GEOMETRIES)

    def _place_left(self) -> SlideshowState:
        up = _still_up(self._slideshow)
        return self._where_it_stands(up) if up is not None else self._slideshow_state

    def _place_coming_back_to(self, location, items) -> SlideshowState | None:
        place = self._place_left()
        if place.location == location or any(item[2] == place.current for item in items):
            return place
        return None

    def remembered(self) -> dict:
        state = self._place_left()
        volume = self._volume_left_at
        return {"last_show": state.saved(),
                "panels": {geometry: place.saved() for geometry, place in self._huds.items()},
                "volume": None if volume is None else asdict(volume),
                "genau": genau_saved(self._where_genau_stands())}

    def filters_saved(self) -> dict:
        return self._filters.saved()

    def restore_filters(self, saved) -> None:
        if isinstance(saved, dict):
            self._filters = SlideshowFilters.restored(saved)

    def clip_seconds_saved(self) -> dict[str, int]:
        return self._clip_seconds.saved()

    def restore_clip_seconds(self, saved) -> None:
        self._clip_seconds.restore(saved)

    def remember(self, saved) -> None:
        if self._fun_time is not None or not isinstance(saved, dict):
            return
        self._slideshow_state = SlideshowState.restored(saved.get("last_show"))
        self._filters = SlideshowFilters.restored(saved.get("filters"))
        self._genau_left = genau_restored(saved.get("genau"))
        self._clip_seconds.restore(saved.get("pace"))
        self._volume_left_at = _volume_saved_as(saved.get("volume"))
        self._huds = _hud_places_saved_as(saved.get("panels"))

    def slideshow_showing_on(self) -> str | None:
        return None if self._slideshow is None else self._standalone_showing

    def held_slideshow(self) -> HeldSlideshow | None:
        slideshow = self._slideshow
        if slideshow is None:
            return None
        return HeldSlideshow(items=tuple(slideshow.whole_set()),
                        geometry=self._base_side(slideshow), order_label=slideshow.hud_order_label,
                        state=self._where_it_stands(slideshow), filters=slideshow.filters)

    def _held_for_the_session(self) -> dict[str, HeldSlideshow]:
        held = self.held_slideshow()
        if held is None:
            return {}
        rows = self._rows_of(held.items)
        parts = ((geometry, {row["prompt_id"] for row in filter_rows(rows, geometry)})
                 for geometry in _GEOMETRIES if geometry_holds(self._standalone_showing, geometry))
        return {geometry: _narrowed_to(held, geometry, ids) for geometry, ids in parts if ids}

    def _rows_of(self, slides) -> list[dict]:
        ids = (slide.prompt_id for slide in slides if slide.prompt_id is not None)
        return self._what_a_slideshow_may_hold(
            row for row in map(self._row_for, ids) if row is not None)

    def put_back(self, held: HeldSlideshow):
        return self.open(list(held.items), rows=self._rows_of(held.items),
                         location=held.state.location, geometry=held.geometry,
                         carrying=Carrying(resume=held.state, filters=held.filters),
                         shuffle=None if held.order_label == SHUFFLE_LABEL else in_order,
                         hud=HudFacts(order_label=held.order_label))

    def close_the_slideshows(self) -> None:
        self._regions_wanted.clear()
        self._asked_for.clear()
        self._giving_them_back = True
        try:
            for slideshow, _location in list(self._live_slideshows):
                slideshow.close()
        finally:
            self._giving_them_back = False

    def _pick_where_it_played(self, prompt_id: str):
        self._slideshow = None
        if not self._giving_them_back:
            self._show_in_core(prompt_id)

    def base_location(self, geometry: str) -> str:
        return geometry_key(gallery.ALL_KEY, geometry)

    def fill_the_wanted_regions(self) -> None:
        for geometry in _GEOMETRIES:
            if geometry in self._regions_wanted:
                self.fill_the_region(geometry)

    def fill_the_region(self, geometry: str) -> None:
        self._regions_wanted.add(geometry)
        asked = self._asked_for.pop(geometry, None)
        if asked is not None:
            asked()
            return
        if self._put_back_what_was_taken_over(geometry) or self.region_slideshow(geometry) is not None:
            return
        self._open_once_made(geometry, self._where_it_opens(geometry))

    def _put_back_what_was_taken_over(self, geometry: str) -> bool:
        taken = self._taken_into_the_session.pop(geometry, None)
        if taken is None:
            return False
        if self.put_back(taken) is None:
            return False
        logger.info("The %s region takes up the slideshow that was up when the "
                    "session took this window over: %d items", geometry, len(taken.items))
        return True

    def _rows_it_opens_on(self, location: str) -> list[dict]:
        return self.rows_at(location)

    def _where_it_opens(self, geometry: str) -> str:
        left = self._regions_left.get(geometry)
        return left.state.location if left is not None else self.base_location(geometry)

    def _open_once_made(self, geometry: str, location: str) -> None:
        self._opening_at[geometry] = (location, time.perf_counter())
        if self._openings.of(geometry, location) is not None:
            self._opening_made(geometry)
        else:
            self._openings.make_ready(geometry, location)

    def _opening_made(self, geometry: str) -> None:
        if (geometry not in self._opening_at or geometry not in self._regions_wanted
                or self.region_slideshow(geometry) is not None):
            return
        location, began = self._opening_at[geometry]
        opening = self._openings.of(geometry, location)
        if opening is not None:
            del self._opening_at[geometry]
            self._open_the_made(geometry, opening, began)
        elif location != self.base_location(geometry):
            self._regions_left.pop(geometry, None)
            self._open_once_made(geometry, self.base_location(geometry))
        else:
            del self._opening_at[geometry]
            logger.info("Nothing in %s geometry to open on the %s region yet", geometry, geometry)

    def _open_the_made(self, geometry: str, opening: RegionOpening, began: float) -> None:
        left = self._regions_left.get(geometry)
        if left is not None and left.state.location == opening.location:
            self.open(opening.items, rows=opening.rows, location=opening.location, geometry=geometry,
                      start=_place_of(left.state.current, opening.items),
                      carrying=Carrying(resume=left.state, filters=left.filters,
                                        versions=opening.versions),
                      **self._order(_plays_newest_first(opening.location), opening.rows))
            logger.info("The %s region opens where it was left: %d items",
                        geometry, len(opening.items))
            return
        self.open(opening.items, rows=opening.rows, location=opening.location, geometry=geometry,
                  carrying=Carrying(versions=opening.versions), opening=opening)
        logger.info("The %s region opens on the library of its geometry: "
                    "%d items, filled in %d ms",
                    geometry, len(opening.items), (time.perf_counter() - began) * 1000)

    @looking_once
    def _opening_of(self, rows: list[dict]) -> RegionOpening:
        items = self.items_of(rows)
        videos = [path for path, media_type, *_rest in items if media_type == MediaType.VIDEO]
        self._groups.learn(videos)
        return RegionOpening(
            rows=rows, items=items, versions=self.versions_of(rows),
            scripts={str(path): funscript_of(path) for path in videos},
            lead=randrange(len(items)) if items else 0)

    def _with_its_lead_on_the_map(self, opening: RegionOpening, geometry: str) -> RegionOpening:
        if opening.location != self.base_location(geometry):
            return opening
        return replace(opening, lead_neighbors=self.neighbors_of(
            opening.items[opening.lead][2], geometry=geometry))

    def library_moved(self) -> None:
        self._tell_the_main_funestra_if_its_column_changed()
        self._openings.library_moved()
        self.make_the_openings_ready()
        self._openings_kept_fresh.start()

    def make_the_openings_ready(self) -> None:
        for geometry in _GEOMETRIES:
            self._make_ready_what_opens_next(geometry)

    def _make_ready_what_opens_next(self, geometry: str) -> None:
        if (self._fun_time is not None and self._fun_time.funestra(geometry) is not None
                and self.region_slideshow(geometry) is None):
            self._openings.make_ready(geometry, self._where_it_opens(geometry))

    def _refill_region(self, geometry: str) -> None:
        if geometry not in self._regions_wanted or self.region_slideshow(geometry) is not None:
            return
        self._open_once_made(geometry, self.base_location(geometry))

    def _geometry_of(self, slideshow) -> str | None:
        return next((geometry for geometry, on_that_side in self._region_slideshows.items()
                     if on_that_side is slideshow), None)

    def reset_region(self, slideshow) -> None:
        geometry = self._base_side(slideshow)
        if geometry is None:
            slideshow.reset_in_place()
            return
        key = self.base_location(geometry)
        rows = self.rows_at(key)
        items = self.items_of(rows)
        if not items:
            slideshow.reset_in_place()
            return
        self._repoint(slideshow, key)
        slideshow.set_versions(self.versions_of(rows))
        slideshow.retune(items)

    def _repoint(self, slideshow, key: str) -> None:
        self._live_slideshows = [(live, key if live is slideshow else where)
                            for live, where in self._live_slideshows]
        self._slideshows_moved()

    def _base_side(self, slideshow) -> str | None:
        if self._fun_time is not None:
            return self._geometry_of(slideshow)
        return self._standalone_geometry if slideshow is self._slideshow else None

    def reorder_slideshow(self, slideshow, latest: bool) -> None:
        played_as = self._play_the_library(slideshow, latest=latest, keep_slide=False)
        if played_as is None:
            slideshow.note_voice_command("Nothing there to play", kind=WARNING)
            return
        slideshow.note_voice_command(played_as)

    def browse_it_all(self, slideshow) -> bool:
        return self._play_the_library(
            slideshow, latest=slideshow.hud_order_label in IN_ORDER_LABELS,
            keep_slide=True) is not None

    def _play_the_geometries_chosen(self, slideshow, filters: SlideshowFilters) -> None:
        chosen = the_geometry_of(geometry for geometry, included in (
            (PORTRAIT, filters.portrait), (LANDSCAPE, filters.landscape)) if included)
        if chosen is None:
            return
        self._standalone_geometry = chosen
        playing = slideshow.whole_set()
        held = _one_geometry_of_the_set(self._rows_of(playing), playing)
        if held is not None and geometry_covers(held, chosen):
            return
        library = self._library_of(chosen, latest=slideshow.hud_order_label in IN_ORDER_LABELS)
        if slideshow.take_in(library.items, filters, order_label=library.order_label):
            self._standalone_showing = chosen
            self._repoint(slideshow, library.key)
            slideshow.set_versions(self.versions_of(library.rows))

    def _library_of(self, geometry: str, *, latest: bool) -> _LibraryInOrder:
        key = geometry_key(_ALL_ITEMS_KEY, geometry) if latest else self.base_location(geometry)
        rows = self.rows_at(key)
        if latest:
            rows = self._in_the_gallerys_order(rows)
        return _LibraryInOrder(key, rows, self.items_of(rows), self._order_label(latest, rows))

    def _play_the_library(self, slideshow, *, latest: bool, keep_slide: bool) -> str | None:
        library = self._library_of(self._base_side(slideshow), latest=latest)
        if not library.items:
            return None
        self._repoint(slideshow, library.key)
        slideshow.set_versions(self.versions_of(library.rows))
        slideshow.reorder(library.items, order_label=library.order_label, keep_slide=keep_slide)
        return library.order_label

    def set_room_paused(self, paused: bool) -> None:
        for slideshow, _where in list(self._live_slideshows):
            try:
                slideshow.set_paused(paused)
            except Exception:
                logger.exception("Freezing a slideshow failed")

    def note_finished(self, row: dict | None):
        if row is None:
            return
        self._line_up_where_it_plays(row, list(self._live_slideshows))
        self._show_where_it_was_asked_for(row)

    def note_arrived(self, rows) -> None:
        in_latest = [(slideshow, location) for slideshow, location in self._live_slideshows
                     if _plays_newest_first(location)]
        for row in rows:
            self._line_up_where_it_plays(row, in_latest)

    def _line_up_where_it_plays(self, row: dict, live) -> None:
        for slideshow, location in live:
            if any(r["prompt_id"] == row["prompt_id"] for r in self.rows_at(location)):
                self._hand_the_file_to(slideshow, row)

    def _show_where_it_was_asked_for(self, row: dict) -> None:
        request = self._db.get_request(row["prompt_id"])
        if not words_of(request):
            return
        for surface in self.surfaces():
            if surface.is_showing() and surface.locked_on == request["source_prompt_id"]:
                self._hand_the_file_to(surface, row)
                for path, *_rest in self.items_of([row]):
                    surface.show_locked(path)

    def note_landed(self, row: dict | None):
        if row is None:
            return
        for slideshow, _location in self._live_slideshows:
            if slideshow.holds(row["prompt_id"]):
                self._hand_the_file_to(slideshow, row)

    def _hand_the_file_to(self, slideshow, row: dict) -> None:
        for item in self.items_of([row]):
            slideshow.note_added(Slide(*item))

    def note_generating(self, prompt_id: str, frame: bytes):
        for slideshow, location in self._live_slideshows:
            if slideshow.holds(prompt_id) or self._would_play(prompt_id, location):
                slideshow.note_generating(prompt_id, frame)

    def _would_play(self, prompt_id: str, location=None) -> bool:
        row = self._run_being_made(prompt_id)
        if row is None or row.get("workflow_name") == gallery.ENHANCE_WORKFLOW:
            return False
        held = (self._library().ids_at(location) if location
                else {r["prompt_id"] for r in self._listing().rows})
        return prompt_id in held or self._latest_would_take(row, location)

    def _latest_would_take(self, row: dict, location) -> bool:
        base, geometry = _split_collection_key(location)
        latest = folder_collection(base)
        if location:
            playing_latest = latest is not None and latest.which == _ALL_ITEMS_KEY
        else:
            playing_latest = self._listing().latest
        return bool(playing_latest
                    and source_of(row) == GenerationSource.GENERATED
                    and filter_rows([row], geometry)
                    and (latest is None or latest.folder in gallery.folder_chain(
                        row, self._library().image_index)))

    def _run_being_made(self, prompt_id: str) -> dict | None:
        row = self._runs_being_made.get(prompt_id) or self._db.get_generation(prompt_id)
        if row is not None:
            self._runs_being_made[prompt_id] = row
        return row

    def note_in_flight(self, items):
        in_flight = {item.key for item in items}
        self._runs_being_made = {prompt_id: row for prompt_id, row in self._runs_being_made.items()
                                 if prompt_id in in_flight}
        for slideshow, location in self._live_slideshows:
            self._offer_the_frames(slideshow, location, items)
            slideshow.note_in_flight(in_flight)

    def _offer_the_frames(self, slideshow, location, items) -> None:
        for item in self._runs_shown_at(location, items, slideshow):
            slideshow.note_generating(item.key, item.reading.frame)

    def _runs_shown_at(self, location, items, slideshow=None) -> list:
        return [item for item in items if item.reading.frame is not None and (
            (slideshow is not None and slideshow.holds(item.key))
            or self._would_play(item.key, location))]

    def _run_being_made_at(self, location) -> dict | None:
        shown = self._runs_shown_at(location, self._job_queue.now()[0])
        return self._db.get_generation(shown[0].key) if shown else None

    def note_enhanced(self, row: dict | None):
        if row is None:
            return
        preview = gallery.resolve_preview(row, OUTPUT_PLACES)
        if preview is None:
            return
        versions = self.versions_of([row])
        for surface in self.surfaces():
            surface.note_enhanced(row["prompt_id"], preview[0], preview[1],
                                  still=row.get("thumbnail_path"))
            surface.add_versions(versions)

    def note_versions_deleted(self, row: dict) -> None:
        preview = gallery.resolve_preview(row, OUTPUT_PLACES)
        if preview is None:
            return
        versions = self.versions_of([row])
        for surface in self.surfaces():
            surface.note_versions_deleted(row["prompt_id"], preview[0], preview[1],
                                          still=row.get("thumbnail_path"), versions=versions)

    def show_again(self, path) -> None:
        for surface in self.surfaces():
            surface.show_again(path)

    def note_enhancing(self, statuses: dict, frames=None) -> None:
        self._enhance_status = dict(statuses)
        for surface in self.surfaces():
            surface.note_enhancing(statuses, frames)

    def note_queue(self, items, foreign: tuple[str | None, ...]) -> None:
        for slideshow in self.surfaces():
            slideshow.shown.set_queue(items, foreign)

    def show_his_words(self, words: str) -> None:
        if self._slideshow is not None:
            self._slideshow.show_his_words(words)

    def say(self, message: str) -> None:
        if self._slideshow is not None:
            self._slideshow.say(message)

    def note_voice_command(self, message: str, *, kind: str = INFO) -> None:
        if self._slideshow is not None:
            self._slideshow.note_voice_command(message, kind=kind)

    def note_voice_run(self, prompt_id: str | None, message: str, *,
                       kind: str = INFO) -> None:
        if self._slideshow is not None:
            self._slideshow.note_voice_run(prompt_id, message, kind=kind)

    def release_media(self, paths, *, the_item_stays: bool = False) -> None:
        for surface in self.surfaces():
            surface.release_media(paths, the_item_stays=the_item_stays)

    def let_go_of(self, prompt_ids) -> None:
        leaving = set(prompt_ids)
        for surface in self.surfaces():
            surface.let_go_of(leaving)

    def run_slideshow_command(self, command: SlideshowCommand, geometry: str | None):
        slideshow = self.surface_for(geometry)
        if command is SlideshowCommand.STOP:
            if slideshow is not None and not self._leave_for_core(slideshow.hud_prompt_id):
                slideshow.close()
            return
        if command is SlideshowCommand.PAUSE:
            self.set_the_room_paused(True)
            if slideshow is not None:
                slideshow.note_voice_command("slideshow paused")
            return
        self.set_the_room_paused(False)
        if slideshow is None:
            self.start(geometry=geometry)
            return
        slideshow.note_voice_command(f"slideshow at {slideshow.clip_seconds}s")

    def play_collection(self, command) -> None:
        if command.collection_key == _FAVORITES_KEY:
            self.set_favorites_filter(command.geometry, True)
            return
        geometry = (command.geometry if command.geometry and self._fun_time is not None
                else self._listing().geometry)
        key = geometry_key(command.collection_key, geometry)
        latest = _plays_newest_first(key)
        rows = self.rows_at(key)
        if latest:
            rows = self._in_the_gallerys_order(rows)
        items = self.items_of(rows)
        if not items:
            return
        self.open(items, rows=rows, location=key, geometry=command.geometry,
                  **self._order(latest, rows))

    def set_favorites_filter(self, geometry, on: bool) -> None:
        slideshow = self.surface_for(geometry)
        if slideshow is None:
            return
        slideshow.set_favorites_filter(on)
        slideshow.note_voice_command("Favorites on" if on else "Favorites off")

    def clear_action_filter(self, geometry: str | None = None) -> None:
        slideshow = self.surface_for(geometry)
        if slideshow is not None:
            slideshow.action_presses.clear_filter()

    def narrow_to_action(self, action: str) -> None:
        slideshow = self.surface_for(None)
        if slideshow is not None:
            slideshow.action_presses.filter(action)

    def set_enhanced_filter(self, geometry: str | None, on: bool) -> None:
        slideshow = self.surface_for(geometry)
        if slideshow is None:
            return
        if not on:
            slideshow.set_enhanced_filter(False)
            slideshow.note_voice_command("Enhanceds off")
        elif slideshow.set_enhanced_filter(True) or slideshow.hud_enhanced_filter:
            slideshow.note_voice_command(f"Enhanceds — {slideshow.pass_size()} to play")
        else:
            slideshow.note_voice_command("nothing here is enhanced", kind=WARNING)


    def run_on_slide(self, command: AppCommand, said_at: float | None = None, *,
                     words: str = "") -> None:
        slideshow = self._slideshow
        if command in _ABOUT_THE_SLIDE_SAID_OVER:
            slideshow.back_to_what_was_said_over(said_at)
        kind = INFO
        already_done = said_at is not None and slideshow.moved_on_by_itself_since(said_at)
        if command is AppCommand.BACK:
            if not already_done:
                slideshow.slideshow_step(-1)
            said = "previous"
        elif command is AppCommand.FORWARD:
            if not already_done:
                slideshow.slideshow_step(1)
            said = "next"
        elif command is AppCommand.CULL:
            slideshow.cull()
            said = words or "trash"
        elif command is AppCommand.FAVORITE:
            said, kind = (("favorited", FAVORITE) if slideshow.favorite()
                          else ("nothing here to favorite", WARNING))
        elif command is AppCommand.LOCK:
            said, kind = ((words or "lock", INFO) if slideshow.set_locked(True)
                          else ("already locked", WARNING))
        else:
            said, kind = ((words or "unlock", INFO) if slideshow.set_locked(False)
                          else ("nothing was locked", WARNING))
        self.note_voice_command(said, kind=kind)

    def _is_favorite(self, prompt_id: str) -> bool:
        return self._library().is_favorite(prompt_id)

    def _is_enhanced(self, prompt_id: str) -> bool:
        return self._library().is_enhanced_id(prompt_id)

    def _geometry_of_item(self, prompt_id: str) -> str | None:
        row = self._library().row_for(prompt_id)
        return None if row is None else row_geometry(row)

    def _kind_being_made(self, prompt_id: str) -> str | None:
        run = self._run_being_made(prompt_id)
        return None if run is None else gallery.media_type_of_row(run)


_COLLECTION_SWITCHES = tuple(found.slideshow_filter for found in ALL_COLLECTIONS
                             if found.slideshow_filter is not None)


def _collection_switches_on(filters: SlideshowFilters) -> set[str]:
    return {name for name in _COLLECTION_SWITCHES if getattr(filters, name)}


def _with_no_collection_switch(filters: SlideshowFilters) -> SlideshowFilters:
    return replace(filters, **dict.fromkeys(_COLLECTION_SWITCHES, False))


def _plays_newest_first(location) -> bool:
    collection = folder_collection(_split_collection_key(location)[0])
    return collection is not None and _collection(collection.which).newest_first


def _hud_places_saved_as(saved) -> dict[str, HudPlace]:
    if not isinstance(saved, dict):
        return {}
    return {geometry: HudPlace.restored(place) for geometry, place in saved.items()
            if isinstance(place, dict)}


def _volume_saved_as(saved) -> VolumeHud | None:
    if (not isinstance(saved, dict) or type(saved.get("volume")) is not int
            or type(saved.get("muted")) is not bool):
        return None
    return VolumeHud(volume=saved["volume"], muted=saved["muted"])
