from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import shiboken6
from app_support.threading_utils import wait_until
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QMovie
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from shared_ui.flow_layout import FlowLayout

from origenerator import gallery, search
from origenerator.db_generations import ENHANCE_WHEN_FINISHED
from origenerator.gallery import sort_order
from origenerator.gallery.collection import (
    ALL_ITEMS_KEY,
    ENHANCED_KEY,
    EXPERIMENTS_KEY,
    FAVORITES_KEY,
    TRASH_KEY,
    FolderCollection,
    collection_keys,
)
from origenerator.gallery.geometries import GEOMETRIES_AND_BOTH, LANDSCAPE
from origenerator.gui import gallery_pane, pane_place
from origenerator.gui.corner_buttons import CornerButtons
from origenerator.gui.folder_tile import FolderTile
from origenerator.gui.gallery_pane import (
    GalleryPane,
    GalleryPaneScrollArea,
    LeadTiles,
    PaneHost,
    TreeNavigation,
)
from origenerator.gui.inflight import RunReading
from origenerator.gui.item_tile import ItemTile
from origenerator.gui.item_type_icon import VideoLength
from origenerator.gui.job_queue import CanMove
from origenerator.gui.tile_pane import TILE_SPACING
from origenerator.item_geometry import geometry_key
from origenerator.library_views import LibrarySnapshot
from origenerator.one_look import entries_in
from tests.real_db import put_rows
from tests.thumbnail_rows import looping_video

_NO_MOD = Qt.KeyboardModifier.NoModifier
_CTRL = Qt.KeyboardModifier.ControlModifier
_SHIFT = Qt.KeyboardModifier.ShiftModifier


def _row(prompt_id, seed, created_at=None):
    return {
        "prompt_id": prompt_id,
        "workflow_name": "sdxl_t2i",
        "positive_prompt": "scene one",
        "seed": seed,
        "params_json": json.dumps({"positive_prompt": "scene one", "seed": seed}),
        "status": "completed",
        "output_files": json.dumps([{"filename": f"{prompt_id}.png",
                                     "subfolder": ""}]),
        "thumbnail_path": None,
        "favorite": 0,
        **({"created_at": created_at} if created_at else {}),
    }


def _ago(**elapsed):
    return (datetime.now(UTC) - timedelta(**elapsed)).strftime("%Y-%m-%d %H:%M:%S")


class _StubJobQueue:
    def __init__(self, order=(), leading=None):
        self.jobs_by_folder = {}
        self.queue_order = list(order)
        self.training = None
        self._leading = leading

    def can_move(self):
        return CanMove(up=set(), down=set())

    def job_for(self, key):
        return None if self._leading is None else SimpleNamespace(prompt_id=self._leading)

    def shield(self, prompt_id, shielded):
        pass


class _StubAuto:
    def is_active(self, key):
        return False


class _NothingEnhancing:
    settings = gallery.EnhanceSettings()

    def run_of(self, _row):
        return None


class _SortedBy:
    def __init__(self, sort):
        self.sort = sort
        self.listed = None

    def for_listing(self, rows):
        self.listed = [row["prompt_id"] for row in rows]
        return self.sort

    def no_listing(self):
        self.listed = None


def _pane_host(lead_tiles=lambda group: LeadTiles(), selected=None,
               animated_preview=lambda row: None, folder_context=lambda key: "",
               sort=sort_order.LATEST):
    return PaneHost(
        rows=list,
        animated_preview=animated_preview,
        enhancing=_NothingEnhancing,
        experiments_enabled=lambda: False,
        lead_tiles=lead_tiles,
        item_name=lambda prompt_id: f"item {prompt_id}",
        tree=TreeNavigation(
            listed_key=lambda: selected,
            folder_context=folder_context,
            group_for_key=lambda key: None,
        ),
        sort_by=sort if isinstance(sort, _SortedBy) else _SortedBy(sort),
    )


def _pane(qtbot, db, rows=(), *, scroll=None, jobs=None, host=None):
    if scroll is None:
        scroll = GalleryPaneScrollArea()
        qtbot.addWidget(scroll)
    put_rows(db, rows)
    pane = GalleryPane(
        scroll, db, jobs or _StubJobQueue(), _StubAuto(), host or _pane_host())
    return pane, scroll


def _open_all_items(pane, rows):
    pane.set_model(LibrarySnapshot(rows))
    pane.show_collection(ALL_ITEMS_KEY)


def _shown_in_order(scroll):
    layout = scroll.widget().layout()
    return [_named(layout.itemAt(index).widget()) for index in range(layout.count())]


def _named(widget):
    if isinstance(widget, ItemTile):
        return widget.prompt_id
    if isinstance(widget, QLabel):
        return widget.text()
    return type(widget).__name__


def test_the_pane_stands_alone_on_six_stubs(qtbot, db):
    pane, scroll = _pane(qtbot, db)
    pane.show_empty()
    assert scroll.widget() is not None
    assert pane.listed_prompt_ids() == []


def test_a_tile_is_captioned_with_the_name_the_gallery_gives_its_item(qtbot, db):
    pane, _scroll = _pane(qtbot, db)

    _open_all_items(pane, [_row("g1", 1)])

    assert pane._thumb_widgets["g1"]._text_label.text() == "item g1"


def test_the_second_look_for_a_place_goes_with_the_canvas_it_was_for(qtbot, db):
    holder = QWidget()
    qtbot.addWidget(holder)
    pane, scroll = _pane(qtbot, db, scroll=GalleryPaneScrollArea(holder))
    pane.show_empty()
    pane.return_to(pane.place())

    shiboken6.delete(scroll)

    qtbot.wait(10)


def test_a_plain_click_picks_one_tile_and_ctrl_toggles_another(qtbot, db):
    rows = [_row("g1", 1), _row("g2", 2), _row("g3", 3)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)

    pane.apply_selection("g1", _NO_MOD)
    assert pane.selected_prompt_ids() == ["g1"]

    pane.apply_selection("g3", _CTRL)
    assert pane.selected_prompt_ids() == ["g1", "g3"], (
        "the keys mirror a typical file manager's")

    pane.apply_selection("g1", _CTRL)
    assert pane.selected_prompt_ids() == ["g3"]


def test_tiles_picked_before_can_be_picked_again_and_say_so(qtbot, db):
    rows = [_row("g1", 1), _row("g2", 2), _row("g3", 3)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)
    pane.apply_selection("g1", _NO_MOD)
    pane.apply_selection("g3", _CTRL)
    before = pane.picks()
    pane.apply_selection("g2", _NO_MOD)

    with qtbot.waitSignal(pane.selection_changed):
        pane.pick_again(before)

    assert pane.selected_prompt_ids() == ["g1", "g3"]


def test_a_tile_click_picks_by_the_keys_held_during_that_click(qtbot, db):
    rows = [_row("g1", 1), _row("g2", 2)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)
    elsewhere = QWidget()
    qtbot.addWidget(elsewhere)
    # Qt Test leaves Ctrl down app-wide after this.
    qtbot.keyClick(elsewhere, Qt.Key.Key_Z, _CTRL)

    qtbot.mouseClick(pane._thumb_widgets["g1"], Qt.MouseButton.LeftButton, _NO_MOD)
    qtbot.mouseClick(pane._thumb_widgets["g2"], Qt.MouseButton.LeftButton, _NO_MOD)

    assert pane.selected_prompt_ids() == ["g2"]


def test_clicking_the_one_selected_tile_unselects_it(qtbot, db):
    rows = [_row("g1", 1), _row("g2", 2)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)
    qtbot.mouseClick(pane._thumb_widgets["g1"], Qt.MouseButton.LeftButton, _NO_MOD)

    qtbot.mouseClick(pane._thumb_widgets["g1"], Qt.MouseButton.LeftButton, _NO_MOD)

    assert pane.selected_prompt_ids() == []


def test_double_clicking_the_one_selected_tile_leaves_it_selected(qtbot, db):
    rows = [_row("g1", 1)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)
    tile = pane._thumb_widgets["g1"]
    qtbot.mouseClick(tile, Qt.MouseButton.LeftButton, _NO_MOD)

    qtbot.mouseClick(tile, Qt.MouseButton.LeftButton, _NO_MOD)
    qtbot.mouseDClick(tile, Qt.MouseButton.LeftButton, _NO_MOD)

    assert pane.selected_prompt_ids() == ["g1"]


def test_shift_extends_a_contiguous_run_from_the_anchor(qtbot, db):
    rows = [_row(f"g{n}", n) for n in range(1, 6)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)

    pane.apply_selection("g2", _NO_MOD)
    pane.apply_selection("g4", _SHIFT)

    assert pane.selected_prompt_ids() == ["g2", "g3", "g4"]


