from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import (
    QEvent,
    QPoint,
    Qt,
)
from PySide6.QtGui import (
    QIcon,
    QKeyEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QScrollArea,
)

from origenerator import (
    gallery,
    trash_collection,
)
from origenerator.branch_session import ENV_FLAG
from origenerator.db import Database, NewGeneration
from origenerator.gallery.collection import (
    ALL_ITEMS_KEY,
    TRASH_KEY,
)
from origenerator.gallery.output import resolve_preview as real_resolve_preview
from origenerator.gallery_edits import GalleryEdits
from origenerator.gui import gallery_view as gallery_view_module
from origenerator.gui.corner_buttons import ENHANCE, RESTORE, STAR, TRASH
from origenerator.gui.gallery_view import _GROUP_ROLE, GalleryView
from origenerator.gui.item_tile import ItemTile
from origenerator.trash import Trash
from tests import gestures
from tests.gallery_view_support import (
    _CTRL,
    _NO_MOD,
    FakeActions,
    _alls,
    _answer_confirmation,
    _answer_menu,
    _at,
    _click_beside_the_mark_of,
    _click_off,
    _collection,
    _double_click_slideshow,
    _enhanceable_db,
    _i2v_video,
    _image,
    _image_workflow,
    _key,
    _menu_labels,
    _name_of,
    _open_leaf,
    _pick_by_clicking,
    _right_click,
    _shown_view_with_one_image,
    _top_level,
    _trash_collection_view,
    _trash_db,
    _video_workflow,
    _workflow_rows,
    held_off_the_window_thread,
    land,
)
from tests.places_support import places_in
from tests.qt_exec import faking_exec
from tests.real_db import database_of, keep_rows_on_disk, on_disk
from tests.test_folder_tree import _shown

_SHIFT = Qt.KeyboardModifier.ShiftModifier



def test_the_trash_collection_is_always_reachable(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    view.refresh()

    collection = _alls(view._tree)["Trash"]
    assert collection.text(0) == "Trash"


def test_the_trash_collection_label_counts_what_it_holds(qtbot):
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1)),
                                     ("d2", _image("d2", "a dog", 50, 2))]))
    qtbot.addWidget(view)
    view.refresh()

    assert _shown(_alls(view._tree)["Trash"]) == "(2) Trash"


def test_the_trash_collection_lists_deleted_items_newest_first(qtbot):
    view = GalleryView(_trash_db(held=[("old", _image("old", "a cat", 50, 1)),
                                     ("new", _image("new", "a dog", 50, 2))]))
    qtbot.addWidget(view)
    view.refresh()

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    assert view.listed_prompt_ids() == ["new", "old"]


def test_following_a_link_to_an_item_in_the_trash_opens_the_trash_on_it(qtbot):
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]))
    qtbot.addWidget(view)
    view.refresh()

    view.follow_link("d1")

    assert view._gallery_pane.showing_trash()
    assert view.listed_prompt_ids() == ["d1"]


def test_a_deleted_item_reaches_the_collection_the_moment_it_is_deleted(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="p1", workflow_name="sdxl_t2i",
                         workflow_version="v1", params_json="{}", workflow_json="{}"))
    db.update_generation("p1", status="completed",
                         output_files=json.dumps([{"filename": "a.png", "subfolder": ""}]))
    view = GalleryView(db, actions=GalleryEdits(db, places_in(tmp_path / "out"),
                                                  Trash(tmp_path / "trash")))
    qtbot.addWidget(view)
    view.refresh()

    view._delete_rows([db.get_generation("p1")])

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    assert view.listed_prompt_ids() == ["p1"]


def test_each_trash_tile_offers_restore_and_permanent_delete(qtbot):
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]))
    qtbot.addWidget(view)
    view.refresh()

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    tooltips = [b.toolTip() for b in view._gallery_pane._thumb_widgets["d1"]._controls.buttons()]
    assert any("Restore" in t for t in tooltips)
    assert any("permanently" in t for t in tooltips)


def test_a_trash_tile_is_captioned_like_any_other_tile(qtbot):
    held = _image("d1", "a cat", 50, 1)
    view = GalleryView(_trash_db(held=[("d1", held)]))
    qtbot.addWidget(view)
    view.refresh()

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    caption = view._gallery_pane._thumb_widgets["d1"]._text_label.text()
    assert caption == f"{gallery.folder_id(gallery.settings_folder_key(held))} 000"


def test_an_old_version_the_backfill_sent_to_the_trash_says_so_on_its_tile(qtbot):
    held = {**_image("d1", "a cat", 50, 1), "old_version_of": "the video it was made again as"}
    view = GalleryView(_trash_db(held=[("d1", held)]))
    qtbot.addWidget(view)
    view.refresh()

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    caption = view._gallery_pane._thumb_widgets["d1"]._text_label.text()
    assert caption == f"Old version · {gallery.folder_id(gallery.settings_folder_key(held))} 000"


def test_the_trash_collection_states_no_deadline_over_what_it_holds(qtbot):
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]))
    qtbot.addWidget(view)
    view.refresh()

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    assert view._avg_label.text() == ""


def test_an_empty_trash_collection_explains_what_it_is_for(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    view.refresh()

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    assert "only their thumbnails are kept" in view._gallery_pane._trash_empty_hint()
    assert view._avg_label.text() == ""


def test_restoring_from_a_tile_hands_the_id_to_the_action(qtbot):
    actions = FakeActions()
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]),
                       actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))

    view._gallery_pane._thumb_widgets["d1"].control_triggered.emit("d1", RESTORE)

    assert actions.restored == [["d1"]]


def test_a_restore_puts_the_item_back_in_its_own_folder(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="p1", workflow_name="sdxl_t2i",
                         workflow_version="v1",
                         params_json=json.dumps({"steps": 20}), workflow_json="{}"))
    db.update_generation("p1", status="completed",
                         output_files=json.dumps([{"filename": "a.png", "subfolder": ""}]))
    view = GalleryView(db, actions=GalleryEdits(db, places_in(tmp_path / "out"),
                                                  Trash(tmp_path / "trash")))
    qtbot.addWidget(view)
    view.refresh()
    view._delete_rows([db.get_generation("p1")])
    assert "Images" not in _top_level(view._tree)

    view.restore_from_trash(["p1"])

    assert "T2I SDXL" in _workflow_rows(view._tree)
    assert view.listed_prompt_ids() == ["p1"]
    assert view._db.list_trashed() == []


def test_purging_asks_before_it_ends_anything(qtbot, monkeypatch):
    actions = FakeActions()
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]),
                       actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    asked = []
    monkeypatch.setattr(view, "_confirm", lambda text: asked.append(text) or False)

    view._gallery_pane._thumb_widgets["d1"].control_triggered.emit("d1", TRASH)

    assert actions.purged == []
    assert "cannot be undone" in asked[0]

    monkeypatch.setattr(view, "_confirm", lambda text: True)
    view._gallery_pane._thumb_widgets["d1"].control_triggered.emit("d1", TRASH)
    assert actions.purged == [["d1"]]


def _with_room_under_the_tiles(view):
    pane = view._scroll.widget()
    pane.resize(600, 600)
    return pane


