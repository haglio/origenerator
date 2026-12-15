from __future__ import annotations

import json

import pytest
from PySide6.QtCore import (
    QPoint,
    Qt,
)
from PySide6.QtWidgets import (
    QPushButton,
)

from origenerator import (
    gallery,
)
from origenerator.db import Database, NewGeneration
from origenerator.gallery.collection import (
    ALL_ITEMS_KEY,
    EXPERIMENTS_KEY,
    FAVORITES_KEY,
    TRASH_KEY,
)
from origenerator.gallery_edits import GalleryEdits
from origenerator.gui import corner_buttons
from origenerator.gui import gallery_view as gallery_view_module
from origenerator.gui import generate_tab as generate_tab_module
from origenerator.gui.enhance_controller import NOTHING_LEFT_TO_ENHANCE
from origenerator.gui.enhancements import _AddRow, _PendingRow, _VersionRow
from origenerator.gui.gallery_view import GalleryView
from origenerator.trash import Trash
from tests.gallery_view_support import (
    _ENHANCE_HISTORY,
    _SDXL,
    FakeActions,
    _click_off,
    _collection,
    _enhanceable_db,
    _enhanced_in_place,
    _image_workflow,
    _menu_offering,
    _open_all_items,
    _png_bytes,
    _reroll_client,
    _select_first_leaf,
    _set_enhance,
    held_off_the_window_thread,
    land,
)
from tests.places_support import places_in
from tests.real_db import keep_on_disk, keep_rows_on_disk
from tests.slideshow_hud_support import funestra_of, press_key_on