def test_clearing_the_thumbnail_selection_announces_it(qtbot, db):
    rows = [_row("g1", 1)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)
    pane.apply_selection("g1", _NO_MOD)
    heard = []
    pane.selection_changed.connect(lambda: heard.append(True))

    pane.clear_thumbnail_selection()

    assert pane.selected_prompt_ids() == []
    assert heard


def _sixty():
    return [_row(f"g{n}", n) for n in range(1, 61)]


def _drawn(scroll, kind=ItemTile):
    return list(scroll.widget().findChildren(kind))


def _drawn_to(scroll) -> int:
    return scroll.widget().heightForWidth(scroll.viewport().width())


def _drawn_ahead(scroll) -> None:
    wait_until(lambda: _drawn_to(scroll) >= scroll.viewport().height() + gallery_pane._REACH,
               pump=QApplication.processEvents)


def _filling(scroll) -> int:
    tile = next(iter(_drawn(scroll, ItemTile) or _drawn(scroll, FolderTile)))
    across = max(1, scroll.viewport().width() // tile.sizeHint().width())
    down = -(-scroll.viewport().height() // tile.sizeHint().height())
    return across * down


def _tiles_told_of_enhancing(scroll, monkeypatch) -> list[str]:
    told = []
    for tile in _drawn(scroll):
        monkeypatch.setattr(tile, "set_enhancing",
                            lambda run, tile=tile: told.append(tile.prompt_id))
    return told


def test_telling_the_tiles_what_is_being_enhanced_touches_only_the_tiles_it_changes(
        qtbot, db, monkeypatch):
    pane, scroll = _pane(qtbot, db)
    _latest_of(pane, [_row("a", 1), _row("b", 2), _row("c", 3)])
    pane.show_enhancing({"b": RunReading(status="queued")})
    told = _tiles_told_of_enhancing(scroll, monkeypatch)

    pane.show_enhancing({})

    assert told == ["b"], (
        "the run reconciled at every change of the Job Queue redraws the tiles whose "
        "enhancement began or ended, never every tile drawn")


def test_a_frame_of_an_enhancement_redraws_only_the_tile_of_its_image(qtbot, db, monkeypatch):
    pane, scroll = _pane(qtbot, db)
    _latest_of(pane, [_row("a", 1), _row("b", 2)])
    told = _tiles_told_of_enhancing(scroll, monkeypatch)

    pane.show_enhancing_of({"b": RunReading(status="running", frame=b"frame")})

    assert told == ["b"]


def test_every_collection_is_both_gathered_and_drawn_on_every_geometry(qtbot, db):
    pane, scroll = _pane(qtbot, db)
    pane.set_model(LibrarySnapshot([_row("a", 1)]))
    not_answered_by_both = []
    for which in collection_keys():
        for geometry in GEOMETRIES_AND_BOTH:
            pane.show_empty()
            empty_page = scroll.widget()
            try:
                gathered = pane.rows_for_collection(geometry_key(which, geometry))
                pane.show_collection(which, geometry)
            except KeyError:
                not_answered_by_both.append((which, geometry))
                continue
            if gathered is None or scroll.widget() is empty_page:
                not_answered_by_both.append((which, geometry))

    assert not_answered_by_both == [], (
        "what a collection gathers and how it draws it answer for the same collections, so a "
        "new collection is an entry in both and neither can answer for one the other does not")


def _latest_of(pane, rows):
    _open_all_items(pane, rows)


def _settings_folder_of(pane, rows):
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))


def _favorites_of(pane, rows):
    pane.set_model(LibrarySnapshot(rows))
    pane.show_collection(FAVORITES_KEY, LANDSCAPE)


def _trash_of(pane, rows):
    pane.set_model(LibrarySnapshot([], rows))
    pane.show_collection(TRASH_KEY)


def _experiments_of(pane, rows):
    pane.set_model(LibrarySnapshot(rows))
    pane.show_collection(EXPERIMENTS_KEY)


def _folder_of_your_own_of(pane, rows):
    pane.show_custom_collection(gallery.CustomCollection(key="custom:1", label="mine", children=[],
                                                         rows=rows, folder_id=1))


@pytest.mark.parametrize(("opened", "marked", "in_the_database"), [
    (_latest_of, {}, True),
    (_settings_folder_of, {}, True),
    (_favorites_of, {"favorite": 1}, True),
    (_trash_of, {}, False),
    (_experiments_of, {"source": "experiment"}, True),
    (_folder_of_your_own_of, {}, True),
], ids=["latest", "settings_folder", "favorites", "trash", "experiments",
        "folder_of_your_own"])
def test_a_folder_draws_at_once_only_the_tiles_that_fill_the_gallery(qtbot, db, opened, marked,
                                                                     in_the_database):
    rows = [dict(row, **marked) for row in _sixty()]
    pane, scroll = _pane(qtbot, db, rows if in_the_database else ())
    scroll.setWidgetResizable(True)
    scroll.resize(900, 400)

    opened(pane, rows)

    listed = [row["prompt_id"] for row in rows]
    drawn = [tile.prompt_id for tile in _drawn(scroll)]
    assert pane.listed_prompt_ids() == listed
    assert drawn == listed[:len(drawn)]
    assert _drawn_to(scroll) >= scroll.viewport().height(), "a tile in view is never missing"
    assert len(drawn) <= _filling(scroll) + gallery_pane._TILES_A_TURN, (
        "every tile built in the click holds the window, so it builds only what shows")


@pytest.mark.parametrize("opened", [_latest_of, _settings_folder_of, _trash_of],
                         ids=["latest", "settings_folder", "trash"])
def test_a_video_tile_says_how_long_its_video_runs(qtbot, db, opened):
    video = {**_row("v1", 1), "output_files": json.dumps([{"filename": "v1.mp4", "subfolder": ""}]),
             "video_seconds": 7.2}
    pane, scroll = _pane(qtbot, db)

    opened(pane, [video])

    assert [length.text() for length in _drawn(scroll, VideoLength)] == ["0:07"]


def _show_folders(pane, groups, collections=()):
    pane.show_collection(ALL_ITEMS_KEY, LANDSCAPE,
                         under=(groups, list(collections)))


def test_a_folder_of_folders_draws_a_page_of_them_at_a_time(qtbot, db):
    folders = [gallery.SettingsGroup(key=f"k{n}", label=f"scene {n}", rows=[_row(f"g{n}", n)])
               for n in range(60)]
    pane, scroll = _pane(qtbot, db)

    scroll.setWidgetResizable(True)
    scroll.resize(900, 400)

    _show_folders(pane, folders)

    assert len(_drawn(scroll, FolderTile)) <= _filling(scroll) + gallery_pane._TILES_A_TURN
    assert _drawn_to(scroll) >= scroll.viewport().height()


_TWO_OF_ONE_NAME = [gallery.SettingsGroup(key="image/alpha/k1", label="30 steps", rows=[_row("a", 1)]),
                    gallery.SettingsGroup(key="image/beta/k2", label="30 steps", rows=[_row("b", 2)])]
_WHERE_EACH_SITS = {"image/alpha/k1": "Images › Alpha", "image/beta/k2": "Images › Beta"}


def _paths_each_folder_wears(scroll):
    return {tile.key: _WHERE_EACH_SITS[tile.key] in {label.toolTip() for label in tile.findChildren(QLabel)}
            for tile in _drawn(scroll, FolderTile)}


def test_folders_of_one_name_gathered_together_are_each_captioned_with_where_it_sits(qtbot, db):
    pane, scroll = _pane(qtbot, db, host=_pane_host(folder_context=_WHERE_EACH_SITS.get))

    pane.show_custom_collection(gallery.CustomCollection(
        key="custom:1", label="mine", children=_TWO_OF_ONE_NAME, rows=[], folder_id=1))

    assert _paths_each_folder_wears(scroll) == {"image/alpha/k1": True, "image/beta/k2": True}, (
        "a grouping can hold two folders of one name from opposite corners of the TOC, so each "
        "is captioned with the path above it")


def test_folders_of_one_name_found_by_a_search_are_each_captioned_with_where_it_sits(qtbot, db):
    pane, scroll = _pane(qtbot, db, host=_pane_host(folder_context=_WHERE_EACH_SITS.get))

    pane.show_search_results(
        [search.SearchTile(row=group.rows[0], group=group) for group in _TWO_OF_ONE_NAME],
        search.SearchTerms(sort_mode=search.SORT_RECENT, query="steps", outcome=None,
                           collapsed=set()))

    assert _paths_each_folder_wears(scroll) == {"image/alpha/k1": True, "image/beta/k2": True}, (
        "a search can find two folders of one name from opposite corners of the TOC, so each "
        "is captioned with the path above it")


