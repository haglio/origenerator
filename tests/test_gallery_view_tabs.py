from __future__ import annotations

import json
from unittest.mock import MagicMock

from PySide6.QtWidgets import (
    QSplitter,
    QTabWidget,
)

from origenerator import (
    gallery,
)
from origenerator.comfyui_client import ComfyUIClient
from origenerator.db import Database, NewGeneration
from origenerator.gui.gallery_view import _GROUP_ROLE, GalleryView
from origenerator.gui.generate_tab import GenerateTab
from origenerator.gui.source_tile import SourceTile
from origenerator.gui.viewport import Viewport
from tests.comfyui_folders import SUITE_FOLDERS
from tests.gallery_view_support import (
    _SDXL,
    _geometry,
    _image,
    _image_workflow,
    _png_bytes,
    _row,
    _video_workflow,
    _viewport_of,
)
from tests.real_db import database_of, keep_rows_on_disk, kept_file


def _animations(view):
    return view.generate_pane.current_generate_tab()._related._animations


def test_selecting_an_image_lists_the_videos_it_was_animated_into(qtbot):
    image = _image("img1", "a cat", 50, 1)
    video = _row("vid1", "wan22_i2v",
                 {"positive_prompt": "dance", "input_image": "sdxl_t2i_img1.png"},
                 "wan22_i2v_vid1.mp4")
    view = GalleryView(database_of([image, video]), client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()

    view._on_thumbnail_clicked("img1")
    assert not _animations(view).isHidden()
    assert len(_animations(view).findChildren(SourceTile)) == 1

    _animations(view).activated.emit("vid1")
    assert view._selected["prompt_id"] == "vid1"


def test_animation_strip_is_hidden_for_a_video_or_an_unanimated_image(qtbot):
    image = _image("img1", "a cat", 50, 1)
    lonely = _image("img2", "a dog", 50, 2)
    video = _row("vid1", "wan22_i2v",
                 {"input_image": "sdxl_t2i_img1.png"}, "wan22_i2v_vid1.mp4")
    view = GalleryView(database_of([image, lonely, video]), client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()
    for tab in view.generate_pane.generate_tabs():
        tab._viewport.show_media = MagicMock()

    view._on_thumbnail_clicked("vid1")
    assert [tile.heading for tile in _animations(view).findChildren(SourceTile)
            if not tile.isHidden()] == ["Animated from"]

    view._on_thumbnail_clicked("img2")
    assert _animations(view).isHidden()
    assert _animations(view).findChildren(SourceTile) == []


def test_clicking_thumbnail_shows_resolved_preview(qtbot, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]))
    qtbot.addWidget(view)
    view.refresh()
    _viewport_of(view).show_media = MagicMock()

    view._on_thumbnail_clicked("i1")

    assert _viewport_of(view).show_media.call_args.args == (
        kept_file("sdxl_t2i_i1.png"), "image", "i1")


def test_clicking_thumbnail_without_media_clears_preview(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]))
    qtbot.addWidget(view)
    view.refresh()
    _viewport_of(view).clear = MagicMock()
    _viewport_of(view).show_media = MagicMock()

    view._on_thumbnail_clicked("i1")

    assert _viewport_of(view).clear.called
    _viewport_of(view).show_media.assert_not_called()