class _FailingActions(FakeActions):
    def restore_deleted(self, prompt_ids):
        raise OSError("a file the OS will not give back")

    def purge_deleted(self, prompt_ids):
        raise OSError("the trash folder is gone")


class _CannotMoveTheFile(FakeActions):
    def delete_rows(self, rows, *, pressed=None):
        raise OSError("the file cannot move to another drive")

    def trash_file(self, path, already_at=None):
        raise OSError("the file cannot move to another drive")


def _one_image_view(qtbot):
    db = Database(":memory:")
    db.insert_generation(NewGeneration(
        prompt_id="i1", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json="{}", workflow_json="{}"))
    db.update_generation("i1", status="completed", output_files=json.dumps(
        [{"filename": "sdxl_t2i_i1.png", "subfolder": ""}]))
    view = GalleryView(db, actions=_CannotMoveTheFile())
    qtbot.addWidget(view)
    return view


@pytest.mark.parametrize("press", [
    pytest.param(lambda view: view.trash_generation("i1"), id="from a slideshow"),
    pytest.param(lambda view: view.trash_file("sdxl_t2i_i1.png"), id="from Fun Time"),
])
def test_a_trash_that_cannot_move_the_file_says_why(qtbot, alerts_answered_by, press):
    view = _one_image_view(qtbot)
    said = _warnings_shown(alerts_answered_by)

    press(view)

    assert said == [("Delete failed",
                     "Could not delete the selected item(s):\n\nthe file cannot move to another drive")]


def test_a_trash_that_cannot_move_the_file_puts_the_tile_back(qtbot, alerts_answered_by):
    view = _one_image_view(qtbot)
    view.refresh()
    _open_leaf(view)
    _warnings_shown(alerts_answered_by)

    view.trash_generation("i1")

    assert view.listed_prompt_ids() == ["i1"]


def _warnings_shown(answered_by):
    said = []
    answered_by(lambda title, text, **_how: said.append((title, text)))
    return said


_TWO_HELD = (("d1", "a cat"), ("d2", "a dog"))


def test_a_trash_tiles_menu_offers_the_names_and_the_two_acts_a_deleted_item_has(
        qtbot, monkeypatch):
    view = _trash_collection_view(qtbot, FakeActions(), held=_TWO_HELD)
    view._gallery_pane.apply_selection("d2", _CTRL)
    labels = []
    _menu_labels(monkeypatch, labels)

    _right_click(view, "d1")

    assert labels == ["Copy 2 names", "", "Restore 2 images", "Delete 2 images permanently"]


def test_a_trash_tiles_menu_copies_the_names_the_picked_items_had(qtbot, monkeypatch):
    view = _trash_collection_view(qtbot, FakeActions(), held=_TWO_HELD)
    view._gallery_pane.apply_selection("d2", _CTRL)
    QApplication.clipboard().clear()
    _answer_menu(monkeypatch, "Copy 2 names")

    _right_click(view, "d1")

    names = {"d1": _name_of(_image("d1", "a cat", 50, 1), 0),
             "d2": _name_of(_image("d2", "a dog", 50, 2), 0)}
    assert QApplication.clipboard().text() == "\n".join(
        names[prompt_id] for prompt_id in view.selected_prompt_ids())


def test_restoring_from_a_trash_tiles_menu_brings_the_whole_pick_back(qtbot, monkeypatch):
    actions = FakeActions()
    view = _trash_collection_view(qtbot, actions, held=_TWO_HELD)
    view._gallery_pane.apply_selection("d2", _CTRL)
    picked = view.selected_prompt_ids()
    _answer_menu(monkeypatch, "Restore 2 images")

    _right_click(view, "d1")

    assert actions.restored == [picked]


def test_the_trash_tiles_menu_can_end_the_whole_pick_for_good(qtbot, monkeypatch):
    actions = FakeActions()
    view = _trash_collection_view(qtbot, actions, held=_TWO_HELD)
    view._gallery_pane.apply_selection("d2", _CTRL)
    picked = view.selected_prompt_ids()
    _answer_menu(monkeypatch, "Delete 2 images permanently")
    _answer_confirmation(monkeypatch, QMessageBox.StandardButton.Yes)

    _right_click(view, "d1")

    assert actions.purged == [picked]


def test_right_clicking_an_unpicked_trash_tile_narrows_to_that_one(qtbot, monkeypatch):
    actions = FakeActions()
    view = _trash_collection_view(qtbot, actions, held=_TWO_HELD)
    _answer_menu(monkeypatch, "Restore 1 image")

    _right_click(view, "d2")

    assert actions.restored == [["d2"]]


def test_a_restore_that_cannot_finish_says_why_and_keeps_the_item_picked(
        qtbot, alerts_answered_by):
    view = _trash_collection_view(qtbot, _FailingActions())
    said = _warnings_shown(alerts_answered_by)

    view.restore_from_trash(["d1"])

    assert said == [("Restore failed",
                     "Could not restore the selected item(s):\n\na file the OS will not give back")]
    assert view.selected_prompt_ids() == ["d1"]


def test_a_purge_that_cannot_finish_says_why_and_keeps_the_item_picked(
        qtbot, monkeypatch, alerts_answered_by):
    view = _trash_collection_view(qtbot, _FailingActions())
    _answer_confirmation(monkeypatch, QMessageBox.StandardButton.Yes)
    said = _warnings_shown(alerts_answered_by)

    view.purge_from_trash(["d1"])

    assert said == [("Delete failed",
                     ("Could not permanently delete the selected item(s):"
                      "\n\nthe trash folder is gone"))]
    assert view.selected_prompt_ids() == ["d1"]


def test_neither_trash_action_asks_anything_of_an_empty_pick(qtbot):
    actions = _FailingActions()
    view = _trash_collection_view(qtbot, actions)
    asked = []
    view._confirm = view.toc_editing.confirm = lambda text: asked.append(text) or False

    view.restore_from_trash([])
    view.purge_from_trash([])

    assert asked == [], (
        "a prompt to permanently delete 0 items would be the app asking the user to confirm "
        "nothing")
    assert actions.restored == []
    assert actions.purged == []


def test_delete_on_the_trash_collection_means_permanently_and_the_trash_at_the_top_grays_out(
        qtbot, monkeypatch):
    actions = FakeActions()
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]),
                       actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    view._gallery_pane.apply_selection("d1", _NO_MOD)
    monkeypatch.setattr(view, "_confirm", lambda text: True)

    assert not view._buttons.delete.isEnabled()
    view._delete_selection()

    assert actions.purged == [["d1"]]
    assert actions.deleted == []


def test_the_delete_button_is_dark_on_an_unpicked_trash_collection(qtbot):
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]))
    qtbot.addWidget(view)
    view.refresh()

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))

    assert not view._buttons.delete.isEnabled()


def test_a_purge_clears_the_item_off_the_collection(qtbot, tmp_path, monkeypatch):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="p1", workflow_name="sdxl_t2i",
                         workflow_version="v1", params_json="{}", workflow_json="{}"))
    db.update_generation("p1", status="completed",
                         output_files=json.dumps([{"filename": "a.png", "subfolder": ""}]))
    view = GalleryView(db, actions=GalleryEdits(db, places_in(tmp_path / "out"),
                                                  Trash(tmp_path / "trash")))
    qtbot.addWidget(view)
    view.refresh()
    view._delete_rows([db.get_generation("p1")])
    monkeypatch.setattr(view, "_confirm", lambda text: True)

    view.purge_from_trash(["p1"])

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    assert view.listed_prompt_ids() == []
    assert db.list_trashed() == []


