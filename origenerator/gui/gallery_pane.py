from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from functools import partial
from html import escape
from typing import NamedTuple, Protocol

from PySide6.QtCore import QObject, QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QLabel,
    QMenu,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from shared_ui.colors import YELLOW
from shared_ui.flow_layout import FlowLayout
from shared_ui.spacing import GAP_DIALOG, MARGIN_DIALOG

from origenerator import gallery, search
from origenerator.content import item_words
from origenerator.deferred import behind_the_press, defer
from origenerator.gallery import sort_order
from origenerator.gallery.collection import (
    ALL_ITEMS_KEY,
    EXPERIMENTS_KEY,
    POPULATING_KEY,
    TRASH_KEY,
    collection,
    folder_collection,
)
from origenerator.gui import folder_icons, icons
from origenerator.gui.collapsible_section import FOLD, FoldHeader
from origenerator.gui.corner_buttons import enhance_state
from origenerator.gui.folder_tile import FolderMarks, FolderTile
from origenerator.gui.inflight import (
    CANCEL_TEXT,
    InFlightItem,
    cancel_tooltip,
    stop_populate_text,
    stop_populate_tooltip,
)
from origenerator.gui.inflight_items import (
    InFlightCallbacks,
    InFlightItems,
    InFlightSources,
)
from origenerator.gui.inflight_tile import InFlightTile
from origenerator.gui.item_tile import (
    CornerButton,
    ItemTile,
    TileAppearance,
    restore_offer_of,
)
from origenerator.gui.link_tip import link
from origenerator.gui.pane_place import (
    PanePlace,
    bring_into_view,
    lay_out_now,
    place_of,
    show_the_tiles_qt_queued_to_show,
    stand_at,
)
from origenerator.gui.picking import Picking, Picks
from origenerator.gui.tile_pane import TilePane
from origenerator.gui.tiles_in_sight import TilesInSight
from origenerator.item_geometry import base_of, filter_rows, key_holds, split_key
from origenerator.job_rows import JobRows
from origenerator.kept_for_the_same_rows import KeptForTheSameRows
from origenerator.library_views import LibrarySnapshot
from origenerator.media import MediaType
from origenerator.one_look import is_file, looking_once

REROLL_VIDEO = "video"
REROLL_IMAGE = "image"

_PREVIEW_COUNT = 4
_ROWS_PAST_A_REVEAL = 3
_MOST_TILES_ACROSS = 4
_NEIGHBORS_PAST_A_REVEAL = _ROWS_PAST_A_REVEAL * _MOST_TILES_ACROSS
_MOST_TILES_DRAWN_FOR_A_REVEAL = 200
_REACH = 600
_TILES_A_TURN = 6
_ROOM_ABOVE_A_SECTIONS_HEADING = GAP_DIALOG
SEARCH_DRAW_LIMIT = 200


class GalleryPaneScrollArea(QScrollArea):
    background_clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.background_clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


CLEAR_SEARCH = "clear-search"
_CLEAR_SEARCH_LINK = f"<p>{link(CLEAR_SEARCH, 'Clear search', YELLOW)}</p>"


def _search_empty_hint(outcome, query: str, scope: str) -> str:
    if outcome.unmatched:
        missing = ", ".join(f"“{escape(word)}”" for word in outcome.unmatched)
        found_nothing = f"Nothing in {escape(scope)} matches {missing}."
        why = ("Every word has to be found somewhere in a generation, so dropping "
               "that one, or searching a wider folder, widens the search.")
    else:
        found_nothing = f"No generation in {escape(scope)} matches all of “{escape(query)}”."
        why = ("Each of those words is in there somewhere, but no single item has "
               "them all, so try fewer of them.")
    return f"<p>{found_nothing}</p>{_CLEAR_SEARCH_LINK}<p>{why}</p>"


@looking_once
def _thumbnails_of(rows) -> list[str]:
    paths = []
    for row in rows:
        thumb = row.get("thumbnail_path")
        if thumb and is_file(thumb):
            paths.append(thumb)
            if len(paths) >= _PREVIEW_COUNT:
                break
    return paths


class _Entry(NamedTuple):
    draw: Callable[[], None]
    item: str | None = None
    folder: str | None = None


class _Pages:
    def __init__(self, listing=None, entries=(), drawn=0):
        self.listing = listing
        self._entries = list(entries)
        self.drawn = drawn

    def items(self) -> list[str]:
        return [entry.item for entry in self._entries if entry.item is not None]

    def folders(self) -> list[str]:
        return [entry.folder for entry in self._entries if entry.folder is not None]

    def more(self) -> bool:
        return self.drawn < len(self._entries)

    @looking_once
    def draw(self, count: int) -> None:
        for entry in self._entries[self.drawn:self.drawn + count]:
            entry.draw()
            self.drawn += 1

    def draw_past(self, shows, neighbors: int = 0) -> None:
        at = self._index(shows)
        if at is not None and at - self.drawn < _MOST_TILES_DRAWN_FOR_A_REVEAL:
            self.draw(at + 1 + neighbors - self.drawn)

    def catch_up(self, earlier: _Pages) -> None:
        last = earlier._entries[earlier.drawn - 1] if earlier.drawn else None
        at = self._index(lambda entry: _same_tile(entry, last))
        self.draw((earlier.drawn if at is None else at + 1) - self.drawn)

    def without(self, items: set[str]) -> _Pages:
        stays = [entry.item not in items for entry in self._entries]
        return _Pages(self.listing, [entry for entry, kept in zip(self._entries, stays, strict=True) if kept],
                      sum(stays[:self.drawn]))

    def ended(self) -> _Pages:
        return _Pages(self.listing, self._entries[:self.drawn], self.drawn)

    def _index(self, shows) -> int | None:
        return next((n for n, entry in enumerate(self._entries) if shows(entry)), None)


