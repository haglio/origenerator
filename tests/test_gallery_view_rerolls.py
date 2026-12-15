from __future__ import annotations

import json
import threading
from collections import Counter
from types import SimpleNamespace
from unittest.mock import ANY, MagicMock

import pytest
from app_support.threading_utils import wait_until
from PIL import Image
from PySide6.QtCore import (
    QPoint,
    QRect,
    Qt,
)
from PySide6.QtWidgets import QApplication

from origenerator import (
    action_settings,
)
from origenerator.db import Database, NewGeneration
from origenerator.db_requests import NewRequest, Turn
from origenerator.gallery.collection import ALL_ITEMS_KEY
from origenerator.gallery.geometries import PORTRAIT
from origenerator.generation_state import GenerationSource
from origenerator.gui import (
    combine_controller,
)
from origenerator.gui.gallery_view import _GROUP_ROLE, GalleryView
from origenerator.gui.generate_button import GenerateButton
from origenerator.gui.inflight_tile import InFlightTile
from origenerator.gui.item_tile import ItemTile
from origenerator.gui.modify_batch_tile import ModifyBatchTile
from origenerator.gui.new_tile import NewTile
from origenerator.gui.progress_bar import ProgressBar
from origenerator.item_geometry import base_of
from origenerator.one_look import once_a_look
from origenerator.prompt_edit import ADD, REWRITTEN, PromptRevision, work_out
from origenerator.workflows import model_files
from tests.gallery_view_support import (
    _REROLL_HISTORY,
    _SDXL,
    _click_the_running_tile,
    _completed_image,
    _every_job_is_with_comfyui,
    _finish_reroll,
    _frame_shown,
    _front_panel,
    _genau_view,
    _generate_in_current_tab,
    _image,
    _image_workflow,
    _new_tile,
    _on_screen,
    _open_leaf,
    _png_bytes,
    _reroll_client,
    _row,
    _running_reroll,
    _running_tile,
    _search_for,
    _seeded_db,
    _select_first_leaf,
    _selected_folder,
    _struck_and_lit,
    _tile_kinds_in_order,
    _top_level,
    held_off_the_window_thread,
    land,
)
from tests.inbox_support import handed_to_evolver
from tests.real_db import database_of, kept_on_disk
from tests.waiting import until


def test_leaf_shows_add_tile_when_client_present(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    assert _new_tile(view) is not None


def test_main_view_reflows_to_fill_extra_width(qtbot):
    rows = [_image(f"i{n}", "a cat", 50, n) for n in range(1, 9)]
    view = GalleryView(database_of(rows))
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)

    layout = view._scroll.widget().layout()
    assert layout.heightForWidth(2000) < layout.heightForWidth(300)


def test_add_tile_leads_the_folders_images(qtbot):
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)]
    view = GalleryView(database_of(rows), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    layout = view._scroll.widget().layout()
    kinds = [type(layout.itemAt(index).widget()) for index in range(layout.count())]
    assert kinds.index(NewTile) < kinds.index(ItemTile)


def test_leaf_has_no_add_tile_without_a_client(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]))
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    assert _new_tile(view) is None