def test_the_trash_collection_is_a_place_back_returns_to(qtbot):
    view = GalleryView(_trash_db([_image("i1", "a cat", 50, 1)],
                               held=[("d1", _image("d1", "a dog", 50, 2))]))
    qtbot.addWidget(view)
    view.refresh()

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    view._tree.setCurrentItem(_collection(view, ALL_ITEMS_KEY))
    view._navigation.go_back()

    assert view._tree.currentItem() is _collection(view, TRASH_KEY)


def test_a_preview_offers_every_trashed_item_like_the_live_app(qtbot, monkeypatch):
    monkeypatch.setenv(ENV_FLAG, "1")
    db = _trash_db(held=[("mine", _image("mine", "a dog", 50, 2))],
                 inherited=[("live", _image("live", "a cat", 50, 1))])
    view = GalleryView(db)
    qtbot.addWidget(view)
    view.refresh()

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    assert sorted(view.listed_prompt_ids()) == ["live", "mine"]
    assert "preview" not in view._gallery_pane._trash_empty_hint()

    view.restore_from_trash(["mine"])

    assert db.get_generation("mine") is not None
    assert db.get_trashed("live") is not None



def test_clicking_a_deleted_tile_opens_it_like_any_other_generation(qtbot):
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]))
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))

    _pick_by_clicking(view, "d1")

    assert view._selected_row["prompt_id"] == "d1"
    shown = view.generate_pane.current_generate_tab().displayed_row()
    assert shown["prompt_id"] == "d1", (
        "the Trash kept it whole, so it fills a Generate tab with the settings that made it: being "
        "able to look before deciding is the point")


def test_double_clicking_a_deleted_tile_keeps_its_tab(qtbot):
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]))
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))

    view._gallery_pane._thumbnail_double_clicked("d1")

    tab = view.generate_pane.current_generate_tab()
    assert tab.displayed_row()["prompt_id"] == "d1"
    assert view.generate_pane._preview_tab is not tab


def test_the_slideshow_button_is_gray_in_the_trash_and_starts_nothing(qtbot, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1)),
                                     ("d2", _image("d2", "a dog", 50, 2))]))
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))

    assert not view._buttons.slideshow.isHidden()
    assert not view._buttons.slideshow.isEnabled()
    assert view._buttons.slideshow.toolTip() == "Trash doesn't play as a slideshow"
    view.slideshows.start()

    assert view.slideshows.showing is None


def _emptied_db(workflow_name="sdxl_t2i"):
    db = _trash_db(held=[("d1", _image("d1", "a cat", 50, 1) | {"workflow_name": workflow_name,
                                                              "params_json": "{}"})])
    record = db.get_trashed("d1")
    db.record_trashed("d1", record["row"], {**record["batch"], "emptied": True})
    return db


_NO_SUCH_WORKFLOW = "made up workflow"


def _in_the_trash(view, qtbot):
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))


@pytest.mark.parametrize("action", [STAR, TRASH, ENHANCE])
def test_an_item_in_the_trash_is_left_alone_by_each_action_that_changes_an_item(qtbot, action):
    view = GalleryView(_emptied_db())
    _in_the_trash(view, qtbot)
    changed = []
    view.set_items_favorite = lambda *asked: changed.append(STAR)
    view._delete_rows = lambda rows: changed.append(TRASH)
    view.enhance.enhance_items = lambda prompt_ids: changed.append(ENHANCE)
    assert view.row_for("d1") is not None

    view.run_item_action("d1", action)

    assert changed == [], (
        "the Trash hands back the row it holds for a deleted item, so an action that changes "
        "an item reads its row from the database, which has none for a deleted one")


def test_an_item_in_the_trash_gets_none_of_an_ordinary_items_right_click_menu(
        qtbot, monkeypatch):
    view = GalleryView(_emptied_db())
    _in_the_trash(view, qtbot)
    opened = []
    faking_exec(monkeypatch, QMenu, lambda menu, *at: opened.append([act.text() for act in menu.actions()]))
    assert view.row_for("d1") is not None

    view.generation_menu(["d1"], QPoint())

    assert opened == [], (
        "a deleted item has no folder to go to, no star and no enhance, so the menu that offers "
        "them reads its rows from the database, which has none for it")


def _restore_button(view):
    return view._gallery_pane._thumb_widgets["d1"]._controls.buttons()[0]


def test_an_emptied_item_that_can_be_made_again_says_so_on_its_restore_button(qtbot):
    view = GalleryView(_emptied_db())
    _in_the_trash(view, qtbot)

    assert _restore_button(view).isEnabled()
    assert _restore_button(view).toolTip() == "Restore — make it again"


def test_an_emptied_item_that_cannot_be_made_again_has_a_gray_restore_saying_why(qtbot):
    view = GalleryView(_emptied_db(_NO_SUCH_WORKFLOW))
    _in_the_trash(view, qtbot)

    assert not _restore_button(view).isEnabled()
    assert _restore_button(view).toolTip() == ("Origenerator doesn't have the workflow this was "
                                               "made with, so it can't be made again")


def test_an_item_with_its_files_keeps_its_restore_as_it_was(qtbot):
    view = GalleryView(_trash_db(held=[("d1", _image("d1", "a cat", 50, 1))]))
    _in_the_trash(view, qtbot)

    assert _restore_button(view).isEnabled()
    assert _restore_button(view).toolTip() == "Restore — put it and its files back where they were"


def test_restoring_an_emptied_item_asks_for_a_job_and_moves_no_files(qtbot):
    actions = FakeActions()
    view = GalleryView(_emptied_db(), actions=actions)
    _in_the_trash(view, qtbot)
    asked = []
    view._jobs.regenerate = lambda _key, row: asked.append(row["prompt_id"])

    view.restore_from_trash(["d1"])

    assert asked == ["d1"]
    assert actions.restored == [[]]


def test_restoring_an_emptied_item_that_cannot_be_made_again_asks_for_nothing(qtbot):
    view = GalleryView(_emptied_db(_NO_SUCH_WORKFLOW), actions=FakeActions())
    _in_the_trash(view, qtbot)
    asked = []
    view._jobs.regenerate = lambda _key, row: asked.append(row)

    view.restore_from_trash(["d1"])

    assert asked == []


def test_the_right_click_menu_grays_restore_when_nothing_picked_can_be_made_again(qtbot):
    view = GalleryView(_emptied_db(_NO_SUCH_WORKFLOW))
    _in_the_trash(view, qtbot)
    menu = QMenu()

    action = trash_collection.restore_action_on(menu, "Restore 1 image", [view.row_for("d1")])

    assert not action.isEnabled()
    assert "can't be made again" in action.toolTip()


def test_a_deleted_item_double_clicked_open_steps_through_the_collection(qtbot):
    view = GalleryView(_trash_db(held=[("d1", on_disk(_image("d1", "a cat", 50, 1))),
                                     ("d2", on_disk(_image("d2", "a dog", 50, 2)))]))
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    view._on_thumbnail_clicked("d1")

    slideshow = _double_click_slideshow(view, qtbot)

    assert [item[2] for item in slideshow._set.playlist._items] == view.listed_prompt_ids()
    assert slideshow._set.playlist.current()[2] == "d1"
    slideshow.close()