def test_a_page_too_short_to_fill_the_pane_draws_on_until_the_pane_is_full(qtbot, db):
    rows = [_row(f"g{n}", n) for n in range(300)]
    pane, scroll = _pane(qtbot, db, rows)
    scroll.resize(1900, 2400)
    with qtbot.waitExposed(scroll):
        scroll.show()

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    assert _drawn_to(scroll) >= scroll.viewport().height(), "a tile in view is never missing"
    wait_until(lambda: _drawn_to(scroll) >= scroll.viewport().height() + gallery_pane._REACH,
               pump=QApplication.processEvents)
    assert len(_drawn(scroll)) < len(rows)




def test_a_press_is_answered_by_the_tiles_in_view_before_any_below_them_is_made(
        qtbot, qapp, db, monkeypatch):
    rows = [_row(f"g{n}", n) for n in range(300)]
    pane, scroll = _pane(qtbot, db, rows)
    scroll.setWidgetResizable(True)
    scroll.resize(1900, 1000)
    scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    happened = []
    monkeypatch.setattr(qapp, "press_timing", SimpleNamespace(
        a_background_turn_begins=lambda: happened.append("answered")), raising=False)
    draw = gallery_pane._Pages.draw
    monkeypatch.setattr(gallery_pane._Pages, "draw",
                        lambda pages, count: happened.append("made") or draw(pages, count))

    wait_until(lambda: "made" in happened, pump=QApplication.processEvents)

    assert happened[:2] == ["answered", "made"]


def test_a_pane_made_taller_after_it_was_drawn_draws_on_without_a_scroll(qtbot, db):
    rows = [_row(f"g{n}", n) for n in range(300)]
    pane, scroll = _pane(qtbot, db, rows)
    scroll.setWidgetResizable(True)
    scroll.resize(1900, 1000)
    with qtbot.waitExposed(scroll):
        scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    scroll.resize(1900, 2400)
    qtbot.waitUntil(lambda: scroll.viewport().height() > 2000)

    wait_until(lambda: _drawn_to(scroll) >= scroll.viewport().height() + gallery_pane._REACH,
               pump=QApplication.processEvents)


def test_scrolling_to_the_foot_of_a_pane_draws_on_by_a_page_not_to_the_end(qtbot, db):
    rows = [_row(f"g{n}", n) for n in range(300)]
    pane, scroll = _pane(qtbot, db, rows)
    scroll.setWidgetResizable(True)
    scroll.resize(1900, 1000)
    with qtbot.waitExposed(scroll):
        scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    opened_on = len(_drawn(scroll))
    qtbot.wait(1)

    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())

    assert opened_on < len(_drawn(scroll)) < len(rows)


def test_a_scroll_to_the_foot_draws_what_comes_into_view_now_and_the_rest_a_few_tiles_a_turn(
        qtbot, db, monkeypatch):
    rows = [_row(f"g{n}", n) for n in range(300)]
    pane, scroll = _pane(qtbot, db, rows)
    scroll.setWidgetResizable(True)
    scroll.resize(1900, 1000)
    scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    QApplication.processEvents()
    drawn_at_a_time = []
    draw = gallery_pane._Pages.draw
    monkeypatch.setattr(gallery_pane._Pages, "draw",
                        lambda pages, count: drawn_at_a_time.append(count) or draw(pages, count))
    bar = scroll.verticalScrollBar()

    bar.setValue(bar.maximum())

    assert _drawn_to(scroll) >= bar.value() + scroll.viewport().height(), (
        "a tile in view is never missing")
    wait_until(lambda: _drawn_to(scroll) >= bar.value() + scroll.viewport().height()
               + gallery_pane._REACH, pump=QApplication.processEvents)
    assert set(drawn_at_a_time) == {gallery_pane._TILES_A_TURN}, (
        "fifty tiles built in one turn hold the window still for a tenth of a second")


def test_a_page_drawn_on_a_scroll_shows_only_its_own_tiles(qtbot, db, monkeypatch):
    rows = [_row(f"g{n}", n) for n in range(300)]
    pane, scroll = _pane(qtbot, db, rows)
    scroll.setWidgetResizable(True)
    scroll.resize(1900, 1000)
    scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    QApplication.processEvents()
    already = set(_drawn(scroll))
    asked = []

    class _Spy:
        @staticmethod
        def sendPostedEvents(receiver, kind):
            asked.append(receiver)
            QApplication.sendPostedEvents(receiver, kind)
    monkeypatch.setattr(pane_place, "QCoreApplication", _Spy)

    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())

    assert asked == [tile for tile in _drawn(scroll) if tile not in already]


def _tile_at(scroll, y):
    return next(tile for tile in _drawn(scroll) if tile.geometry().contains(10, y))


def test_only_the_videos_in_sight_play_their_loops(qtbot, db, tmp_path):
    video = looping_video(tmp_path)
    rows = [_row(f"g{n}", n) for n in range(200)]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(animated_preview=lambda row: video))
    scroll.setWidgetResizable(True)
    scroll.resize(800, 600)
    with qtbot.waitExposed(scroll):
        scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    _drawn_ahead(scroll)
    bar = scroll.verticalScrollBar()
    bar.setValue(bar.maximum())
    qtbot.wait(1)

    in_sight = _tile_at(scroll, bar.value() + scroll.viewport().height() // 2)
    assert in_sight._image_label.movie().state() == QMovie.MovieState.Running
    assert pane._thumb_widgets["g0"]._image_label.movie().state() == QMovie.MovieState.Paused


def test_revealing_a_folder_past_the_first_page_draws_its_square(qtbot, db):
    folders = [gallery.SettingsGroup(key=f"k{n}", label=f"scene {n}", rows=[_row(f"g{n}", n)])
               for n in range(60)]
    pane, scroll = _pane(qtbot, db)
    _show_folders(pane, folders)

    assert pane.reveal_folder("k59")
    assert [tile.key for tile in _drawn(scroll, FolderTile) if tile._selected] == ["k59"]


def test_revealing_an_item_past_the_first_page_draws_and_picks_its_tile(qtbot, db):
    rows = _sixty()
    pane, scroll = _pane(qtbot, db, rows)
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    assert pane.reveal_tile("g60")
    assert pane.selected_prompt_ids() == ["g60"]
    assert "g60" in [tile.prompt_id for tile in _drawn(scroll)]


def test_an_item_many_pages_down_is_not_drawn_down_to_since_that_holds_the_whole_app_still(
        qtbot, db):
    rows = [_row(f"g{n}", n) for n in range(400)]
    pane, scroll = _pane(qtbot, db, rows)
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    drawn_before = len(_drawn(scroll))

    assert not pane.reveal_tile("g399")
    assert (len(_drawn(scroll)), pane.selected_prompt_ids()) == (drawn_before, [])


def test_latest_heads_each_batch_with_when_it_was_made(qtbot, db):
    rows = [_row("g1", 1, "2026-09-12 23:00:00"), _row("g2", 2, "2026-09-12 22:50:00"),
            _row("g3", 3, "2026-09-12 19:00:00")]
    pane, scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)

    first, _, second = gallery.section_headings(rows)
    assert _shown_in_order(scroll) == [first, "g1", "g2", second, "g3"]


def _running(prompt_id, seed, created_at=None):
    return dict(_row(prompt_id, seed, created_at), status="running",
                output_files=json.dumps([]))


def test_latest_opens_on_its_first_heading_with_the_work_still_running_beneath_it(qtbot, db):
    finished = [_row("g1", 1, _ago(minutes=5))]
    pane, scroll = _pane(qtbot, db, [_running("j1", 2), *finished])
    _open_all_items(pane, finished)

    [heading] = gallery.section_headings(finished)
    assert _shown_in_order(scroll) == [heading, "InFlightTile", "g1"]


def _waiting(prompt_id, seed, created_at=None):
    return dict(_running(prompt_id, seed, created_at), status="pending")


def test_latest_draws_the_back_of_the_line_first_and_the_run_being_made_last(qtbot, db):
    finished = [_row("g1", 1, _ago(minutes=5))]
    rows = [_running("j1", 2), _waiting("j2", 3), _waiting("j3", 4), *finished]
    pane, _scroll = _pane(qtbot, db, rows, jobs=_StubJobQueue(order=["j1", "j2", "j3"]))

    _open_all_items(pane, finished)

    assert list(pane._inflight_tiles) == ["j3", "j2", "j1"]


