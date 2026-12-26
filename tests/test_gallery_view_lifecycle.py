from __future__ import annotations

import gc
import json
import os
import weakref
from unittest.mock import MagicMock, call

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QWidget

from origenerator import item_names, library_views, one_look, search
from origenerator.comfyui_api import ForeignQueue
from origenerator.comfyui_client import ComfyUIClient
from origenerator.gui.gallery_view import GalleryView
from origenerator.gui.inflight_items import InFlightItems
from tests.gallery_view_support import (
    _REROLL_HISTORY,
    FakeActions,
    _image,
    _new_tile,
    _reroll_client,
    _seeded_db,
    _select_first_leaf,
    _selected_folder,
)
from tests.gestures import press_key
from tests.places_support import places_in
from tests.real_db import database_of, put_rows


def _gallery(qtbot, db=None):
    view = GalleryView(db or database_of([_image("i1", "scene one", 50, 1)]))
    qtbot.addWidget(view)
    return view


def _press_escape_elsewhere(qtbot):
    elsewhere = QWidget()
    qtbot.addWidget(elsewhere)
    elsewhere.show()
    press_key(elsewhere, Qt.Key.Key_Escape)


def test_a_deleted_gallery_is_let_go_of_whole():
    view = GalleryView(database_of([_image("i1", "scene one", 50, 1)]))
    gone = weakref.ref(view)
    view.close()
    view.deleteLater()
    del view

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()

    assert gone() is None


def test_closing_a_gallery_that_was_never_shown_stops_its_poll(qtbot):
    view = _gallery(qtbot)
    assert view._poll_timer.isActive()

    view.close()

    assert not view._poll_timer.isActive()


def test_a_closed_gallery_stops_answering_the_rooms_keys(qtbot, monkeypatch):
    view = _gallery(qtbot)
    reached = []
    monkeypatch.setattr(view.keys, "handle_escape", lambda _modifiers: bool(reached.append(True)))
    _press_escape_elsewhere(qtbot)
    assert reached

    view.close()
    reached.clear()
    _press_escape_elsewhere(qtbot)

    assert reached == []


def test_a_gallery_shown_after_a_close_takes_the_keys_back(qtbot, monkeypatch):
    view = _gallery(qtbot)
    view.close()

    view.show()
    reached = []
    monkeypatch.setattr(view.keys, "handle_escape", lambda _modifiers: bool(reached.append(True)))
    _press_escape_elsewhere(qtbot)

    assert reached, (
        "the key filter dropped as the gallery closes has to go back on as it is shown, or a "
        "reopened gallery is one Delete and one Esc short of working")


def test_being_shown_again_over_an_unmoved_library_draws_nothing_afresh(qtbot, monkeypatch):
    """Windows answers a minimize with a hide and then a show."""
    view = _gallery(qtbot)
    view.refresh()
    drawn = []
    monkeypatch.setattr(view, "_rebuild", lambda rows, meta, **_: drawn.append(rows))

    view.show()

    assert drawn == [], (
        "drawing four thousand generations afresh is seconds of the one thread that also "
        "answers the session's commands")


def test_being_shown_again_over_a_library_nobody_wrote_to_reads_none_of_its_items(
        qtbot, monkeypatch):
    db = database_of([_image("i1", "scene one", 50, 1)])
    view = _gallery(qtbot, db)
    view.refresh()
    view._poll()
    listed = []
    monkeypatch.setattr(db, "list_generations", lambda: listed.append(1) or [])

    view.show()

    assert listed == [], "reading and comparing every item held the window a second in Fun Time"


def test_being_shown_again_draws_what_landed_while_it_was_away(qtbot, monkeypatch):
    db = database_of([_image("i1", "scene one", 50, 1)])
    view = _gallery(qtbot, db)
    view.refresh()
    drawn = []
    monkeypatch.setattr(view, "_rebuild", lambda rows, meta, **_: drawn.append(rows))
    put_rows(db, [_image("i2", "scene two", 50, 2)])

    view.show()

    assert drawn


def _reads_held_back(view):
    held = []
    view.off_thread = lambda work, done: held.append(done)
    return held


def test_a_tick_while_the_last_ones_reads_are_out_asks_for_nothing_more(qtbot):
    view = _gallery(qtbot)
    held = _reads_held_back(view)

    view._poll()
    view._poll()

    assert len(held) == 1