def test_a_deleted_video_plays_its_own_file_out_of_the_trash(qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    out = tmp_path / "out" / "video"
    out.mkdir(parents=True)
    (out / "clip.mp4").write_bytes(b"x")
    db.insert_generation(NewGeneration(prompt_id="v1", workflow_name="wan22_i2v",
                         workflow_version="v1", params_json="{}", workflow_json="{}"))
    db.update_generation("v1", status="completed", output_files=json.dumps(
        [{"filename": "clip.mp4", "subfolder": "video"}]))
    view = GalleryView(db, actions=GalleryEdits(db, places_in(tmp_path / "out"),
                                                  Trash(tmp_path / "trash")))
    qtbot.addWidget(view)
    view.refresh()
    view._delete_rows([db.get_generation("v1")])

    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    (held,) = view.library.reading.held_rows
    resolved = real_resolve_preview(held, tmp_path / "out")

    assert resolved is not None
    path, media_type = resolved
    assert media_type == "video"
    assert Path(path).exists()
    assert Path(path).is_relative_to(tmp_path / "trash")


def _scroll_into_view(widget):
    inside = widget.parentWidget()
    while inside is not None and not isinstance(inside, QScrollArea):
        inside = inside.parentWidget()
    if inside is not None:
        inside.ensureWidgetVisible(widget)
        QApplication.processEvents()



def test_delete_key_deletes_the_selected_thumbnail(qtbot):
    actions = FakeActions()
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)

    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._delete_selection()

    assert len(actions.deleted) == 1
    assert [r["prompt_id"] for r in actions.deleted[0]] == ["i1"]


def test_a_branch_session_deletes_into_the_shared_trash_through_the_actions_the_app_builds(
        qtbot, monkeypatch, tmp_path):
    monkeypatch.setenv(ENV_FLAG, "1")
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    file_path = output_dir / "sdxl_t2i_i1.png"
    file_path.write_bytes(b"data")
    monkeypatch.setattr(gallery_view_module, "OUTPUT_PLACES", places_in(output_dir, trash=tmp_path / "trash"))
    db = database_of([_image("i1", "a cat", 50, 1)])
    view = GalleryView(db)
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)

    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._delete_selection()

    assert db.get_generation("i1") is None
    assert not file_path.exists()
    assert list((tmp_path / "trash").rglob("*.png"))


def test_ctrl_click_extends_selection_and_delete_takes_all_picked(qtbot):
    actions = FakeActions()
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2),
            _image("i3", "a cat", 50, 3)]
    view = GalleryView(database_of(rows), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)

    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._gallery_pane.apply_selection("i3", _CTRL)
    assert set(view.selected_prompt_ids()) == {"i1", "i3"}

    view._delete_selection()
    assert {r["prompt_id"] for r in actions.deleted[0]} == {"i1", "i3"}


def test_ctrl_click_again_deselects_a_tile(qtbot):
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)

    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._gallery_pane.apply_selection("i2", _CTRL)
    view._gallery_pane.apply_selection("i2", _CTRL)
    assert view.selected_prompt_ids() == ["i1"]


def test_shift_click_selects_the_contiguous_range(qtbot):
    rows = [_image(f"i{i}", "a cat", 50, i) for i in range(1, 5)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    order = view.listed_prompt_ids()

    view._gallery_pane.apply_selection(order[0], _NO_MOD)
    view._gallery_pane.apply_selection(order[2], _SHIFT)
    assert view.selected_prompt_ids() == order[:3]


def test_plain_click_replaces_the_whole_selection(qtbot):
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)

    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._gallery_pane.apply_selection("i2", _CTRL)
    view._gallery_pane.apply_selection("i2", _NO_MOD)
    assert view.selected_prompt_ids() == ["i2"]


def test_changing_folders_clears_the_selection(qtbot):
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a dog", 50, 1)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    cat_leaf = _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    assert view.selected_prompt_ids() == ["i1"]

    dog_leaf = _at(cat_leaf.parent(), 1)
    view._tree.setCurrentItem(dog_leaf)
    assert view.selected_prompt_ids() == ["i2"]


def test_clicking_the_pane_background_drops_the_selection(qtbot):
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    assert view.selected_prompt_ids() == ["i1"]

    pane = _with_room_under_the_tiles(view)
    qtbot.mouseClick(pane, Qt.MouseButton.LeftButton, pos=QPoint(560, 560))

    assert view.selected_prompt_ids() == []
    assert "folder" in view.enhance.pane._enhance_button.toolTip()


def test_clicking_the_pane_background_leaves_the_tiles_on_screen(qtbot):
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)

    pane = _with_room_under_the_tiles(view)
    qtbot.mouseClick(pane, Qt.MouseButton.LeftButton, pos=QPoint(560, 560))

    assert set(view.listed_prompt_ids()) == {"i1", "i2"}
    assert not any(w._selected for w in view._gallery_pane._thumb_widgets.values())


def test_clicking_a_thumbnail_keeps_its_press_to_itself(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    view._gallery_pane.clear_thumbnail_selection()

    qtbot.mouseClick(view._gallery_pane._thumb_widgets["i1"], Qt.MouseButton.LeftButton)
    assert view.selected_prompt_ids() == ["i1"]


def test_right_clicking_the_pane_background_keeps_the_selection(qtbot):
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)

    pane = _with_room_under_the_tiles(view)
    qtbot.mouseClick(pane, Qt.MouseButton.RightButton, pos=QPoint(560, 560))

    assert view.selected_prompt_ids() == ["i1"], (
        "a right click opens a context menu, and losing the selection out from under one would "
        "aim it at nothing")


def test_deleting_a_folder_can_be_cancelled_at_the_prompt(qtbot, monkeypatch):
    actions = FakeActions()
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    _click_off(view)
    _answer_confirmation(monkeypatch, QMessageBox.StandardButton.No)

    view._delete_selection()

    assert actions.deleted == []