def test_the_enhance_panes_button_lives_on_but_goes_dark_with_nothing_awaiting(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    _click_off(view)
    assert not view.enhance.pane._enhance_button.isHidden()
    assert view.enhance.pane._enhance_button.isEnabled()
    assert "1 not-yet-enhanced image" in view.enhance.pane._enhance_button.toolTip()

    db.insert_generation(NewGeneration(
        prompt_id="e0", workflow_name="image_enhance", workflow_version="v001",
        params_json=json.dumps({"input_image": "image/sdxl_t2i_g0.png [output]"}),
        workflow_json="{}",
    ))
    db.update_generation("e0", status="completed",
                         output_files=json.dumps([{"filename": "image_enhance_e0.png"}]))
    view.refresh()
    key = gallery.settings_folder_key(db.get_generation("g0"))
    view._tree.setCurrentItem(view.toc.item_for(key))
    assert not view.enhance.pane._enhance_button.isHidden(), (
        "a button that vanishes is one the user has to go looking for")
    assert not view.enhance.pane._enhance_button.isEnabled()
    assert view.enhance.pane._enhance_button.toolTip() == NOTHING_LEFT_TO_ENHANCE


def test_enhance_all_never_stops_one_of_its_own_images_for_the_next(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_enhanceable_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    view.enhance._enhance_all()

    client.interrupt.assert_not_called()
    client.submit_job.assert_called_once()


def test_enhance_all_queues_every_image_in_the_folder(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_enhanceable_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    view.enhance._enhance_all()

    jobs = view._jobs.all_jobs
    assert len(jobs) == 2
    assert {j.workflow.name for j in jobs} == {"image_enhance"}
    assert all(j.params["input_image"].startswith("image/sdxl_t2i_g") for j in jobs)
    assert {j.params["positive_prompt"] for j in jobs} == {"a cat"}

    running = next(j for j in jobs if j.prompt_id == view._jobs.queue_order[0])
    waiting = next(j for j in jobs if j is not running)
    client.job_completed.emit(running.prompt_id, _ENHANCE_HISTORY)

    assert [j.prompt_id for j in view._jobs.all_jobs] == [waiting.prompt_id]
    assert view._db.get_generation(running.prompt_id) is None
    (upgraded,) = [r for r in view._db.list_generations() if r.get("original_files")]
    files = gallery.row_output_files(upgraded)
    assert files[0]["filename"] == "image_enhance_00001_.png"
    assert files[1]["filename"] == f"sdxl_t2i_{upgraded['prompt_id']}.png"
    assert gallery.is_enhanced_row(upgraded)


def test_a_finished_enhancement_reaches_the_open_tabs_version_list(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_enhanceable_db(tmp_path, count=1), client=client)
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("g0")
    tab = view.generate_pane.current_generate_tab()
    assert len(tab._enhancements._host.findChildren(_VersionRow)) == 1
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs

    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)

    rows = tab._enhancements._host.findChildren(_VersionRow)
    assert len(rows) == 2
    assert not tab._enhancements._host.findChildren(_PendingRow)
    assert tab.displayed_row()["prompt_id"] == "g0"


def test_a_finished_enhancement_leaves_a_tab_on_another_image_alone(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_enhanceable_db(tmp_path, count=2), client=client)
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("g1")
    tab = view.generate_pane.current_generate_tab()
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs

    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)

    assert tab.displayed_row()["prompt_id"] == "g1"
    assert len(tab._enhancements._host.findChildren(_VersionRow)) == 1


def test_a_queue_rows_shield_keeps_its_run_going_for_the_image_asked_for_after_it(
        qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_enhanceable_db(tmp_path), client=client)
    qtbot.addWidget(view)
    view.refresh()
    view.enhance_items(["g0"])
    (first,) = view._jobs.all_jobs
    client.progress.emit(first.prompt_id, "s", 1, 10)
    view.job_queue.update()

    view.job_queue.view.rows()[0]._shield.click()
    view.enhance_items(["g1"])

    client.interrupt.assert_not_called()
    assert view._jobs.queue_order[0] == first.prompt_id


def _cancel_from_the_queue(view, job):
    view.job_queue.update()
    (queued,) = view.job_queue.view.rows()
    queued._cancel.click()


def _cancel_from_the_images_menu(view, job):
    view.enhance.cancel_for([view._db.get_generation("g0")])


def _cancel_from_the_bar_on_the_images_tile(view, job):
    view.run_item_action("g0", corner_buttons.CANCEL_ENHANCE)


def _fail_on_comfyui(view, job):
    view._client.job_error.emit(job.prompt_id, "boom")


@pytest.mark.parametrize("end_unfinished", [
    _cancel_from_the_queue, _cancel_from_the_images_menu,
    _cancel_from_the_bar_on_the_images_tile, _fail_on_comfyui])
def test_an_enhancement_that_ends_unfinished_leaves_its_tab_as_before_the_press(
        qtbot, tmp_path, monkeypatch, end_unfinished):
    output_dir = tmp_path / "output"
    (output_dir / "image").mkdir(parents=True)
    image = output_dir / "image" / "sdxl_t2i_g0.png"
    image.write_bytes(_png_bytes())
    monkeypatch.setattr(generate_tab_module, "OUTPUT_PLACES", places_in(output_dir))
    client = _reroll_client()
    view = GalleryView(_enhanceable_db(tmp_path, count=1), client=client)
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("g0")
    tab = view.generate_pane.current_generate_tab()
    (plus,) = tab._enhancements._host.findChildren(_AddRow)
    qtbot.mouseClick(plus, Qt.MouseButton.LeftButton)
    (job,) = view._jobs.all_jobs
    client.preview_image.emit(job.prompt_id, _png_bytes())

    end_unfinished(view, job)

    assert not tab._enhancements._host.findChildren(_PendingRow)
    assert tab._enhancements._host.findChildren(_AddRow)
    assert not tab._viewport._live
    assert tab._viewport.is_showing_any([image])


def _deleting_versions_in(view, db):
    view._edits.delete_versions = lambda row, filenames: db.update_generation(
        row["prompt_id"], **gallery.remove_versions(row, filenames)) or True


def test_binning_a_version_reaches_a_tab_on_that_image_that_is_not_in_front(qtbot, tmp_path):
    client = _reroll_client()
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=client, actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("g0")
    first_tab = view.generate_pane.current_generate_tab()
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)
    assert len(first_tab._enhancements._host.findChildren(_VersionRow)) == 2
    view.generate_pane.pin_current_tab()
    view.generate_pane.open_config("sdxl_t2i", {"positive_prompt": "a dog"})
    assert view.generate_pane.current_generate_tab() is not first_tab
    _deleting_versions_in(view, db)

    first_tab.versions_delete_requested.emit("g0", ["image_enhance_00001_.png"])

    assert len(first_tab._enhancements._host.findChildren(_VersionRow)) == 1


def test_binning_a_version_tells_the_slideshows_what_the_image_has_left(qtbot, tmp_path):
    client = _reroll_client()
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=client, actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)
    _deleting_versions_in(view, db)
    told = []
    view.slideshows.note_versions_deleted = told.append

    view.generate_pane.current_generate_tab().versions_delete_requested.emit("g0", ["image_enhance_00001_.png"])

    assert [(row["prompt_id"], "image_enhance_00001_.png" in row["output_files"]) for row in told] == [
        ("g0", False), ("g0", False)], "told at the press, and again once the library has it"