def _same_tile(entry: _Entry, other: _Entry | None) -> bool:
    return (other is not None and (other.item or other.folder) is not None
            and (entry.item, entry.folder) == (other.item, other.folder))


def _drawn_height(drawn: QWidget, width: int) -> int:
    height = drawn.heightForWidth(width)
    return height if height >= 0 else drawn.sizeHint().height()


_COLLECTION_TILE = "collection"
_REVIEW_TILE = "collection with a verdict"
_FOLDER_TILE = "folder"
_SEEDS_TILE = "folder with re-rolls"
_TRASH_TILE = "trash"

OLD_VERSION = "Old version"


def _back_of_the_line_first(items, keys) -> list:
    return [item for item in reversed(items) if item.key in keys]


def _inflight_signature(items) -> tuple:
    return tuple(it.key for it in items)


_NOW_HEADING = "Now"
_FOLDERS_HEADING = "Folders"


def _open_sections(pane, headings, *, opens_now=False, draw_leading=lambda: None):
    if opens_now:
        pane.put_heading(_NOW_HEADING)
        draw_leading()
    if headings and headings[0]:
        pane.put_heading(headings[0])
    if not opens_now:
        draw_leading()


def _with_new_work(pane, headings, entries, *, last: bool, opens_now: bool,
                   draw_new_work) -> list[_Entry]:
    if not last:
        _open_sections(pane, headings, opens_now=opens_now, draw_leading=draw_new_work)
        return entries

    def draw_after_the_newest():
        if opens_now:
            pane.put_heading(_NOW_HEADING)
        draw_new_work()

    _open_sections(pane, headings)
    return [*entries, _Entry(draw_after_the_newest)]


def _between_headings(pane, rows, headings, draw) -> list[_Entry]:
    def under_its_heading(heading, row):
        pane.put_heading(heading)
        draw(row)
    return [_Entry(partial(under_its_heading, heading, row) if index and heading
                   else partial(draw, row), row["prompt_id"])
            for index, (row, heading) in enumerate(zip(rows, headings, strict=True))]


@dataclass(frozen=True)
class LeadTiles:
    reroll: QWidget | None = None
    modify_batch: QWidget | None = None


@dataclass(frozen=True)
class TreeNavigation:
    listed_key: Callable[[], str | None]
    folder_context: Callable[[str], str]
    group_for_key: Callable[[str], object]


class SortChoice(Protocol):
    def for_listing(self, rows: list[dict]) -> str: ...

    def no_listing(self) -> None: ...


@dataclass(frozen=True)
class PaneHost:
    rows: Callable[[], list]
    animated_preview: Callable[[dict], str | None]
    enhancing: Callable[[], object]
    experiments_enabled: Callable[[], bool]
    lead_tiles: Callable[[object], LeadTiles]
    item_name: Callable[[str], str]
    tree: TreeNavigation
    sort_by: SortChoice