def test_delete_key_on_a_workflow_folder_does_nothing(qtbot):
    actions = FakeActions()
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a dog", 50, 1)]
    view = GalleryView(database_of(rows), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    workflow = _image_workflow(view._tree)
    view._tree.setCurrentItem(workflow)
    view._confirm = view.toc_editing.confirm = lambda text: True

    view._delete_selection()

    assert actions.deleted == []


def test_a_failed_delete_is_surfaced_not_swallowed(qtbot, alerts_answered_by):
    class BoomActions(FakeActions):
        def delete_rows(self, rows):
            raise OSError("the file is held by another process")

    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=BoomActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    warned = []
    alerts_answered_by(lambda *a, **k: warned.append(a))

    view._delete_selection()

    assert warned


def test_right_clicking_an_unpicked_thumbnail_selects_it(qtbot, monkeypatch):
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    faking_exec(monkeypatch, QMenu, lambda self, *a: None)

    view._gallery_pane._thumbnail_context_menu("i2", QPoint(0, 0))

    assert view.selected_prompt_ids() == ["i2"]


def test_right_click_delete_removes_the_picked_thumbnails(qtbot, monkeypatch):
    actions = FakeActions()
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)]
    view = GalleryView(database_of(rows), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    faking_exec(monkeypatch, QMenu,
        lambda self, *a: self.actions()[-1]
    )

    view._gallery_pane._thumbnail_context_menu("i1", QPoint(0, 0))

    assert {r["prompt_id"] for r in actions.deleted[0]} == {"i1"}


def test_right_click_delete_acts_on_the_whole_multi_selection(qtbot, monkeypatch):
    actions = FakeActions()
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2),
            _image("i3", "a cat", 50, 3)]
    view = GalleryView(database_of(rows), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._gallery_pane.apply_selection("i3", _CTRL)
    faking_exec(monkeypatch, QMenu,
        lambda self, *a: self.actions()[-1]
    )

    view._gallery_pane._thumbnail_context_menu("i3", QPoint(0, 0))

    assert {r["prompt_id"] for r in actions.deleted[0]} == {"i1", "i3"}


def test_right_clicking_a_selected_tile_preserves_the_multi_selection(qtbot, monkeypatch):
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2),
            _image("i3", "a cat", 50, 3)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._gallery_pane.apply_selection("i3", _CTRL)
    faking_exec(monkeypatch, QMenu, lambda self, *a: None)

    qtbot.mouseClick(view._gallery_pane._thumb_widgets["i3"], Qt.MouseButton.RightButton)

    assert set(view.selected_prompt_ids()) == {"i1", "i3"}