def test_latest_oldest_first_ends_with_the_work_still_being_made(qtbot, db):
    finished = [_row("g1", 1, _ago(minutes=5)), _row("g2", 2, _ago(minutes=6))]
    rows = [_running("j1", 3), _waiting("j2", 4), *finished]
    pane, scroll = _pane(qtbot, db, rows, jobs=_StubJobQueue(order=["j1", "j2"]),
                         host=_pane_host(sort=sort_order.OLDEST))

    _open_all_items(pane, finished)

    [heading, _] = gallery.section_headings(finished)
    assert _shown_in_order(scroll) == [heading, "g2", "g1", "InFlightTile", "InFlightTile"]
    assert list(pane._inflight_tiles) == ["j1", "j2"]


def test_latest_longest_first_lists_every_item_by_length_with_no_headings(qtbot, db):
    short, long = _video("short", 1, 2.0), _video("long", 2, 9.0)
    pane, scroll = _pane(qtbot, db, [short, long], host=_pane_host(sort=sort_order.LONGEST))

    _open_all_items(pane, [short, long])

    assert _shown_in_order(scroll) == ["long", "short"]


def test_a_duration_sort_gives_a_folders_new_work_no_now_heading(qtbot, db):
    rows = [_row("g1", 1, _ago(hours=5))]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(
        lead_tiles=lambda group: LeadTiles(reroll=QLabel("new")), sort=sort_order.SHORTEST))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    assert _shown_in_order(scroll) == ["new", "g1"]


def _video(prompt_id, seed, seconds):
    return {**_row(prompt_id, seed, _ago(minutes=5 + seed)), "workflow_name": "wan22_t2v",
            "video_seconds": seconds,
            "output_files": json.dumps([{"filename": f"{prompt_id}.mp4", "subfolder": ""}])}


def test_a_collection_oldest_first_lists_its_items_the_other_way_round(qtbot, db):
    rows = [_row("g1", 1, _ago(minutes=5)), _row("g2", 2, _ago(minutes=6))]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(sort=sort_order.OLDEST))

    pane.show_custom_collection(gallery.CustomCollection(key="c1", label="mine", children=[], rows=rows))

    assert _shown_in_order(scroll) == ["g2", "g1"]


def test_the_trash_oldest_first_lists_its_items_the_other_way_round(qtbot, db):
    rows = [_row("g1", 1, _ago(minutes=5)), _row("g2", 2, _ago(minutes=6))]
    pane, scroll = _pane(qtbot, db, host=_pane_host(sort=sort_order.OLDEST))

    _trash_of(pane, rows)

    assert [name for name in _shown_in_order(scroll) if name in ("g1", "g2")] == ["g2", "g1"]


def test_a_new_sort_redraws_the_listing_on_screen_in_its_order(qtbot, db):
    sort_by = _SortedBy(sort_order.LATEST)
    rows = [_row("g1", 1, _ago(minutes=5)), _row("g2", 2, _ago(minutes=6))]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(sort=sort_by))
    pane.show_custom_collection(gallery.CustomCollection(key="c1", label="mine", children=[], rows=rows))

    sort_by.sort = sort_order.OLDEST
    pane.redraw_in_the_new_order()

    assert _shown_in_order(scroll) == ["g2", "g1"]


def test_a_new_sort_draws_only_the_top_of_the_new_order(qtbot, db):
    sort_by = _SortedBy(sort_order.LATEST)
    rows = [_row(f"g{n}", n, _ago(minutes=n)) for n in range(200)]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(sort=sort_by))
    scroll.setWidgetResizable(True)
    scroll.resize(900, 400)
    pane.show_custom_collection(gallery.CustomCollection(key="c1", label="mine", children=[], rows=rows))
    pane._pages.draw(150 - pane._pages.drawn)

    sort_by.sort = sort_order.OLDEST
    pane.redraw_in_the_new_order()

    assert pane._pages.drawn <= _filling(scroll) + gallery_pane._TILES_A_TURN


def test_a_new_sort_keeps_the_picked_item_picked(qtbot, db):
    sort_by = _SortedBy(sort_order.LATEST)
    rows = [_row("g1", 1, _ago(minutes=5)), _row("g2", 2, _ago(minutes=6))]
    pane, _scroll = _pane(qtbot, db, rows, host=_pane_host(sort=sort_by))
    pane.show_custom_collection(gallery.CustomCollection(key="c1", label="mine", children=[], rows=rows))
    pane.apply_selection("g2", _NO_MOD)

    sort_by.sort = sort_order.OLDEST
    pane.redraw_in_the_new_order()

    assert pane.selected_ids == {"g2"}


def test_search_results_have_no_listing_to_sort(qtbot, db):
    sort_by = _SortedBy(sort_order.LATEST)
    rows = [_row("g1", 1)]
    pane, _scroll = _pane(qtbot, db, rows, host=_pane_host(sort=sort_by))
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    assert sort_by.listed == ["g1"]

    pane.show_search_results([search.SearchTile(row=rows[0], group=gallery.SettingsGroup(
        key="k1", label="scene one", rows=rows))], search.SearchTerms(
        sort_mode=search.SORT_RECENT, query="scene", outcome=None, collapsed=set()))

    assert sort_by.listed is None


def test_a_folder_of_folders_lists_them_oldest_first_by_the_newest_item_in_each(qtbot, db):
    older = gallery.SettingsGroup(key="k1", label="older", rows=[_row("g1", 1, _ago(hours=5))])
    newer = gallery.SettingsGroup(key="k2", label="newer", rows=[_row("g2", 2, _ago(hours=1))])
    pane, _scroll = _pane(qtbot, db, [*older.rows, *newer.rows],
                          host=_pane_host(sort=sort_order.OLDEST))

    _show_folders(pane, [newer, older])

    assert pane._listed_folders == ["k1", "k2"]


def test_latest_redraws_its_tiles_when_the_line_changes_order(qtbot, db):
    jobs = _StubJobQueue(order=["j1", "j2"])
    pane, _scroll = _pane(qtbot, db, [_waiting("j1", 1), _waiting("j2", 2)], jobs=jobs, host=_pane_host(selected=ALL_ITEMS_KEY))
    _open_all_items(pane, [])
    jobs.queue_order = ["j2", "j1"]

    pane.refresh_inflight()

    assert list(pane._inflight_tiles) == ["j1", "j2"], (
        "a drag in the Job Queue, or a job ComfyUI turns out to be making, moves jobs without adding "
        "or taking any away")


def test_drawing_latest_lists_the_jobs_in_flight_now_without_copying_the_library(
        qtbot, db, monkeypatch):
    listed_then = [_waiting("ended since", 1), _row("g1", 2)]
    pane, _scroll = _pane(qtbot, db, [_row("ended since", 1), _row("g1", 2), _waiting("j2", 3)],
                          host=_pane_host(selected=ALL_ITEMS_KEY))
    monkeypatch.setattr(pane._db, "list_generations", lambda: pytest.fail(
        "a copy of every item was a fifth of what a new Sort by order took to draw"))

    _open_all_items(pane, listed_then)

    assert list(pane._inflight_tiles) == ["j2"]


def test_a_pane_with_no_live_tiles_off_latest_asks_the_database_nothing(qtbot, db):
    pane, _scroll = _pane(qtbot, db, [_waiting("j1", 1)])
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=[_row("g1", 1)]))
    asked = []
    pane._db.list_generations = lambda: asked.append("rows") or []
    pane._db.list_requests = lambda: asked.append("requests") or []

    pane.refresh_inflight()

    assert asked == [], "a pane holding no live tiles has nothing to bring up to date"


def _a_folder_with_jobs_waiting(qtbot, db):
    rows = [_waiting("j1", 2), _waiting("j2", 3), _row("g1", 1)]
    pane, _scroll = _pane(qtbot, db, rows)
    pane.set_model(LibrarySnapshot(rows), requests=[])
    return pane, gallery.SettingsGroup(key="k1", label="scene one", rows=rows)


def test_drawing_a_settings_folder_with_jobs_waiting_copies_no_row_of_the_library(qtbot, db):
    pane, folder = _a_folder_with_jobs_waiting(qtbot, db)
    asked = []
    pane._db.list_generations = lambda: asked.append("rows") or []
    pane._db.list_requests = lambda: asked.append("requests") or []

    pane.show_thumbnails(folder)

    assert asked == [], (
        "the folder is drawn twice for each Generate press and at every rebuild, and the "
        "library's rows and requests are already in memory")
    assert sorted(pane._inflight_tiles) == ["j1", "j2"]