def test_gallery_creates_a_viewport(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    assert isinstance(_viewport_of(view), Viewport)


def test_gallery_panes_sit_in_a_draggable_splitter(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)

    for splitter in (view._arrangement.panes, view._arrangement.folder_panes, view._arrangement.left_column):
        assert isinstance(splitter, QSplitter)
        assert not splitter.childrenCollapsible()
    assert view._arrangement.folder_panes.count() == 2
    assert view._arrangement.folder_panes.widget(0).isAncestorOf(view._tree)
    assert view._arrangement.folder_panes.widget(1).isAncestorOf(view._scroll)
    assert view._arrangement.left_column.count() == 2
    assert view._arrangement.left_column.widget(0) is view._arrangement.folder_panes
    assert view._arrangement.left_column.widget(1) is view.job_queue.view
    assert view._arrangement.panes.count() == 2
    assert view._arrangement.panes.widget(0) is view._arrangement.left_column
    assert view._arrangement.panes.widget(1).isAncestorOf(_viewport_of(view))
    assert not view._arrangement.panes.widget(1).isAncestorOf(view.job_queue.view)


def test_the_generate_panes_floor_is_the_tab_it_holds(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    tab = view.generate_pane.current_generate_tab()
    assert view._arrangement.panes.widget(1).minimumWidth() == 0
    assert view._arrangement.panes.widget(1).minimumSizeHint().width() >= tab.minimumSizeHint().width()
    assert tab.minimumSizeHint().width() == tab._contents_floor()


def test_the_generate_pane_is_a_tab_widget_of_editable_generate_tabs(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    assert isinstance(view.generate_pane, QTabWidget)
    assert view._arrangement.panes.widget(1).isAncestorOf(view.generate_pane)
    assert isinstance(view.generate_pane.widget(0), GenerateTab)
    assert view.generate_pane.widget(0).isAncestorOf(_viewport_of(view))


def test_selecting_a_thumbnail_loads_it_into_the_front_tab(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()

    view._on_thumbnail_clicked("i1")

    tab = view.generate_pane.current_generate_tab()
    assert tab is view.generate_pane.currentWidget()
    assert tab._displayed_row["prompt_id"] == "i1"


def test_a_rebuilds_reselection_leaves_the_active_tab_alone(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(view.toc.leaf_by_id["i1"])
    editing = view.generate_pane._add_subtab()
    editing._viewport.show_media = MagicMock()
    count = view.generate_pane.count()

    view._reselect_generation("i1")

    assert view._selected_row["prompt_id"] == "i1"
    assert view.generate_pane.currentWidget() is editing
    assert view.generate_pane.count() == count
    assert editing._displayed_row is None
    editing._viewport.show_media.assert_not_called()


def _current_form(view):
    return view.generate_pane.current_generate_tab()._param_form


def test_selecting_a_thumbnail_loads_its_params_into_the_form(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    params = dict(_SDXL.default_params(), positive_prompt="a wizard", seed=123)
    db.insert_generation(NewGeneration(
        prompt_id="g1", workflow_name="sdxl_t2i", workflow_version="v002",
        positive_prompt="a wizard", seed=123,
        params_json=json.dumps(params), workflow_json="{}",
    ))
    view = GalleryView(db, client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()

    view._on_thumbnail_clicked("g1")

    values = _current_form(view).get_values()
    assert values["positive_prompt"] == "a wizard"
    assert values["seed"] == 123


def test_a_rebuilds_reselection_does_not_reload_the_form(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    params = dict(_SDXL.default_params(), positive_prompt="a wizard")
    db.insert_generation(NewGeneration(
        prompt_id="g1", workflow_name="sdxl_t2i", workflow_version="v002",
        positive_prompt="a wizard", params_json=json.dumps(params), workflow_json="{}",
    ))
    view = GalleryView(db, client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(view.toc.leaf_by_id["g1"])
    view._on_thumbnail_clicked("g1")
    _current_form(view).set_values({"positive_prompt": "my edit"})

    view.refresh()

    assert _current_form(view).get_values()["positive_prompt"] == "my edit"


def test_selecting_an_unregistered_thumbnail_leaves_no_settings_from_before(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    db.insert_generation(NewGeneration(
        prompt_id="reg", workflow_name="sdxl_t2i", workflow_version="v002",
        positive_prompt="a cat", params_json=json.dumps(dict(_SDXL.default_params())),
        workflow_json="{}",
    ))
    db.insert_generation(NewGeneration(
        prompt_id="unreg", workflow_name="unknown", workflow_version="imported",
        params_json=json.dumps({"steps": 20}), workflow_json="{}",
    ))
    view = GalleryView(db, client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("reg")

    view._on_thumbnail_clicked("unreg")

    tab = view.generate_pane.current_generate_tab()
    assert tab._displayed_row["prompt_id"] == "unreg"
    assert tab._workflow_dropdown.currentIndex() == -1
    assert tab._param_form is None


def test_a_restored_selection_leaves_the_resting_tab_empty(qtbot, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)]
    db = database_of(rows)
    probe = GalleryView(db)
    qtbot.addWidget(probe)
    probe.refresh()
    probe._tree.setCurrentItem(probe.toc.leaf_by_id["i1"])
    folder_key = probe.selected_folder()

    view = GalleryView(db)
    qtbot.addWidget(view)
    _viewport_of(view).show_media = MagicMock()
    view.select_folder(folder_key)
    view.select_generation("i2")
    view.refresh()

    assert view.selected_generation() == "i2"
    tab = view.generate_pane.current_generate_tab()
    assert tab.is_blank(), (
        "restoring the selection refreshes the tab in front, and one that holds no generation must not "
        "come up as a blank form under someone else's image")
    tab._viewport.show_media.assert_not_called()


def _make_db(tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(
        prompt_id="p1",
        workflow_name="sdxl_t2i",
        workflow_version="v002",
        positive_prompt="a cat",
        negative_prompt="blurry",
        seed=7,
        params_json=json.dumps({"steps": 20}),
        workflow_json="{}",
    ))
    return db


def test_clicking_a_thumbnail_seeds_the_tab_with_its_parameters(qtbot, tmp_path):
    db = _make_db(tmp_path)
    view = GalleryView(db)
    qtbot.addWidget(view)

    view._on_thumbnail_clicked("p1")

    tab = view.generate_pane.current_generate_tab()
    assert tab._workflow_dropdown.currentData() == "sdxl_t2i"
    values = tab._param_form.get_values()
    assert (values["steps"], values["positive_prompt"], values["negative_prompt"],
            values["seed"]) == (20, "a cat", "blurry", 7)


def test_double_clicking_a_thumbnail_pins_the_tab_it_opened(qtbot, tmp_path):
    db = _make_db(tmp_path)
    view = GalleryView(db)
    qtbot.addWidget(view)
    view._on_thumbnail_clicked("p1")
    assert view.generate_pane._preview_tab is view.generate_pane.current_generate_tab()

    view._gallery_pane._thumbnail_double_clicked("p1")

    tab = view.generate_pane.current_generate_tab()
    assert tab.displayed_row()["prompt_id"] == "p1"
    assert view.generate_pane._preview_tab is None


def test_browsing_item_after_item_costs_one_tab(qtbot, tmp_path):
    db = _make_db(tmp_path)
    for i, prompt in enumerate(["a dog", "a heron", "a fox"], start=2):
        db.insert_generation(NewGeneration(
            prompt_id=f"p{i}", workflow_name="sdxl_t2i", workflow_version="v002",
            positive_prompt=prompt, seed=i, params_json=json.dumps({"steps": 20}),
            workflow_json="{}",
        ))
    view = GalleryView(db)
    qtbot.addWidget(view)

    for i in range(1, 5):
        view._on_thumbnail_clicked(f"p{i}")

    assert view.generate_pane.count() == 1


def test_a_double_click_then_a_click_leaves_two_tabs(qtbot, tmp_path):
    db = _make_db(tmp_path)
    db.insert_generation(NewGeneration(
        prompt_id="p2", workflow_name="sdxl_t2i", workflow_version="v002",
        positive_prompt="a dog", seed=8, params_json=json.dumps({"steps": 20}),
        workflow_json="{}",
    ))
    view = GalleryView(db)
    qtbot.addWidget(view)

    view._gallery_pane._thumbnail_double_clicked("p1")
    view._on_thumbnail_clicked("p2")

    assert view.generate_pane.count() == 2
    kept = view.generate_pane.widget(0)
    assert kept.displayed_row()["prompt_id"] == "p1"


def test_double_clicking_an_unregistered_thumbnail_still_pins_its_tab(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    db.insert_generation(NewGeneration(
        prompt_id="unreg", workflow_name="unknown", workflow_version="imported",
        params_json=json.dumps({"steps": 20}), workflow_json="{}",
    ))
    view = GalleryView(db)
    qtbot.addWidget(view)

    view._gallery_pane._thumbnail_double_clicked("unreg")

    assert view.generate_pane._preview_tab is None


def test_selecting_generation_shows_typical_time_in_the_loaded_tab(qtbot):
    rows = [
        _row("v1", "wan22_i2v", {"seed": 1}, "wan22_i2v_1.mp4", duration_seconds=700.0),
        _row("v2", "wan22_i2v", {"seed": 2}, "wan22_i2v_2.mp4", duration_seconds=724.0),
        _row("v3", "wan22_i2v", {"seed": 3}, "wan22_i2v_3.mp4", duration_seconds=800.0),
    ]
    view = GalleryView(database_of(rows), client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()
    for tab in view.generate_pane.generate_tabs():
        tab._viewport.show_media = MagicMock()

    view._on_thumbnail_clicked("v1")
    estimate = view.generate_pane.current_generate_tab()._estimate_label
    assert estimate.text() == "~12 min (based on 3 runs)"


def test_selecting_a_folder_shows_average_time_across_its_items(qtbot):
    rows = [
        _row("v1", "wan22_i2v", {"seed": 1}, "wan22_i2v_1.mp4", duration_seconds=700.0),
        _row("v2", "wan22_i2v", {"seed": 2}, "wan22_i2v_2.mp4", duration_seconds=724.0),
        _row("v3", "wan22_i2v", {"seed": 3}, "wan22_i2v_3.mp4", duration_seconds=800.0),
    ]
    view = GalleryView(database_of(rows))
    qtbot.addWidget(view)
    view.refresh()

    workflow = _video_workflow(view._tree)
    view._tree.setCurrentItem(workflow)
    assert view._avg_label.text() == "Average time: ~12 min (across 3 runs)"


def test_folder_without_timed_items_shows_no_average(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]))
    qtbot.addWidget(view)
    view.refresh()

    workflow = _image_workflow(view._tree)
    view._tree.setCurrentItem(workflow)
    assert view._avg_label.text() == ""


def _find_settings_node(view, predicate):
    def walk(item):
        group = item.data(0, _GROUP_ROLE)
        if isinstance(group, gallery.SettingsGroup) and predicate(group):
            return item
        for i in range(item.childCount()):
            hit = walk(item.child(i))
            if hit is not None:
                return hit
        return None
    half = _geometry(view._tree)
    for i in range(half.topLevelItemCount()):
        hit = walk(half.topLevelItem(i))
        if hit is not None:
            return hit
    return None


def test_untimed_prompt_folder_falls_back_to_workflow_time(qtbot):
    rows = [
        _row("v_untimed", "wan22_i2v", {"steps": 30, "seed": 2}, "wan22_i2v_2.mp4"),
        _row("v_timed", "wan22_i2v", {"steps": 20, "seed": 1}, "wan22_i2v_1.mp4",
             duration_seconds=1390.0),
    ]
    view = GalleryView(database_of(rows))
    qtbot.addWidget(view)
    view.refresh()

    node = _find_settings_node(
        view, lambda g: all(r.get("duration_seconds") is None for r in g.rows)
    )
    assert node is not None
    view._tree.setCurrentItem(node)
    assert view._avg_label.text() == "Average time: ~23 min (across 1 run)", (
        "a folder with no timed item is common for a single video prompt, which is rarely made again")


def test_timed_prompt_folder_uses_its_own_average_not_the_workflow(qtbot):
    rows = [
        _row("v_slow", "wan22_i2v", {"steps": 30, "seed": 9}, "wan22_i2v_9.mp4",
             duration_seconds=1390.0),
        _row("v1", "wan22_i2v", {"steps": 20, "seed": 1}, "wan22_i2v_1.mp4",
             duration_seconds=60.0),
        _row("v2", "wan22_i2v", {"steps": 20, "seed": 2}, "wan22_i2v_2.mp4",
             duration_seconds=80.0),
    ]
    view = GalleryView(database_of(rows))
    qtbot.addWidget(view)
    view.refresh()

    node = _find_settings_node(view, lambda g: {r["prompt_id"] for r in g.rows} == {"v1", "v2"})
    assert node is not None
    view._tree.setCurrentItem(node)
    assert view._avg_label.text() == "Average time: ~1 min (across 2 runs)"


def test_a_rebuild_takes_an_item_that_has_gone_off_the_tab_showing_it(qtbot, tmp_path):
    db = database_of([_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)])
    view = GalleryView(db)
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("i2")
    tab = view.generate_pane.current_generate_tab()
    gone = tmp_path / "gone.png"
    gone.write_bytes(_png_bytes())
    tab._viewport.show_image(gone)

    db.delete_generation("i2")
    view.refresh()

    assert not tab._viewport.is_showing_any([gone])


def test_an_item_shown_in_one_tab_leaves_every_other_tabs_generate_button_alone(
        qtbot, monkeypatch):
    rows = [_image(name, "a cat", steps, 1) for name, steps in (("i1", 20), ("i2", 30), ("i3", 30))]
    view = GalleryView(database_of(rows), client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("i1")
    view.generate_pane.pin_current_tab()
    view._on_thumbnail_clicked("i2")
    front = view.generate_pane.current_generate_tab()
    others = [tab for tab in view.generate_pane.generate_tabs() if tab is not front]
    reread = []
    for tab in others:
        monkeypatch.setattr(tab, "reread_generate_button", lambda tab=tab: reread.append(tab))

    view._on_thumbnail_clicked("i3")

    assert (len(others), view.generate_pane.current_generate_tab()) == (1, front)
    assert reread == [], "every click re-aimed the Generate button of every tab open"


def _two_tabs_open(qtbot):
    rows = [_image(name, "a cat", steps, 1) for name, steps in (("i1", 20), ("i2", 30))]
    view = GalleryView(database_of(rows), client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("i1")
    view.generate_pane.pin_current_tab()
    view._on_thumbnail_clicked("i2")
    front = view.generate_pane.current_generate_tab()
    [behind] = [tab for tab in view.generate_pane.generate_tabs() if tab is not front]
    return view, front, behind


def test_a_job_changing_reads_again_only_the_generate_button_in_front(qtbot, monkeypatch):
    view, front, behind = _two_tabs_open(qtbot)
    reread = []
    for tab in (front, behind):
        monkeypatch.setattr(tab, "reread_generate_button", lambda tab=tab: reread.append(tab))
        monkeypatch.setattr(tab, "refresh_generate_caption", lambda tab=tab: reread.append(tab))

    view.refresh()

    assert behind not in reread
    assert front in reread


def test_a_tab_brought_to_the_front_reads_its_generate_button_again(qtbot, monkeypatch):
    view, _front, behind = _two_tabs_open(qtbot)
    reread = []
    monkeypatch.setattr(behind, "reread_generate_button", lambda: reread.append(behind))

    view.generate_pane.setCurrentWidget(behind)

    assert reread == [behind]


def _link_tiles(view):
    return [tile for tile in _animations(view).findChildren(SourceTile) if not tile.isHidden()]


def _pending_video(prompt_id):
    return NewGeneration(
        prompt_id=prompt_id, workflow_name="wan22_i2v", workflow_version="v1",
        params_json=json.dumps({"positive_prompt": "dance",
                                "input_image": "sdxl_t2i_img1.png"}), workflow_json="{}")


def _showing_img1(qtbot):
    db = database_of([_image("img1", "a cat", 50, 1), _image("img2", "a dog", 50, 2)])
    view = GalleryView(db, client=ComfyUIClient(folders=SUITE_FOLDERS))
    qtbot.addWidget(view)
    view.refresh()
    view._on_thumbnail_clicked("img1")
    return db, view


def test_a_video_queued_from_the_image_shown_joins_its_links_at_once(qtbot):
    db, view = _showing_img1(qtbot)
    assert _link_tiles(view) == []

    db.insert_generation(_pending_video("vid1"))
    view.refresh()

    [tile] = _link_tiles(view)
    assert tile.run.scrim.text() == "Queued…"


def test_a_link_still_being_made_goes_to_that_item(qtbot):
    db, view = _showing_img1(qtbot)
    db.insert_generation(_pending_video("vid1"))
    view.refresh()

    _animations(view).activated.emit("vid1")

    assert view.generate_pane.current_generate_tab().shown_item() == "vid1"


def test_a_tab_behind_another_catches_its_links_up_as_it_comes_in_front(qtbot):
    db, view = _showing_img1(qtbot)
    view.pin_generate_tab()
    behind = view.generate_pane.current_generate_tab()
    view._on_thumbnail_clicked("img2")
    assert view.generate_pane.current_generate_tab() is not behind

    db.insert_generation(_pending_video("vid1"))
    view.refresh()
    assert behind._related._animations.isHidden()
    view.generate_pane.setCurrentWidget(behind)

    [tile] = _link_tiles(view)
    assert tile.prompt_id == "vid1"