def test_deleting_a_folder_lands_on_the_parent_not_the_top(qtbot, tmp_path):
    db = Database(tmp_path / "g.db")
    out = tmp_path / "output"
    out.mkdir()
    for pid, prompt in [("i1", "a cat"), ("i2", "a dog")]:
        db.insert_generation(NewGeneration(
            prompt_id=pid, workflow_name="sdxl_t2i", workflow_version="v1",
            positive_prompt=prompt,
            params_json=json.dumps({"positive_prompt": prompt, "steps": 20}),
            workflow_json="{}",
        ))
        (out / f"sdxl_t2i_{pid}.png").write_bytes(b"x")
        db.update_generation(
            pid, status="completed",
            output_files=json.dumps([{"filename": f"sdxl_t2i_{pid}.png", "subfolder": ""}]),
        )
    actions = GalleryEdits(db, places_in(out), Trash(tmp_path / "trash"))
    view = GalleryView(db, actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    model = _at(_image_workflow(view._tree), 0)
    view._tree.setCurrentItem(_at(model, 0, 0))
    _click_off(view)
    view._confirm = view.toc_editing.confirm = lambda text: True

    view._delete_selection()

    current = view._tree.currentItem().data(0, _GROUP_ROLE)
    assert isinstance(current, gallery.LoraGroup)


def test_deleting_a_folder_lands_on_its_parent_whatever_was_open_before(qtbot, tmp_path):
    db = Database(tmp_path / "g.db")
    out = tmp_path / "output"
    out.mkdir()
    for pid, prompt in [("i1", "a cat"), ("i2", "a dog")]:
        db.insert_generation(NewGeneration(
            prompt_id=pid, workflow_name="sdxl_t2i", workflow_version="v1",
            positive_prompt=prompt,
            params_json=json.dumps({"positive_prompt": prompt, "steps": 20}),
            workflow_json="{}",
        ))
        (out / f"sdxl_t2i_{pid}.png").write_bytes(b"x")
        db.update_generation(
            pid, status="completed",
            output_files=json.dumps([{"filename": f"sdxl_t2i_{pid}.png", "subfolder": ""}]),
        )
    actions = GalleryEdits(db, places_in(out), Trash(tmp_path / "trash"))
    view = GalleryView(db, actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    lora = _at(_image_workflow(view._tree), 0, 0)
    first_leaf, second_leaf = _at(lora, 0), _at(lora, 1)
    lora_key = lora.data(0, _GROUP_ROLE).key
    view._tree.setCurrentItem(first_leaf)
    view._tree.setCurrentItem(second_leaf)
    _click_off(view)
    view._confirm = view.toc_editing.confirm = lambda text: True

    view._delete_selection()

    assert view._tree.currentItem().data(0, _GROUP_ROLE).key == lora_key, (
        "the folder opened before may be far off in the TOC; the parent is where the deleted one stood")


def test_back_after_deleting_a_folder_goes_to_the_folder_open_before_it(qtbot, tmp_path):
    db = Database(tmp_path / "g.db")
    out = tmp_path / "output"
    out.mkdir()
    for pid, prompt in [("i1", "a cat"), ("i2", "a dog")]:
        db.insert_generation(NewGeneration(
            prompt_id=pid, workflow_name="sdxl_t2i", workflow_version="v1",
            positive_prompt=prompt,
            params_json=json.dumps({"positive_prompt": prompt, "steps": 20}),
            workflow_json="{}",
        ))
        (out / f"sdxl_t2i_{pid}.png").write_bytes(b"x")
        db.update_generation(
            pid, status="completed",
            output_files=json.dumps([{"filename": f"sdxl_t2i_{pid}.png", "subfolder": ""}]),
        )
    actions = GalleryEdits(db, places_in(out), Trash(tmp_path / "trash"))
    view = GalleryView(db, actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    lora = _at(_image_workflow(view._tree), 0, 0)
    first_key = _at(lora, 0).data(0, _GROUP_ROLE).key
    view._tree.setCurrentItem(_at(lora, 0))
    view._tree.setCurrentItem(_at(lora, 1))
    _click_off(view)
    view._confirm = view.toc_editing.confirm = lambda text: True
    view._delete_selection()

    view._navigation.go_back()

    assert view._tree.currentItem().data(0, _GROUP_ROLE).key == first_key, (
        "the deleted folder is no place to go back to, so one press passes it by")


def test_delete_folder_refuses_a_workflow_group(qtbot):
    actions = FakeActions()
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    view._confirm = view.toc_editing.confirm = lambda text: True

    view.toc_editing.delete_folders([_image_workflow(view._tree).data(0, _GROUP_ROLE)])

    assert actions.deleted == [], (
        "a workflow's whole history can never be wiped in one action")


def test_the_hover_rows_trash_icon_deletes_the_folder_it_names(qtbot, monkeypatch):
    actions = FakeActions()
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a dog", 50, 1)]
    view = GalleryView(database_of(rows), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    lora = _at(_image_workflow(view._tree), 0, 0)
    _answer_confirmation(monkeypatch, QMessageBox.StandardButton.Yes)

    _click_beside_the_mark_of(qtbot, view, _key(_at(lora, 0)), which=1)

    assert {r["prompt_id"] for r in actions.deleted[0]} == {"i1"}


@pytest.mark.parametrize("depth", [1, 2])
def test_a_model_or_lora_folder_is_no_leaf_folder_and_is_not_deleted(qtbot, depth):
    actions = FakeActions()
    rows = [_i2v_video("v1", "styleA"), _i2v_video("v2", "styleB")]
    view = GalleryView(database_of(rows), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    folder = _at(_video_workflow(view._tree), *([0] * depth))
    assert isinstance(folder.data(0, _GROUP_ROLE), (gallery.ModelGroup, gallery.LoraGroup))
    view._tree.setCurrentItem(folder)
    view._confirm = view.toc_editing.confirm = lambda text: True

    view._delete_selection()

    assert actions.deleted == []
    assert view._buttons.delete.toolTip() == "Only a leaf folder can be deleted"


def test_undo_button_reflects_pending_action_and_triggers_undo(qtbot):
    actions = FakeActions()
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    assert not view._buttons.undo.isEnabled()

    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._delete_selection()
    assert view._buttons.undo.isEnabled()
    assert "Delete" in view._buttons.undo.toolTip()

    view._buttons.undo.click()
    assert actions.undo_count == 1
    assert not view._buttons.undo.isEnabled()


def test_redo_button_sits_beside_undo_and_walks_back_the_other_way(qtbot):
    actions = FakeActions()
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    assert not view._buttons.redo.isEnabled()
    assert view._buttons.redo.toolTip() == "Nothing to redo"

    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._delete_selection()
    view._buttons.undo.click()

    assert view._buttons.redo.isEnabled()
    assert "Delete" in view._buttons.redo.toolTip()
    view._buttons.redo.click()
    assert actions.redo_count == 1
    assert not view._buttons.redo.isEnabled()
    assert view._buttons.undo.isEnabled()


def test_ctrl_shift_z_redoes_where_ctrl_z_undoes(qtbot, monkeypatch):
    actions = FakeActions()
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    monkeypatch.setattr(view.keys, "gallery_owns_keys", lambda **_kw: True)
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._delete_selection()

    ctrl = Qt.KeyboardModifier.ControlModifier
    view.keys.pressed(view, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z, ctrl))
    assert (actions.undo_count, actions.redo_count) == (1, 0)

    view.keys.pressed(view, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Z,
                                     ctrl | Qt.KeyboardModifier.ShiftModifier))
    assert (actions.undo_count, actions.redo_count) == (1, 1)


def test_delete_then_undo_through_the_view_round_trips(qtbot, tmp_path):
    db = Database(tmp_path / "g.db")
    output_dir = tmp_path / "output"
    db.insert_generation(NewGeneration(
        prompt_id="i1", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json=json.dumps({"steps": 50}), workflow_json="{}",
    ))
    file_path = output_dir / "sdxl_t2i_i1.png"
    file_path.parent.mkdir(parents=True)
    file_path.write_bytes(b"img")
    db.update_generation(
        "i1", status="completed",
        output_files=json.dumps([{"filename": "sdxl_t2i_i1.png", "subfolder": ""}]),
    )
    actions = GalleryEdits(db, places_in(output_dir), Trash(tmp_path / "trash"))
    view = GalleryView(db, actions=actions)
    qtbot.addWidget(view)
    view.refresh()

    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view._delete_selection()
    assert db.get_generation("i1") is None
    assert not file_path.exists()

    view._undo()
    assert db.get_generation("i1") is not None
    assert file_path.exists()


def test_a_delete_can_let_go_of_the_files_it_is_about_to_move(qtbot):
    # Windows refuses to move a file that is open.
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    assert view._edits._environment.release_files == view._release_held_media


def test_releasing_held_media_clears_a_pane_under_the_one_in_front(qtbot, tmp_path):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    doomed = tmp_path / "doomed.png"
    doomed.write_bytes(b"x")
    covered = view.generate_pane.current_generate_tab()
    covered._viewport.show_image(doomed)
    view.generate_pane._add_subtab()

    view._release_held_media([doomed])

    assert not covered._viewport.is_showing_any([doomed])


def test_releasing_held_media_reaches_an_open_slideshow(qtbot, tmp_path):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    view.slideshows._slideshow = MagicMock()

    view._release_held_media([tmp_path / "clip.mp4"])

    # Windows refuses to move a file that is open, so the paths must reach the slideshow.
    view.slideshows.showing.release_media.assert_called_once_with(
        [tmp_path / "clip.mp4"], the_item_stays=False)


def test_a_slideshow_hears_when_the_file_it_lets_go_of_is_a_version_of_an_item_that_stays(
        qtbot, tmp_path):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    view.slideshows._slideshow = MagicMock()

    view._release_held_media([tmp_path / "better.png"], the_item_stays=True)

    view.slideshows.showing.release_media.assert_called_once_with(
        [tmp_path / "better.png"], the_item_stays=True)


def test_pressing_delete_after_clicking_a_thumbnail_removes_it(qtbot, tmp_path):
    view, db, file_path = _shown_view_with_one_image(qtbot, tmp_path)
    _open_leaf(view)
    thumb = view._gallery_pane._thumb_widgets["i1"]
    view._gallery_pane.clear_thumbnail_selection()

    qtbot.mouseClick(thumb, Qt.MouseButton.LeftButton)
    qtbot.keyClick(thumb, Qt.Key.Key_Delete)

    assert db.get_generation("i1") is None
    assert not file_path.exists()


def test_delete_works_with_gallery_as_the_central_widget(qtbot, tmp_path):
    db = Database(tmp_path / "g.db")
    out = tmp_path / "output"
    out.mkdir()
    db.insert_generation(NewGeneration(
        prompt_id="i1", workflow_name="sdxl_t2i", workflow_version="v1",
        positive_prompt="a cat",
        params_json=json.dumps({"positive_prompt": "a cat", "steps": 20}),
        workflow_json="{}",
    ))
    (out / "sdxl_t2i_i1.png").write_bytes(b"x")
    db.update_generation(
        "i1", status="completed",
        output_files=json.dumps([{"filename": "sdxl_t2i_i1.png", "subfolder": ""}]),
    )
    actions = GalleryEdits(db, places_in(out), Trash(tmp_path / "trash"))
    view = GalleryView(db, actions=actions)
    win = QMainWindow()
    win.setCentralWidget(view)
    qtbot.addWidget(win)
    with qtbot.waitExposed(win):
        win.show()
    view.refresh()
    view._tree.setCurrentItem(_at(_image_workflow(view._tree), 0, 0, 0))
    view._gallery_pane.apply_selection("i1", _NO_MOD)

    qtbot.keyClick(view, Qt.Key.Key_Delete)

    assert db.get_generation("i1") is None


def test_delete_after_a_click_in_the_generate_pane_wipes_no_thumbnail(qtbot, tmp_path):
    view, db, _file_path = _shown_view_with_one_image(qtbot, tmp_path)
    _open_leaf(view)
    with qtbot.waitActive(view):
        view.activateWindow()
    thumb = view._gallery_pane._thumb_widgets["i1"]
    gestures.click(thumb, thumb.rect().center())
    form = view.generate_pane.current_generate_tab()._param_form
    header = next(iter(form._sections.values()))._header
    _scroll_into_view(header)
    gestures.click(header, header.rect().center())

    gestures.press_key(view, Qt.Key.Key_Delete)

    assert db.get_generation("i1") is not None


def test_delete_works_without_a_thumbnail_holding_focus(qtbot, tmp_path):
    view, db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)

    qtbot.keyClick(view, Qt.Key.Key_Delete)

    assert db.get_generation("i1") is None


def test_insert_key_also_deletes(qtbot, tmp_path):
    view, db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)

    qtbot.keyClick(view, Qt.Key.Key_Insert)

    assert db.get_generation("i1") is None, (
        "some keyboards send Insert where Delete is expected")


def test_ctrl_z_undoes_a_delete(qtbot, tmp_path):
    view, db, file_path = _shown_view_with_one_image(qtbot, tmp_path)
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    qtbot.keyClick(view, Qt.Key.Key_Delete)
    assert db.get_generation("i1") is None

    qtbot.keyClick(view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)

    assert db.get_generation("i1") is not None
    assert file_path.exists()


def test_delete_on_a_tree_folder_removes_it_via_the_keyboard(qtbot, tmp_path):
    view, db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    _open_leaf(view)
    view._confirm = view.toc_editing.confirm = lambda text: True

    qtbot.keyClick(view._tree, Qt.Key.Key_Delete)

    assert db.get_generation("i1") is None


def test_delete_is_ignored_when_the_gallery_tab_is_not_showing(qtbot, tmp_path):
    view, db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    view.hide()

    qtbot.keyClick(view, Qt.Key.Key_Delete)

    assert db.get_generation("i1") is not None


def test_delete_passes_through_to_a_focused_text_field(qtbot, tmp_path, monkeypatch):
    view, db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    _open_leaf(view)
    view._gallery_pane.apply_selection("i1", _NO_MOD)
    editor = QLineEdit()
    monkeypatch.setattr(
        "origenerator.gui.gallery_view.QApplication.focusWidget", lambda: editor
    )

    qtbot.keyClick(view, Qt.Key.Key_Delete)

    assert db.get_generation("i1") is not None


def test_a_trash_item_wears_delete_where_every_item_does_and_restore_where_the_star_goes(qtbot):
    view = GalleryView(_trash_db(rows=[_image("i1", "a dog", 50, 3)],
                               held=[("d1", _image("d1", "a cat", 50, 1))]))
    _in_the_trash(view, qtbot)
    in_the_trash = view._gallery_pane._thumb_widgets["d1"]._controls
    restore, delete, enhance = in_the_trash.buttons()
    usual = ItemTile("i1", None, "a dog")
    qtbot.addWidget(usual)
    star, usual_delete, _usual_enhance = usual._controls.buttons()

    assert restore.pos() == star.pos()
    assert delete.pos() == usual_delete.pos()
    assert not restore.isHidden()
    assert not delete.isHidden()
    assert enhance.isHidden(), (
        "an ordinary tile's star, its enhance and its right-click menu each want a row in the "
        "gallery, and a deleted item has none")
    assert delete.toolTip() == "Delete permanently — remove it and its files for good"


def test_a_restore_that_cannot_run_is_drawn_dimmer_than_the_delete_beside_it(qtbot):
    view = GalleryView(_emptied_db(_NO_SUCH_WORKFLOW))
    _in_the_trash(view, qtbot)
    restore, delete, _enhance = view._gallery_pane._thumb_widgets["d1"]._controls.buttons()

    def strongest_ink(button):
        size = button.iconSize()
        image = button.icon().pixmap(size, QIcon.Mode.Disabled if not button.isEnabled()
                                     else QIcon.Mode.Normal).toImage()
        return max(image.pixelColor(x, y).alpha() * image.pixelColor(x, y).lightness()
                   for x in range(image.width()) for y in range(image.height()))

    assert strongest_ink(restore) < strongest_ink(delete) * 0.6


def test_redoing_a_delete_draws_the_folder_without_the_item_at_once(qtbot, tmp_path):
    view, _db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    view._tree.setCurrentItem(view.toc.leaf_by_id["i1"])
    (row,) = view._db.list_generations()
    view._delete_rows([row])
    view._undo()
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    trash_before = view.listed_prompt_ids()

    view._redo()

    assert trash_before == []
    assert view.listed_prompt_ids() == ["i1"]


def test_a_delete_its_undo_and_its_redo_read_the_library_off_the_window_thread(
        qtbot, tmp_path, monkeypatch):
    view, _db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    view._tree.setCurrentItem(view.toc.leaf_by_id["i1"])
    (row,) = view._db.list_generations()
    held = held_off_the_window_thread(view, monkeypatch)

    view._delete_rows([row])
    land(held)
    after_the_delete = view.listed_prompt_ids()
    view._undo()
    land(held)
    after_the_undo = view.listed_prompt_ids()
    view._redo()
    land(held)

    assert (after_the_delete, after_the_undo, view.listed_prompt_ids()) == ([], ["i1"], [])


def test_a_trashed_tile_is_gone_before_the_pointer_lets_waiting_work_run(qtbot, tmp_path, monkeypatch):
    view, db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    view._tree.setCurrentItem(view.toc.leaf_by_id["i1"])
    listed, spin = [], gallery_view_module.spin_the_pointer
    monkeypatch.setattr(gallery_view_module, "spin_the_pointer",
                        lambda: (listed.append(view.listed_prompt_ids()), spin())[1])

    view._delete_rows(db.list_generations())

    assert listed == [[]]


def test_undoing_a_delete_shows_the_tile_before_the_library_is_read_again(
        qtbot, tmp_path, monkeypatch):
    view, _db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    view._tree.setCurrentItem(view.toc.leaf_by_id["i1"])
    view._delete_rows(view._db.list_generations())
    held_off_the_window_thread(view, monkeypatch)

    view._undo()

    assert (view.listed_prompt_ids(), view._gallery_pane.selected_prompt_ids()) == (["i1"], ["i1"])


def _view_of_three_images(qtbot, tmp_path):
    db = _enhanceable_db(tmp_path, count=3)
    view = GalleryView(db, actions=GalleryEdits(db, places_in(tmp_path), Trash(tmp_path / "trash")))
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    return view, db


def test_an_undone_delete_puts_the_tile_back_in_its_place_at_the_press(qtbot, tmp_path, monkeypatch):
    view, db = _view_of_three_images(qtbot, tmp_path)
    before = view.listed_prompt_ids()
    view._delete_rows([db.get_generation("g1")])
    after_the_delete = view.listed_prompt_ids()
    held_off_the_window_thread(view, monkeypatch)

    view._undo()

    assert (before, after_the_delete, view.listed_prompt_ids()) == (
        ["g2", "g1", "g0"], ["g2", "g0"], ["g2", "g1", "g0"])


def test_an_undone_delete_opens_the_folder_he_had_left_at_the_press_and_draws_it_once(
        qtbot, tmp_path, monkeypatch):
    view, db = _view_of_three_images(qtbot, tmp_path)
    folder = view.selected_folder_key()
    view._delete_rows([db.get_generation("g1")])
    view._tree.setCurrentItem(_collection(view, TRASH_KEY))
    held_off_the_window_thread(view, monkeypatch)
    drawn, draw = [], view._gallery_pane.show_thumbnails
    monkeypatch.setattr(view._gallery_pane, "show_thumbnails",
                        lambda group: (drawn.append(len(group.rows)), draw(group)))

    view._undo()

    assert (view.selected_folder_key(), view.listed_prompt_ids(), drawn) == (
        folder, ["g2", "g1", "g0"], [3])


def test_redoing_a_delete_takes_the_tile_away_before_its_files_move(qtbot, tmp_path, monkeypatch):
    view, db, file = _shown_view_with_one_image(qtbot, tmp_path)
    view._tree.setCurrentItem(view.toc.leaf_by_id["i1"])
    (row,) = db.list_generations()
    view._delete_rows([row])
    view._undo()
    later = []
    monkeypatch.setattr(view, "_after_painting", later.append)

    view._redo()

    assert (view.listed_prompt_ids(), file.exists()) == ([], True)
    while later:
        later.pop(0)()
    assert (db.get_generation("i1"), file.exists()) == (None, False)


class _ListingWatchingActions(FakeActions):
    def __init__(self, view_of):
        super().__init__()
        self._view_of = view_of
        self.listed_while_deleting = []

    def delete_rows(self, rows, *, pressed=None):
        view = self._view_of()
        self.listed_while_deleting.append(view.listed_prompt_ids())
        super().delete_rows(rows, pressed=pressed)
        for row in rows:
            view._db.delete_generation(row["prompt_id"])


def test_a_trashed_tile_leaves_the_gallery_before_its_files_move(qtbot, monkeypatch):
    shown = []
    actions = _ListingWatchingActions(lambda: shown[0])
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1), _image("i2", "a dog", 50, 2)]),
                       actions=actions)
    shown.append(view)
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(view.toc.item_for(ALL_ITEMS_KEY))
    held = held_off_the_window_thread(view, monkeypatch)

    view._delete_rows([view._db.get_generation("i1")])

    assert (actions.listed_while_deleting, view.listed_prompt_ids()) == ([["i2"]], ["i2"])
    assert "i1" not in view._gallery_pane._thumb_widgets
    land(held)
    assert view.listed_prompt_ids() == ["i2"]