def test_a_waiting_job_asked_to_be_enhanced_says_so_when_its_folder_is_drawn_again(qtbot, db):
    pane, folder = _a_folder_with_jobs_waiting(qtbot, db)
    db.ask_when_finished("j1", ENHANCE_WHEN_FINISHED)

    pane.show_thumbnails(folder)

    assert pane._inflight_by_key["j1"].enhance_queued is True, (
        "what is asked of a job in flight is written to its row at once, before the library "
        "is read again")


def test_latest_puts_work_started_long_after_the_newest_item_in_a_now_section(qtbot, db):
    finished = [_row("g1", 1, _ago(hours=5))]
    pane, scroll = _pane(qtbot, db, [_running("j1", 2), *finished])
    _open_all_items(pane, finished)

    [heading] = gallery.section_headings(finished)
    assert _shown_in_order(scroll) == ["Now", "InFlightTile", heading, "g1"]


def test_a_later_page_of_latest_heads_only_the_batches_that_begin_on_it(qtbot, db):
    later = [_row(f"a{n}", n, f"2026-09-12 22:{59 - n:02d}:00") for n in range(55)]
    earlier = [_row(f"b{n}", n, f"2026-09-12 18:{59 - n:02d}:00") for n in range(5)]
    rows = later + earlier
    pane, scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)

    pane._pages.draw(50)

    first, second = [heading for heading in gallery.section_headings(rows) if heading]
    shown = _shown_in_order(scroll)
    assert shown[0] == first
    assert shown[shown.index("a50") - 1] == "a49"
    assert shown[shown.index("b0") - 1] == second


def test_a_folders_grid_heads_its_batches_with_when_they_were_made(qtbot, db):
    rows = [_row("g1", 1, "2026-09-12 23:00:00"), _row("g2", 2, "2026-09-12 19:00:00")]
    pane, scroll = _pane(qtbot, db, rows)

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    first, second = gallery.section_headings(rows)
    assert _shown_in_order(scroll) == [first, "g1", second, "g2"]


def test_a_video_tile_finds_its_start_frame_in_the_models_image_index(qtbot, db):
    image = _row("img", 1)
    video = {**_row("vid", 2), "workflow_name": "wan22_i2v",
             "params_json": json.dumps({"input_image": "img.png [output]", "noise_seed": 2}),
             "output_files": json.dumps([{"filename": "vid.mp4", "subfolder": ""}])}
    pane, _scroll = _pane(qtbot, db, [image, video])
    pane.set_model(LibrarySnapshot([image, video]))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=[video]))

    assert [b.toolTip() for b in pane._thumb_widgets["vid"]._corner_buttons] == [
        "Randomize video seed", "Randomize image seed"]


def test_a_folder_last_made_a_long_while_ago_gives_its_new_tile_a_section_of_its_own(qtbot, db):
    rows = [_row("g1", 1, _ago(hours=5))]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(lead_tiles=lambda group: LeadTiles(reroll=QLabel("new"))))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    [heading] = gallery.section_headings(rows)
    assert _shown_in_order(scroll) == ["Now", "new", heading, "g1"]


def test_a_folder_made_lately_keeps_its_new_tile_in_the_newest_section(qtbot, db):
    rows = [_row("g1", 1, _ago(minutes=5))]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(lead_tiles=lambda group: LeadTiles(reroll=QLabel("new"))))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    [heading] = gallery.section_headings(rows)
    assert _shown_in_order(scroll) == [heading, "new", "g1"]


def test_the_modify_batch_tile_stands_above_a_folders_sections_when_it_has_several(qtbot, db):
    rows = [_row("g1", 1, _ago(minutes=5)), _row("g2", 2, _ago(hours=5))]
    tiles = LeadTiles(reroll=QLabel("new"), modify_batch=QLabel("modify batch"))
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(lead_tiles=lambda group: tiles))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    first, second = gallery.section_headings(rows)
    assert _shown_in_order(scroll) == ["modify batch", first, "new", "g1", second, "g2"]


def test_a_now_section_counts_toward_putting_the_modify_batch_tile_above_the_sections(qtbot, db):
    rows = [_row("g1", 1, _ago(hours=5))]
    tiles = LeadTiles(reroll=QLabel("new"), modify_batch=QLabel("modify batch"))
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(lead_tiles=lambda group: tiles))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    [heading] = gallery.section_headings(rows)
    assert _shown_in_order(scroll) == ["modify batch", "Now", "new", heading, "g1"]


def test_the_modify_batch_tile_stays_with_a_folders_only_section(qtbot, db):
    rows = [_row("g1", 1, _ago(minutes=5))]
    tiles = LeadTiles(reroll=QLabel("new"), modify_batch=QLabel("modify batch"))
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(lead_tiles=lambda group: tiles))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    [heading] = gallery.section_headings(rows)
    assert _shown_in_order(scroll) == [heading, "new", "modify batch", "g1"]


def test_the_run_in_front_stands_after_the_modify_batch_tile_where_its_image_will_land(qtbot, db):
    finished = _row("g1", 1, _ago(minutes=5))
    rows = [_running("r1", 2), finished]
    tiles = LeadTiles(reroll=QLabel("new"), modify_batch=QLabel("modify batch"))
    pane, scroll = _pane(qtbot, db, rows, jobs=_StubJobQueue(order=["r1"], leading="r1"),
                         host=_pane_host(lead_tiles=lambda group: tiles))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    [heading] = gallery.section_headings([finished])
    assert _shown_in_order(scroll) == [heading, "new", "modify batch", "InFlightTile", "g1"]


def test_the_run_in_front_stays_beside_the_new_tile_when_the_modify_batch_tile_stands_above(
        qtbot, db):
    finished = [_row("g1", 1, _ago(minutes=5)), _row("g2", 2, _ago(hours=5))]
    rows = [_running("r1", 3), *finished]
    tiles = LeadTiles(reroll=QLabel("new"), modify_batch=QLabel("modify batch"))
    pane, scroll = _pane(qtbot, db, rows, jobs=_StubJobQueue(order=["r1"], leading="r1"),
                         host=_pane_host(lead_tiles=lambda group: tiles))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    first, second = gallery.section_headings(finished)
    assert _shown_in_order(scroll) == ["modify batch", first, "new", "InFlightTile", "g1",
                                       second, "g2"]


def test_oldest_first_puts_a_folders_new_work_after_its_newest_item_and_the_modify_batch_tile_on_top(
        qtbot, db):
    finished = [_row("g1", 1, _ago(minutes=5)), _row("g2", 2, _ago(hours=5))]
    rows = [_running("r1", 3), _waiting("r2", 4), *finished]
    tiles = LeadTiles(reroll=QLabel("new"), modify_batch=QLabel("modify batch"))
    pane, scroll = _pane(qtbot, db, rows,
                         jobs=_StubJobQueue(order=["r1", "r2"], leading="r1"),
                         host=_pane_host(lead_tiles=lambda group: tiles, sort=sort_order.OLDEST))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    newer, older = gallery.section_headings(finished)
    assert _shown_in_order(scroll) == ["modify batch", older, "g2", newer, "g1",
                                       "InFlightTile", "InFlightTile", "new"]


def test_a_folder_draws_its_runs_back_of_the_line_first_and_the_one_in_front_last(qtbot, db):
    finished = _row("g1", 1, _ago(minutes=5))
    rows = [_running("r1", 2), _waiting("r2", 3), _waiting("r3", 4), finished]
    tiles = LeadTiles(reroll=QLabel("new"))
    pane, scroll = _pane(qtbot, db, rows, jobs=_StubJobQueue(order=["r1", "r2", "r3"], leading="r1"), host=_pane_host(lead_tiles=lambda group: tiles))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))

    [heading] = gallery.section_headings([finished])
    assert _shown_in_order(scroll) == [heading, "new", "InFlightTile", "InFlightTile",
                                       "InFlightTile", "g1"]
    assert list(pane._inflight_tiles) == ["r3", "r2", "r1"]


def test_a_folder_holding_runs_is_not_redrawn_as_latest_when_the_line_changes(qtbot, db):
    finished = _row("g1", 1, _ago(minutes=5))
    rows = [_running("r1", 2), _waiting("r2", 3), _waiting("r3", 4), finished]
    tiles = LeadTiles(reroll=QLabel("new"))
    jobs = _StubJobQueue(order=["r1", "r2", "r3"], leading="r1")
    pane, scroll = _pane(qtbot, db, rows, jobs=jobs, host=_pane_host(lead_tiles=lambda group: tiles))
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    drawn = _shown_in_order(scroll)
    jobs.queue_order = ["r1", "r3", "r2"]

    pane.refresh_inflight()

    assert _shown_in_order(scroll) == drawn, (
        "a folder is rebuilt by the database fingerprint, so it is never redrawn here as Latest")


