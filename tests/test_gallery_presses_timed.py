from __future__ import annotations

from types import SimpleNamespace

import pytest
from shared_ui.press_timing import PressRecord

from origenerator.gallery.collection import ALL_ITEMS_KEY
from origenerator.gallery_edits import GalleryEdits
from origenerator.gui.gallery_view import GalleryView
from origenerator.prompt_edit import ADD, REWRITTEN, PromptRevision
from origenerator.trash import Trash
from tests.gallery_view_support import (
    _ENHANCE_HISTORY,
    _SDXL,
    _enhanceable_db,
    _generate_in_current_tab,
    _reroll_client,
    _seeded_db,
    _shown_view_with_one_image,
    held_off_the_window_thread,
    land,
)
from tests.places_support import places_in


class _PressesSettledByTheTest(PressRecord):
    def a_background_turn_begins(self) -> None:
        pass


@pytest.fixture
def presses(qapp, monkeypatch):
    record = _PressesSettledByTheTest(write=lambda _line: None, after_a_minute=lambda _then: None)
    monkeypatch.setattr(qapp, "press_timing", record, raising=False)
    return record


def _the_press_is_answered_with_the_library_still_being_read(view, monkeypatch, presses, press):
    held = held_off_the_window_thread(view, monkeypatch)
    behind = []
    monkeypatch.setattr(view, "_after_painting", behind.append)
    presses.pressed("a press")
    press()
    while behind:
        behind.pop(0)()
    presses.settled()
    assert held, "the library is read behind the press"
    answered = not presses.anything_open()
    land(held)
    return answered


@pytest.mark.parametrize("prompt", ["a cat", "a totally new prompt"],
                         ids=["into a folder the TOC has", "into a new folder"])
def test_a_generate_is_answered_by_its_tile(qtbot, tmp_path, monkeypatch, presses, prompt):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()

    assert _the_press_is_answered_with_the_library_still_being_read(
        view, monkeypatch, presses,
        lambda: _generate_in_current_tab(view, positive_prompt=prompt, seed=9))


def test_a_spoken_request_is_answered_by_its_tile_in_all(qtbot, tmp_path, monkeypatch, presses):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(view.toc.item_for(ALL_ITEMS_KEY))
    row = view._db.get_generation("orig")
    params = dict(_SDXL.default_params(), seed=7, positive_prompt="a cat")
    revision = PromptRevision("a cat", "", "a cat in a hat", "", "hat", ADD, REWRITTEN)

    assert _the_press_is_answered_with_the_library_still_being_read(
        view, monkeypatch, presses, lambda: view.queue_request(
            row, _SDXL, params, SimpleNamespace(heard="", text="a hat"), revision))


def test_a_delete_is_answered_once_its_tile_is_gone_and_an_undo_once_it_is_back(
        qtbot, tmp_path, monkeypatch, presses):
    view, db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    view._tree.setCurrentItem(view.toc.leaf_by_id["i1"])
    rows = db.list_generations()

    assert _the_press_is_answered_with_the_library_still_being_read(
        view, monkeypatch, presses, lambda: view._delete_rows(rows))
    assert _the_press_is_answered_with_the_library_still_being_read(
        view, monkeypatch, presses, view._undo)


def test_a_deleted_version_is_answered_by_the_tab_without_it(qtbot, tmp_path, monkeypatch, presses):
    client = _reroll_client()
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=client, actions=GalleryEdits(
        db, places_in(tmp_path), Trash(tmp_path / "trash")))
    qtbot.addWidget(view)
    view.refresh()
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)

    assert _the_press_is_answered_with_the_library_still_being_read(
        view, monkeypatch, presses,
        lambda: view.delete_versions("g0", ["image_enhance_00001_.png"]))