def test_an_undone_delete_of_a_version_puts_it_back_in_the_tab_at_the_press(
        qtbot, tmp_path, monkeypatch):
    client = _reroll_client()
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=client, actions=GalleryEdits(
        db, places_in(tmp_path), Trash(tmp_path / "trash")))
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("g0")
    tab = view.generate_pane.current_generate_tab()
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)

    def versions_listed():
        return len(tab._enhancements._host.findChildren(_VersionRow))

    listed = [versions_listed()]
    tab.versions_delete_requested.emit("g0", ["image_enhance_00001_.png"])
    listed.append(versions_listed())
    held_off_the_window_thread(view, monkeypatch)
    view._undo()

    assert [*listed, versions_listed()] == [2, 1, 2]


class FakeChoosingFixes:
    def __init__(self):
        self.asked: list = []

    def change(self, *asked) -> None:
        self.asked.append(("change", *asked))

    def settle(self) -> None:
        self.asked.append("settle")

    def close(self) -> None:
        self.asked.append("close")


def test_a_change_made_to_a_fix_on_an_enhancements_row_goes_to_the_choosing_of_fixes(
        qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_enhanceable_db(tmp_path, count=1), client=client, actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("g0")
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)
    asked = []
    view.choosing_fixes._fixes.change = lambda row, *change: asked.append(
        (row["prompt_id"], *change))

    view.generate_pane.current_generate_tab()._enhancements.fix_change_requested.emit(
        0, "faces", "on", False)

    assert asked == [("g0", "image_enhance_00001_.png", "faces", "on", False)]


def test_making_an_enhancement_again_first_records_the_fixes_just_chosen(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_enhanceable_db(tmp_path, count=1), client=client, actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("g0")
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)
    settled_with = []
    view.choosing_fixes._fixes.settle = lambda: settled_with.append(len(view._jobs.all_jobs)) or []

    view.generate_pane.current_generate_tab().enhance_again_requested.emit(
        "g0", "image_enhance_00001_.png")

    assert settled_with == [0], (
        "a Re-enhance pressed straight after a click would leave out what the record said, "
        "never what the screen showed")
    assert len(view._jobs.all_jobs) == 1


def _with_two_versions(db):
    db.update_generation("g0", output_files=json.dumps([
        {"filename": name, "subfolder": "image", "type": "output"}
        for name in ("sdxl_t2i_g0.png", "made_up_enhanced_g0.png")]))
    return db


def test_deleting_a_version_first_records_the_fixes_just_chosen(qtbot, tmp_path):
    view = GalleryView(_with_two_versions(_enhanceable_db(tmp_path, count=1)),
                       client=_reroll_client(), actions=FakeActions())
    qtbot.addWidget(view)
    view.choosing_fixes = FakeChoosingFixes()
    deleted = []
    view._edits.delete_versions = lambda row, filenames: deleted.append(
        view.choosing_fixes.asked[:]) or True

    view.delete_versions("g0", ["made_up_enhanced_g0.png"])

    assert deleted == [["settle"]], (
        "the record a version is deleted from would lack the fixes the screen already shows")