def test_work_running_in_a_folder_made_a_long_while_ago_goes_in_the_now_section(qtbot, db):
    running = _running("r1", 2, _ago(minutes=1))
    finished = _row("g1", 1, _ago(hours=5))
    pane, scroll = _pane(qtbot, db, [running, finished])

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one",
                                               rows=[running, finished]))

    [heading] = gallery.section_headings([finished])
    assert _shown_in_order(scroll) == ["Now", "InFlightTile", heading, "g1"]


def test_the_experiments_collection_heads_each_batch_it_collected(qtbot, db):
    rows = [dict(_row("e1", 1, "2026-09-12 23:00:00"), source="experiment"),
            dict(_row("e2", 2, "2026-09-12 19:00:00"), source="experiment")]
    pane, scroll = _pane(qtbot, db, rows)
    pane.set_model(LibrarySnapshot(rows))

    pane.show_collection(EXPERIMENTS_KEY)

    first, second = gallery.section_headings(rows)
    assert _shown_in_order(scroll) == [first, "e1", second, "e2"]


def test_rows_for_collection_answers_by_name_not_by_what_is_on_screen(qtbot, db):
    latest = [_row("g1", 1)]
    held = [_row("d1", 9)]
    pane, _scroll = _pane(qtbot, db, latest)
    pane.set_model(LibrarySnapshot(latest, held))
    pane.show_collection(ALL_ITEMS_KEY)

    assert [r["prompt_id"] for r in pane.rows_for_collection(TRASH_KEY)] == ["d1"], (
        "a slideshow hosted by Fun Time outlives the selection that opened it, and a spoken "
        "collection is asked for by name too, while the Gallery pane shows something else")


@pytest.mark.parametrize(("folder", "kind"), [
    (gallery.ALL_KEY, "generations"), ("image", "images"), ("video/wan22_i2v", "videos")])
def test_an_empty_latest_names_the_kind_its_folder_holds(qtbot, db, folder, kind):
    pane, scroll = _pane(qtbot, db)
    pane.set_model(LibrarySnapshot([]))

    pane.show_collection(FolderCollection(ALL_ITEMS_KEY, folder).key, LANDSCAPE)

    assert scroll.widget().text().startswith(f"No {kind} yet.")


def test_the_empty_trash_hint_says_what_a_day_there_leaves(qtbot, db):
    pane, _scroll = _pane(qtbot, db)
    pane.set_model(LibrarySnapshot([]))

    assert "After a day, only their thumbnails are kept" in pane._trash_empty_hint()


def _made_with(prompt_id, checkpoint, prompt="scene one", favorite=0):
    row = _row(prompt_id, 1)
    row["params_json"] = json.dumps({"positive_prompt": prompt, "seed": 1,
                                     "checkpoint": checkpoint})
    row["favorite"] = favorite
    return row


def _models(tree):
    (images,) = tree
    (workflow,) = gallery.child_groups(images)
    return {model.label: model for model in gallery.child_groups(workflow)}


def test_a_folders_latest_lists_only_what_that_folder_holds(qtbot, db):
    rows = [_made_with("a1", "alpha.safetensors"), _made_with("b1", "beta.safetensors")]
    tree = gallery.build_gallery_tree(rows)
    pane, _scroll = _pane(qtbot, db, rows)
    pane.set_model(LibrarySnapshot(rows))

    pane.show_collection(FolderCollection(ALL_ITEMS_KEY, _models(tree)["alpha"].key).key, LANDSCAPE)

    assert pane.listed_prompt_ids() == ["a1"]


def test_a_folders_trash_holds_what_was_deleted_from_that_folder(qtbot, db):
    kept = [_made_with("a1", "alpha.safetensors"), _made_with("b1", "beta.safetensors")]
    deleted = [_made_with("a2", "alpha.safetensors"), _made_with("b2", "beta.safetensors")]
    tree = gallery.build_gallery_tree(kept)
    pane, _scroll = _pane(qtbot, db, kept)
    pane.set_model(LibrarySnapshot(kept, deleted))
    trash = FolderCollection(TRASH_KEY, _models(tree)["alpha"].key).key

    pane.show_collection(trash, LANDSCAPE)

    assert pane.listed_prompt_ids() == ["a2"]
    assert [row["prompt_id"] for row in pane.rows_for_collection(geometry_key(trash, LANDSCAPE))]         == ["a2"]


def _in_flight(prompt_id, checkpoint):
    return {**_made_with(prompt_id, checkpoint), "status": "running", "output_files": None}


def test_a_folders_latest_leads_with_only_its_own_work_in_flight(qtbot, db):
    rows = [_made_with("a1", "alpha.safetensors"), _in_flight("a2", "alpha.safetensors"),
            _made_with("b1", "beta.safetensors"), _in_flight("b2", "beta.safetensors")]
    tree = gallery.build_gallery_tree(rows)
    pane, _scroll = _pane(qtbot, db, rows)
    pane.set_model(LibrarySnapshot(rows))

    pane.show_collection(FolderCollection(ALL_ITEMS_KEY, _models(tree)["alpha"].key).key, LANDSCAPE)

    assert list(pane._inflight_tiles) == ["a2"]


def test_a_folders_favorites_are_its_favorite_items_beside_the_favorite_folders_below_it(qtbot, db):
    rows = [_made_with("a1", "alpha.safetensors", favorite=1),
            _made_with("a2", "alpha.safetensors", prompt="scene two"),
            _made_with("b1", "beta.safetensors", favorite=1)]
    tree = gallery.build_gallery_tree(rows)
    alpha = _models(tree)["alpha"]
    (lora,) = gallery.child_groups(alpha)
    (scene_two,) = [leaf for leaf in gallery.child_groups(lora) if leaf.rows[0]["prompt_id"] == "a2"]
    pane, _scroll = _pane(qtbot, db, rows)
    pane.set_model(LibrarySnapshot(
        rows, folder_meta={scene_two.key: {"custom_name": None, "favorite": True}}))
    favorites = FolderCollection(FAVORITES_KEY, alpha.key).key

    pane.show_collection(favorites, LANDSCAPE)

    assert pane.listed_prompt_ids() == ["a1"]
    assert pane._listed_folders == [scene_two.key]
    assert [row["prompt_id"] for row in
            pane.rows_for_collection(geometry_key(favorites, LANDSCAPE))] == ["a1"]


def _enhanced_made_with(prompt_id, checkpoint):
    row = _made_with(prompt_id, checkpoint)
    row["original_files"] = json.dumps([{"filename": f"sdxl_t2i_{prompt_id}_base.png"}])
    return row


def test_a_folders_enhanced_lists_the_enhanced_images_under_it(qtbot, db):
    rows = [_enhanced_made_with("a1", "alpha.safetensors"),
            _made_with("a2", "alpha.safetensors", prompt="scene two"),
            _enhanced_made_with("b1", "beta.safetensors")]
    tree = gallery.build_gallery_tree(rows)
    pane, _scroll = _pane(qtbot, db, rows)
    pane.set_model(LibrarySnapshot(rows))
    enhanced = FolderCollection(ENHANCED_KEY, _models(tree)["alpha"].key).key

    pane.show_collection(enhanced, LANDSCAPE)

    assert pane.listed_prompt_ids() == ["a1"]
    assert [row["prompt_id"] for row in
            pane.rows_for_collection(geometry_key(enhanced, LANDSCAPE))] == ["a1"]


def test_a_folders_experiments_are_the_ones_made_in_that_folder(qtbot, db):
    kept = [_made_with("a1", "alpha.safetensors"), _made_with("b1", "beta.safetensors")]
    tried = [dict(_made_with("a2", "alpha.safetensors"), source="experiment"),
             dict(_made_with("b2", "beta.safetensors"), source="experiment")]
    tree = gallery.build_gallery_tree(kept + tried)
    pane, _scroll = _pane(qtbot, db, kept + tried)
    pane.set_model(LibrarySnapshot(kept + tried))

    pane.show_collection(FolderCollection(EXPERIMENTS_KEY, _models(tree)["beta"].key).key, LANDSCAPE)

    assert pane.listed_prompt_ids() == ["b2"]


def _failed(prompt_id, checkpoint, prompt):
    return {**_made_with(prompt_id, checkpoint, prompt=prompt), "status": "error",
            "output_files": None}


def _folders_of_folders(tree):
    found = [gallery.ALL_KEY]

    def walk(groups):
        for group in groups:
            if gallery.child_groups(group):
                found.append(group.key)
                walk(gallery.child_groups(group))

    walk(tree)
    return found