class GalleryPane(QObject):
    thumbnail_activated = Signal(str)
    tab_pin_requested = Signal()
    slideshow_requested = Signal(str)
    item_jump_requested = Signal(str)
    folder_open_requested = Signal(str)
    reveal_reroll_requested = Signal(str)
    folder_menu_requested = Signal(str, QPoint)
    menu_requested = Signal(list, QPoint)
    trash_menu_requested = Signal(QPoint)
    item_action_triggered = Signal(str, str)
    seed_reroll_requested = Signal(str, str)
    experiment_verdict = Signal(str, str)
    trash_action_triggered = Signal(str, str)
    cancel_requested = Signal(str)
    selection_changed = Signal()
    pane_reset = Signal()

    def __init__(self, scroll, db, jobs, populate, host: PaneHost):
        super().__init__()
        self._scroll = scroll
        self._db = db
        self._jobs = jobs
        self._tree = host.tree
        self._host = host
        self._queue_model = InFlightItems(
            InFlightSources(db=db, jobs=jobs, populate=populate, tree=self._tree),
            rows=host.rows,
            image_index=lambda: self._model.image_index,
            callbacks=InFlightCallbacks(
                cancel=self.cancel_requested.emit,
                reveal=self.reveal_reroll_requested.emit,
                go_to_item=self.item_jump_requested.emit,
                shield=jobs.shield),
        )
        self._renders = {
            ALL_ITEMS_KEY: self._render_all_items,
            POPULATING_KEY: self._render_populating,
            EXPERIMENTS_KEY: self._render_experiments,
            TRASH_KEY: self._render_trash,
        }
        self._selection = Picking()
        self._listed_folders: list[str] = []
        self._thumb_widgets: dict[str, ItemTile] = {}
        self._tile_pane = TilePane()
        self._in_sight = TilesInSight()
        self._inflight_tiles: dict[str, InFlightTile] = {}
        self._inflight_by_key: dict[str, InFlightItem] = {}
        self._inflight_signature: tuple = ()
        self._selected_run: str | None = None
        self._model = LibrarySnapshot([])
        self._requests: list[dict] | None = None
        self._jobs_listed: KeptForTheSameRows[JobRows, list[InFlightItem]] | None = None
        self._pages = _Pages()
        self._drawing_ahead_of: QWidget | None = None
        self._drawn_again: Callable[[], None] | None = None
        self._search_rows: list[dict] = []
        self._showing_search = False
        self._collection_geometry: str | None = None
        self._folders_below: tuple = ()
        self._collection_folder = gallery.ALL_KEY
        scroll.verticalScrollBar().valueChanged.connect(self.follow_the_scroll)
        scroll.verticalScrollBar().rangeChanged.connect(self.follow_the_scroll)

    def set_model(self, model: LibrarySnapshot, *, requests: list[dict] | None = None):
        self._model = model
        self._requests = requests

    @contextmanager
    def listing_the_jobs_once(self):
        self._jobs_listed = KeptForTheSameRows()
        try:
            yield
        finally:
            self._jobs_listed = None

    def _open_collection_rows(self, collection: str) -> list[dict]:
        return self._model.in_collection(collection, self._collection_geometry,
                                         self._collection_folder)

    def show_enhancing(self, runs: dict):
        for prompt_id, tile in self._thumb_widgets.items():
            run = runs.get(prompt_id)
            if run is not None or tile.enhancing is not None:
                tile.set_enhancing(run)

    def show_enhancing_of(self, runs: dict):
        for prompt_id, run in runs.items():
            if (tile := self._thumb_widgets.get(prompt_id)) is not None:
                tile.set_enhancing(run)

    def show_widget(self, widget: QWidget):
        self._pages = self._pages.ended()
        if widget is self._scroll.widget():
            self._scroll_bar().setValue(0)
        else:
            self._scroll.setWidget(widget)  # Qt deletes the previous widget

    def _show_paged(self, entries) -> None:
        pages = _Pages(self._tree.listed_key(), entries)
        self._selection.note_shown(*pages.items())
        self._listed_folders = pages.folders()
        if pages.listing == self._pages.listing:
            pages.catch_up(self._pages)
        self.show_widget(self._tile_pane.widget)
        self._tile_pane.finish()
        self._in_sight.drawn_again()
        self._pages = pages
        self.follow_the_scroll()
        if self._scroll.isVisible():
            lay_out_now(self._scroll)
        # Qt has not laid out a pane drawn this turn, so its tiles have no positions yet.
        defer(self._scroll, self.follow_the_scroll)

    def show_empty(self):
        self._reset_pane_state()
        self._host.sort_by.no_listing()
        self._drawn_again = None
        self.show_widget(QWidget())

    def _reset_pane_state(self):
        self.clear_selection()
        self.pane_reset.emit()
        self._inflight_tiles = {}
        self._inflight_by_key = {}
        self._selection.forget_what_was_shown()
        self._listed_folders = []
        self._search_rows = []
        self._showing_search = False

    def _tile_pane_to_draw(self) -> TilePane:
        if self._drawing_the_same_listing():
            self._tile_pane.draw_again()
        else:
            self._tile_pane = self._tile_pane.followed_by_another()
        self._reset_pane_state()
        return self._tile_pane

    def _drawing_the_same_listing(self) -> bool:
        listed = self._tree.listed_key()
        return (listed is not None and listed == self._pages.listing
                and self._scroll.widget() is self._tile_pane.widget)

    def _add_folder_tile(self, pane, group, *, favorite, context=""):
        def wire(tile):
            tile.clicked.connect(self._drill_into)
            tile.context_requested.connect(self.folder_menu_requested)

        self._put_folder_tile(
            pane, group.key, group.label, self._preview_paths(group),
            gallery.counted(gallery.rows_under(group)),
            FolderMarks(favorite, context, folder_icons.folder_kind_icon(group)), wire)

    @staticmethod
    def _put_folder_tile(pane, key, text, previews, count, marks, wire):
        def make():
            tile = FolderTile(key, text, previews, count, marks)
            wire(tile)
            return tile

        pane.put(("folder", key), FolderTile.look_of(key, text, previews, count, marks),
                 make).set_selected(False)

    def reveal_folder(self, folder_key: str) -> bool:
        self._pages.draw_past(lambda entry: entry.folder is not None
                              and key_holds(entry.folder, folder_key))
        drawn = self._scroll.widget()
        if drawn is None:
            return False
        for tile in drawn.findChildren(FolderTile):
            if key_holds(tile.key, folder_key):
                self._mark_only_this_folder(drawn, tile)
                bring_into_view(self._scroll, tile)
                return True
        return False

    def _mark_only_this_folder(self, drawn, picked) -> None:
        for tile in drawn.findChildren(FolderTile):
            tile.set_selected(tile is picked)

    def mark_folder_favorite(self, folder_key: str, favorite: bool) -> None:
        for tile in self._scroll.widget().findChildren(FolderTile):
            if tile.key == folder_key:
                tile.set_favorite(favorite)

    def _in_the_chosen_order(self, rows) -> list[dict]:
        sort = self._host.sort_by.for_listing(rows)
        return sort_order.in_order(rows, [None] * len(rows), sort)[0]

    def _folders_under(self, pane, under, sort: str, *, after_items: bool) -> list[_Entry]:
        if not under:
            return []
        groups, collections = under
        groups = sort_order.folders_in_order(list(groups), sort)
        entries = [_Entry(partial(self._add_collection_tile, pane, key)) for key in collections]
        entries.extend(
            _Entry(partial(self._add_folder_tile, pane, group, favorite=group.favorite),
                   folder=group.key)
            for group in groups)
        if after_items and entries:
            entries.insert(0, _Entry(partial(pane.put_heading, _FOLDERS_HEADING)))
        return entries

    def _add_collection_tile(self, pane, key: str):
        rows = self.rows_for_collection(key)
        which = folder_collection(base_of(key)).which
        self._put_folder_tile(
            pane, key, collection(which).label, _thumbnails_of(rows), gallery.counted(rows),
            FolderMarks(kind_icon=folder_icons.collection_kind_icon(which)),
            lambda tile: tile.clicked.connect(self._drill_into))

    def show_custom_collection(self, group):
        self._drawn_again = partial(self.show_custom_collection, group)
        self._show_gathered(group.rows, gallery.child_groups(group), show_favorites=True,
                            empty=f"“{group.label}” is empty.\n\nDrag folders from the list, "
                                  "or items, onto it, or pick several folders with "
                                  "Shift/Ctrl and group them.")

    def _show_gathered(self, rows, groups, *, show_favorites: bool, empty: str):
        pane = self._tile_pane_to_draw()
        sort = self._host.sort_by.for_listing(rows)
        rows = sort_order.in_order(rows, [None] * len(rows), sort)[0]
        groups = sort_order.folders_in_order(list(groups), sort)
        if not (rows or groups):
            self.show_widget(self._empty_state(empty))
            return

        def folder(group):
            return lambda: self._add_folder_tile(
                pane, group, favorite=show_favorites and group.favorite,
                context=self._tree.folder_context(group.key))

        self._show_paged([
            *(_Entry(partial(self._add_collection_thumbnail, pane, row), item=row["prompt_id"])
              for row in rows),
            *(_Entry(folder(group), folder=group.key) for group in groups)])

    def show_search_results(self, tiles, terms: search.SearchTerms):
        self._reset_pane_state()
        self._host.sort_by.no_listing()
        self._drawn_again = None
        self._showing_search = True
        if not tiles:
            self.show_widget(self._clearing_search(
                _search_empty_hint(terms.outcome, terms.query, terms.scope), terms))
            return
        drawn = list(tiles)[:SEARCH_DRAW_LIMIT]
        container = QWidget()
        column = QVBoxLayout(container)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(_ROOM_ABOVE_A_SECTIONS_HEADING)
        if terms.sort_mode == search.SORT_MODEL_LORA:
            self._put_sections(column, drawn, terms.collapsed, terms.on_section_toggled)
        else:
            column.addWidget(self._flat_results(drawn))
        column.addWidget(self._clearing_search(_CLEAR_SEARCH_LINK, terms))
        column.addStretch(1)
        self.show_widget(container)

    def _clearing_search(self, text: str, terms: search.SearchTerms) -> QLabel:
        label = self._empty_state(text)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        if terms.on_clear_search is not None:
            label.linkActivated.connect(lambda _href: terms.on_clear_search())
        return label

    def _flat_results(self, tiles) -> QWidget:
        self._tile_pane = TilePane()
        for tile in tiles:
            self._add_search_tile(self._tile_pane, tile)
        return self._tile_pane.widget

    def _put_sections(self, column, tiles, collapsed, on_toggled) -> None:
        for heading, section in search.group_by_model_lora(tiles):
            section_pane = TilePane()
            section_widget = section_pane.widget
            shut = heading in collapsed
            column.addWidget(
                self._section_header(heading, len(section), section_widget, shut, on_toggled))
            for tile in section:
                self._add_search_tile(section_pane, tile)
            section_widget.setVisible(not shut)
            column.addWidget(section_widget)

    @staticmethod
    def _section_header(heading: str, count: int, section_widget: QWidget, shut: bool,
                        on_toggled) -> FoldHeader:
        button = FoldHeader(warns=False)
        button.setObjectName("tileGroupHeading")
        button.setFlat(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setText(f"{heading}   ({count})")

        def paint(collapsed: bool):
            button.set_fold(FOLD[collapsed])

        # Qt: isVisible() is False for any widget whose window is not yet shown, so the fold state is kept here.
        state = {"shut": shut}

        def toggle():
            state["shut"] = not state["shut"]
            section_widget.setVisible(not state["shut"])
            paint(state["shut"])
            if on_toggled is not None:
                on_toggled(heading, state["shut"])

        button.clicked.connect(toggle)
        paint(shut)
        return button

    def _add_search_tile(self, pane, tile: search.SearchTile):
        if tile.group is not None:
            self._add_folder_tile(pane, tile.group, favorite=tile.group.favorite,
                                  context=self._tree.folder_context(tile.group.key))
            self._listed_folders.append(tile.group.key)
        else:
            (self._add_trash_thumbnail if "days_in_trash" in tile.row
             else self._add_collection_thumbnail)(pane, tile.row)
            self._selection.note_shown(tile.row["prompt_id"])
        self._search_rows.extend(tile.rows if tile.group is not None else tile.rows or [tile.row])

    def showing_search(self) -> bool:
        return self._showing_search

    def show_collection(self, key: str, geometry: str | None = None, under=()):
        in_folder = folder_collection(key)
        if in_folder is None:
            return
        self._collection_geometry = geometry
        self._collection_folder = in_folder.folder
        self._folders_below = under
        self._drawn_again = partial(self.show_collection, key, geometry, under)
        render = self._renders.get(in_folder.which)
        if render is not None:
            render()
        else:
            self._show_gathered_collection(in_folder.which)

    def _show_gathered_collection(self, which: str):
        gathered = collection(which)
        folders = (self._favorite_folders(self._collection_geometry, self._collection_folder)
                   if gathered.gathers_folders else ())
        self._show_gathered(self._open_collection_rows(which), folders,
                            show_favorites=False, empty=gathered.empty)

    def _render_all_items(self, items=None):
        self._render_newest_first(ALL_ITEMS_KEY, self._all_items_empty_hint(), items=items,
                                  folders_below=self._folders_below)

    def _render_populating(self, items=None):
        self._render_newest_first(POPULATING_KEY, collection(POPULATING_KEY).empty, items=items)

    def _render_newest_first(self, which: str, empty: str, *, items=None, folders_below=()):
        pane = self._tile_pane_to_draw()
        rows = self._open_collection_rows(which)
        if items is None:
            items = self._newest_first_items(which, *(
                (self._model.job_rows, self._requests) if self._jobs_listed is not None else ()))
        self._inflight_signature = _inflight_signature(items)
        self._inflight_tiles = {}
        self._inflight_by_key = {}

        sort = self._host.sort_by.for_listing(rows)
        last = sort == sort_order.OLDEST
        opens_now = (bool(items) and sort_order.by_date(sort)
                     and gallery.new_work_opens_a_section(rows))
        rows, headings = sort_order.in_order(rows, gallery.section_headings(rows), sort)

        def draw_new_work():
            for item in reversed(items) if last else items:
                self._add_inflight_tile(pane, item)

        entries = _with_new_work(
            pane, headings,
            _between_headings(pane, rows, headings,
                              lambda row: self._add_collection_thumbnail(pane, row)),
            last=last, opens_now=opens_now, draw_new_work=draw_new_work)
        folders = self._folders_under(pane, folders_below, sort,
                                      after_items=bool(items or rows))
        if not (items or rows or folders):
            self.show_widget(self._empty_state(empty))
            return
        self._show_paged([*entries, *folders])

    def follow_the_scroll(self, *_):
        drawn, seen = self._scroll.widget(), self._scroll.viewport()
        if drawn is None:
            return
        top = self._scroll_bar().value()
        while self._pages.more() and self._drawn_below(drawn, top) < 0:
            self._draw_more(drawn)
        if self._pages.more() and self._drawn_below(drawn, top) < _REACH:
            self._draw_ahead_soon(drawn)
        self._in_sight.follow(drawn, self._thumb_widgets.values(), top, top + seen.height())

    def _drawn_below(self, drawn: QWidget, top: int) -> int:
        seen = self._scroll.viewport()
        return _drawn_height(drawn, seen.width()) - top - seen.height()

    def _draw_more(self, drawn: QWidget) -> None:
        grid = drawn.layout()
        added_since = grid.count()
        with grid.appending() if isinstance(grid, FlowLayout) else nullcontext():
            self._pages.draw(_TILES_A_TURN)
            # Qt only queues the show of a tile added to a page on screen; until it runs the page measures as nothing.
            show_the_tiles_qt_queued_to_show(drawn, added_since)

    def _draw_ahead_soon(self, drawn: QWidget) -> None:
        if self._drawing_ahead_of is drawn:
            return
        self._drawing_ahead_of = drawn
        behind_the_press(drawn, partial(self._draw_ahead, drawn))

    def _draw_ahead(self, drawn: QWidget) -> None:
        self._drawing_ahead_of = None
        if self._scroll.widget() is not drawn:
            return
        self._draw_more(drawn)
        self.follow_the_scroll()

    def _scroll_bar(self):
        return self._scroll.verticalScrollBar()

    def _add_collection_thumbnail(self, pane, row, corner_buttons=None):
        def wire(tw):
            self._wire_picking(tw)
            tw.double_clicked.connect(self._collection_double_clicked)
            tw.context_requested.connect(self._thumbnail_context_menu)
            tw.control_triggered.connect(self._on_tile_control)
            if corner_buttons:
                tw.corner_button_triggered.connect(self.experiment_verdict)

        return self._draw_tile(
            pane, row, _REVIEW_TILE if corner_buttons else _COLLECTION_TILE, wire,
            TileAppearance(
                item_type=gallery.item_type_of(row),
                video_seconds=row.get("video_seconds"),
                video_frames=row.get("video_frames"),
                movie_path=self._host.animated_preview(row),
                favorite=bool(row.get("favorite")),
                enhance=self._enhance_state(row),
                enhancing=self._host.enhancing().run_of(row),
                corner_buttons=corner_buttons),
        )

    def _draw_tile(self, pane, row, wiring: str, wire,
                   appearance: TileAppearance) -> ItemTile:
        prompt_id = row["prompt_id"]
        thumb_path = row.get("thumbnail_path")
        caption = self._host.item_name(prompt_id) if appearance.caption is None else appearance.caption

        def make():
            tile = ItemTile(prompt_id, thumb_path, caption, appearance)
            wire(tile)
            return tile

        tile = pane.put(
            ("item", prompt_id),
            (wiring, ItemTile.look_of(prompt_id, thumb_path, caption, appearance)), make)
        tile.set_favorite(appearance.favorite)
        tile.set_enhance(appearance.enhance)
        tile.set_enhancing(appearance.enhancing)
        tile.set_selected(self._selection.holds(prompt_id))
        self._thumb_widgets[prompt_id] = tile
        return tile

    def _tile_items(self, listed: JobRows | None = None, requests=None) -> list[InFlightItem]:
        return [replace(item, caption=self._host.item_name(item.key) or item.caption)
                for item in self.inflight_items(listed, requests)
                if item.job_kind != gallery.JobKind.ENHANCE and not item.going_to_trash]

    def _all_items_inflight_items(self, listed: JobRows | None = None,
                                  requests=None) -> list[InFlightItem]:
        if listed is None:
            listed = self._model.job_rows.with_in_flight(
                self._db.generations_where(gallery.is_in_progress))
        in_progress = filter_rows(listed.in_progress, self._collection_geometry)
        held = {row["prompt_id"] for row in self._model.placement(self._collection_geometry)
                .held_by(self._collection_folder, in_progress)}
        return _back_of_the_line_first(self._tile_items(listed, requests), held)

    def _newest_first_items(self, which: str, listed: JobRows | None = None,
                            requests=None) -> list[InFlightItem]:
        items = self._all_items_inflight_items(listed, requests)
        if which != POPULATING_KEY:
            return items
        populating = self._model.populating()
        return [item for item in items if item.key in populating]

    def _all_items_empty_hint(self) -> str:
        noun = next((label.lower() for kind, label in gallery.item_type_labels().items()
                     if key_holds(kind, self._collection_folder)), "generations")
        return (f"No {noun} yet.\n\nItems you make — from a Generate tab or a "
                "gallery re-roll — collect here.")

    def showing_all_items(self) -> bool:
        return base_of(self._tree.listed_key()) == ALL_ITEMS_KEY

    def _newest_first_shown(self) -> str | None:
        shown = folder_collection(base_of(self._tree.listed_key()))
        return shown.which if shown is not None and collection(shown.which).newest_first else None

    def refresh_inflight(self, listed: JobRows | None = None, requests=None):
        newest_first = self._newest_first_shown()
        if not self._inflight_tiles and newest_first is None:
            return
        items = (self._newest_first_items(newest_first, listed, requests)
                 if newest_first is not None else self._tile_items(listed, requests))
        if newest_first is not None and _inflight_signature(items) != self._inflight_signature:
            place = self.place()
            self._renders[newest_first](items)
            self.return_to(place)
            return
        for item in items:
            self._inflight_by_key[item.key] = item
            tile = self._inflight_tiles.get(item.key)
            if tile is not None:
                tile.update_item(item)

    def show_a_new_run(self, prompt_id: str):
        self.refresh_inflight(self._model.job_rows.with_fresh(self._db.get_generations([prompt_id])),
                              self._requests)

    def select_run(self, prompt_id: str | None):
        self._selected_run = prompt_id
        for key, tile in self._inflight_tiles.items():
            tile.set_selected(key == prompt_id)

    def show_live_frame(self, prompt_id: str, frame: bytes):
        self._change_inflight(prompt_id, lambda item: replace(
            item, reading=replace(item.reading, frame=frame)))

    def _change_inflight(self, prompt_id: str, change: Callable[[InFlightItem], InFlightItem]):
        item, tile = self._inflight_by_key.get(prompt_id), self._inflight_tiles.get(prompt_id)
        if item is not None and tile is not None:
            item = self._inflight_by_key[prompt_id] = change(item)
            tile.update_item(item)

    def inflight_items(self, listed: JobRows | None = None, requests=None) -> list:
        if self._jobs_listed is None or listed is None:
            return self._queue_model.build(listed, requests)
        return self._jobs_listed.of(
            listed, lambda of_these: self._queue_model.build(of_these, requests))

    def _on_inflight_clicked(self, key: str):
        item = self._inflight_by_key.get(key)
        if item is not None:
            item.reveal()

    def _inflight_context_menu(self, key: str, global_pos):
        item = self._inflight_by_key.get(key)
        if item is not None and item.is_an_item:
            self.menu_requested.emit([key], global_pos)
            return
        if item is None or item.cancel is None:
            return
        menu = QMenu(self._scroll)
        discard = menu.addAction(CANCEL_TEXT)
        discard.setToolTip(cancel_tooltip(item.populating))
        stop = None
        if item.populating and item.stop_populate is not None:
            stop = menu.addAction(stop_populate_text())
            stop.setToolTip(stop_populate_tooltip())
        chosen = menu.exec(global_pos)
        if chosen is discard:
            item.cancel()
        elif stop is not None and chosen is stop:
            item.stop_populate()
            item.cancel()

    def _collection_double_clicked(self, prompt_id: str):
        self.item_jump_requested.emit(prompt_id)
        self.tab_pin_requested.emit()

    def _render_experiments(self):
        pane = self._tile_pane_to_draw()
        actions = [
            CornerButton("keep", icons.experiment_verdict_icon("up"),
                         "Keep — add it to the gallery"),
            CornerButton("reject", icons.experiment_verdict_icon("down"),
                         "Reject — trash it and steer future experiments away"),
        ]
        rows = self._open_collection_rows(EXPERIMENTS_KEY)
        if not rows:
            self.show_widget(self._empty_state(self._experiments_empty_hint()))
            return

        def draw(row):
            self._add_collection_thumbnail(pane, row, corner_buttons=list(actions))

        rows, headings = sort_order.in_order(
            rows, gallery.section_headings(rows), self._host.sort_by.for_listing(rows))
        _open_sections(pane, headings)
        self._show_paged(_between_headings(pane, rows, headings, draw))


    def _experiments_empty_hint(self) -> str:
        if self._host.experiments_enabled():
            return ("Nothing to review yet.\n\nEach time you close the app, "
                    "variations of your own generations are queued up and run "
                    "while you're away; they collect here for your verdict.")
        return ("Background experiments are off.\n\nTurn them on above and the "
                "time the app is closed will be spent trying variations of your "
                "work — new prompts on proven settings, nudged parameters, other "
                "models. Results collect here; your keep/reject verdicts steer "
                "what gets tried next.")

    def _render_trash(self):
        pane = self._tile_pane_to_draw()
        rows = self._in_the_chosen_order(self._open_collection_rows(TRASH_KEY))
        if not rows:
            self.show_widget(self._empty_state(self._trash_empty_hint()))
            return
        self._show_paged([
            _Entry(partial(self._add_trash_thumbnail, pane, row),
                   item=row["prompt_id"])
            for row in rows])

    def _add_trash_thumbnail(self, pane, row):
        def wire(tile):
            self._wire_picking(tile)
            tile.double_clicked.connect(self._thumbnail_double_clicked)
            tile.context_requested.connect(self._trash_context_menu)
            tile.control_triggered.connect(self.trash_action_triggered)

        name = self._host.item_name(row["prompt_id"])
        return self._draw_tile(
            pane, row, _TRASH_TILE, wire,
            TileAppearance(
                caption=f"{OLD_VERSION} · {name}" if row.get("old_version_of") else name,
                item_type=gallery.item_type_of(row),
                video_seconds=row.get("video_seconds"),
                video_frames=row.get("video_frames"),
                movie_path=self._host.animated_preview(row),
                favorite=bool(row.get("favorite")),
                restore=restore_offer_of(row)),
        )

    def _trash_context_menu(self, prompt_id: str, global_pos):
        if not self._selection.holds(prompt_id):
            self.apply_selection(prompt_id, Qt.KeyboardModifier.NoModifier)
        self.trash_menu_requested.emit(global_pos)

    def _trash_empty_hint(self) -> str:
        return ("Nothing deleted.\n\nItems you delete wait here. After a day, only "
                "their thumbnails are kept, and restoring one makes it again. Restore "
                "one, or delete it permanently when you're sure.")

    def showing_trash(self) -> bool:
        return base_of(self._tree.listed_key()) == TRASH_KEY

    def showing_populating(self) -> bool:
        return base_of(self._tree.listed_key()) == POPULATING_KEY

    def _favorite_folders(self, geometry: str | None, folder: str) -> list:
        group = self._model.placement(geometry).folder(folder)
        return gallery.favorite_folders(gallery.child_groups(group)) if group else []

    @staticmethod
    def _empty_state(text: str) -> QWidget:
        label = QLabel(text)
        label.setObjectName("mutedLabel")
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        label.setContentsMargins(MARGIN_DIALOG, MARGIN_DIALOG, MARGIN_DIALOG, MARGIN_DIALOG)
        return label

    def collection_rows(self) -> list[dict] | None:
        if self.showing_search():
            return list(self._search_rows)
        return self.selected_collection_rows()

    def collection_counts(self, geometry: str) -> dict[str, int]:
        return self._model.collection_counts(geometry)

    def selected_collection_rows(self) -> list[dict] | None:
        return self.rows_for_collection(self._tree.listed_key())

    def rows_for_collection(self, key: str | None) -> list[dict] | None:
        base, geometry = split_key(key)
        collection = folder_collection(base)
        if collection is None:
            return None
        return self._model.in_collection(collection.which, geometry, collection.folder)

    def redraw_in_the_new_order(self) -> None:
        if self._drawn_again is not None:
            picks = self._selection.picks()
            self._pages = _Pages()
            self._drawn_again()
            self._selection.pick_again(picks)
            self._refresh_selection_highlights()

    def show_thumbnails(self, group):
        pane = self._tile_pane_to_draw()
        self._drawn_again = partial(self.show_thumbnails, group)
        i2v = bool(group.rows) \
            and gallery.is_image_conditioned(group.rows[0].get("workflow_name")) \
            and gallery.media_type_of_row(group.rows[0]) == MediaType.VIDEO
        def wire(tw):
            self._wire_picking(tw)
            tw.double_clicked.connect(self._thumbnail_double_clicked)
            tw.context_requested.connect(self._thumbnail_context_menu)
            tw.control_triggered.connect(self._on_tile_control)
            if i2v:
                tw.corner_button_triggered.connect(self.seed_reroll_requested)

        def draw(row):
            self._draw_tile(
                pane, row, _SEEDS_TILE if i2v else _FOLDER_TILE, wire,
                TileAppearance(
                    item_type=gallery.item_type_of(row),
                    video_seconds=row.get("video_seconds"),
                video_frames=row.get("video_frames"),
                    movie_path=self._host.animated_preview(row),
                    favorite=bool(row.get("favorite")),
                    enhance=self._enhance_state(row),
                    enhancing=self._host.enhancing().run_of(row),
                    corner_buttons=self._seed_reroll_actions(row) if i2v else None),
            )

        finished = [row for row in group.rows if gallery.produced_output(row)]
        sort = self._host.sort_by.for_listing(finished)
        finished, headings = sort_order.in_order(
            finished, gallery.section_headings(finished), sort)
        lead = self._host.lead_tiles(group)
        tiles = self._folder_inflight_items(group)
        opens_now = ((lead.reroll is not None or bool(tiles)) and sort_order.by_date(sort)
                     and gallery.new_work_opens_a_section(finished))
        last = sort == sort_order.OLDEST
        sections = opens_now + sum(1 for heading in headings if heading)
        modify_batch_above = lead.modify_batch is not None and (last or sections > 1)
        if modify_batch_above:
            pane.put_own(lead.modify_batch)
        new_work = [
            *(partial(pane.put_own, tile) for tile in (
                lead.reroll, None if modify_batch_above else lead.modify_batch)
              if tile is not None),
            *(partial(self._add_inflight_tile, pane, item) for item in tiles),
        ]

        def draw_new_work():
            for draw_one in reversed(new_work) if last else new_work:
                draw_one()

        self._show_paged(_with_new_work(
            pane, headings, _between_headings(pane, finished, headings, draw),
            last=last, opens_now=opens_now, draw_new_work=draw_new_work))

    def _folder_inflight_items(self, group) -> list[InFlightItem]:
        waiting = ({row["prompt_id"] for row in group.rows if not gallery.produced_output(row)}
                   | {job.prompt_id for job in self._jobs.jobs_by_folder.get(group.key, ())})
        if not waiting:
            return []
        listed = self._model.job_rows
        unread = waiting if self._jobs_listed is None else {
            prompt_id for prompt_id in waiting if listed.row_for(prompt_id) is None}
        if unread:
            listed = listed.with_fresh(self._db.get_generations(unread))
        return _back_of_the_line_first(self._tile_items(listed, self._requests), waiting)

    def _add_inflight_tile(self, pane, item):
        def make():
            tile = InFlightTile(item)
            tile.clicked.connect(self._on_inflight_clicked)
            tile.control_triggered.connect(self._on_tile_control)
            tile.context_requested.connect(self._inflight_context_menu)
            return tile

        tile = pane.put(("in flight", item.key), InFlightTile.look_of(item), make)
        tile.update_item(item)
        tile.set_selected(item.key == self._selected_run)
        self._inflight_tiles[item.key] = tile
        self._inflight_by_key[item.key] = item

    def _seed_reroll_actions(self, row) -> list:
        if not gallery.rerollable(row):
            return []
        made = gallery.item_type_of(row)
        actions = [CornerButton(REROLL_VIDEO, icons.reroll_seed_icon(made),
                                f"Randomize {item_words(made)[0]} seed")]
        if gallery.rebuildable_source_image_id_in(row, self._model.image_index) is not None:
            actions.append(CornerButton(REROLL_IMAGE, icons.reroll_seed_icon(MediaType.IMAGE),
                                        "Randomize image seed"))
        return actions

    @staticmethod
    def _preview_paths(group) -> list[str]:
        return _thumbnails_of(gallery.rows_under(group))

    def _drill_into(self, key: str):
        self.folder_open_requested.emit(key)

    def listed_prompt_ids(self) -> list[str]:
        return self._selection.shown

    def take_out(self, prompt_ids) -> None:
        leaving = set(prompt_ids)
        for prompt_id in leaving:
            self._thumb_widgets.pop(prompt_id, None)
            self._tile_pane.take(("item", prompt_id))
        self._pages = self._pages.without(leaving)
        self._selection.forget(leaving)
        if self._scroll.widget() is self._tile_pane.widget and self._scroll.isVisible():
            lay_out_now(self._scroll)
            self._scroll.viewport().repaint()

    def _thumbnail_double_clicked(self, prompt_id: str):
        self.thumbnail_activated.emit(prompt_id)
        self.tab_pin_requested.emit()
        self.slideshow_requested.emit(prompt_id)

    def _wire_picking(self, tile):
        tile.pressed.connect(self._press_tile)
        tile.clicked.connect(self.thumbnail_activated)
        tile.double_clicked.connect(self._pick_only)

    def _pick_only(self, prompt_id: str):
        self.apply_selection(prompt_id, Qt.KeyboardModifier.NoModifier)

    def _press_tile(self, prompt_id: str, modifiers):
        if modifiers == Qt.KeyboardModifier.NoModifier and self._selection.picked == {prompt_id}:
            self._selection.clear()
            self._refresh_selection_highlights()
            return
        self.apply_selection(prompt_id, modifiers)

    def apply_selection(self, prompt_id: str, modifiers):
        self._selection.apply(
            prompt_id,
            ctrl=bool(modifiers & Qt.KeyboardModifier.ControlModifier),
            shift=bool(modifiers & Qt.KeyboardModifier.ShiftModifier),
        )
        self._refresh_selection_highlights()

    def reveal_tile(self, prompt_id: str) -> bool:
        self._pages.draw_past(lambda entry: entry.item == prompt_id, _NEIGHBORS_PAST_A_REVEAL)
        widget = self._thumb_widgets.get(prompt_id)
        if widget is None:
            return False
        self.apply_selection(prompt_id, Qt.KeyboardModifier.NoModifier)
        self._scroll_to(widget)
        # Qt has not laid out a pane drawn this turn, so its tiles have no positions yet.
        defer(self._scroll, lambda: self._reapply_reveal(prompt_id, widget))
        return True

    def _reapply_reveal(self, prompt_id: str, widget):
        if self._thumb_widgets.get(prompt_id) is widget:
            self._scroll_to(widget)

    def _scroll_to(self, widget):
        bring_into_view(self._scroll, widget)

    def place(self) -> PanePlace:
        return place_of(self._scroll, self._selection, self._thumb_widgets)

    def return_to(self, place: PanePlace) -> None:
        self._selection.pick_again(place.picks)
        self._refresh_selection_highlights()
        drawn = self._scroll.widget()
        stand_at(self._scroll, self._thumb_widgets, place, drawn)
        # Qt has not laid out a pane drawn this turn, so its tiles have no positions yet.
        defer(self._scroll, lambda: stand_at(self._scroll, self._thumb_widgets, place, drawn))

    def _refresh_selection_highlights(self):
        for pid, widget in self._thumb_widgets.items():
            widget.set_selected(self._selection.holds(pid))
        self.selection_changed.emit()

    def clear_selection(self):
        self._selection.clear()
        self._thumb_widgets = {}
        self.selection_changed.emit()

    def clear_thumbnail_selection(self):
        self._selection.clear()
        self._refresh_selection_highlights()

    @property
    def selected_ids(self) -> set:
        return self._selection.picked

    def picks(self) -> Picks:
        return self._selection.picks()

    def pick_again(self, picks: Picks) -> None:
        self._selection.pick_again(picks)
        self._refresh_selection_highlights()

    def selected_prompt_ids(self) -> list[str]:
        return self._selection.in_shown_order()

    def _thumbnail_context_menu(self, prompt_id: str, global_pos):
        if not self._selection.holds(prompt_id):
            self.apply_selection(prompt_id, Qt.KeyboardModifier.NoModifier)
            self.thumbnail_activated.emit(prompt_id)
        self.menu_requested.emit(self.selected_prompt_ids(), global_pos)

    def _on_tile_control(self, prompt_id: str, action: str):
        self.item_action_triggered.emit(prompt_id, action)

    def _enhance_state(self, row) -> str | None:
        return enhance_state(row, self._host.enhancing().settings)

    @looking_once
    def refresh_corners(self):
        rows = self._db.get_generations(self._thumb_widgets)
        for prompt_id, tile in self._thumb_widgets.items():
            row = rows.get(prompt_id)
            if row is not None:
                tile.set_enhance(self._enhance_state(row))
                tile.set_favorite(bool(row.get("favorite")))
        self.refresh_inflight()

    def mark_favorite(self, prompt_ids, favorite: bool) -> None:
        for prompt_id in prompt_ids:
            if (tile := self._thumb_widgets.get(prompt_id)) is not None:
                tile.set_favorite(favorite)
            self._change_inflight(prompt_id, lambda item: replace(item, favorite=favorite))