def test_deleting_a_version_reads_the_library_off_the_window_thread(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(_with_two_versions(_enhanceable_db(tmp_path, count=1)),
                       client=_reroll_client(), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    held = held_off_the_window_thread(view, monkeypatch)
    shown = []
    monkeypatch.setattr(view.generate_pane, "refresh_displayed",
                        lambda row, image_rows: shown.append(row["prompt_id"]))

    view.delete_versions("g0", ["made_up_enhanced_g0.png"])
    assert shown == ["g0"]
    land(held)

    assert shown == ["g0", "g0"]


def test_a_deleted_version_leaves_the_tab_before_its_file_moves(qtbot, tmp_path, monkeypatch):
    view = GalleryView(_with_two_versions(_enhanceable_db(tmp_path, count=1)),
                       client=_reroll_client(), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    later = []
    monkeypatch.setattr(view, "_after_painting", later.append)
    edited, shown = [], []
    monkeypatch.setattr(view._edits, "delete_versions",
                        lambda row, filenames: edited.append(filenames) or True)
    monkeypatch.setattr(view.generate_pane, "refresh_displayed", lambda row, image_rows: shown.append(
        [f["filename"] for f in json.loads(row["output_files"])]))

    view.delete_versions("g0", ["made_up_enhanced_g0.png"])

    assert (edited, shown) == ([], [["sdxl_t2i_g0.png"]])
    later.pop()()
    assert edited == [["made_up_enhanced_g0.png"]]


def test_closing_the_window_records_the_fixes_just_chosen(qtbot, tmp_path):
    view = GalleryView(_enhanceable_db(tmp_path, count=1), client=_reroll_client())
    qtbot.addWidget(view)
    view.choosing_fixes = FakeChoosingFixes()

    view.close()

    assert view.choosing_fixes.asked == ["close"]


def test_enhance_items_queues_the_picked_images(qtbot, tmp_path):
    view = GalleryView(_enhanceable_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()

    view.enhance_items(["g0", "g1"])

    jobs = view._jobs.all_jobs
    assert len(jobs) == 2
    assert {j.workflow.name for j in jobs} == {"image_enhance"}


def test_the_enhance_panes_button_is_aimed_and_pressed_at_what_awaits_in_the_folder(qtbot, tmp_path):
    view = GalleryView(_enhanceable_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    button = view.enhance.pane._enhance_button

    assert button.isEnabled()
    assert button.toolTip() == view.enhance.offer().tip

    button.click()

    assert view._jobs.all_jobs
    assert {job.workflow.name for job in view._jobs.all_jobs} == {"image_enhance"}


def test_enhance_pane_stays_up_wherever_you_are(qtbot, tmp_path):
    view = GalleryView(_enhanceable_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    assert not view.enhance.pane.isHidden()

    for item in (_image_workflow(view._tree), _collection(view, ALL_ITEMS_KEY),
                 _collection(view, FAVORITES_KEY), _collection(view, EXPERIMENTS_KEY),
                 _collection(view, TRASH_KEY)):
        view._tree.setCurrentItem(item)
        assert not view.enhance.pane.isHidden()


def test_the_enhance_panel_shows_in_the_collections_what_it_shows_on_a_folder(qtbot, tmp_path):
    view = GalleryView(_enhanceable_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    view.enhance.pane._steps.setValue(33)

    for which in (ALL_ITEMS_KEY, FAVORITES_KEY, EXPERIMENTS_KEY):
        view._tree.setCurrentItem(_collection(view, which))
        assert view.enhance.pane.settings().params["enhance_steps"] == 33, (
            "the enhancement settings are the app's, not a folder's, so they follow the user into "
            "the collections as they were on the folder")


def test_the_panel_opens_on_the_settings_the_session_left(qtbot, tmp_path):
    view = GalleryView(_enhanceable_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    _set_enhance(view, auto=True, params={"enhance_scale": 3.0, "enhance_steps": 42,
                                          "enhance_denoise": 0.4})

    shown = view.enhance.pane.settings()
    assert shown.auto is True
    assert shown.params["enhance_scale"] == 3.0
    assert shown.params["enhance_steps"] == 42
    assert gallery.EnhanceSettings.parse(view.enhance.settings_json()).auto is True


def test_editing_the_panel_takes_effect_at_once(qtbot, tmp_path):
    view = GalleryView(_enhanceable_db(tmp_path), client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)

    view.enhance.pane._steps.setValue(33)

    assert gallery.EnhanceSettings.parse(
        view.enhance.settings_json()
    ).params["enhance_steps"] == 33


def test_enhance_all_runs_at_the_panels_settings(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _set_enhance(view, params={"enhance_scale": 1.5, "enhance_steps": 44,
                               "enhance_denoise": 0.3})
    _select_first_leaf(view)

    view.enhance._enhance_all()

    (job,) = view._live_jobs.values()
    assert job.params["enhance_scale"] == 1.5
    assert job.params["enhance_steps"] == 44
    assert job.params["enhance_denoise"] == 0.3


def test_a_single_enhance_runs_at_the_same_settings_from_anywhere(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _set_enhance(view, params={"enhance_steps": 51})

    view.enhance_items(["g0"])

    (job,) = view._live_jobs.values()
    assert job.params["enhance_steps"] == 51


def test_auto_enhance_claims_a_newly_generated_image(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _set_enhance(view, auto=True, params={"enhance_steps": 27})

    view._on_reroll_finished(gallery.settings_folder_key(db.get_generation("g0")), "g0")

    (job,) = view._live_jobs.values()
    assert job.workflow.name == "image_enhance"
    assert job.params["enhance_steps"] == 27


def test_auto_enhance_leaves_a_new_image_alone_with_the_tick_off(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()

    view._on_reroll_finished(gallery.settings_folder_key(db.get_generation("g0")), "g0")

    assert view._live_jobs == {}


def test_a_reroll_never_inherits_the_enhancement_of_what_it_varies(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    db.set_params_json("g0", json.dumps(dict(
        _SDXL.default_params(), positive_prompt="a cat", seed=0, enhance=True)))
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)

    view._start_reroll(key)

    (job,) = view._live_jobs.values()
    assert job.params["enhance"] is False


def test_a_running_enhance_shows_in_the_strip_of_the_tab_showing_that_image(qtbot,
                                                                            tmp_path):
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()
    row = db.get_generation("g0")
    tab.show_saved_generation(row, view.library.reading.image_rows)

    view.enhance_items(["g0"])

    assert tab._enhancements._host.findChildren(_PendingRow)
    (job,) = view._live_jobs.values()
    view._client.preview_image.emit(job.prompt_id, b"a frame")
    status, frame, params = tab._pending_enhancement
    assert (status, frame) == ("running", b"a frame")
    assert gallery.describe_enhance_params(params).startswith("2x · 20 steps · 0.15 redraw")

    view.enhance_items(["g1"])
    assert tab._pending_enhancement == ("queued", None, params)


def test_each_tab_reads_its_own_image_out_of_a_batch_of_enhances(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    first = view.generate_pane.current_generate_tab()
    first.show_saved_generation(db.get_generation("g0"), view.library.reading.image_rows)
    second = view.generate_pane._add_subtab()
    second.show_saved_generation(db.get_generation("g1"), view.library.reading.image_rows)

    view.enhance_items(["g0", "g1"])

    leader, follower = view._jobs.all_jobs
    assert [j.workflow.name for j in (leader, follower)] == \
        ["image_enhance", "image_enhance"]
    assert len(view._jobs.jobs) == 1
    assert view.enhance.run_of(db.get_generation("g1")).status == "queued"

    view._client.preview_image.emit(leader.prompt_id, b"a frame")
    assert first._pending_enhancement == ("running", b"a frame", leader.params)
    assert second._pending_enhancement == ("queued", None, follower.params)


def test_a_running_enhance_also_streams_onto_the_images_own_tile(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    assert view._gallery_pane._thumb_widgets["g0"]._enhancing is None

    view.enhance_items(["g0"])

    tile = view._gallery_pane._thumb_widgets["g0"]
    assert tile._enhancing is not None, (
        "the Gallery pane is where the user is looking while a folder enhances itself, so the "
        "run streams onto the image's own tile there too")
    assert view._gallery_pane._thumb_widgets["g1"]._enhancing is None

    (job,) = view._jobs.all_jobs
    view._client.preview_image.emit(job.prompt_id, _png_bytes())
    tile = view._gallery_pane._thumb_widgets["g0"]
    assert tile._image_label.pixmap() is not None
    assert not tile._image_label.pixmap().isNull()

    view._jobs._jobs.clear()
    view.enhance.reconcile()
    assert tile._enhancing is None


def test_an_enhancing_tiles_bar_names_a_step_that_sends_no_frame(qtbot, tmp_path, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    db = _enhanceable_db(tmp_path, count=1)
    keep_on_disk(db)
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    upscale = next(node for node, step in job._stages.items() if step == "Upscale")

    client.node_executing.emit(job.prompt_id, upscale)
    client.progress.emit(job.prompt_id, upscale, 1, 4)
    view._poll()

    assert view._gallery_pane._thumb_widgets["g0"]._enhancing.stage == "Upscale", (
        "the Job Queue names the Upscale step, and the image's tile in the Gallery is the same "
        "run, so its bar says the same though the step sends no frame")


def test_right_clicking_an_enhancing_tile_offers_to_cancel_the_enhancement(
        qtbot, tmp_path, monkeypatch):
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    view.enhance_items(["g0"])
    (_job,) = view._jobs.all_jobs
    assert view._gallery_pane._thumb_widgets["g0"]._enhancing is not None
    labels = _menu_offering(monkeypatch, pick="Cancel")

    view._gallery_pane._thumbnail_context_menu("g0", QPoint(0, 0))

    assert "Cancel 1 enhancement" in labels[0], (
        "an enhancement gets no tile of its own, it shows on the tile of the image it improves, so "
        "that tile's menu is the only thing in the middle column that can be asked to stop it")
    assert view._jobs.all_jobs == []
    assert db.get_generation("g0") is not None
    assert view._gallery_pane._thumb_widgets["g0"]._enhancing is None


def test_canceling_one_enhancement_leaves_the_others_alone(
        qtbot, tmp_path, monkeypatch):
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    view.enhance_items(["g0", "g1"])
    leader, follower = view._jobs.all_jobs
    _menu_offering(monkeypatch, pick="Cancel")

    view._gallery_pane._thumbnail_context_menu("g1", QPoint(0, 0))

    assert view._jobs.all_jobs == [leader]
    assert follower not in view._jobs.all_jobs


def test_a_tile_with_nothing_in_flight_offers_no_cancel(qtbot, tmp_path, monkeypatch):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    labels = _menu_offering(monkeypatch)

    view._gallery_pane._thumbnail_context_menu("g0", QPoint(0, 0))

    assert not any(label.startswith("Cancel") for label in labels[0])


def test_a_running_enhance_gets_no_tile_of_its_own_on_latest(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()

    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    view.refresh()
    _open_all_items(view)

    assert job.prompt_id not in view._gallery_pane._inflight_tiles
    assert view._gallery_pane._thumb_widgets["g0"]._enhancing is not None
    assert view.job_queue.view.keys() == [job.prompt_id]


def test_enhancing_an_image_lifts_its_tile_to_the_top_of_latest(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=3)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _open_all_items(view)
    assert view.listed_prompt_ids() == ["g2", "g1", "g0"]

    view.enhance_items(["g0"])
    view.refresh()

    assert view.listed_prompt_ids() == ["g0", "g2", "g1"], (
        "the run shows only on the tile of the image it improves, which can have been made a "
        "thousand tiles ago; what is being done to an image is the newest thing about it")
    assert view._gallery_pane._thumb_widgets["g0"]._enhancing is not None


def test_an_enhance_still_queued_lends_its_tile_no_frame(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    resting = view._gallery_pane._thumb_widgets["g1"]._image_label.pixmap().toImage()

    view.enhance_items(["g0", "g1"])
    leader, follower = view._jobs.all_jobs
    view._client.preview_image.emit(leader.prompt_id, _png_bytes())

    tiles = view._gallery_pane._thumb_widgets
    assert tiles["g0"]._enhancing is not None
    assert tiles["g1"]._enhancing is not None
    assert not tiles["g0"]._image_label.pixmap().isNull()
    assert follower.state == "idle"
    assert tiles["g1"]._resting_pixmap is None
    assert tiles["g1"]._image_label.pixmap().toImage() == resting, (
        "a tile keeps its own thumbnail until a frame of its run arrives: the base render is "
        "out and worth looking at, which is the point of generating it first")


def test_a_locked_slide_says_queued_until_comfyui_picks_its_run_up(qtbot, tmp_path,
                                                                 monkeypatch):
    db = _enhanceable_db(tmp_path, count=1)
    keep_on_disk(db)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    view.slideshows.start()
    slideshow = view.slideshows.showing
    funestra_of(slideshow.shown)

    press_key_on(slideshow, Qt.Key.Key_Down)

    (job,) = view._jobs.all_jobs
    assert slideshow.hud_item_note == "Enhancement queued"

    view._client.preview_image.emit(job.prompt_id, _png_bytes())

    assert slideshow.hud_item_note == "Enhancing…"
    slideshow.close()


def test_deleting_an_image_cancels_the_enhance_being_made_of_it(qtbot, monkeypatch,
                                                                tmp_path):
    monkeypatch.setattr(gallery_view_module, "OUTPUT_PLACES", places_in(tmp_path / "output", trash=tmp_path / "state" / "trash"))
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view.enhance_items(["g0", "g1"])
    doomed, kept = view._jobs.all_jobs

    view._delete_rows([db.get_generation("g0")])

    assert doomed.state == "canceled", (
        "on a delete the run has nowhere to fold, and left running it would spend minutes "
        "making a file with no original")
    assert db.get_generation(doomed.prompt_id) is None
    assert view._jobs.all_jobs == [kept]


def test_a_re_enhance_is_cancelled_by_deleting_its_image_too(qtbot, monkeypatch,
                                                             tmp_path):
    monkeypatch.setattr(gallery_view_module, "OUTPUT_PLACES", places_in(tmp_path / "output", trash=tmp_path / "state" / "trash"))
    db = _enhanceable_db(tmp_path, count=1)
    db.update_generation(
        "g0",
        output_files=json.dumps([
            {"filename": "image_enhance_e0.png", "subfolder": "image", "type": "output"},
            {"filename": "sdxl_t2i_g0.png", "subfolder": "image", "type": "output"},
        ]),
        original_files=json.dumps([{"filename": "sdxl_t2i_g0.png",
                                    "subfolder": "image", "type": "output"}]),
    )
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    assert "sdxl_t2i_g0.png" in job.params["input_image"]

    view._delete_rows([db.get_generation("g0")])

    assert job.state == "canceled"
    assert view._jobs.all_jobs == []


def test_rejecting_an_experiment_cancels_the_enhance_being_made_of_it(qtbot, monkeypatch,
                                                                      tmp_path):
    monkeypatch.setattr(gallery_view_module, "OUTPUT_PLACES", places_in(tmp_path / "output", trash=tmp_path / "state" / "trash"))
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="g0", workflow_name="sdxl_t2i", workflow_version="v002",
        positive_prompt="a cat", seed=0, workflow_json="{}", source="experiment",
        params_json=json.dumps({"positive_prompt": "a cat", "steps": 30, "seed": 0}),
    ))
    db.update_generation("g0", status="completed",
                         output_files=json.dumps([{"filename": "sdxl_t2i_g0.png",
                                                   "subfolder": "image",
                                                   "type": "output"}]))
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs

    view.trash_generation("g0")

    assert job.state == "canceled", (
        "a rejection keeps the row but takes its files, so nothing is left for a landing "
        "enhance to fold onto, and one that did land would bring a rejected experiment back as "
        "an enhanced image")
    assert view._jobs.all_jobs == []


def test_the_version_lists_delete_trashes_that_level_and_keeps_the_image(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    row = _enhanced_in_place(db)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()
    tab.show_saved_generation(row, view.library.reading.image_rows)

    tab._enhancements.delete_requested.emit([0])

    updated = db.get_generation("g0")
    assert json.loads(updated["output_files"]) == [
        {"filename": "sdxl_t2i_g0.png", "subfolder": "image"}
    ]
    assert not gallery.is_enhanced_row(updated)
    assert view._edits.can_undo()
    assert not view._buttons.undo.isHidden()


def test_pressing_a_versions_trash_can_trashes_that_level_and_the_last_one_has_none(qtbot,
                                                                                tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    row = _enhanced_in_place(db)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()
    tab.show_saved_generation(row, view.library.reading.image_rows)
    enhancement = tab._enhancements._host.findChildren(_VersionRow)[0]

    enhancement.findChild(QPushButton, "deleteButton").click()

    updated = db.get_generation("g0")
    assert json.loads(updated["output_files"]) == [
        {"filename": "sdxl_t2i_g0.png", "subfolder": "image"}
    ]
    assert view._edits.can_undo()
    (original,) = tab._enhancements._host.findChildren(_VersionRow)
    assert original.findChild(QPushButton, "deleteButton") is None


def test_auto_enhance_stops_after_one_pass_rather_than_looping(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    _set_enhance(view, auto=True)

    view._on_reroll_finished(gallery.settings_folder_key(db.get_generation("g0")), "g0")
    (job,) = view._live_jobs.values()
    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)

    assert view._live_jobs == {}
    upgraded = db.get_generation("g0")
    assert gallery.is_enhanced_row(upgraded)
    assert [lvl.label for lvl in gallery.enhancement_versions(upgraded)] == \
        ["Enhancement 1/1", "Original"]


def test_a_tile_wears_an_enhancing_scrim_while_its_run_is_in_flight(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    tile = view._gallery_pane._thumb_widgets["g0"]
    assert tile._enhancing is None

    view.enhance_items(["g0"])
    view._rerender_current_leaf()

    assert view._gallery_pane._thumb_widgets["g0"]._enhancing is not None, (
        "without it a folder generating with auto-enhance on looks like it is turning out plain "
        "images and ignoring the switch")


def test_the_add_tile_enhances_the_image_the_tab_is_showing(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()
    tab.show_saved_generation(db.get_generation("g0"), view.library.reading.image_rows)
    _set_enhance(view, params={"enhance_steps": 29})

    tab._enhancements.enhance_requested.emit()

    (job,) = view._live_jobs.values()
    assert job.workflow.name == "image_enhance"
    assert job.params["enhance_steps"] == 29


def test_a_tab_turned_to_an_image_being_enhanced_shows_that_run(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    tab = view.generate_pane.current_generate_tab()
    tab.show_saved_generation(db.get_generation("g1"), view.library.reading.image_rows)
    view.enhance_items(["g0"])
    assert not tab._enhancements._host.findChildren(_PendingRow)

    tab.show_saved_generation(db.get_generation("g0"), view.library.reading.image_rows)

    assert tab._enhancements._host.findChildren(_PendingRow)


def test_a_tick_tells_a_locked_slide_its_run_began_though_no_frame_has_come(qtbot, tmp_path,
                                                                            monkeypatch):
    keep_rows_on_disk(monkeypatch)
    db = _enhanceable_db(tmp_path, count=1)
    keep_on_disk(db)
    client = _reroll_client()
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    view.slideshows.start()
    slideshow = view.slideshows.showing
    funestra_of(slideshow.shown)
    press_key_on(slideshow, Qt.Key.Key_Down)
    (job,) = view._jobs.all_jobs
    assert slideshow.hud_item_note == "Enhancement queued"

    client.executing_prompts = lambda: [job.prompt_id]
    view._poll()

    assert slideshow.hud_item_note == "Enhancing…"
    slideshow.close()


def test_a_landed_enhancement_retires_the_enhance_panes_button_and_the_tabs_live_row(qtbot, tmp_path):
    client = _reroll_client()
    view = GalleryView(_enhanceable_db(tmp_path, count=1), client=client)
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    tab = view.generate_pane.current_generate_tab()
    assert view.enhance.pane._enhance_button.isEnabled()
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs

    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)

    assert not view.enhance.pane._enhance_button.isEnabled()
    assert tab._pending_enhancement is None
    assert view.enhance._by_prompt == {}


def test_pressing_enhance_leaves_the_image_picked_and_new_settings_offer_another(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=1)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    pane = view._gallery_pane
    pane.apply_selection("g0", Qt.KeyboardModifier.NoModifier)

    view.enhance.enhance_the_selection()

    assert pane.selected_prompt_ids() == ["g0"]
    enhance_pane = view.enhance.pane
    enhance_pane._denoise.setValue(enhance_pane._denoise.value() + 0.1)
    assert enhance_pane._enhance_button.isEnabled()


def test_an_enhancement_that_lands_is_no_longer_told_to_the_slideshows_as_enhancing(
        qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    heard = []
    view.slideshows.note_enhancing = lambda statuses, frames: heard.append(statuses)

    view._client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)
    view.enhance.tell_the_slideshows()

    assert heard[-1] == {}, "the poll tells the slideshows what is enhancing every second"


def test_an_image_auto_enhanced_as_it_lands_leaves_the_folders_enhance_offer_at_once(
        qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=2)
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    _click_off(view)
    _set_enhance(view, auto=True)
    button = view.enhance.pane._enhance_button
    assert button.toolTip().startswith("Enhance 2 not-yet-enhanced images in this folder")

    view._on_reroll_finished(gallery.settings_folder_key(db.get_generation("g0")), "g0")

    assert button.toolTip().startswith("Enhance 1 not-yet-enhanced image in this folder")


def test_an_enhancement_made_again_is_listed_as_a_new_one_and_the_old_one_stays(
        qtbot, tmp_path):
    client = _reroll_client()
    db = _enhanceable_db(tmp_path, count=1)
    actions = FakeActions()
    deleted = []
    actions.delete_versions = (
        lambda row, filenames: deleted.append((row["prompt_id"], list(filenames))) or True)
    view = GalleryView(db, client=client, actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    view.enhance_items(["g0"])
    (job,) = view._jobs.all_jobs
    client.job_completed.emit(job.prompt_id, _ENHANCE_HISTORY)

    view.enhance.enhance_again("g0", "image_enhance_00001_.png")
    (again,) = view._jobs.all_jobs
    client.job_completed.emit(again.prompt_id, {"outputs": {"12": {"images": [
        {"filename": "image_enhance_00002_.png", "subfolder": "image", "type": "output"}]}}})

    assert deleted == []
    assert [f["filename"] for f in gallery.row_output_files(db.get_generation("g0"))] == [
        "image_enhance_00002_.png", "image_enhance_00001_.png", "sdxl_t2i_g0.png"]