def test_a_redraw_of_the_latest_collection_keeps_the_tiles_it_already_drew(qtbot, db):
    rows = [_row("a", 1), _row("b", 2)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)
    drawn = dict(pane._thumb_widgets)

    _open_all_items(pane, [dict(row) for row in rows])

    assert pane._thumb_widgets == drawn
    assert all(shiboken6.isValid(tile) and tile.parent() is not None for tile in drawn.values())


def test_a_redraw_of_the_open_folder_leaves_its_tiles_where_they_stand(qtbot, db):
    rows = [_row("a", 1), _row("b", 2)]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(selected="k1"))
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    drawn, tiles = scroll.widget(), dict(pane._thumb_widgets)

    new = _row("c", 3)
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=[new, *rows]))

    assert scroll.widget() is drawn
    assert {key: pane._thumb_widgets[key] for key in tiles} == tiles
    assert _shown_in_order(scroll) == ["c", "a", "b"]


def test_a_redraw_tells_a_tile_that_changed_nothing_about_its_corners(qtbot, db, monkeypatch):
    rows = [_row("a", 1), _row("b", 2)]
    pane, _scroll = _pane(qtbot, db, rows, host=_pane_host(selected="k1"))
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    told = []
    show_for = CornerButtons.show_for
    monkeypatch.setattr(CornerButtons, "show_for", lambda corners, **shown: (
        told.append(corners.parent().prompt_id), show_for(corners, **shown)))

    pane.show_thumbnails(gallery.SettingsGroup(
        key="k1", label="scene one", rows=[{**rows[0], "favorite": 1}, rows[1]]))

    assert told == ["a"]


def test_a_folder_drawn_again_with_more_tiles_has_room_for_them_at_once(qtbot, db):
    rows = [_row(f"g{n}", n) for n in range(60)]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(selected="k1"))
    scroll.setWidgetResizable(True)
    scroll.resize(300, 700)
    scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows[:1]))
    QApplication.processEvents()

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows[:12]))

    drawn = [tile.geometry() for tile in pane._thumb_widgets.values()]
    assert len(drawn) > 4
    assert all(scroll.widget().rect().contains(place) for place in drawn), (
        "a press on a tile the pane had not grown to hold yet reached nothing")


def test_a_folder_shown_again_starts_at_its_top(qtbot, db):
    rows = [_row(f"g{n}", n) for n in range(60)]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(selected="k1"))
    scroll.setWidgetResizable(True)
    scroll.resize(700, 400)
    scroll.show()
    folder = gallery.SettingsGroup(key="k1", label="scene one", rows=rows)
    pane.show_thumbnails(folder)
    QApplication.processEvents()
    scroll.verticalScrollBar().setValue(300)

    pane.show_thumbnails(folder)

    assert scroll.verticalScrollBar().value() == 0


def test_a_kept_tile_takes_the_star_its_row_now_wears(qtbot, db):
    rows = [_row("a", 1)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)
    tile = pane._thumb_widgets["a"]

    _open_all_items(pane, [{**rows[0], "favorite": 1}])

    assert pane._thumb_widgets["a"] is tile
    assert tile._favorite is True


def test_a_tile_whose_thumbnail_changed_is_drawn_afresh(qtbot, db):
    rows = [_row("a", 1)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)
    tile = pane._thumb_widgets["a"]

    _open_all_items(pane, [{**rows[0], "thumbnail_path": "elsewhere.jpg"}])

    assert pane._thumb_widgets["a"] is not tile


def test_a_tile_drawn_for_a_folder_is_not_taken_for_a_collection(qtbot, db):
    rows = [_made_with("a1", "alpha.safetensors")]
    tree = gallery.build_gallery_tree(rows)
    (lora,) = gallery.child_groups(_models(tree)["alpha"])
    (leaf,) = gallery.child_groups(lora)
    pane, _scroll = _pane(qtbot, db, rows)
    pane.set_model(LibrarySnapshot(rows))
    pane.show_thumbnails(leaf)
    in_folder = pane._thumb_widgets["a1"]

    pane.show_collection(ALL_ITEMS_KEY, LANDSCAPE)

    assert pane._thumb_widgets["a1"] is not in_folder, (
        "a folder's tile and a collection's answer a double-click differently, so one is never "
        "wired for the other")


def test_each_folders_collection_counts_what_that_collection_lists(qtbot, db):
    rows = [_made_with("a1", "alpha.safetensors", favorite=1),
            dict(_made_with("a2", "alpha.safetensors", prompt="scene two"), source="experiment"),
            _made_with("b1", "beta.safetensors"),
            _made_with("b2", "beta.safetensors", prompt="scene two"),
            _failed("b3", "beta.safetensors", "scene two")]
    (lora,) = gallery.child_groups(_models(gallery.build_gallery_tree(rows))["beta"])
    favorite_leaf = next(leaf.key for leaf in gallery.child_groups(lora)
                        if leaf.rows[0]["prompt_id"] == "b2")
    deleted = [_made_with("a4", "alpha.safetensors"), _made_with("b4", "beta.safetensors")]
    pane, _scroll = _pane(qtbot, db, rows)
    library = LibrarySnapshot(rows, deleted,
                              folder_meta={favorite_leaf: {"custom_name": None, "favorite": True}})
    pane.set_model(library)
    tree = library.tree(LANDSCAPE)

    counts = pane.collection_counts(LANDSCAPE)

    assert counts[FolderCollection(TRASH_KEY, _models(tree)["alpha"].key).key] == 1
    for folder in _folders_of_folders(tree):
        for collection in (FAVORITES_KEY, EXPERIMENTS_KEY, TRASH_KEY):
            key = FolderCollection(collection, folder).key
            listing = pane.rows_for_collection(geometry_key(key, LANDSCAPE))
            assert counts.get(key, 0) == len(listing), key


def test_a_collection_square_wears_the_mark_its_row_wears(qtbot, db):
    rows = [_made_with("a1", "alpha.safetensors")]
    pane, scroll = _pane(qtbot, db, rows)
    pane.set_model(LibrarySnapshot(rows))

    _show_folders(pane, [], [geometry_key(TRASH_KEY, LANDSCAPE)])

    (tile,) = scroll.widget().findChildren(FolderTile)
    assert [label for label in tile.findChildren(QLabel)
            if label.toolTip() == "Trash" and not label.pixmap().isNull()]


def test_a_folders_items_come_first_then_one_folders_section_of_its_collections_and_folders(
        qtbot, db):
    rows = [_made_with("a1", "alpha.safetensors")]
    tree = gallery.build_gallery_tree(rows)
    pane, scroll = _pane(qtbot, db, rows)
    pane.set_model(LibrarySnapshot(rows))

    _show_folders(pane, tree, [geometry_key(TRASH_KEY, LANDSCAPE)])

    layout = scroll.widget().layout()
    shown = [layout.itemAt(index).widget() for index in range(layout.count())]
    after_the_item = [widget.objectName()
                      for widget in shown[[w.objectName() for w in shown].index("tileGroupHeading", 1):]]
    assert after_the_item == ["tileGroupHeading", "folderTile", "folderTile"]
    assert [pane.listed_prompt_ids(), [w.text().strip() for w in shown
            if w.objectName() == "tileGroupHeading"]] == [["a1"], ["Folders"]]


def test_a_slideshow_closing_with_the_app_marks_no_folder_square_in_an_empty_pane(qtbot, db):
    pane, _scroll = _pane(qtbot, db)

    assert pane.reveal_folder("image/sdxl_t2i/abc::landscape") is False


def test_a_shut_search_section_still_holds_its_tiles_in_the_shown_order(qtbot, db):
    pane, _scroll = _pane(qtbot, db)
    tiles = [search.SearchTile(row=_row("a", 1)), search.SearchTile(row=_row("b", 2))]
    heading = search.group_by_model_lora(tiles)[0][0]

    pane.show_search_results(tiles, search.SearchTerms(
        sort_mode=search.SORT_MODEL_LORA, query="scene", outcome=None, collapsed={heading}))

    assert [row["prompt_id"] for row in pane.collection_rows()] == ["a", "b"], (
        "a shut section's tiles are still built and still counted, so unfolding it is instant")