def test_no_add_tile_for_unknown_workflow(qtbot):
    rows = [_row("x1", "unknown", {"seed": 1}, "x1.png")]
    view = GalleryView(database_of(rows), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    assert _new_tile(view) is None


def test_no_add_tile_for_an_import_that_never_named_its_starting_image(qtbot):
    rows = [_row("imp", "image_enhance", {"seed": 1}, "imp.png", source="imported")]
    view = GalleryView(database_of(rows), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    assert _new_tile(view) is None


def test_add_tile_shows_for_imported_with_known_workflow(qtbot):
    rows = [_row("imp", "sdxl_t2i", {"seed": 1}, "imp.png", source="imported")]
    view = GalleryView(database_of(rows), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    assert _new_tile(view) is not None


def test_a_folder_made_with_a_lora_no_longer_installed_grays_its_new_tile_and_says_why(
        qtbot, installed_models):
    rows = [_row("i1", "sdxl_t2i", {"positive_prompt": "a cat", "seed": 1,
                                    "lora": "retired_look.safetensors"}, "i1.png")]
    view = GalleryView(database_of(rows), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    tile = _new_tile(view)
    assert not tile.isEnabled()
    assert tile.toolTip() == ("This was made with retired_look, which isn't installed anymore, "
                              "so no new ones can be made with it until an installed one is "
                              "picked in its place.")


def test_a_folder_made_with_a_lora_no_longer_installed_grays_populate_and_says_why(
        qtbot, installed_models):
    rows = [_row("i1", "sdxl_t2i", {"positive_prompt": "a cat", "seed": 1,
                                    "lora": "retired_look.safetensors"}, "i1.png")]
    view = GalleryView(database_of(rows), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    assert not view._buttons.populate.isEnabled()
    assert view._buttons.populate.toolTip() == _new_tile(view).toolTip()


def test_a_click_on_a_folder_looks_through_each_models_folder_once(
        qtbot, installed_models, monkeypatch):
    rows = [_row("i1", "sdxl_t2i", {"positive_prompt": "a cat", "seed": 1,
                                    "lora": "retired_look.safetensors"}, "i1.png")]
    view = GalleryView(database_of(rows), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(None)
    walked = Counter()
    walk = model_files._folder_stamp.__wrapped__
    monkeypatch.setattr(model_files, "_folder_stamp",
                        once_a_look(lambda folder: walked.update([folder]) or walk(folder)))

    _select_first_leaf(view)

    assert set(walked.values()) == {1}, "one look, as the folder opens: the selection works nothing out"


def test_reroll_of_sparse_import_fills_params_from_defaults(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="imp", workflow_name="sdxl_t2i", workflow_version="imported",
        positive_prompt="a cat", seed=1,
        params_json=json.dumps({"positive_prompt": "a cat", "seed": 1}),
        workflow_json="{}", source="imported",
    ))
    db.update_generation("imp", status="completed",
                         output_files=json.dumps([{"filename": "imp.png", "subfolder": ""}]))
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _new_tile(view).add_requested.emit()

    job = view._live_jobs[key]
    assert job.params["checkpoint"] == _SDXL.default_params()["checkpoint"]
    assert job.params["seed"] != 1
    client.submit_job.assert_called_once_with(job.payload, job.prompt_id)


def test_clicking_add_starts_a_reroll_with_a_new_seed(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _new_tile(view).add_requested.emit()

    assert key in view._live_jobs
    job = view._live_jobs[key]
    assert job.workflow.name == "sdxl_t2i"
    assert job.params["seed"] != 7
    client.submit_job.assert_called_once_with(job.payload, job.prompt_id)


def test_starting_a_reroll_grays_the_plus_and_gives_the_run_a_tile_after_the_request_tile(
        qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    _new_tile(view).add_requested.emit()

    assert not _new_tile(view).isEnabled()
    kinds = _tile_kinds_in_order(view)
    assert kinds.index(ModifyBatchTile) == kinds.index(NewTile) + 1
    assert kinds.index(InFlightTile) == kinds.index(ModifyBatchTile) + 1


def test_a_change_of_the_job_queue_that_leaves_the_folders_jobs_as_they_were_draws_no_tile_again(
        qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    _new_tile(view).add_requested.emit()
    drawn, generating = view._scroll.widget(), _running_tile(view)

    view._jobs.changed.emit()

    assert view._scroll.widget() is drawn, (
        "the Job Queue says it changed twice for each job it takes in, and more often besides; "
        "the open folder's tiles are drawn again only when its own jobs change")
    assert _running_tile(view) is generating


def test_a_job_of_the_open_folder_ending_draws_its_tiles_again(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    _new_tile(view).add_requested.emit()

    view._cancel_job(view._live_jobs[key].prompt_id)

    assert _running_tile(view) is None
    assert _new_tile(view).isEnabled()


def _press_at(qtbot, view, spot):
    container = view._scroll.widget()
    target = container.childAt(spot) or container
    qtbot.mouseClick(target, Qt.MouseButton.LeftButton, pos=target.mapFrom(container, spot))


def test_a_second_press_where_the_runs_cancel_was_starts_no_new_run(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    _on_screen(qtbot, view, 1200, 800)
    key = _select_first_leaf(view)
    _new_tile(view).add_requested.emit()
    cancel = _running_tile(view)._bar
    spot = cancel.mapTo(view._scroll.widget(), cancel.rect().center())

    _press_at(qtbot, view, spot)
    wait_until(lambda: key not in view._live_jobs, pump=QApplication.processEvents)
    _press_at(qtbot, view, spot)
    QApplication.processEvents()

    assert key not in view._live_jobs
    assert client.submit_job.call_count == 1


def test_clicking_add_twice_starts_only_one_job(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    view._start_reroll(key)
    view._start_reroll(key)

    assert list(view._live_jobs) == [key]
    client.submit_job.assert_called_once()



def test_a_press_into_a_folder_already_making_one_leaves_the_generate_pane_where_it_was(
        qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._start_reroll(key)
    view._clear_reroll_selection()

    view._start_reroll(key)

    assert view._selected_reroll_key is None, (
        "a folder already making one is skipped without taking the Generate pane back to its "
        "run")


def _request_tile(view):
    tiles = view._scroll.widget().findChildren(ModifyBatchTile)
    return tiles[0] if tiles else None


def _folder_db(tmp_path, seeds=(7, 8, 9), prompt="a cat on a couch"):
    db = Database(tmp_path / "folder.db")
    for seed in seeds:
        db.insert_generation(NewGeneration(
            prompt_id=f"pic{seed}", workflow_name="sdxl_t2i",
            workflow_version=_SDXL.version, positive_prompt=prompt,
            negative_prompt="blurry", seed=seed,
            params_json=json.dumps(dict(_SDXL.default_params(), seed=seed,
                                        positive_prompt=prompt,
                                        negative_prompt="blurry")),
            workflow_json="{}",
        ))
        db.update_generation(
            f"pic{seed}", status="completed",
            output_files=json.dumps([{"filename": f"sdxl_{seed}.png", "subfolder": ""}]),
        )
    return db


def _rewritten(view, key, prompt="a dog on a couch"):
    params = dict(_SDXL.default_params(), seed=7, positive_prompt=prompt,
                  negative_prompt="blurry")
    view._on_modify_batch_requested(key, "sdxl_t2i", params)


def test_a_folder_offers_a_request_tile_beside_its_new_tile(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    assert _request_tile(view) is not None
    assert _new_tile(view) is not None


def test_a_folder_with_nothing_finished_in_it_has_nothing_to_request(qtbot):
    rows = [_row("run1", "sdxl_t2i", {"positive_prompt": "a cat", "seed": 1}, "x.png",
                 status="running", output_files=json.dumps([]))]
    view = GalleryView(database_of(rows), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    assert _request_tile(view) is None


def test_the_tile_opens_the_folders_prompt_in_a_tab_rather_than_launching(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_folder_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _request_tile(view).clicked.emit()

    tab = view.generate_pane.current_generate_tab()
    assert tab._modify_batch.folder_key == key
    assert tab._viewport._stack.currentWidget() is tab._viewport._inline_gallery
    client.submit_job.assert_not_called()


def test_opening_the_folders_prompt_lets_go_of_a_selected_run(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _running_reroll(view)
    _click_the_running_tile(view)

    _request_tile(view).clicked.emit()

    assert (view._selected_reroll_key, _running_tile(view)._selected) == (None, False), (
        "the tab the folder's prompt opens in is about the folder, not about a run in flight")


def test_a_request_runs_every_image_again_with_its_own_seed(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path, seeds=(7, 8, 9)), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _rewritten(view, key)

    jobs = view._jobs.all_jobs
    assert [job.params["seed"] for job in jobs] == [7, 8, 9], (
        "launched oldest first, so the new folder lists its seeds in the old folder's order "
        "rather than in reverse")
    assert {job.params["positive_prompt"] for job in jobs} == {"a dog on a couch"}


def test_a_rewrite_never_stops_one_of_its_own_images_for_the_next(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_folder_db(tmp_path, seeds=(7, 8, 9)), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _rewritten(view, key)

    client.interrupt.assert_not_called()
    client.submit_job.assert_called_once()


def test_the_rewrite_lands_in_one_folder_beside_the_one_it_came_from(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _rewritten(view, key)

    landing = set(view._jobs.jobs_by_folder)
    assert len(landing) == 1
    assert landing != {key}


def test_a_request_reads_the_library_off_the_window_thread_then_stands_on_its_folder(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(_folder_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    held = held_off_the_window_thread(view, monkeypatch)

    _rewritten(view, key)
    land(held)

    (landing,) = view._jobs.jobs_by_folder
    assert _selected_folder(view) == landing


def test_each_rewritten_image_is_linked_to_the_one_it_came_from(qtbot, tmp_path):
    db = _folder_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _rewritten(view, key)

    records = db.list_requests()
    assert {r["source_prompt_id"] for r in records} == {"pic7", "pic8", "pic9"}, (
        "image to image, not folder to folder: the link says which image this one is the rewrite "
        "of, and it shows on the item itself")
    assert {r["prompt_id"] for r in records} == {job.prompt_id for job in view._jobs.all_jobs}
    one = records[0]
    assert one["old_positive"] == "a cat on a couch"
    assert one["new_positive"] == "a dog on a couch"
    assert one["heard"] == ""


def test_a_rewrite_of_a_folder_that_has_gone_launches_nothing(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    _rewritten(view, "image/sdxl_t2i/nosuchfolder")

    assert view._jobs.all_jobs == []


def test_the_folders_live_tile_stands_the_image_it_was_asked_of_behind_the_wait(
        qtbot, tmp_path):
    thumb = tmp_path / "asked_of.png"
    Image.new("RGB", (32, 24), (40, 160, 80)).save(thumb)
    db = _folder_db(tmp_path, seeds=(7,))
    db.update_generation("pic7", thumbnail_path=str(thumb))
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _rewritten(view, key)

    assert not _running_tile(view)._image.pixmap().isNull()


def test_the_whole_batch_shows_in_the_new_folder_at_once(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path, seeds=(7, 8, 9)), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _rewritten(view, key)

    queued = [job.prompt_id for job in view._jobs.all_jobs]
    assert _running_tile(view) is not None
    assert set(view._gallery_pane._inflight_tiles) == set(queued)
    assert len(queued) == 3


def test_the_new_folder_lists_its_images_in_the_order_the_old_one_reads(qtbot, tmp_path):
    db = _folder_db(tmp_path, seeds=(7, 8, 9))
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    was = [row["seed"] for row in view.toc.item_for(key).data(0, _GROUP_ROLE).rows]

    _rewritten(view, key)

    made = {job.prompt_id for job in view._jobs.all_jobs}
    now = [row["seed"] for row in db.list_generations() if row["prompt_id"] in made]
    assert was == [9, 8, 7]
    assert now == was, (
        "the same order, not merely a steady one: laid side by side, the two folders show at a "
        "glance that it worked")



def test_toggling_populate_starts_populate(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    view._buttons.populate.click()

    assert view._populate.is_active(key), (
        "Populate runs under the folder's own key, not the TOC row's, which carries the geometry: "
        "it is filed with the jobs it launches, and those are keyed by folder whichever geometry's "
        "row is selected")
    assert key in view._live_jobs
    client.submit_job.assert_called_once()
    assert view._buttons.populate.isChecked()


def test_populating_in_a_folder_favorites_it(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    view._buttons.populate.click()

    assert db.folder_meta_map()[key]["favorite"] is True
    assert view.group_for_key(key).favorite
    view.refresh()
    assert {row["prompt_id"]: bool(row["favorite"]) for row in db.list_generations()} == {
        row["prompt_id"]: True for row in db.list_generations()}, (
        "what Populate makes there arrives in a favorite folder, so it is made a favorite too")


def test_populating_in_a_favorite_folder_leaves_it_a_favorite(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view.toc_editing.toggle_favorite(key)

    view._buttons.populate.click()

    assert db.folder_meta_map()[key]["favorite"] is True
    assert view.group_for_key(key).favorite


def test_populate_relaunches_when_a_variation_finishes(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    job = view._live_jobs[key]

    client.job_completed.emit(job.prompt_id, _REROLL_HISTORY)

    assert client.submit_job.call_count == 2
    assert view._populate.is_active(key)
    assert key in view._live_jobs


def test_toggling_populate_off_stops_populate(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    job = view._live_jobs[key]

    view._toggle_populate(False)
    client.job_completed.emit(job.prompt_id, _REROLL_HISTORY)

    assert client.submit_job.call_count == 1
    assert not view._populate.is_active(key)


def test_populate_stops_when_a_variation_fails(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    job = view._live_jobs[key]

    client.job_error.emit(job.prompt_id, "boom")

    assert not view._populate.is_active(key)
    assert client.submit_job.call_count == 1


def test_cancelling_a_reroll_keeps_populate_on_and_tries_another_seed(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    canceled = view._live_jobs[key].prompt_id

    view._cancel_job(view._live_jobs[key].prompt_id)

    assert view._populate.is_active(key)
    assert view._buttons.populate.isChecked()
    assert client.submit_job.call_count == 2
    assert view._live_jobs[key].prompt_id != canceled


def test_cancelling_an_populate_folders_job_by_name_keeps_populate_going(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    canceled = view._live_jobs[key].prompt_id

    view._cancel_job(canceled)

    assert view._populate.is_active(key), (
        "this is the Job Queue row's Cancel and a Generate tab's, which name the run to stop")
    assert client.submit_job.call_count == 2
    assert view._live_jobs[key].prompt_id != canceled


def test_a_tab_watching_populate_follows_it_onto_the_next_seed(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    _click_the_running_tile(view)
    tab = view.generate_pane.current_generate_tab()

    tab._cancel_btn.click()
    client.preview_image.emit(view._live_jobs[key].prompt_id, _png_bytes())

    assert tab.watched_key() == key
    assert _frame_shown(tab._viewport, _png_bytes())


def test_only_the_populate_toggle_ends_populate_not_a_string_of_cancels(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)

    for _ in range(3):
        view._cancel_job(view._live_jobs[key].prompt_id)
    assert view._populate.is_active(key)
    assert client.submit_job.call_count == 4

    view._toggle_populate(False)

    assert not view._populate.is_active(key)


def _folder_tab(view, db):
    row = db.get_generation("orig")
    view.generate_pane.load_selection(row, [row])
    return view.generate_pane.current_generate_tab()


def test_populate_rewords_the_cancel_hover_in_all_three_panes(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    _folder_tab(view, db)

    view._toggle_populate(True)

    next_seed = "Throw away this seed and start the next"
    assert _running_tile(view)._bar.toolTip() == next_seed
    assert [row._cancel.text() for row in view.job_queue.view.rows()] == ["Cancel"]
    assert [row._cancel.toolTip() for row in view.job_queue.view.rows()] == [next_seed]
    assert view.generate_pane.current_generate_tab()._cancel_btn.toolTip() == next_seed


def test_turning_populate_off_hovers_a_plain_cancel_again_with_the_run_still_in_flight(
        qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    _folder_tab(view, db)
    view._toggle_populate(True)

    view._toggle_populate(False)

    assert key in view._live_jobs
    plain = "Cancel this generation"
    assert _running_tile(view)._bar.toolTip() == plain
    assert [row._cancel.toolTip() for row in view.job_queue.view.rows()] == [plain]
    assert view.generate_pane.current_generate_tab()._cancel_btn.toolTip() == plain


def test_the_tiles_new_seed_lights_the_tab_showing_that_folder(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    _folder_tab(view, db)

    _new_tile(view).add_requested.emit()

    tab = view.generate_pane.current_generate_tab()
    job = next(iter(view._live_jobs.values()))
    assert tab._cancel_btn.isHidden() is False
    assert tab.launched_runs() == [job.origin]


def test_populate_lights_the_tab_showing_that_folder_too(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    _folder_tab(view, db)

    view._toggle_populate(True)
    first = view._live_jobs[key]
    assert view.generate_pane.current_generate_tab().launched_runs() == [first.origin]

    client.job_completed.emit(first.prompt_id, _REROLL_HISTORY)

    tab = view.generate_pane.current_generate_tab()
    assert tab._cancel_btn.isHidden() is False
    assert tab.launched_runs() == [view._live_jobs[key].origin]


def test_populate_opens_no_tabs(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    view._toggle_populate(True)
    for _ in range(3):
        client.job_completed.emit(view._live_jobs[key].prompt_id, _REROLL_HISTORY)

    assert view.generate_pane.count() == 1
    tab = view.generate_pane.current_generate_tab()
    assert tab.displayed_row()["prompt_id"] == "orig"

    landed = next(r for r in db.list_generations() if r["status"] == "completed")
    view._on_thumbnail_clicked(landed["prompt_id"])

    assert view.generate_pane.count() == 1, (
        "a variation loaded into the pane's resting tab would stop that tab being blank, and "
        "the next clicked generation would open a tab beside it")


def test_populate_leaves_the_open_tabs_preview_alone(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    tab = _folder_tab(view, db)
    showing = tab._displayed_row
    tab._viewport.show_frame = MagicMock()
    tab._viewport.show_media = MagicMock()

    view._toggle_populate(True)
    job = view._live_jobs[key]
    client.preview_image.emit(job.prompt_id, b"a frame")
    client.job_completed.emit(job.prompt_id, _REROLL_HISTORY)

    tab._viewport.show_frame.assert_not_called()
    tab._viewport.show_media.assert_not_called()
    assert tab._displayed_row is showing
    assert view._selected_reroll_key is None


def test_watching_populate_in_the_pane_carries_on_to_the_next_variation(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    _click_the_running_tile(view)
    tab = view.generate_pane.current_generate_tab()
    tab._viewport.show_frame = MagicMock()

    client.job_completed.emit(view._live_jobs[key].prompt_id, _REROLL_HISTORY)
    client.preview_image.emit(view._live_jobs[key].prompt_id, b"the next one")

    assert view._selected_reroll_key == key
    tab._viewport.show_frame.assert_called_with(b"the next one", generation=ANY)


def test_populate_ending_lets_the_pane_go(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    _click_the_running_tile(view)
    client.job_completed.emit(view._live_jobs[key].prompt_id, _REROLL_HISTORY)

    view._toggle_populate(False)
    view._cancel_job(view._live_jobs[key].prompt_id)

    assert view._selected_reroll_key is None


def test_a_tab_on_other_settings_does_not_claim_the_tiles_launch(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    tab = _folder_tab(view, db)
    tab._param_form.set_values({"positive_prompt": "an entirely different subject"})

    _new_tile(view).add_requested.emit()

    assert view._live_jobs
    assert tab._cancel_btn.isHidden() is True
    assert tab._generating is False


def test_a_run_no_open_tab_is_for_opens_one_of_its_own(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    parked = _folder_tab(view, db)
    parked._param_form.set_values({"positive_prompt": "an entirely different subject"})

    _new_tile(view).add_requested.emit()

    opened = view.generate_pane.current_generate_tab()
    assert opened is not parked
    assert opened.watched_key() == key, (
        "filling a tab in with a run's settings ends its following of a run, so a tab pointed at"
        " a run is filled in first and told to follow after, or the filling in undoes it")
    assert parked.watched_key() is None


def test_the_tab_opened_on_the_tiles_run_is_kept(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    parked = _folder_tab(view, db)
    parked._param_form.set_values({"positive_prompt": "an entirely different subject"})

    _new_tile(view).add_requested.emit()

    assert view.generate_pane._preview_tab is None, (
        "that run's Cancel and its filling bar are in the opened tab, so it is no longer one a later "
        "click may take over")


def test_populate_toggle_greys_off_a_settings_leaf_but_stays_on_screen(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    assert not view._buttons.populate.isHidden()
    assert view._buttons.populate.isEnabled()

    view._tree.setCurrentItem(_image_workflow(view._tree))

    assert not view._buttons.populate.isHidden()
    assert not view._buttons.populate.isEnabled()
    assert view._buttons.populate.toolTip() == (
        "Populate works in a leaf folder, where every item shares its settings. "
        "Open one to use it.")


def test_populate_greyed_on_a_leaf_with_no_comfyui_says_so(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=None)
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    assert not view._buttons.populate.isEnabled()
    assert view._buttons.populate.toolTip() == (
        "Populate needs ComfyUI, and Origenerator is not connected to it.")


def test_a_tip_with_no_link_in_it_stays_qts_own_tooltip(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    said = (view._buttons.populate.toolTip() != "", view._buttons.populate_tip._html)
    assert said == (True, ""), (
        "the tip that can be clicked into is only for words holding a link; ordinary words stay "
        "with Qt's tooltip, which shows them well enough")


def test_generate_launches_a_reroll_in_the_configs_existing_folder(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    orig_folder = _select_first_leaf(view)
    view._tree.setCurrentItem(_image_workflow(view._tree))

    folder = _generate_in_current_tab(view, positive_prompt="a cat", seed=123)

    assert folder == orig_folder
    assert folder in view._live_jobs
    assert _selected_folder(view) == folder
    assert view._selected_reroll_key == folder


def test_generate_navigates_to_a_brand_new_folder_immediately(qtbot, tmp_path):
    db = _seeded_db(tmp_path, seed=7)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    before = {base_of(key) for key in view.toc.item_by_key}

    folder = _generate_in_current_tab(view, positive_prompt="a totally new prompt", seed=5)

    assert folder not in before
    assert view.toc.item_for(folder) is not None
    assert folder in view._live_jobs
    assert _selected_folder(view) == folder


def test_generate_reads_the_library_off_the_window_thread_then_stands_on_the_run(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    held = held_off_the_window_thread(view, monkeypatch)

    folder = _generate_in_current_tab(view, positive_prompt="a totally new prompt", seed=5)
    land(held)

    assert folder in view._live_jobs
    assert _selected_folder(view) == folder


@pytest.mark.parametrize("prompt", ["a cat", "a totally new prompt"],
                         ids=["into a folder the TOC has", "into a new folder"])
def test_generate_shows_the_new_tile_before_the_library_is_read(
        qtbot, tmp_path, monkeypatch, prompt):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    held = held_off_the_window_thread(view, monkeypatch)

    folder = _generate_in_current_tab(view, positive_prompt=prompt, seed=9)

    launched = view._live_jobs[folder].prompt_id
    assert (_selected_folder(view), launched in view._gallery_pane._inflight_tiles) == (folder, True)
    land(held)
    assert _selected_folder(view) == folder


def test_generate_into_a_folder_the_toc_has_lists_no_generations_at_the_press(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    held_off_the_window_thread(view, monkeypatch)
    listings = []
    listing = view._db.list_generations
    monkeypatch.setattr(view._db, "list_generations", lambda: listings.append(1) or listing())

    _generate_in_current_tab(view, positive_prompt="a cat", seed=9)

    assert listings == []


def test_generate_into_a_new_folder_shows_its_tile_before_the_toc_is_drawn(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    held_off_the_window_thread(view, monkeypatch)
    after_painting = []
    monkeypatch.setattr(view, "_after_painting", after_painting.append)
    listings = []
    listing = view._db.list_generations
    monkeypatch.setattr(view._db, "list_generations", lambda: listings.append(1) or listing())

    folder = _generate_in_current_tab(view, positive_prompt="a totally new prompt", seed=9)

    launched = view._live_jobs[folder].prompt_id
    assert (launched in view._gallery_pane._inflight_tiles, listings) == (True, [])
    for work in after_painting:
        work()
    assert _selected_folder(view) == folder


@pytest.mark.parametrize("prompt", ["a cat", "a totally new prompt"],
                         ids=["into a folder the TOC has", "into a new folder"])
def test_generate_aims_the_buttons_after_the_tile_is_painted(
        qtbot, tmp_path, monkeypatch, prompt):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    held_off_the_window_thread(view, monkeypatch)
    after_painting = []
    monkeypatch.setattr(view, "_after_painting", after_painting.append)
    aimed = []
    monkeypatch.setattr(view._buttons, "apply", aimed.append)

    _generate_in_current_tab(view, positive_prompt=prompt, seed=9)
    assert aimed == []
    while after_painting:
        after_painting.pop(0)()

    assert aimed


def test_a_spoken_request_shows_its_tile_in_all_before_the_library_is_read(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(view.toc.item_for(ALL_ITEMS_KEY))
    held_off_the_window_thread(view, monkeypatch)
    row = view._db.get_generation("orig")
    params = dict(_SDXL.default_params(), seed=7, positive_prompt="a cat")
    revision = PromptRevision("a cat", "", "a cat in a hat", "", "hat", ADD, REWRITTEN)

    view.queue_request(row, _SDXL, params, SimpleNamespace(heard="", text="a hat"), revision)

    (request,) = [job.prompt_id for job in view._live_jobs.values()]
    assert request in view._gallery_pane._inflight_tiles


def test_a_folder_clicked_while_a_generate_is_read_keeps_him_there(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    held = held_off_the_window_thread(view, monkeypatch)

    _generate_in_current_tab(view, positive_prompt="a totally new prompt", seed=5)
    clicked = _select_first_leaf(view)
    land(held)

    assert _selected_folder(view) == clicked, (
        "his click came after the press, so it is where he wants to be, as it was when the "
        "press held the window and the click waited behind it")



def test_a_tabs_go_to_folder_opens_the_folder_its_settings_have_made(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    folder = _select_first_leaf(view)
    tab = view.generate_pane.current_generate_tab()
    tab.prefill("sdxl_t2i",
                  dict(_SDXL.default_params(), seed=7, positive_prompt="a cat"))
    view._tree.setCurrentItem(_image_workflow(view._tree))

    view.generate_pane.folder_requested.emit(tab.settings_folder_key())

    assert _selected_folder(view) == folder


def test_a_tabs_go_to_folder_puts_a_running_search_away(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path, seed=7), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()
    tab.prefill("sdxl_t2i",
                  dict(_SDXL.default_params(), seed=7, positive_prompt="a cat"))
    _search_for(view, "cat")

    view.generate_pane.folder_requested.emit(tab.settings_folder_key())

    assert view.search.field.text() == ""


_TWO_CATS_SAID = 'Replaced "a cat" with "two cats" in the Positive prompt.'


def test_a_run_generated_with_a_request_typed_on_its_tab_is_recorded_as_one(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("orig")
    tab = view.generate_pane.current_generate_tab()
    view._voice.requests._wait_for_the_graphics_card = lambda comfyui, holder, **settings: True
    view._voice.requests._work_out = lambda positive, negative, words, **_: work_out(
        positive, negative, words, ask=lambda p, n, r, known: {"changes": [
            {"prompt": "positive", "replace": "a cat", "with": "two cats", "for": "two cats"}]})
    exchange = tab._param_form.request_exchange()
    qtbot.keyClicks(exchange._line, "two cats")
    qtbot.keyClick(exchange._line, Qt.Key.Key_Return)
    until(lambda: exchange.turns() == [("two cats", _TWO_CATS_SAID)])

    view._on_generate_requested("sdxl_t2i", [{"seed": 9, "positive_prompt": "two cats"}])

    (job,) = view._live_jobs.values()
    record = db.get_request(job.prompt_id)
    assert (record["asked"], record["heard"], record["source_prompt_id"]) == ("two cats", "", "orig")
    assert (record["old_positive"], record["new_positive"]) == ("a cat", "two cats")
    (turn,) = db.requests.exchange_of(job.prompt_id)
    assert (turn.said, turn.answered, turn.old_positive, turn.new_positive) == (
        "two cats", _TWO_CATS_SAID, "a cat", "two cats")


def test_the_tabs_own_generate_running_a_request_keeps_the_seed_of_the_item_it_was_asked_of(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)

    view._on_generate_requested("sdxl_t2i", [{"seed": 9, "positive_prompt": "two cats"}])

    (job,) = view._live_jobs.values()
    assert job.params["seed"] == 7


def test_a_batch_generated_with_a_request_pending_makes_the_one_image_it_asks_for(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)

    view._on_generate_requested("sdxl_t2i", [{"seed": 9, "positive_prompt": "two cats"},
                                             {"seed": 10, "positive_prompt": "two cats"}])

    (job,) = view._live_jobs.values()
    assert job.params["seed"] == 7


def test_generate_under_a_turn_asked_with_random_ticked_keeps_the_seed_of_the_item_asked_of(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path, random_seed=True)
    tab = view.generate_pane.current_generate_tab()

    tab._param_form.request_exchange().generate_asked.emit(0)

    (job,) = view._live_jobs.values()
    assert job.params["seed"] == 7
    assert tab._param_form.seed_is_random()


def test_the_tabs_own_generate_pressed_with_random_ticked_runs_a_request_on_the_asked_seed(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path, random_seed=True)
    tab = view.generate_pane.current_generate_tab()

    qtbot.mouseClick(tab._generate_btn, Qt.MouseButton.LeftButton)

    (job,) = view._live_jobs.values()
    assert (job.params["seed"], tab._param_form.seed_is_random()) == (7, True)


def test_auto_generate_with_random_ticked_runs_a_request_on_the_asked_seed(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path, random_seed=True, auto_generate=True)
    tab = view.generate_pane.current_generate_tab()

    (job,) = view._live_jobs.values()
    assert (job.params["seed"], tab._param_form.seed_is_random()) == (7, True)


def _tab_asked_for_two_cats(qtbot, tmp_path, *, random_seed=False, auto_generate=False):
    view, exchange = _asking_for_two_cats(qtbot, tmp_path, random_seed=random_seed,
                                          auto_generate=auto_generate)
    until(lambda: exchange.turns() == [("two cats", _TWO_CATS_SAID)])
    return view


def _asking_for_two_cats(qtbot, tmp_path, answer_once=None, *, unanswered=False, random_seed=False,
                         auto_generate=False):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("orig")
    tab = view.generate_pane.current_generate_tab()
    view._voice.requests._wait_for_the_graphics_card = lambda comfyui, holder, **settings: True

    def two_cats(positive, negative, words, **_):
        if answer_once is not None:
            answer_once.wait()
        if unanswered:
            raise TimeoutError("the model gave no answer")
        return work_out(positive, negative, words, ask=lambda p, n, r, known: {"changes": [
            {"prompt": "positive", "replace": "a cat", "with": "two cats", "for": "two cats"}]})

    view._voice.requests._work_out = two_cats
    if random_seed:
        tab._param_form._randomize_checks["seed"].click()
    exchange = tab._param_form.request_exchange()
    if auto_generate:
        exchange._auto_generate.click()
    qtbot.keyClicks(exchange._line, "two cats")
    qtbot.keyClick(exchange._line, Qt.Key.Key_Return)
    return view, exchange


def test_generate_under_a_turn_runs_it_and_records_its_request(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    exchange = view.generate_pane.current_generate_tab()._param_form.request_exchange()

    exchange.generate_asked.emit(0)

    (job,) = view._live_jobs.values()
    record = view._db.get_request(job.prompt_id)
    assert (record["asked"], record["source_prompt_id"], record["new_positive"]) == (
        "two cats", "orig", "two cats")
    assert [entry.made for entry in exchange._entries()] == [job.prompt_id]


def _generating_state(tab) -> tuple:
    return (tab.displayed_row(), tab.watched_key() is not None, tab._cancel_btn.isVisibleTo(tab),
            tab.launched_runs(),
            _struck_and_lit(tab._param_form._widgets["positive_prompt"].boxes()[0]))


def test_generate_under_a_turn_shows_the_tab_generating_as_the_tabs_own_generate_does(
        qtbot, tmp_path):
    by_the_turn = _tab_asked_for_two_cats(qtbot, tmp_path / "turn")
    by_the_tab = _tab_asked_for_two_cats(qtbot, tmp_path / "tab")
    turns_tab = by_the_turn.generate_pane.current_generate_tab()
    tabs_tab = by_the_tab.generate_pane.current_generate_tab()

    turns_tab._param_form.request_exchange().generate_asked.emit(0)
    qtbot.mouseClick(tabs_tab._generate_btn, Qt.MouseButton.LeftButton)

    (job,) = by_the_turn._live_jobs.values()
    assert _generating_state(turns_tab) == (None, True, True, [job.prompt_id], ("", ""))
    assert _generating_state(tabs_tab)[1:3] == (True, True)


def _placed_in_the_conversation(tab, kind) -> list:
    return [widget for widget in
            tab._param_form.request_exchange()._conversation.viewport().findChildren(kind)
            if not widget.isHidden()]


def _the_turns_generate(tab) -> GenerateButton:
    (button,) = _placed_in_the_conversation(tab, GenerateButton)
    return button


def test_generate_pressed_under_a_turn_leaves_the_request_section_on_the_tab(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    view.resize(1400, 700)
    view.show()
    tab = view.generate_pane.current_generate_tab()

    qtbot.mouseClick(_the_turns_generate(tab), Qt.MouseButton.LeftButton)

    assert view._live_jobs
    assert tab._param_form.request_section().isVisibleTo(tab)


def _place_on_the_tab(tab, widget) -> QRect:
    return QRect(widget.mapTo(tab, QPoint(0, 0)), widget.size())


def test_generate_pressed_under_a_turn_gives_way_to_its_progress_bar_with_nothing_scrolled(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    view.resize(1400, 500)
    view.show()
    tab = view.generate_pane.current_generate_tab()
    pressed = _the_turns_generate(tab)
    tab._settings_scroll.ensureWidgetVisible(pressed)
    QApplication.processEvents()
    scrolled, where = tab._settings_scroll.verticalScrollBar().value(), _place_on_the_tab(tab, pressed)
    assert scrolled > 0

    qtbot.mouseClick(pressed, Qt.MouseButton.LeftButton)

    until(lambda: _placed_in_the_conversation(tab, ProgressBar))
    (bar,) = _placed_in_the_conversation(tab, ProgressBar)
    until(lambda: _place_on_the_tab(tab, bar) == where)
    assert tab._settings_scroll.verticalScrollBar().value() == scrolled


def _shown_by_the_tab(view) -> tuple[str, list, tuple[str, str]]:
    tab = view.generate_pane.current_generate_tab()
    return (tab.displayed_row()["prompt_id"], tab._param_form.request_exchange().turns(),
            _struck_and_lit(tab._param_form._widgets["positive_prompt"].boxes()[0]))


def test_the_image_a_turns_generate_made_becomes_the_tab_when_it_lands_with_nothing_marked(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    view.generate_pane.current_generate_tab()._param_form.request_exchange().generate_asked.emit(0)
    (job,) = view._live_jobs.values()
    until(lambda: _every_job_is_with_comfyui(view))

    _finish_reroll(view, job)

    assert _shown_by_the_tab(view) == (job.prompt_id, [("two cats", _TWO_CATS_SAID)], ("", ""))


def _press_generate_under_the_turn(qtbot, tab) -> None:
    tab._param_form.request_exchange().generate_asked.emit(0)


def _press_the_tabs_own_generate(qtbot, tab) -> None:
    qtbot.mouseClick(tab._generate_btn, Qt.MouseButton.LeftButton)


@pytest.mark.parametrize(("auto_generate", "press"), [
    (False, _press_generate_under_the_turn),
    (False, _press_the_tabs_own_generate),
    (True, None),
])
def test_the_conversation_shows_on_the_tab_the_moment_its_image_lands(
        qtbot, tmp_path, auto_generate, press):
    view = _tab_asked_for_two_cats(qtbot, tmp_path, auto_generate=auto_generate)
    tab = view.generate_pane.current_generate_tab()
    if press is not None:
        press(qtbot, tab)
    (job,) = view._live_jobs.values()
    until(lambda: _every_job_is_with_comfyui(view))

    _finish_reroll(view, job)

    exchange = tab._param_form.request_exchange()
    assert (tab._param_form.request_section().isVisibleTo(tab),
            exchange._conversation.isVisibleTo(tab), exchange.turns()) == (
        True, True, [("two cats", _TWO_CATS_SAID)])


def test_the_image_auto_generate_made_becomes_the_tab_when_it_lands(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path, auto_generate=True)
    (job,) = view._live_jobs.values()
    until(lambda: _every_job_is_with_comfyui(view))

    _finish_reroll(view, job)

    assert _shown_by_the_tab(view) == (job.prompt_id, [("two cats", _TWO_CATS_SAID)], ("", ""))


def test_a_turns_image_that_fails_leaves_the_tab_on_the_image_asked_of(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path, auto_generate=True)
    (job,) = view._live_jobs.values()
    until(lambda: _every_job_is_with_comfyui(view))

    view._client.job_error.emit(job.prompt_id, "boom")
    view.refresh()

    assert _shown_by_the_tab(view)[:2] == ("orig", [("two cats", _TWO_CATS_SAID)])


def _generate_under_the_turn_then(qtbot, view, end):
    exchange = view.generate_pane.current_generate_tab()._param_form.request_exchange()
    exchange.generate_asked.emit(0)
    (job,) = view._live_jobs.values()
    until(lambda: _every_job_is_with_comfyui(view))
    end(job)
    view.refresh()
    return exchange


def test_a_turns_image_canceled_in_the_job_queue_offers_generate_under_the_turn_again(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)

    exchange = _generate_under_the_turn_then(
        qtbot, view, lambda job: view._gallery_pane.cancel_requested.emit(job.prompt_id))

    assert _shown_by_the_tab(view)[:2] == ("orig", [("two cats", _TWO_CATS_SAID)])
    assert _generate_offered(exchange)


def test_a_turns_image_canceled_under_the_turn_offers_generate_there_again(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)

    exchange = _generate_under_the_turn_then(
        qtbot, view, lambda job: exchange_of(view).cancel_asked.emit(job.prompt_id))

    assert view._live_jobs == {}
    assert _generate_offered(exchange)


def exchange_of(view):
    return view.generate_pane.current_generate_tab()._param_form.request_exchange()


def test_a_turns_image_that_fails_offers_generate_under_the_turn_again(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)

    exchange = _generate_under_the_turn_then(
        qtbot, view, lambda job: view._client.job_error.emit(job.prompt_id, "boom"))

    assert _generate_offered(exchange)


def test_a_turns_image_canceled_while_the_tab_shows_its_image_again_offers_generate_again(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)

    def back_on_the_image_then_cancel(job):
        view._on_thumbnail_clicked("orig")
        view._gallery_pane.cancel_requested.emit(job.prompt_id)

    exchange = _generate_under_the_turn_then(qtbot, view, back_on_the_image_then_cancel)

    assert _generate_offered(exchange)


def _ask_for_a_hat(qtbot, view, answer_once=None):
    def a_hat(positive, negative, words, **_):
        if answer_once is not None:
            answer_once.wait()
        return work_out(positive, negative, words, ask=lambda p, n, r, known: {"changes": [
            {"prompt": "positive", "replace": "two cats", "with": "two cats, a hat",
             "for": "a hat"}]})

    view._voice.requests._work_out = a_hat
    exchange = view.generate_pane.current_generate_tab()._param_form.request_exchange()
    qtbot.keyClicks(exchange._line, "a hat")
    qtbot.keyClick(exchange._line, Qt.Key.Key_Return)
    if answer_once is None:
        until(lambda: exchange.turns()[-1][1] != "")


def test_a_request_answered_while_the_last_ones_image_is_made_comes_along_to_that_image(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    tab = view.generate_pane.current_generate_tab()
    answer_now = threading.Event()
    _ask_for_a_hat(qtbot, view, answer_once=answer_now)
    tab._param_form.request_exchange().generate_asked.emit(0)
    (job,) = view._live_jobs.values()

    answer_now.set()
    until(lambda: tab._request_aim.turns[-1].answered != "")
    until(lambda: _every_job_is_with_comfyui(view))
    _finish_reroll(view, job)

    shown, turns, (_struck, lit) = _shown_by_the_tab(view)
    assert (shown, [said for said, _answer in turns], lit) == (
        job.prompt_id, ["two cats", "a hat"], ", a hat")


def _what_the_tab_shows(tab) -> tuple:
    return (tab.displayed_row()["prompt_id"], tab.watched_key(), tab.launched_runs(),
            tab._param_form._widgets["positive_prompt"].value(),
            _struck_and_lit(tab._param_form._widgets["positive_prompt"].boxes()[0]))


def _land_the_running_job(qtbot, view):
    until(lambda: any(view._db.get_generation(job.prompt_id)["status"] == "running"
                                for job in view._live_jobs.values()))
    job = next(job for job in view._live_jobs.values()
               if view._db.get_generation(job.prompt_id)["status"] == "running")
    _finish_reroll(view, job)
    return job


def _asked_for_two_cats_then_a_hat(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    _ask_for_a_hat(qtbot, view)
    return view, view.generate_pane.current_generate_tab()


def _generate_under_the_turn_before_one_already_made(qtbot, tmp_path):
    view, tab = _asked_for_two_cats_then_a_hat(qtbot, tmp_path)
    _earlier, last = _placed_in_the_conversation(tab, GenerateButton)
    qtbot.mouseClick(last, Qt.MouseButton.LeftButton)
    later = _land_the_running_job(qtbot, view)
    before = _what_the_tab_shows(tab)
    qtbot.mouseClick(_the_turns_generate(tab), Qt.MouseButton.LeftButton)
    (job,) = (job for job in view._live_jobs.values() if job.prompt_id != later.prompt_id)
    return view, tab, job, before, later


def test_generate_under_a_turn_with_no_later_one_made_shows_the_tab_generating_it(
        qtbot, tmp_path):
    view, tab = _asked_for_two_cats_then_a_hat(qtbot, tmp_path)
    earlier, _last = _placed_in_the_conversation(tab, GenerateButton)

    qtbot.mouseClick(earlier, Qt.MouseButton.LeftButton)

    (job,) = view._live_jobs.values()
    assert _generating_state(tab) == (None, True, True, [job.prompt_id], ("", ", a hat"))


def test_the_image_of_a_turn_with_no_later_one_made_becomes_the_tab_with_the_later_turn_marked(
        qtbot, tmp_path):
    view, tab = _asked_for_two_cats_then_a_hat(qtbot, tmp_path)
    earlier, _last = _placed_in_the_conversation(tab, GenerateButton)
    qtbot.mouseClick(earlier, Qt.MouseButton.LeftButton)

    job = _land_the_running_job(qtbot, view)

    shown, turns, marks = _shown_by_the_tab(view)
    assert (shown, [said for said, _answer in turns], marks) == (
        job.prompt_id, ["two cats", "a hat"], ("", ", a hat"))
    assert len(_placed_in_the_conversation(tab, GenerateButton)) == 1


def test_generate_under_a_turn_before_one_already_made_leaves_the_tab_on_what_it_shows(
        qtbot, tmp_path):
    _view, tab, job, before, later = _generate_under_the_turn_before_one_already_made(
        qtbot, tmp_path)

    assert _what_the_tab_shows(tab) == before
    assert [entry.made for entry in tab._param_form.request_exchange()._entries()] == [
        job.prompt_id, later.prompt_id]
    assert len(_placed_in_the_conversation(tab, ProgressBar)) == 1


def test_the_image_of_a_turn_before_one_already_made_lands_under_its_turn_with_the_tab_left_alone(
        qtbot, tmp_path):
    view, tab, job, before, _later = _generate_under_the_turn_before_one_already_made(
        qtbot, tmp_path)
    until(lambda: _every_job_is_with_comfyui(view))

    _finish_reroll(view, job)

    assert _what_the_tab_shows(tab) == before
    assert (tab._param_form.request_exchange()._made_of(0).item,
            _placed_in_the_conversation(tab, GenerateButton),
            _placed_in_the_conversation(tab, ProgressBar)) == (job.prompt_id, [], [])


@pytest.mark.parametrize("end", ["canceled", "failed"])
def test_the_image_of_a_turn_before_one_already_made_that_never_comes_offers_its_generate_again(
        qtbot, tmp_path, end):
    view, tab, job, before, _later = _generate_under_the_turn_before_one_already_made(
        qtbot, tmp_path)
    until(lambda: _every_job_is_with_comfyui(view))

    if end == "canceled":
        view._gallery_pane.cancel_requested.emit(job.prompt_id)
    else:
        view._client.job_error.emit(job.prompt_id, "boom")
    view.refresh()

    assert _what_the_tab_shows(tab) == before
    assert (len(_placed_in_the_conversation(tab, GenerateButton)),
            _placed_in_the_conversation(tab, ProgressBar)) == (1, [])


def test_two_requests_generated_one_after_another_each_become_the_tab_in_turn(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path, auto_generate=True)
    first = _land_the_running_job(qtbot, view)
    _ask_for_a_hat(qtbot, view)
    second = _land_the_running_job(qtbot, view)

    shown, turns, _marks = _shown_by_the_tab(view)
    assert (shown, [said for said, _answer in turns]) == (second.prompt_id, ["two cats", "a hat"])
    assert view._db.get_request(second.prompt_id)["source_prompt_id"] == first.prompt_id


def test_a_requests_image_landing_after_the_tab_moved_on_leaves_the_tab_where_it_is(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path, auto_generate=True)
    view._on_thumbnail_clicked("orig")

    _land_the_running_job(qtbot, view)

    assert _shown_by_the_tab(view)[0] == "orig"


def test_a_thumbnail_in_the_request_conversation_opens_its_item_as_a_link_tile_does(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    _completed_image(view._db, "child", "two cats", 8)
    view.refresh()
    exchange = view.generate_pane.current_generate_tab()._param_form.request_exchange()

    exchange.item_activated.emit("child")

    assert view.generate_pane.current_generate_tab().displayed_row()["prompt_id"] == "child"


def test_the_conversation_knows_which_item_the_tab_shows_so_its_thumbnail_links_nowhere(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    _completed_image(view._db, "child", "a cat, a hat", 8)
    view._db.record_request(NewRequest(
        prompt_id="child", source_prompt_id="orig", heard="", asked="a hat",
        old_positive="a cat", new_positive="a cat, a hat",
        turns=(Turn("a hat", "Added a hat.", "a cat", "", "a cat, a hat", ""),)))
    view.refresh()

    view.follow_link("child")

    exchange = view.generate_pane.current_generate_tab()._param_form.request_exchange()
    assert exchange._showing == "child"


def test_generate_under_a_turn_that_would_make_an_image_already_made_makes_no_second_copy(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    _completed_image(view._db, "already", "two cats", 7)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()

    tab._param_form.request_exchange().generate_asked.emit(0)

    assert not view._live_jobs
    assert not tab._param_form.seed_is_random()


def _generate_offered(exchange) -> bool:
    return any(not button.isHidden()
               for button in exchange._conversation.viewport().findChildren(GenerateButton))


def test_a_turn_whose_change_would_make_an_image_already_made_shows_that_image_for_generate(
        qtbot, tmp_path):
    answer = threading.Event()
    view, exchange = _asking_for_two_cats(qtbot, tmp_path, answer_once=answer)
    _completed_image(view._db, "already", "two cats", 7)
    answer.set()

    until(lambda: exchange.turns() == [("two cats", _TWO_CATS_SAID)])

    assert (_generate_offered(exchange), exchange._made_of(0).item) == (False, "already")


def test_a_requests_generate_writes_the_library_once(qtbot, tmp_path, monkeypatch):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    written, reading = [], []
    prepare = view.library.prepare

    def preparing_off_the_window_thread(*args):
        reading.append(True)
        try:
            return prepare(*args)
        finally:
            reading.pop()

    monkeypatch.setattr(view.library, "prepare", preparing_off_the_window_thread)
    view._db.when_changed(lambda: reading or written.append(1))

    view._on_generate_requested("sdxl_t2i", [{"seed": 9, "positive_prompt": "two cats"}])

    assert len(written) == 1, (
        "each write to the library waits for the disk; a press's row, its settings, its "
        "actions and its request go in one")


def test_a_turn_whose_change_would_make_a_new_image_offers_generate(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)

    exchange = view.generate_pane.current_generate_tab()._param_form.request_exchange()
    assert _generate_offered(exchange)


def _request_turns_shown(view):
    tab = view.generate_pane.current_generate_tab()
    return tab._param_form.request_exchange().turns(), tab._param_form._widgets["positive_prompt"].value()


def test_what_was_asked_of_an_image_follows_it_into_whichever_tab_shows_it_next(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)

    view.follow_link("orig")
    view._on_thumbnail_clicked("orig")

    assert _request_turns_shown(view) == ([("two cats", _TWO_CATS_SAID)], "two cats")


def test_what_was_asked_of_an_image_stays_when_a_slideshow_exits_onto_an_image_made_from_it(
        qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    _completed_image(view._db, "child", "a cat, a hat", 8)
    view._db.record_request(NewRequest(
        prompt_id="child", source_prompt_id="orig", heard="", asked="a hat",
        old_positive="a cat", new_positive="a cat, a hat",
        turns=(Turn("a hat", "Added a hat.", "a cat", "", "a cat, a hat", ""),)))
    view.refresh()

    view.follow_link("child")
    assert _request_turns_shown(view) == ([("a hat", "Added a hat.")], "a cat, a hat")
    view._on_thumbnail_clicked("orig")

    assert _request_turns_shown(view) == ([("two cats", _TWO_CATS_SAID)], "two cats")


def test_a_requests_answer_reaches_its_image_after_the_tab_that_asked_is_closed(qtbot, tmp_path):
    answer_now = threading.Event()
    view, _exchange = _asking_for_two_cats(qtbot, tmp_path, answer_once=answer_now)
    pane = view.generate_pane
    pane._close_subtab(pane.indexOf(pane.current_generate_tab()))
    aims = pane.current_generate_tab()._request_aims

    answer_now.set()
    until(lambda: bool(aims.of("orig").turns))
    view._on_thumbnail_clicked("orig")

    assert _request_turns_shown(view) == ([("two cats", _TWO_CATS_SAID)], "two cats")


def _reopened_while_asking(qtbot, tmp_path, answer_now, *, unanswered=False):
    view, _exchange = _asking_for_two_cats(qtbot, tmp_path, answer_once=answer_now,
                                           unanswered=unanswered)
    pane = view.generate_pane
    pane._close_subtab(pane.indexOf(pane.current_generate_tab()))
    view._on_thumbnail_clicked("orig")
    exchange = pane.current_generate_tab()._param_form.request_exchange()
    assert (exchange.turns(), exchange._line.isEnabled()) == ([("two cats", "")], False)
    return view, exchange


def test_a_requests_answer_reaches_the_tab_that_reopened_its_image_while_it_was_asked(
        qtbot, tmp_path):
    answer_now = threading.Event()
    view, exchange = _reopened_while_asking(qtbot, tmp_path, answer_now)

    answer_now.set()
    until(exchange._line.isEnabled)

    assert _request_turns_shown(view) == ([("two cats", _TWO_CATS_SAID)], "two cats")


def test_a_request_left_unanswered_frees_the_tab_that_reopened_its_image_while_it_was_asked(
        qtbot, tmp_path):
    answer_now = threading.Event()
    view, exchange = _reopened_while_asking(qtbot, tmp_path, answer_now, unanswered=True)

    answer_now.set()
    until(exchange._line.isEnabled)

    assert _request_turns_shown(view) == ([], "a cat")
    assert exchange._status.text() == "couldn't work that into the prompts"


def test_the_image_a_request_made_lists_the_request_when_it_lands(qtbot, tmp_path):
    view = _tab_asked_for_two_cats(qtbot, tmp_path)
    view._on_generate_requested("sdxl_t2i", [{"seed": 9, "positive_prompt": "two cats"}])
    (job,) = view._live_jobs.values()

    _finish_reroll(view, job)

    assert _request_turns_shown(view) == ([("two cats", _TWO_CATS_SAID)], "two cats")


def test_a_run_generated_with_no_request_records_none(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("orig")

    view._on_generate_requested("sdxl_t2i", [{"seed": 9, "positive_prompt": "a dog"}])

    (job,) = view._live_jobs.values()
    assert db.get_request(job.prompt_id) is None


def test_generate_request_over_a_duplicate_re_rolls_without_asking(qtbot, tmp_path):
    db = _seeded_db(tmp_path, seed=42)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()

    view._on_generate_requested("sdxl_t2i", [{"seed": 42, "positive_prompt": "a cat"}])

    job = next(iter(view._live_jobs.values()))
    assert job.workflow.name == "sdxl_t2i"
    assert job.params["seed"] != 42


def test_generate_from_a_tab_back_on_its_videos_own_seeds_draws_a_fresh_one(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    db.insert_generation(NewGeneration(
        prompt_id="vid", workflow_name="wan22_i2v", workflow_version="v002",
        params_json=json.dumps({"positive_prompt": "dance", "input_image": "frame.png",
                                "noise_seed": 22, "audio_seed": 33}),
        workflow_json="{}"))
    db.update_generation("vid", status="completed", output_files=json.dumps(
        [{"filename": "vid.mp4", "subfolder": "video"}]))
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    tab = _front_panel(view)
    tab._viewport.show_media = MagicMock()
    tab.show_saved_generation(db.get_generation("vid"), [])
    tab._param_form.set_seed_random(False)

    tab._on_generate()

    job = next(iter(view._live_jobs.values()))
    assert job.params["noise_seed"] != 22, (
        "saved before its workflow gained its later settings, this video matches no saved row "
        "key for key, so nothing but the tab's own promise of a random seed draws a fresh one")


def test_generate_request_without_a_duplicate_launches_straight_away(qtbot, tmp_path):
    db = _seeded_db(tmp_path, seed=42)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()

    view._on_generate_requested("sdxl_t2i", [{"seed": 999, "positive_prompt": "a novel prompt"}])

    job = next(iter(view._live_jobs.values()))
    assert job.params["seed"] == 999


def test_a_press_for_several_puts_every_one_in_its_folder_at_once(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()
    tab._workflow_dropdown.setCurrentIndex(tab._workflow_dropdown.findData("sdxl_t2i"))
    tab._how_many.set_how_many(4)

    tab._on_generate()

    (folder,) = view._jobs.jobs_by_folder.values()
    assert len({job.params["seed"] for job in folder}) == 4
    client.interrupt.assert_not_called()
    assert len(tab.launched_runs()) == 4
    assert tab._generate_btn.isEnabled() is False



def test_the_genau_lane_runs_looping_settings(qtbot, tmp_path, monkeypatch):
    view = _genau_view(qtbot, tmp_path)

    view.combine.generate_category("img", "alpha", action_settings.GENAU)

    job = next(iter(view._live_jobs.values()))
    assert job.workflow.name == "wan22_flf2v_loop"
    assert job.params["input_image"] == "sdxl_pick.png [output]"


def test_the_view_asks_the_video_lane_unless_told_otherwise(qtbot, tmp_path, monkeypatch):
    view = _genau_view(qtbot, tmp_path)
    asked = []

    def spy(category, candidates, intent=action_settings.VIDEO):
        asked.append(intent)
        return "vid"

    monkeypatch.setattr(combine_controller.action_settings, "most_used_video", spy)

    view.combine.generate_category("img", "dancing")
    view.combine.generate_category("img", "dancing", action_settings.GENAU)

    assert asked == [action_settings.VIDEO, action_settings.GENAU]


def test_a_pressed_generate_leaves_its_clip_in_the_gallery(qtbot, tmp_path, monkeypatch):
    view = _genau_view(qtbot, tmp_path)
    kept_on_disk(view._db, view._db.get_generation("loop"), tmp_path / "flf2v_loop_1.mp4")
    sent = handed_to_evolver(monkeypatch)

    view.combine.generate_category("img", "alpha", action_settings.GENAU)
    job = next(iter(view._live_jobs.values()))
    assert view._db.get_generation(job.prompt_id)["genau_requested_at"] is None

    view._on_reroll_finished("k", "loop")
    assert sent == []
    assert view._db.get_generation("loop")["genau_exported_at"] is None


def test_a_tabs_generate_goes_off_the_moment_its_folder_is_making_one(qtbot, tmp_path):
    db = _seeded_db(tmp_path, seed=42)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()
    tab._workflow_dropdown.setCurrentIndex(tab._workflow_dropdown.findData("sdxl_t2i"))
    assert tab._generate_btn.isEnabled() is True
    config = tab.current_config()

    view._on_generate_requested(config.workflow_name, [config.params])

    assert tab._generate_btn.isEnabled() is False, (
        "the user's rule: one item at a time per folder. The press that starts a run takes the "
        "button with it, so the second half of a double-click lands on nothing")


def test_a_second_press_into_a_folder_already_making_one_makes_nothing(qtbot, tmp_path):
    db = _seeded_db(tmp_path, seed=42)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()
    tab._workflow_dropdown.setCurrentIndex(tab._workflow_dropdown.findData("sdxl_t2i"))
    config = tab.current_config()

    view._on_generate_requested(config.workflow_name, [config.params])
    view._on_generate_requested(config.workflow_name, [config.params])

    assert len(view._jobs.all_jobs) == 1


def test_only_a_settings_folder_has_generations_to_rewrite(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()

    assert GalleryView._modify_batch_rows(_image_workflow(view._tree).data(0, _GROUP_ROLE)) == []


def test_the_tile_counts_a_run_for_every_image_with_or_without_a_thumbnail(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path, seeds=(7, 8, 9)), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    _request_tile(view).clicked.emit()

    tab = view.generate_pane.current_generate_tab()
    assert tab._modify_batch.count == 3


def test_opening_a_folders_prompt_in_a_tab_puts_the_run_down_as_the_selection(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _running_reroll(view)
    assert view._selected_reroll_key is not None

    _request_tile(view).clicked.emit()

    assert view._selected_reroll_key is None


def test_a_rewrite_that_comfyui_refuses_for_one_image_still_sends_the_rest(qtbot, tmp_path):
    client = _reroll_client()
    sent = []

    def refusing_the_first(payload, prompt_id):
        sent.append(prompt_id)
        if len(sent) == 1:
            raise ConnectionError("made-up refusal")
        return prompt_id

    client.submit_job = refusing_the_first
    db = _folder_db(tmp_path, seeds=(7, 8, 9))
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    _rewritten(view, key)

    assert len(db.list_requests()) == 2


def test_a_rewrite_of_a_sparsely_recorded_image_keeps_its_own_seed_not_the_tabs(qtbot, tmp_path):
    db = Database(tmp_path / "sparse.db")
    db.insert_generation(NewGeneration(
        prompt_id="sparse", workflow_name="sdxl_t2i", workflow_version=_SDXL.version,
        positive_prompt="a cat", negative_prompt="", seed=5,
        params_json=json.dumps({"positive_prompt": "a cat"}), workflow_json="{}"))
    db.update_generation("sparse", status="completed",
                         output_files=json.dumps([{"filename": "a.png", "subfolder": ""}]))
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    view._on_modify_batch_requested(key, "sdxl_t2i", {"positive_prompt": "a dog", "seed": 123456})

    (job,) = view._jobs.all_jobs
    assert job.params["seed"] != 123456


def test_a_rewrite_lands_in_the_folder_of_its_words_on_the_workflows_defaults(qtbot, tmp_path):
    view = GalleryView(_folder_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    view._on_modify_batch_requested(key, "sdxl_t2i", {"positive_prompt": "a dog"})

    assert list(view._jobs.jobs_by_folder) == [view.library.folder_key_for(
        "sdxl_t2i", dict(_SDXL.default_params(), positive_prompt="a dog"))]


def test_populate_switched_on_over_a_folder_already_making_one_stays_on(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    _new_tile(view).add_requested.emit()

    view._toggle_populate(True)

    assert view._populate.is_active(key)


def test_populate_switched_on_over_a_folders_experiment_carries_on_when_it_lands(
        qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._jobs.start_prepared(key, _SDXL, dict(_SDXL.default_params(), positive_prompt="a cat"),
                              source=GenerationSource.EXPERIMENT)
    experiment = view._live_jobs[key]
    view._toggle_populate(True)

    client.job_completed.emit(experiment.prompt_id, _REROLL_HISTORY)

    assert view._populate.is_active(key)
    assert key in view._live_jobs, (
        "Populate switched on while an experiment was being made there launched nothing of "
        "its own, so the experiment landing is its turn to launch, or the switch stays lit "
        "with nothing running")


def test_populate_that_could_not_launch_forgets_the_settings_it_read(qtbot, tmp_path):
    client = _reroll_client()

    def refusing(payload, prompt_id):
        raise ConnectionError("made-up refusal")

    client.submit_job = refusing
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    view._toggle_populate(True)

    assert view._populate_settings == {}


def test_populate_ending_forgets_the_settings_it_ran_on(qtbot, tmp_path):
    view = GalleryView(_seeded_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    assert key in view._populate_settings

    view._toggle_populate(False)

    assert view._populate_settings == {}


def test_watching_populate_the_next_variation_is_the_selection_not_a_saved_item(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._toggle_populate(True)
    _click_the_running_tile(view)

    client.job_completed.emit(view._live_jobs[key].prompt_id, _REROLL_HISTORY)

    assert view.selected_generation() is None
    assert view.selected_prompt_ids() == []


def test_a_seed_re_roll_into_a_folder_already_making_one_starts_nothing(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_seeded_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    _new_tile(view).add_requested.emit()
    asked = []
    view._jobs.reroll_image_seed = lambda *args: asked.append(args)

    view._reroll_item_seed("orig", "image")

    assert asked == []


def _a_portrait_launch_while_landscape_is_browsed(qtbot, tmp_path):
    db = _seeded_db(tmp_path)
    tall = dict(_SDXL.default_params(), positive_prompt="a standing one", width=720, height=1280)
    db.insert_generation(NewGeneration(
        prompt_id="tall", workflow_name="sdxl_t2i", workflow_version=_SDXL.version,
        positive_prompt="a standing one", negative_prompt="", seed=3,
        params_json=json.dumps(tall), workflow_json="{}"))
    db.update_generation("tall", status="completed",
                         output_files=json.dumps([{"filename": "sdxl_tall.png", "subfolder": ""}]))
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_top_level(view._tree)["All"])
    params = dict(_SDXL.default_params(), positive_prompt="a tall one", width=720, height=1280)
    key = view.library.folder_key_for("sdxl_t2i", params)
    view._jobs.start_prepared(key, _SDXL, params)
    return view, key


def test_a_launch_in_a_portrait_folder_is_shown_on_that_side_whichever_is_browsed(qtbot, tmp_path):
    view, key = _a_portrait_launch_while_landscape_is_browsed(qtbot, tmp_path)

    assert view._launched_side(key) == PORTRAIT


def test_a_revealed_launch_parks_on_the_latest_that_holds_its_in_flight_tile(qtbot, tmp_path):
    view, key = _a_portrait_launch_while_landscape_is_browsed(qtbot, tmp_path)

    view.reveal_launch(key)

    assert view._jobs.job_for(key).prompt_id in view._gallery_pane._inflight_tiles, (
        "a run just launched is revealed on the geometry its asked size says, since it has no "
        "result to measure yet, read the same way its in-flight tile is filed between the "
        "two Latest collections, or the view parks on the Latest collection that does not "
        "hold the run's tile")


def test_an_experiment_landing_where_a_combine_was_revealed_leaves_the_reveal_waiting(
        qtbot, tmp_path):
    view, key = _a_portrait_launch_while_landscape_is_browsed(qtbot, tmp_path)
    view._db.insert_generation(NewGeneration(
        prompt_id="e1", workflow_name="sdxl_t2i", workflow_version=_SDXL.version,
        positive_prompt="a tall one", negative_prompt="", seed=8, params_json="{}",
        workflow_json="{}", source=GenerationSource.EXPERIMENT))
    view.reveal_launch(key)
    standing_on = view.selected_folder_key()

    view._on_reroll_finished(key, "e1")

    assert (view.selected_folder_key(), view._pending_combine_key) == (standing_on, key), (
        "a background experiment that lands moves nothing on screen, so it spends no "
        "combine's reveal")