def test_a_slideshows_trash_takes_the_tile_and_the_slide_away_before_the_files_move(
        qtbot, monkeypatch):
    shown = []
    actions = _ListingWatchingActions(lambda: shown[0])
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1), _image("i2", "a dog", 50, 2)]),
                       actions=actions)
    shown.append(view)
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(view.toc.item_for(ALL_ITEMS_KEY))
    let_go = []
    monkeypatch.setattr(view.slideshows, "let_go_of", lambda prompt_ids: let_go.append(
        (list(prompt_ids), list(actions.listed_while_deleting))), raising=False)

    view.trash_generation("i1")

    assert (let_go, actions.listed_while_deleting) == ([(["i1"], [])], [["i2"]])


def test_sending_a_file_to_trash_reads_the_library_off_the_window_thread(
        qtbot, monkeypatch):
    actions = FakeActions()
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    held = held_off_the_window_thread(view, monkeypatch)

    view.trash_file("made_one.png")
    land(held)

    assert actions.trashed_files == ["made_one.png"]


def test_a_deleted_item_picked_in_the_trash_has_nothing_to_favorite(qtbot):
    view = _trash_collection_view(qtbot, FakeActions())

    assert view.selected_prompt_ids() == ["d1"]
    assert not view._buttons.favorite.isEnabled()