def _asked_by_the_mouse(qtbot, pane, scroll, prompt_id):
    heard = []
    pane.thumbnail_activated.connect(lambda chosen: heard.append(("shown", chosen)))
    pane.item_jump_requested.connect(lambda chosen: heard.append(("jumped to", chosen)))
    pane.slideshow_requested.connect(lambda chosen: heard.append(("slideshow", chosen)))
    pane.menu_requested.connect(lambda chosen, _at: heard.append(("menu", chosen)))
    with qtbot.waitExposed(scroll):
        scroll.show()
    tile = pane._thumb_widgets[prompt_id]

    qtbot.mouseClick(tile, Qt.MouseButton.LeftButton)
    qtbot.mouseDClick(tile, Qt.MouseButton.LeftButton)
    tile.customContextMenuRequested.emit(QPoint(0, 0))
    return heard


def test_a_search_hit_answers_the_mouse_as_it_does_in_latest(qtbot, db):
    rows = [_row("a", 1)]
    in_latest, latest_scroll = _pane(qtbot, db, rows)
    _open_all_items(in_latest, rows)
    found, found_scroll = _pane(qtbot, db)
    found.show_search_results([search.SearchTile(row=rows[0])], search.SearchTerms(
        sort_mode=search.SORT_MODEL_LORA, query="scene", outcome=None, collapsed=set()))

    asked_in_latest = _asked_by_the_mouse(
        qtbot, in_latest, latest_scroll, "a")
    asked_of_the_hit = _asked_by_the_mouse(
        qtbot, found, found_scroll, "a")

    assert {kind for kind, _ in asked_in_latest} >= {"shown", "jumped to", "menu"}
    assert asked_of_the_hit == asked_in_latest, (
        "a result is the same thing wherever it was found, so its tile answers a click, a "
        "double-click and a right-click as it does in Latest")


def test_search_results_are_listed_in_the_order_their_sections_are_laid_out(qtbot, db):
    pane, _scroll = _pane(qtbot, db)
    scored = [search.SearchTile(row=_made_with("a", "alpha.safetensors")),
              search.SearchTile(row=_made_with("b", "beta.safetensors")),
              search.SearchTile(row=_made_with("c", "alpha.safetensors"))]

    pane.show_search_results(scored, search.SearchTerms(
        sort_mode=search.SORT_MODEL_LORA, query="scene", outcome=None, collapsed=set()))

    assert [row["prompt_id"] for row in pane.collection_rows()] == ["a", "c", "b"], (
        "the shown order, which Shift-select and the slideshow read, is the order the sections "
        "are laid out in rather than the order the search scored them")


def test_a_page_of_tiles_lists_each_folder_its_tiles_look_in_once(tmp_path, monkeypatch):
    listed = []
    scandir = os.scandir
    monkeypatch.setattr(os, "scandir", lambda folder: listed.append(folder) or scandir(folder))
    pages = gallery_pane._Pages(entries=[gallery_pane._Entry(lambda: entries_in(tmp_path))
                                         for _ in range(3)])

    pages.draw(3)

    assert len(listed) == 1


def test_refreshing_the_corners_of_many_drawn_tiles_reads_their_rows_in_one_query(qtbot, db, monkeypatch):
    rows = [_row(f"g{n}", n) for n in range(4)]
    pane, _scroll = _pane(qtbot, db, rows)
    _open_all_items(pane, rows)
    asked_one_by_one = []
    monkeypatch.setattr(db, "get_generation", asked_one_by_one.append)

    pane.refresh_corners()

    assert asked_one_by_one == []


def test_a_folder_s_preview_lists_its_thumbnails_folder_rather_than_asking_after_each(
        tmp_path, monkeypatch):
    rows = [{"thumbnail_path": str(tmp_path / f"gone {n}.png")} for n in range(6)]

    asked = []

    def asking_through(real):
        def asking(path, *args, **kwargs):
            if tmp_path in path.parents:
                asked.append(path.name)
            return real(path, *args, **kwargs)
        return asking

    monkeypatch.setattr(Path, "exists", asking_through(Path.exists))
    monkeypatch.setattr(Path, "is_file", asking_through(Path.is_file))

    assert gallery_pane._thumbnails_of(rows) == []
    assert asked == []


def _a_big_folder_scrolled_to_rest(qtbot, db, count=300):
    rows = [_row(f"g{n}", n) for n in range(count)]
    pane, scroll = _pane(qtbot, db, rows)
    scroll.setWidgetResizable(True)
    scroll.resize(1100, 1000)
    scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    QApplication.processEvents()
    return pane, scroll


def test_scroll_steps_that_draw_no_page_measure_nothing_and_tell_only_the_tiles_that_cross(
        qtbot, db, monkeypatch):
    pane, scroll = _a_big_folder_scrolled_to_rest(qtbot, db)
    bar = scroll.verticalScrollBar()
    drawn = len(pane._thumb_widgets)
    told = []
    monkeypatch.setattr(ItemTile, "set_in_sight",
                        lambda tile, in_sight: told.append((tile.prompt_id, in_sight)))
    flows = scroll.widget().findChildren(FlowLayout)
    assert flows, "no flow layout found to count the measuring of"
    measured_before = [flow.times_measured for flow in flows]

    tiles = list(pane._thumb_widgets.values())
    crossing = []
    for _step in range(3):
        before = _in_sight_at(tiles, bar.value(), scroll)
        bar.setValue(bar.value() + 1)
        after = _in_sight_at(tiles, bar.value(), scroll)
        crossing += [(tile.prompt_id, after[tile]) for tile in tiles if after[tile] != before[tile]]

    assert len(pane._thumb_widgets) == drawn, "the steps were meant to draw nothing"
    assert ([flow.times_measured for flow in flows], told) == (measured_before, crossing), (
        "every tile drawn was measured and told again on each step, where only the ones "
        "that came into sight or went out of it needed telling")


def _in_sight_at(tiles, top, scroll):
    foot = top + scroll.viewport().height()
    return {tile: tile.y() < foot and tile.y() + tile.height() > top for tile in tiles}


def _grid_places(count, width, tile, spacing):
    across = max(1, (width + spacing) // (tile.width() + spacing))
    return [((n % across) * (tile.width() + spacing), (n // across) * (tile.height() + spacing))
            for n in range(count)]


@pytest.mark.parametrize("count", [7, 60, 130])
@pytest.mark.parametrize("width", [700, 1100, 1900])
def test_every_tile_of_a_folder_sits_on_the_grid_at_every_width(qtbot, db, count, width):
    rows = [_row(f"g{n}", n) for n in range(count)]
    pane, scroll = _pane(qtbot, db, rows)
    scroll.setWidgetResizable(True)
    scroll.resize(width, 900)
    scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    bar = scroll.verticalScrollBar()
    while len(pane._thumb_widgets) < count:
        bar.setValue(bar.maximum())
        QApplication.processEvents()
    QApplication.processEvents()

    tiles = [pane._thumb_widgets[row["prompt_id"]] for row in rows]
    drawn = scroll.widget()
    places = _grid_places(count, drawn.width(), tiles[0].size(), TILE_SPACING)
    assert [(tile.x(), tile.y()) for tile in tiles] == places
    assert drawn.height() == max(scroll.viewport().height(),
                                 places[-1][1] + tiles[-1].height())


def test_a_video_just_below_the_view_holds_still_until_it_scrolls_into_it(qtbot, db, tmp_path):
    video = looping_video(tmp_path)
    rows = [_row(f"g{n}", n) for n in range(200)]
    pane, scroll = _pane(qtbot, db, rows, host=_pane_host(animated_preview=lambda row: video))
    scroll.setWidgetResizable(True)
    scroll.resize(800, 600)
    scroll.show()
    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=rows))
    _drawn_ahead(scroll)
    foot = scroll.viewport().height()
    below = next(tile for tile in _drawn(scroll) if foot < tile.y() < foot + gallery_pane._REACH)
    held = below._image_label.movie().state()

    scroll.verticalScrollBar().setValue(below.y())

    assert (held, below._image_label.movie().state()) == (
        QMovie.MovieState.Paused, QMovie.MovieState.Running), (
        "only what is on screen plays: each loop playing out of sight costs the window "
        "a decode for every frame")


def test_a_flick_s_tile_offers_to_randomize_the_flick_s_seed(qtbot, db):
    flick = {**_row("loop", 2), "workflow_name": "wan22_flf2v_loop",
             "params_json": json.dumps({"input_image": "picked.png", "noise_seed": 2}),
             "output_files": json.dumps([{"filename": "loop.mp4", "subfolder": ""}])}
    pane, _scroll = _pane(qtbot, db, [flick])
    pane.set_model(LibrarySnapshot([flick]))

    pane.show_thumbnails(gallery.SettingsGroup(key="k1", label="scene one", rows=[flick]))

    assert [b.toolTip() for b in pane._thumb_widgets["loop"]._corner_buttons] == [
        "Randomize flick seed"]