def test_a_tick_whose_answers_raise_leaves_the_next_tick_free_to_read(qtbot):
    view = _gallery(qtbot)
    held = _reads_held_back(view)
    view._poll()

    def raises():
        raise RuntimeError("made-up failure")

    view.enhance.put_what_is_locked_first = raises
    with pytest.raises(RuntimeError):
        held[0](None)
    view._poll()

    assert len(held) == 2


def test_the_ticks_reads_are_handed_what_the_jobs_were_at_the_tick(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._start_reroll(key)
    (job,) = view._jobs.all_jobs
    reads = []
    view.off_thread = lambda work, done: reads.append(work)
    view._poll()

    view._cancel_job(job.prompt_id)
    assert job.state == "canceled"
    client.fetch_history.reset_mock()
    reads[0]()

    assert client.fetch_history.call_args_list == [call(job.prompt_id)], (
        "the tick's reads run off the window's thread, so they are handed the jobs' names and "
        "states as strings and touch nothing the window owns")


def test_a_tick_asks_comfyui_only_inside_the_read_it_hands_off(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view._start_reroll(_select_first_leaf(view))
    comfyui = MagicMock(spec=ComfyUIClient)
    comfyui.fetch_queue.return_value = set()
    comfyui.fetch_history.return_value = {}
    comfyui.foreign_backlog.return_value = None
    comfyui.executing_prompts.return_value = []
    comfyui.foreign_queue.return_value = ForeignQueue(running=[], pending=[], names=())
    view._client = view._jobs._client = comfyui
    for job in view._jobs.all_jobs:
        job._client = comfyui
    hops = []
    view.off_thread = lambda work, done: hops.append((work, done))
    asked = {"on the window's thread": [], "in the read handed off": []}

    def asked_since(where):
        asked[where] += [name for name, _args, _kwargs in comfyui.mock_calls]
        comfyui.reset_mock()

    view._poll()
    while hops:
        work, done = hops.pop(0)
        asked_since("on the window's thread")
        facts = work()
        asked_since("in the read handed off")
        done(facts)
    asked_since("on the window's thread")

    assert asked == {"on the window's thread": [], "in the read handed off": [
        "fetch_queue", "fetch_history", "foreign_backlog", "executing_prompts", "foreign_queue"]}, (
        "every read a poll tick makes of ComfyUI is in the one read it hands off the window's "
        "thread, so none of them blocks the window")


def test_a_listing_that_could_not_be_read_draws_nothing_and_leaves_the_next_tick_free(qtbot):
    view = _gallery(qtbot)
    view.refresh()
    drawn = view.library.drawn_version
    view.off_thread = lambda work, done: done(None)

    view._poll()

    assert view.library.drawn_version == drawn
    assert view._poll_inflight is False


def test_a_rebuild_works_out_the_buttons_once(qtbot, monkeypatch):
    db = database_of([_image("i1", "scene one", 50, 1)])
    view = _gallery(qtbot, db)
    view.refresh()
    _select_first_leaf(view)
    put_rows(db, [_image("i2", "scene two", 50, 2)])
    worked_out = []
    states = view.button_states
    monkeypatch.setattr(view, "button_states", lambda: worked_out.append(1) or states())

    view.refresh()

    assert len(worked_out) == 1, (
        "each working out of the buttons walks every item the open folder plays, so a rebuild "
        "that did it once per signal held the window for a fifth of a second")


def test_a_change_the_poll_finds_is_worked_out_in_the_read_it_hands_off(qtbot, monkeypatch):
    db = database_of([_image("i1", "scene one", 50, 1)])
    view = _gallery(qtbot, db)
    view.refresh()
    put_rows(db, [_image("i2", "scene two", 50, 2)])
    where = ["on the window's thread"]
    built_in = []
    building = library_views.gallery.build_gallery_tree
    monkeypatch.setattr(library_views.gallery, "build_gallery_tree",
                        lambda *a, **kw: built_in.append(where[0]) or building(*a, **kw))
    named_in = []
    working_out = item_names.ItemNames.work_out
    monkeypatch.setattr(item_names.ItemNames, "work_out",
                        lambda *a, **kw: named_in.append(where[0]) or working_out(*a, **kw))
    enhanced_in = []
    enhanced = library_views.gallery.enhanced_generations
    monkeypatch.setattr(library_views.gallery, "enhanced_generations",
                        lambda *a, **kw: enhanced_in.append(where[0]) or enhanced(*a, **kw))
    indexed_in = []
    indexing = search._build_entry
    monkeypatch.setattr(search, "_build_entry",
                        lambda row: indexed_in.append(where[0]) or indexing(row))
    hops = []
    view.off_thread = lambda work, done: hops.append((work, done))

    view._poll()
    while hops:
        work, done = hops.pop(0)
        where[0] = "in the read handed off"
        answer = work()
        where[0] = "on the window's thread"
        done(answer)

    assert "i2" in view.library.live_ids
    assert view.search.index.search("two").results
    assert set(built_in) == set(named_in) == set(enhanced_in) == set(indexed_in) == {
        "in the read handed off"}, (
        "the folders, the item names, the counts of the collections and what a search finds "
        "of a library that changed are worked out off the window's thread, which only draws "
        "them")


def test_a_change_the_poll_finds_is_drawn_from_folders_listed_in_the_read_it_hands_off(
        qtbot, tmp_path, monkeypatch):
    places = places_in(tmp_path)
    made = [_image(name, "scene one", 50, seed) for seed, name in enumerate(("i1", "i2"))]
    for row in made:
        (tmp_path / json.loads(row["output_files"])[0]["filename"]).write_bytes(b"x")
    db = database_of(made[:1])
    view = GalleryView(db, actions=FakeActions(places=places, thumb_dir=tmp_path / "thumbs"))
    qtbot.addWidget(view)
    view.refresh()
    put_rows(db, made[1:])
    view.refresh()
    put_rows(db, [_image("i3", "scene one", 50, 3)])
    where = ["on the window's thread"]
    listed_in = []
    scandir = os.scandir
    monkeypatch.setattr(one_look.os, "scandir",
                        lambda folder: listed_in.append(where[0]) or scandir(folder))
    hops = []
    view.off_thread = lambda work, done: hops.append((work, done))

    view._poll()
    while hops:
        work, done = hops.pop(0)
        where[0] = "in the read handed off"
        answer = work()
        where[0] = "on the window's thread"
        done(answer)

    assert "i3" in view.library.live_ids
    assert set(listed_in) == {"in the read handed off"}, (
        "a folder of thousands of files took the window's thread a tenth of a second to list, "
        "at every job that ended")


def test_a_change_the_poll_finds_has_the_jobs_listed_once(qtbot, monkeypatch):
    db = database_of([_image("i1", "scene one", 50, 1)])
    view = _gallery(qtbot, db)
    view.refresh()
    put_rows(db, [_image("i2", "scene two", 50, 2)])
    listed = []
    listing = InFlightItems.build
    monkeypatch.setattr(InFlightItems, "build",
                        lambda *a: listed.append(1) or listing(*a))

    view._poll()

    assert "i2" in view.library.live_ids
    assert len(listed) == 1


def test_a_refresh_handed_off_the_windows_thread_draws_the_library_and_then_says_so(
        qtbot, monkeypatch):
    view = _gallery(qtbot, database_of([_image("i1", "scene one", 50, 1)]))
    where = ["on the window's thread"]
    built_in = []
    building = library_views.gallery.build_gallery_tree
    monkeypatch.setattr(library_views.gallery, "build_gallery_tree",
                        lambda *a, **kw: built_in.append(where[0]) or building(*a, **kw))
    hops = []
    view.off_thread = lambda work, done: hops.append((work, done))
    said = []

    view.refresh_off_the_window_thread(lambda: said.append(_selected_folder(view)))
    assert said == []
    work, done = hops.pop()
    where[0] = "in the read handed off"
    answer = work()
    where[0] = "on the window's thread"
    done(answer)

    assert said == [_selected_folder(view)]
    assert "i1" in view.library.live_ids
    assert set(built_in) == {"in the read handed off"}


def test_a_job_that_finishes_has_the_library_worked_out_in_a_read_handed_off(
        qtbot, tmp_path, monkeypatch):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    _new_tile(view).add_requested.emit()
    prompt_id = view._live_jobs[key].prompt_id
    where = ["on the window's thread"]
    built_in = []
    building = library_views.gallery.build_gallery_tree
    monkeypatch.setattr(library_views.gallery, "build_gallery_tree",
                        lambda *a, **kw: built_in.append(where[0]) or building(*a, **kw))
    hops = []
    view.off_thread = lambda work, done: hops.append((work, done))

    client.job_completed.emit(prompt_id, _REROLL_HISTORY)
    while hops:
        work, done = hops.pop(0)
        where[0] = "in the read handed off"
        answer = work()
        where[0] = "on the window's thread"
        done(answer)

    assert prompt_id in view.library.live_ids
    assert set(built_in) == {"in the read handed off"}, (
        "the library a finished job changed is worked out off the window's thread, which "
        "only draws it")


def _two_images_shown(qtbot, tmp_path) -> GalleryView:
    places = places_in(tmp_path)
    made = [_image(name, "scene one", 50, seed) for seed, name in enumerate(("i1", "i2"))]
    for row in made:
        (tmp_path / json.loads(row["output_files"])[0]["filename"]).write_bytes(b"x")
    view = GalleryView(database_of(made),
                       actions=FakeActions(places=places, thumb_dir=tmp_path / "thumbs"))
    qtbot.addWidget(view)
    view.refresh()
    return view


def _where_folders_are_listed_after_a_poll(view, monkeypatch) -> list[str]:
    where = ["on the window's thread"]
    listed_in = []
    scandir = os.scandir
    monkeypatch.setattr(one_look.os, "scandir",
                        lambda folder: listed_in.append(where[0]) or scandir(folder))
    hops = []
    view.off_thread = lambda work, done: hops.append((work, done))
    view._poll()
    while hops:
        work, done = hops.pop(0)
        where[0] = "in the read handed off"
        answer = work()
        where[0] = "on the window's thread"
        done(answer)
    return listed_in


def test_a_click_on_a_tile_lists_no_folder_on_the_windows_thread_that_the_poll_looked_in(
        qtbot, tmp_path, monkeypatch):
    view = _two_images_shown(qtbot, tmp_path)
    view._on_thumbnail_clicked("i1")
    listed_in = _where_folders_are_listed_after_a_poll(view, monkeypatch)

    view._on_thumbnail_clicked("i2")

    assert "on the window's thread" not in listed_in, (
        "his output folders, thousands of files on the cloud drive, were listed again at "
        "every click, three and a half seconds in two clicks on 2026-12-03")


def test_the_gallery_goes_to_the_item_a_slideshow_locked_behind_the_lock(qtbot, tmp_path, monkeypatch):
    view = _two_images_shown(qtbot, tmp_path)
    view.show_generation("i1")
    behind = []
    monkeypatch.setattr(view, "_after_painting", behind.append)

    view.follow_a_lock("i2")
    tab = view.generate_pane.current_generate_tab()
    answered_with = tab.shown_item()
    while behind:
        behind.pop(0)()

    assert (answered_with, tab.shown_item()) == ("i1", "i2"), (
        "going to the item took up to half a second, and the lock's own star waited for it")


def test_going_to_the_item_a_slideshow_locked_lists_no_folder_on_the_windows_thread_that_the_poll_looked_in(
        qtbot, tmp_path, monkeypatch):
    view = _two_images_shown(qtbot, tmp_path)
    view.show_generation("i1")
    listed_in = _where_folders_are_listed_after_a_poll(view, monkeypatch)

    view.show_generation("i2")

    assert "on the window's thread" not in listed_in, (
        "Core opening the folder of the item a lock held listed his output folder of 20,000 "
        "files again at every lock, though the poll had just listed it")


def test_opening_a_folder_lists_no_folder_on_the_windows_thread_that_the_poll_looked_in(
        qtbot, tmp_path, monkeypatch):
    view = _two_images_shown(qtbot, tmp_path)
    folder = view._tree.currentItem()
    view._on_folder_selected(folder, None)
    listed_in = _where_folders_are_listed_after_a_poll(view, monkeypatch)

    view._on_folder_selected(folder, None)

    assert listed_in
    assert "on the window's thread" not in listed_in, (
        "each tile drawn as a folder opens looks for its video's file and its moving "
        "thumbnail, and listing those folders again held the window's thread")