def test_trashing_an_item_with_no_row_from_a_slideshow_does_nothing(qtbot):
    actions = FakeActions()
    view = _trash_collection_view(qtbot, actions)

    view.trash_generation("d1")

    assert actions.deleted == []
    assert actions.rejected == []
    assert actions.purged == [], (
        "the only delete left in the Trash is the permanent one, which is asked for from the tile and "
        "confirmed, never done on a keystroke")


class _PointerWatchingActions(FakeActions):
    def __init__(self):
        super().__init__()
        self.pointers = []

    def _watch(self):
        cursor = QApplication.overrideCursor()
        self.pointers.append(cursor and cursor.shape())

    def delete_rows(self, rows, *, pressed=None):
        self._watch()
        super().delete_rows(rows, pressed=pressed)

    def restore_deleted(self, prompt_ids):
        self._watch()
        return super().restore_deleted(prompt_ids)

    def purge_deleted(self, prompt_ids):
        self._watch()
        super().purge_deleted(prompt_ids)


def _pointer_while_redrawing(view, monkeypatch):
    seen = []
    real = view._rebuild
    monkeypatch.setattr(view, "_rebuild", lambda *a, **kw: (
        seen.append((cursor := QApplication.overrideCursor()) and cursor.shape()),
        real(*a, **kw))[1])
    return seen


@pytest.mark.parametrize("act", ["restore", "purge", "send to trash"])
def test_each_trash_action_spins_the_pointer_until_the_gallery_is_redrawn(qtbot, monkeypatch, act):
    actions = _PointerWatchingActions()
    db = _trash_db(rows=[_image("i1", "a dog", 50, 2)],
                   held=[("d1", _image("d1", "a cat", 50, 1))])
    view = GalleryView(db, actions=actions)
    qtbot.addWidget(view)
    view.refresh()
    monkeypatch.setattr(view, "_confirm", lambda text: True)
    redrawing = _pointer_while_redrawing(view, monkeypatch)
    held = held_off_the_window_thread(view, monkeypatch)

    {"restore": lambda: view.restore_from_trash(["d1"]),
     "purge": lambda: view.purge_from_trash(["d1"]),
     "send to trash": lambda: view._delete_rows([db.get_generation("i1")])}[act]()
    land(held)

    assert actions.pointers == redrawing == [Qt.CursorShape.WaitCursor]
    assert QApplication.overrideCursor() is None


def test_deleting_an_items_enhancement_versions_puts_the_delete_on_the_undo_button(qtbot):
    class DeletesVersions(FakeActions):
        def delete_versions(self, row, filenames):
            self._label = "Delete 1 version"
            return True

    db = database_of([_image("i1", "a cat", 50, 1)])
    db.update_generation("i1", output_files=json.dumps([
        {"filename": name, "subfolder": "image", "type": "output"} for name in ("i1.png", "enhanced.png")]))
    view = GalleryView(db, actions=DeletesVersions())
    qtbot.addWidget(view)
    view.refresh()
    assert not view._buttons.undo.isEnabled()

    view.generate_pane.current_generate_tab().versions_delete_requested.emit("i1", ["enhanced.png"])

    assert view._buttons.undo.isEnabled()
    assert "Delete 1 version" in view._buttons.undo.toolTip()


def test_a_deleted_folder_leaves_the_toc_and_a_restored_one_comes_back_before_the_reread(
        qtbot, tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="p1", workflow_name="sdxl_t2i",
                         workflow_version="v1",
                         params_json=json.dumps({"steps": 20}), workflow_json="{}"))
    db.update_generation("p1", status="completed",
                         output_files=json.dumps([{"filename": "a.png", "subfolder": ""}]))
    view = GalleryView(db, actions=GalleryEdits(db, places_in(tmp_path / "out"),
                                                  Trash(tmp_path / "trash")))
    qtbot.addWidget(view)
    view.refresh()
    rereads = []
    view._redraws._off_thread = lambda work, done: rereads.append((work, done))

    view._delete_rows([db.get_generation("p1")])
    assert "T2I SDXL" not in _workflow_rows(view._tree)

    view.restore_from_trash(["p1"])
    assert "T2I SDXL" in _workflow_rows(view._tree)
    assert rereads, "the reread still follows, to draw everything else"
    while rereads:
        work, done = rereads.pop(0)
        done(work())
    assert QApplication.overrideCursor() is None
