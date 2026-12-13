from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import shiboken6
from funestra.file_channel import consume_command_file, publish_whole
from funestra.hud_title import FAVORITES_LABEL
from funestra.main_hud import OSR2_PARKED, OSR2_RETRACTED
from funestra.messages import read_message
from funestra.satellite_hud import parse_hud
from funestra.status import FunestraStatus, status_fields
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QKeyEvent, QMovie, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel
from shared_ui.message_shape import INFO, WARNING
from shared_ui.testing import icons_drawn

from origenerator import gallery
from origenerator.db import Database
from origenerator.fun_time_mode import FunestraChannel, FunTimeSession, Rect
from origenerator.gallery.collection import ALL_ITEMS_KEY, ENHANCED_KEY, FAVORITES_KEY
from origenerator.gallery.orientations import TOGETHER
from origenerator.generation_state import GenerationSource
from origenerator.gui.collapsible_section import FoldHeader
from origenerator.gui.gallery_view import GalleryView, Shared
from origenerator.gui.generate_pane import GeneratePane
from origenerator.gui.generate_tab import GenerateTab
from origenerator.gui.pane_arrangement import SESSION_TOC_OPENING_WIDTH, TOC_OPENING_WIDTH
from origenerator.gui.panes import PaneSplitter
from origenerator.gui.slideshow_clip_seconds import STEP_S as CLIP_SECONDS_STEP_S
from origenerator.gui.slideshow_hud import slideshow_hud_model
from origenerator.slideshow_buttons import answer
from origenerator.trash import Genau
from origenerator.voice.app_commands import AppCommand
from origenerator.voice.commands import CollectionCommand, SurfaceCommand
from origenerator.workflows import WORKFLOW_REGISTRY
from origenerator.workflows.detail_parts import part_table
from origenerator.workflows.non_ai import non_ai_workflow
from tests.gallery_view_support import (
    _collection,
    _enhanced_image,
    _FakeRadio,
    _image,
    _keys_are_the_gallerys,
    _press_escape,
    _reroll_client,
    _row,
    _select_first_leaf,
    _SignalMotion,
    _tab_with_prompts,
    _will_move_on,
)
from tests.own_funestra_support import a_folder
from tests.real_db import database_of, keep_rows_on_disk
from tests.slideshow_hud_support import (
    open_both_orientations,
    program_of,
)


class _NoOsr2Word:
    def set_has_osr2(self, has_it):
        pass


def _funestras() -> dict:
    folder = a_folder()
    folder.mkdir(parents=True, exist_ok=True)
    return {f"{orientation}_funestra": FunestraChannel(
        playlist=folder / f"{orientation}.tsv", command_file=folder / f"{orientation}_cmd.txt",
        status_file=folder / f"{orientation}_status.txt", hud_file=folder / f"{orientation}_hud.json",
        message_file=folder / f"{orientation}_said.txt") for orientation in ("portrait", "landscape")}


def _session(tmp_path=None):
    return FunTimeSession(
        main_rect=Rect(0, 206, 853, 1234),
        command_file=None, paused_file=None, status_file=None,
        dashboard_cmd_file=None, **_funestras(),
    )


def _said_on(slideshow) -> str:
    return read_message(slideshow.channel.message_file).message


def _published_names(slideshow) -> list[str]:
    model = parse_hud(slideshow.channel.hud_file.read_text(encoding="utf-8"))
    return [button.command.removeprefix("portrait_") for row in model.rows for button in row
            if button.command]


def _as_items(rows):
    return [row if isinstance(row, tuple)
            else (f"{row['prompt_id']}.png", "image", row["prompt_id"],
                  row.get("thumbnail_path"))
            for row in rows]


def _a_gallery_showing(webp):
    class _Showing(GalleryView):
        def animated_preview(self, row):
            return str(webp)

    return _Showing


def _fun_time_view(qtbot, rows=()):
    view = GalleryView(database_of(list(rows)), fun_time=_session())
    qtbot.addWidget(view)
    return view


def _lit(model, action: str) -> bool:
    return next(button.lit for row in model.rows for button in row
                if button.command == action)


def test_fun_time_gallery_builds_no_shared_appliance_switches(qtbot):
    view = _fun_time_view(qtbot)
    view.set_radio_enabled(True)
    view.set_mic_enabled(True)

    assert (view.radio_enabled(), view.mic_enabled()) == (False, False), (
        "the room's sound is the Main Funestra's and its microphone Fun Time's: a second switch for "
        "either would be a switch over something this window does not hold")


def test_fun_time_gallery_builds_no_osr2_surface(qtbot):
    view = _fun_time_view(qtbot)
    assert view.osr2.motion is None, (
        "Fun Time's Main Funestra owns the OSR2 for the whole session, so a hosted Origenerator "
        "must offer no way to reach the device")
    assert view.osr2.driver is None
    assert view.osr2.control.isEnabled() is False
    assert view.osr2.control.state() == OSR2_PARKED
    assert view._osr2_controls is None


def test_fun_time_gallery_ignores_the_motion_keys(qtbot):
    view = _fun_time_view(qtbot)
    view.show()
    event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_J,
                      Qt.KeyboardModifier.NoModifier)
    assert view.keys.pressed(view, event) is False, (
        "Space and friends belong to Fun Time's own hotkeys while hosted; nothing here may "
        "swallow them")


def test_fun_time_gallery_does_not_put_the_standalone_osr2_state_on_but_hands_it_back_untouched(qtbot):
    view = _fun_time_view(qtbot)

    view.osr2.restore_state(OSR2_RETRACTED)

    assert view.osr2.control.state() == OSR2_PARKED, (
        "hosted, the device is the session's, so the state the standalone app was left in "
        "cannot be put on")
    assert view.osr2.state() == OSR2_RETRACTED, (
        "handed back untouched on the way out rather than saved over, since both runs keep the "
        "one state file")


def _the_panes(view):
    arrangement = view._arrangement
    return (view.generate_pane, arrangement.folder_panes.widget(0),
            arrangement.folder_panes.widget(1), view.job_queue.view)


def _placement(view) -> dict[str, bool]:
    generate, toc, gallery, queue = (
        pane.rect().translated(pane.mapTo(view, QPoint())) for pane in _the_panes(view))
    return {
        "the Generate pane over the TOC": generate.bottom() < toc.top(),
        "the TOC beside the Gallery pane": (toc.right() < gallery.left()
                                            and toc.top() == gallery.top()),
        "the Job Queue under the TOC": toc.bottom() < queue.top(),
        "the Job Queue beside the Generate pane": queue.right() < generate.left(),
    }


def _shown(qtbot, view, size=(600, 900)):
    view.resize(*size)
    with qtbot.waitExposed(view):
        view.show()
    return view


_FOLDED = {"the Generate pane over the TOC": True, "the TOC beside the Gallery pane": True,
           "the Job Queue under the TOC": True, "the Job Queue beside the Generate pane": False}
_SIDE_BY_SIDE = {"the Generate pane over the TOC": False, "the TOC beside the Gallery pane": True,
                 "the Job Queue under the TOC": True, "the Job Queue beside the Generate pane": True}


def test_fun_time_gallery_stacks_the_generate_tabs_over_the_gallery_pane(qtbot):
    view = _shown(qtbot, _fun_time_view(qtbot))

    assert view._arrangement.folded
    assert _placement(view) == _FOLDED


def test_a_gallery_folds_into_a_session_and_back_without_moving_a_pane_out_of_its_place(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    holders = [pane.parentWidget() for pane in _the_panes(view)]

    view.become_hosted(_session())
    held_while_hosted = [pane.parentWidget() for pane in _the_panes(view)]
    view.become_standalone()

    assert held_while_hosted == holders, (
        "a pane moved to another holder takes every widget in it through Qt's restyling, which"
        " froze the window for seconds as Fun Time took it in")
    assert [pane.parentWidget() for pane in _the_panes(view)] == holders


def test_fun_time_gallery_gives_the_lower_corner_to_the_queue(qtbot):
    view = _shown(qtbot, _fun_time_view(qtbot))
    toc = view._arrangement.folder_panes.widget(0)
    corner = view.job_queue.view.mapTo(view, view.job_queue.view.rect().bottomLeft())
    tree_foot = toc.mapTo(view, toc.rect().bottomLeft())
    assert tree_foot.y() < corner.y()
    assert view.job_queue.view.mapTo(view, view.job_queue.view.rect().topLeft()).x() <= (
        toc.mapTo(view, toc.rect().topLeft()).x()
    )


def test_fun_time_gallery_has_no_chevron_to_fold_its_toc_away(qtbot):
    with icons_drawn() as drawn:
        view = _fun_time_view(qtbot)
        view.grab()

    folds = [header.fold for header in view.findChildren(FoldHeader)
             if not view.generate_pane.isAncestorOf(header)]
    sideways = sorted({name for name in drawn + folds if name in ("chevron_left", "chevron_right")})
    assert sideways == ["chevron_left", "chevron_right"], (
        "outside the Generate pane's sections the only sideways chevrons are Back's and"
        " Forward's: one that folded the TOC away would read as a third of them, and folding"
        " gains a column this narrow very little")


def test_fun_time_gallery_opens_its_toc_wider_than_a_window_of_its_own_starts_it(qtbot):
    view = _shown(qtbot, _fun_time_view(qtbot), (900, 1400))

    assert SESSION_TOC_OPENING_WIDTH > TOC_OPENING_WIDTH
    assert view._arrangement.folder_panes.widget(0).width() == SESSION_TOC_OPENING_WIDTH


def test_fun_time_gallery_draws_the_whole_row_over_its_toc_at_the_gallery_pane_buttons_size(qtbot):
    view = _fun_time_view(qtbot)
    with qtbot.waitExposed(view):
        view.show()

    row = (view._tree.separate_button, view._tree.together_button,
           view._tree.over_the_lists.reticle, view._tree.over_the_lists.up_arrow,
           view._tree.over_landscape.reticle, view._tree.over_landscape.up_arrow)
    assert all(button.isVisible() for button in row)
    assert {button.size() for button in row} == {view._buttons.favorite.size()}


def test_standalone_gallery_keeps_its_panes_side_by_side(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    _shown(qtbot, view, (1400, 900))

    assert not view._arrangement.folded
    assert _placement(view) == _SIDE_BY_SIDE


def test_a_headset_gallery_keeps_the_standalone_panes_side_by_side(qtbot):
    view = GalleryView(database_of([]), fun_time=replace(
        _session(), frames_file=Path("frame.bin"), input_file=Path("input.txt")))
    qtbot.addWidget(view)

    assert not view._arrangement.folded, (
        "the headset got the upright fold, which is the Random Faves Browser's rect asking for it")


def _row_of(item) -> dict:
    return {"prompt_id": item[2], "output_files": "[]", "thumbnail_path": item[3]}


def _items_of(rows) -> list:
    return [(row["thumbnail_path"], "image", row["prompt_id"], row["thumbnail_path"])
            for row in rows]


class _Slides(NamedTuple):
    name: str
    width: int
    height: int
    count: int = 1


def _open_slideshow(view, monkeypatch, tmp_path, slides):
    name, width, height, count = slides
    still = tmp_path / f"{name}.png"
    Image.new("RGB", (width, height)).save(still)
    items = [(str(still), "image", f"id-{name}-{n}", str(still))
             for n in range(count)]
    monkeypatch.setattr(view, "rows_to_play",
                        lambda: [{"prompt_id": item[2], "workflow_name": "sdxl_t2i",
                                  "params_json": json.dumps({"width": width, "height": height})}
                                 for item in items])
    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: list(items))
    monkeypatch.setattr(view, "slideshow_subject", lambda: name)
    view.slideshows.start()
    if view._fun_time is not None:
        view.fill_the_region("portrait" if height > width else "landscape")


def test_slideshow_lands_in_the_region_matching_its_orientation(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    slideshow = view.slideshows._region_slideshows["portrait"]
    assert slideshow is not None
    assert slideshow.is_showing()
    assert slideshow.channel is view._fun_time.funestra("portrait")


def test_both_regions_can_hold_a_slideshow_at_once(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("wide", 200, 100))
    portrait = view.slideshows._region_slideshows["portrait"]
    landscape = view.slideshows._region_slideshows["landscape"]
    assert portrait is not None, (
        "the point of sending slideshows to the satellite regions: the main window stays usable "
        "while up to two slideshows run")
    assert portrait.is_showing()
    assert landscape is not None, (
        "the point of sending slideshows to the satellite regions: the main window stays usable "
        "while up to two slideshows run")
    assert landscape.is_showing()
    assert portrait is not landscape


def _both_regions_playing(view, qtbot, monkeypatch, tmp_path):
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("wide", 200, 100))
    slideshows = view.slideshows._region_slideshows
    return slideshows["portrait"], slideshows["landscape"]


def test_each_regions_clip_seconds_step_without_the_others(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    portrait, landscape = _both_regions_playing(view, qtbot, monkeypatch, tmp_path)
    before = landscape.clip_seconds

    portrait.step_clip_seconds(2)

    assert portrait.clip_seconds == before + 2 * CLIP_SECONDS_STEP_S
    assert landscape.clip_seconds == before


def test_each_satellite_opens_at_the_clip_seconds_of_its_orientation(
        qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    view._clip_seconds.of("portrait").set_seconds(9)
    view._clip_seconds.of("landscape").set_seconds(5)

    portrait, landscape = _both_regions_playing(view, qtbot, monkeypatch, tmp_path)

    assert (portrait.clip_seconds, landscape.clip_seconds) == (9, 5)


def test_the_next_slideshow_on_a_region_opens_at_the_clip_seconds_set_there(
        qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("first", 100, 200))
    first = view.slideshows._region_slideshows["portrait"]
    first.step_clip_seconds(3)

    _open_slideshow(view, monkeypatch, tmp_path, _Slides("second", 90, 200))

    second = view.slideshows._region_slideshows["portrait"]
    assert second.clip_seconds == first.clip_seconds


def test_a_slideshow_in_a_session_begins_on_the_one_item_picked(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    last = view.slideshows._region_slideshows["portrait"]
    closed_on = last._set.playlist.current().prompt_id
    last.close()
    picked = next(f"id-tall-{n}" for n in range(3) if f"id-tall-{n}" != closed_on)
    monkeypatch.setattr(view, "selected_prompt_ids", lambda: [picked])

    view.slideshows.start()

    slideshow = view.slideshows._region_slideshows["portrait"]
    assert slideshow._set.playlist.current().prompt_id == picked


def test_in_fun_time_the_slideshow_button_is_lit_while_a_satellite_plays_the_folder_in_view(
        qtbot, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    view = _fun_time_view(qtbot, [_image("i1", "a cat", 50, 1)])
    view.refresh()
    _select_first_leaf(view)

    view._buttons.slideshow.click()
    assert view._buttons.slideshow.isChecked()

    view._tree.setCurrentItem(view.toc.item_for(ALL_ITEMS_KEY))
    assert not view._buttons.slideshow.isChecked()



def test_in_fun_time_a_favorites_slideshow_leaves_the_slideshow_button_gray_on_enhanced(
        qtbot, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    db = database_of([_image("i1", "a cat", 50, 1), _enhanced_image("i2", "a cat", 50, 2)])
    db.set_generation_favorite("i1", True)
    view = GalleryView(db, fun_time=_session())
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(_collection(view, FAVORITES_KEY))
    view._buttons.slideshow.click()
    assert view._buttons.slideshow.isChecked()

    view._tree.setCurrentItem(_collection(view, ENHANCED_KEY))

    assert not view._buttons.slideshow.isChecked()

def test_esc_reaching_a_gallery_in_a_session_asks_the_session_for_omnipause(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    _keys_are_the_gallerys(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("wide", 200, 100))
    slideshow = view.slideshows._region_slideshows["landscape"]

    assert _press_escape(view) is True

    channel = tmp_path / "dashboard_cmd.txt"
    assert channel.read_text(encoding="utf-8").split() == ["omnipause_toggle"]
    assert slideshow.is_showing()


def test_a_new_slideshow_takes_over_what_the_region_plays(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("first", 100, 200))
    first = view.slideshows._region_slideshows["portrait"]
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("second", 90, 200))
    second = view.slideshows._region_slideshows["portrait"]
    assert second is first
    assert [slide.prompt_id for slide in second.whole_set()] == ["id-second-0"]
    assert second.is_showing()


def test_a_preview_double_click_lands_its_slideshow_on_the_matching_region(qtbot, tmp_path):
    view = _fun_time_view(qtbot)
    wide = tmp_path / "wide.png"
    Image.new("RGB", (200, 100)).save(wide)

    slideshow = view.slideshows.open_on_preview((str(wide), "image"), None)

    assert view.region_slideshow("landscape") is slideshow
    assert slideshow.channel is view._fun_time.funestra("landscape")


def _a_region_slideshow_beside_the_gallerys_radio(qtbot, tmp_path):
    radio = _FakeRadio()
    view = GalleryView(database_of([]), fun_time=_session(), shared=Shared(radio=radio))
    qtbot.addWidget(view)
    wide = tmp_path / "wide.png"
    Image.new("RGB", (200, 100)).save(wide)
    slideshow = view.slideshows.open_on_preview((str(wide), "image"), None)
    return view, slideshow, radio


def test_a_region_slideshow_plays_none_of_the_gallerys_radio(qtbot, tmp_path):
    _view, _slideshow, radio = _a_region_slideshow_beside_the_gallerys_radio(qtbot, tmp_path)

    assert radio.held == [], (
        "hosted, each Satellite Funestra plays the stations the session deals it")


def test_a_preview_double_click_opens_the_slideshow_on_a_region(qtbot, tmp_path):
    view = _fun_time_view(qtbot)
    view.show()
    tab = view.generate_pane.current_generate_tab()
    wide = tmp_path / "wide.png"
    Image.new("RGB", (200, 100)).save(wide)
    tab._viewport.show_media(str(wide), "image")

    qtbot.mouseDClick(tab._viewport, Qt.MouseButton.LeftButton,
                      pos=QPoint(tab._viewport.width() // 2,
                                 tab._viewport.height() // 2))

    slideshow = view.region_slideshow("landscape")
    assert slideshow is not None
    assert slideshow.is_showing()
    assert slideshow.channel is view._fun_time.funestra("landscape")


def test_a_presented_slideshow_wears_the_funestras_own_hud(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    slideshow = view.slideshows._region_slideshows["portrait"]

    names = _published_names(slideshow)
    assert {"prev", "next", "lock", "trash"} <= set(names)
    assert "minimize" not in names, (
        "the window a Funestra's minimize parks is not this slideshow's")


def test_a_click_on_a_tabs_viewport_in_a_session_asks_the_session_for_omnipause(
        qtbot, tmp_path):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)

    QTest.mousePress(_tab_with_prompts(view)._viewport, Qt.MouseButton.LeftButton)

    channel = tmp_path / "dashboard_cmd.txt"
    assert channel.read_text(encoding="utf-8").split() == ["omnipause_toggle"]


def test_a_spoken_pause_slideshow_asks_the_room_for_omnipause_and_play_slideshow_asks_it_back(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    channel = tmp_path / "dashboard_cmd.txt"

    assert view.run_spoken_command("portrait pause slideshow")
    assert channel.read_text(encoding="utf-8").split() == ["omnipause_toggle"]

    view.set_room_paused(True)
    assert view.run_spoken_command("portrait play slideshow")
    assert channel.read_text(encoding="utf-8").split() == ["omnipause_toggle", "omnipause_toggle"]


def _the_funestra_says(slideshow, *, idle: bool = False, **fields) -> None:
    shown = str(slideshow._set.playlist.current()[0])
    lines = {**status_fields(FunestraStatus(video=shown, **fields)), "loads": "1",
             "asked_load": "0", "asked_step": "0", "idle": "1" if idle else "0",
             "showing": shown}
    publish_whole(slideshow.channel.status_file,
                  "".join(f"{key}={value}\n" for key, value in lines.items()))


def _session_with_dashboard(tmp_path):
    return FunTimeSession(
        main_rect=Rect(0, 206, 853, 1234),
        command_file=None, paused_file=None, status_file=None,
        dashboard_cmd_file=tmp_path / "dashboard_cmd.txt", **_funestras(),
    )


def test_a_double_click_on_a_non_ai_video_in_a_session_plays_it_on_the_main_funestra(
        qtbot, tmp_path):
    video = tmp_path / "non_AI" / "sample" / "full" / "video one.mp4"
    non_ai = {**_image("n1", "", 50, 1), "workflow_name": non_ai_workflow("sample full"),
              "source": "non_ai", "workflow_version": "non_ai",
              "params_json": json.dumps({"folder": "sample/full"}),
              "output_files": json.dumps([{"filename": video.name, "library_path": str(video)}])}
    view = GalleryView(database_of([non_ai]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    view.refresh()

    view._gallery_pane.slideshow_requested.emit("n1")

    assert (tmp_path / "dashboard_cmd.txt").read_text(encoding="utf-8").splitlines() == [
        f"kino_play|{video}"]
    assert not any(view.slideshows._region_slideshows.values())


def _non_ai_row(prompt_id: str, video) -> dict:
    return {**_image(prompt_id, "", 50, 1), "workflow_name": non_ai_workflow("sample full"),
            "source": "non_ai", "workflow_version": "non_ai",
            "params_json": json.dumps({"folder": "sample/full"}),
            "output_files": json.dumps([{"filename": video.name, "library_path": str(video)}])}


def _ids_a_slideshow_takes_from_the_folder_of(view, prompt_id: str) -> list[str]:
    director = view.slideshows
    folder = director._location_of(director._row_for(prompt_id))
    return [row["prompt_id"] for row in director.rows_at(folder)]


def test_in_a_session_no_slideshow_takes_a_non_ai_video_and_standalone_they_do(
        qtbot, tmp_path, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    rows = [_image("i1", "a cat", 50, 1),
            _non_ai_row("n1", tmp_path / "non_AI" / "sample" / "full" / "video one.mp4")]
    hosted = GalleryView(database_of(rows), fun_time=_session_with_dashboard(tmp_path))
    standalone = GalleryView(database_of(rows))
    for view in (hosted, standalone):
        qtbot.addWidget(view)
        view.refresh()
        monkeypatch.setattr(view.slideshows, "_listing",
                            lambda: SimpleNamespace(shown=["i1", "n1"]))

    assert (_ids_a_slideshow_takes_from_the_folder_of(hosted, "n1"),
            _ids_a_slideshow_takes_from_the_folder_of(standalone, "n1")) == ([], ["n1"])
    assert ([row["prompt_id"] for row in hosted.slideshows._listed_rows()],
            [row["prompt_id"] for row in standalone.slideshows._listed_rows()]) == (
        ["i1"], ["i1", "n1"])


def test_a_double_click_on_a_non_ai_videos_preview_in_a_session_plays_it_on_the_main_funestra(
        qtbot, tmp_path):
    video = tmp_path / "non_AI" / "sample" / "full" / "video one.mp4"
    view = GalleryView(database_of([_non_ai_row("n1", video)]),
                       fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    view.refresh()

    opened = view.slideshows.open_on_preview((video, "video"), "n1")

    assert opened is None
    assert (tmp_path / "dashboard_cmd.txt").read_text(encoding="utf-8").splitlines() == [
        f"kino_play|{video}"]
    assert not any(view.slideshows._region_slideshows.values())


def test_a_double_click_on_one_of_genaus_videos_in_a_session_plays_it_in_genau(qtbot, tmp_path):
    genau = Genau(tmp_path / "genau" / "kept")
    video = genau.flicks / "2D" / "non_AI" / "video one.mp4"
    view = GalleryView(database_of([_non_ai_row("n1", video)]),
                       fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    view.refresh()
    view.slideshows._genau = genau

    view._gallery_pane.slideshow_requested.emit("n1")

    assert (tmp_path / "dashboard_cmd.txt").read_text(encoding="utf-8").splitlines() == [
        f"genau_play|{video}"]


def _a_flick_in_fun_time(qtbot, tmp_path):
    video = tmp_path / "videos" / "flick one.mp4"
    video.parent.mkdir()
    video.write_bytes(b"")
    flick = {**_image("s1", "", 50, 1), "workflow_name": "wan22_flf2v_loop",
             "output_files": json.dumps([{"filename": video.name, "library_path": str(video)}])}
    view = GalleryView(database_of([flick]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    view.refresh()
    return view, video


def _played_in_genau_on_the_main_funestra_alone(view, tmp_path, video) -> bool:
    return ((tmp_path / "dashboard_cmd.txt").read_text(encoding="utf-8").splitlines()
            == [f"genau_play|{video}"]
            and not any(view.slideshows._region_slideshows.values()))


def test_a_double_click_on_a_flicks_tile_in_fun_time_plays_it_in_genau(qtbot, tmp_path):
    view, video = _a_flick_in_fun_time(qtbot, tmp_path)

    view._gallery_pane.slideshow_requested.emit("s1")

    assert _played_in_genau_on_the_main_funestra_alone(view, tmp_path, video)


def test_a_double_click_on_a_flicks_viewport_in_fun_time_plays_it_in_genau(qtbot, tmp_path):
    view, video = _a_flick_in_fun_time(qtbot, tmp_path)

    assert view.slideshows.open_on_preview((video, "video"), "s1") is None
    assert _played_in_genau_on_the_main_funestra_alone(view, tmp_path, video)


def _fox_library(tmp_path):
    tall = tmp_path / "tall.png"
    Image.new("RGB", (100, 200)).save(tall)
    rows = [_image("g1", "a red fox", 50, 1), _image("g2", "a red fox", 50, 2),
            _image("g3", "a red fox at dawn", 50, 1), _image("g4", "a blue car", 30, 9),
            _row("v1", "wan22_i2v",
                 {"positive_prompt": "the fox runs", "noise_seed": 5,
                  "input_image": "sdxl_t2i_g1.png"},
                 "wan22_i2v_v1.mp4", video_actions=json.dumps(["alpha"]))]
    for row in rows:
        row["thumbnail_path"] = str(tall)
        if row["workflow_name"] == "sdxl_t2i":
            row["params_json"] = json.dumps(
                {**json.loads(row["params_json"]), "width": 720, "height": 1280})
    return rows


def _open_the_fox_slideshow(qtbot, view, monkeypatch, rows):
    view.refresh()
    monkeypatch.setattr(view, "rows_to_play", lambda: rows)
    monkeypatch.setattr(view.slideshows, "items_of", _as_items)
    monkeypatch.setattr(view, "slideshow_subject", lambda: "the fox folder")
    view.slideshows.start()
    view.fill_the_region("portrait")
    slideshow = view.region_slideshow("portrait")
    slideshow.show_item("g1.png")
    return slideshow


def test_the_huds_map_is_the_gamma_around_the_slide_on_screen(qtbot, tmp_path, monkeypatch):
    rows = _fox_library(tmp_path)
    view = GalleryView(database_of(rows), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    slideshow = _open_the_fox_slideshow(qtbot, view, monkeypatch, rows)

    model = slideshow_hud_model("portrait", slideshow)

    assert model.corner.path == "g1.png"
    assert [cell.path for cell in model.seeds] == ["g2.png"]
    a_configuration, an_action = model.actions
    assert (a_configuration.path, an_action.path) == ("g3.png", "v1.png")
    assert (a_configuration.label, an_action.label) == ("", "alpha")
    assert model.current_action == "Source image"
    assert (model.seed_count, model.action_count) == (2, 3)
    assert model.playing == ("corner", 0)
    assert model.active_loop == ""
    assert model.title == "Unlocked · Latest", (
        "a slideshow started on a folder of folders plays it in the order the gallery lists it")
    assert model.locked is False

    slideshow.slideshow_toggle_lock()
    _the_funestra_says(slideshow, locked=True)
    slideshow.tick()
    assert slideshow_hud_model("portrait", slideshow).locked is True


def test_the_map_re_homes_on_whatever_the_slideshow_moves_to(qtbot, tmp_path, monkeypatch):
    rows = _fox_library(tmp_path)
    view = GalleryView(database_of(rows), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    slideshow = _open_the_fox_slideshow(qtbot, view, monkeypatch, rows)

    slideshow.show_item("g4.png")

    model = slideshow_hud_model("portrait", slideshow)
    assert model.corner.path == "g4.png"
    assert (model.seeds, model.actions) == ((), ())


def test_a_map_click_on_a_cell_the_set_never_held_plays_it_all_the_same(qtbot, tmp_path, monkeypatch):
    rows = _fox_library(tmp_path)
    view = GalleryView(database_of(rows), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    view.refresh()
    monkeypatch.setattr(view, "rows_to_play", lambda: rows[:2])
    monkeypatch.setattr(view.slideshows, "items_of", _as_items)
    monkeypatch.setattr(view, "slideshow_subject", lambda: "the fox folder")
    view.slideshows.start()
    view.fill_the_region("portrait")
    slideshow = view.region_slideshow("portrait")
    slideshow.show_item("g1.png")

    slideshow.show_item("v1.png")

    assert slideshow._set.playlist.current()[2] == "v1"
    assert slideshow.hud_map().corner.path == "v1.png"


def test_a_hud_map_click_jumps_the_slideshow_to_that_item(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    still_b = tmp_path / "b.png"
    Image.new("RGB", (100, 200)).save(still_b)
    items = [(str(tmp_path / "tall.png"), "image", "id-a", str(tmp_path / "tall.png")),
             (str(still_b), "image", "id-b", str(still_b))]
    Image.new("RGB", (100, 200)).save(tmp_path / "tall.png")
    monkeypatch.setattr(view, "rows_to_play",
                        lambda: [{"prompt_id": item[2], "workflow_name": item[2],
                                  "thumbnail_path": item[3]} for item in items])
    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: list(items))
    monkeypatch.setattr(view, "slideshow_subject", lambda: "a folder")
    view.slideshows.start()
    view.fill_the_region("portrait")
    slideshow = view.slideshows._region_slideshows["portrait"]

    slideshow.show_item(str(still_b), lock=True)

    assert slideshow._set.playlist.current()[0] == str(still_b)
    told = consume_command_file(slideshow.channel.command_file, uppercase=False)
    assert [verb for verb in told if verb.startswith("LOCK_")][-1].startswith("LOCK_ON")


def test_a_latest_slideshow_plays_newest_first_not_shuffled(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    monkeypatch.setattr(view, "_current_collection_key", lambda: ALL_ITEMS_KEY)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.slideshows._region_slideshows["portrait"]

    assert slideshow._set.playlist.order == [0, 1, 2]
    assert slideshow.hud_order_label == "Latest"


def test_favorites_on_a_slideshow_narrows_the_set_to_the_favorites(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    monkeypatch.setattr(view.slideshows, "_is_favorite", lambda prompt_id: prompt_id == "id-tall-1")
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.slideshows._region_slideshows["portrait"]

    answer(slideshow, "favorites")

    assert slideshow.hud_favorites_filter is True
    assert slideshow.pass_size() == 1
    model = slideshow_hud_model("portrait", slideshow)
    assert _lit(model, "portrait_favorites")
    assert FAVORITES_LABEL in model.title

    answer(slideshow, "favorites")
    assert slideshow.pass_size() == 3
    slideshow._set.playlist.jump_to(1)
    assert slideshow.hud_is_favorite is True, (
        "every item of this fixture shares one file, so the slideshow is stepped to the "
        "favorite by its position and not by its path")
    slideshow._set.playlist.jump_to(0)
    assert slideshow.hud_is_favorite is False


def test_a_hosted_slideshow_keeps_up_with_its_own_folder(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    portrait = view.region_slideshow("portrait")
    view.slideshows._live_slideshows = [(portrait, "folder-a")]
    landed = {"prompt_id": "new-1"}
    monkeypatch.setattr(view.slideshows, "rows_at",
                        lambda key: [landed] if key == "folder-a" else [])
    still = tmp_path / "new.png"
    Image.new("RGB", (100, 200)).save(still)
    monkeypatch.setattr(view.slideshows, "items_of",
                        lambda rows: [(str(still), "image", "new-1", str(still))])
    before = portrait.pass_size()

    view.slideshows.note_finished(landed)

    assert portrait.pass_size() == before + 1, (
        "each slideshow is fed from the folder it opened at: by the time a Populate item lands "
        "the Gallery pane has usually moved on, and the two regions may be playing different "
        "folders")


def test_a_landing_reaches_only_the_slideshow_playing_its_folder(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("wide", 200, 100))
    portrait, landscape = view.region_slideshow("portrait"), view.region_slideshow("landscape")
    view.slideshows._live_slideshows = [(portrait, "folder-a"), (landscape, "folder-b")]
    landed = {"prompt_id": "new-1"}
    monkeypatch.setattr(view.slideshows, "rows_at",
                        lambda key: [landed] if key == "folder-b" else [])
    still = tmp_path / "new.png"
    Image.new("RGB", (200, 100)).save(still)
    monkeypatch.setattr(view.slideshows, "items_of",
                        lambda rows: [(str(still), "image", "new-1", str(still))])
    counts = [portrait.pass_size(), landscape.pass_size()]

    view.slideshows.note_finished(landed)

    assert portrait.pass_size() == counts[0]
    assert landscape.pass_size() == counts[1] + 1


def test_a_spoken_side_and_collection_plays_it_on_that_region(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    still = tmp_path / "wide.png"
    Image.new("RGB", (200, 100)).save(still)
    rows = [{"prompt_id": "new-1", "thumbnail_path": str(still)}]
    monkeypatch.setattr(view.library.reading, "rows_at",
                        lambda key: rows if key == "__recents__::landscape" else [])
    monkeypatch.setattr(view.slideshows, "items_of",
                        lambda r: [(str(still), "image", row["prompt_id"], str(still))
                                   for row in r])

    view._voice.on_command(CollectionCommand("__recents__", "landscape"))

    slideshow = view.region_slideshow("landscape")
    assert slideshow is not None
    assert slideshow.is_showing()
    assert slideshow.hud_order_label == "Latest"
    assert view.region_slideshow("portrait") is None


def test_a_spoken_side_and_collection_leaves_the_gallery_pane_where_it_was(qtbot, tmp_path):
    view = _fun_time_view(qtbot, _fox_library(tmp_path))
    view.refresh()
    browsing = view.selected_folder_key()

    view._voice.on_command(CollectionCommand("__recents__", "portrait"))

    assert view.selected_folder_key() == browsing, (
        "a spoken side and collection starts a slideshow and is no request to browse, so the "
        "Gallery pane stays where it was")


def test_the_maps_loop_button_loops_the_seed_row_and_the_next_press_ends_it(
        qtbot, tmp_path, monkeypatch):
    rows = _fox_library(tmp_path)
    view = GalleryView(database_of(rows), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    slideshow = _open_the_fox_slideshow(qtbot, view, monkeypatch, rows)

    answer(slideshow, "seed_loop")

    assert [item[2] for item in slideshow._set.playlist.items] == ["g1", "g2"]
    model = slideshow_hud_model("portrait", slideshow)
    assert model.active_loop == "seed"
    assert model.filter_query == model.current_action == "Source image", (
        "a seed loop lights the row it is playing, which is what that row's button says about "
        "it; an action filter would light every row it keeps")
    assert model.title.startswith("Looping seeds")
    assert "Unlocked" not in model.title, (
        "a set playing through holds nothing, so the line drops Unlocked, exactly as a looping "
        "Satellite's does")
    assert _said_on(slideshow) == "Looping seeds: 2"

    answer(slideshow, "no_loop")

    assert slideshow.is_showing()
    assert slideshow.pass_size() == 3, (
        "the folder plays as its list shows it, one item for each run")
    assert slideshow._set.playlist.current()[2] == "g1"
    dropped = slideshow_hud_model("portrait", slideshow)
    assert dropped.active_loop == ""
    assert "Looping" not in dropped.title


def test_more_seeds_widens_the_row_to_the_nearest_configurations_and_loops_it(
        qtbot, tmp_path, monkeypatch):
    rows = _fox_library(tmp_path)
    view = GalleryView(database_of(rows), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    slideshow = _open_the_fox_slideshow(qtbot, view, monkeypatch, rows)

    answer(slideshow, "more_seeds")

    model = slideshow_hud_model("portrait", slideshow)
    assert [cell.path for cell in model.seeds] == ["g2.png", "g3.png"]
    assert model.seed_count == 4
    assert model.active_loop == "seed"
    assert [item[2] for item in slideshow._set.playlist.items] == ["g1", "g2", "g3", "g4"]
    assert _said_on(slideshow) == "More seeds"


def test_the_base_state_is_not_a_loop_and_says_so(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    tall = tmp_path / "tall.png"
    Image.new("RGB", (100, 200)).save(tall)
    base = [(str(tall), "image", f"lib-{n}", str(tall)) for n in range(4)]
    monkeypatch.setattr(view.slideshows, "rows_at",
                        lambda key: ([_row_of(item) for item in base]
                                     if key == "__all__::portrait" else []))
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)

    open_both_orientations(view)

    slideshow = view.region_slideshow("portrait")
    model = slideshow_hud_model("portrait", slideshow)
    assert model.active_loop == "", (
        "a region browsing its whole library is what a Satellite does with no loop on, so its "
        "HUD must read that way")
    assert model.title == "Unlocked · Shuffle"


def test_a_region_the_session_wants_never_stays_empty(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    tall = tmp_path / "tall.png"
    Image.new("RGB", (100, 200)).save(tall)
    base = [(str(tall), "image", f"lib-{n}", str(tall)) for n in range(4)]
    library = {"rows": []}
    monkeypatch.setattr(view.slideshows, "rows_at",
                        lambda key: ([_row_of(item) for item in library["rows"]]
                                     if key == "__all__::portrait" else []))
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)

    open_both_orientations(view)
    assert view.region_slideshow("portrait") is None

    library["rows"] = base
    view.refresh()
    slideshow = view.region_slideshow("portrait")
    assert slideshow is not None, (
        "not a dead end: the session's open can arrive before the first refresh has read the "
        "library, the launch racing the boot, so a region asked for too early is filled on the "
        "next refresh")

    slideshow.close()
    later = view.region_slideshow("portrait")
    assert later is not None, (
        "the Funestra under a region is blacked for the whole mode, so a region left empty is a "
        "black rectangle, not a fallback")
    assert later is not slideshow

    view.close_the_slideshows()
    assert view.region_slideshow("portrait") is None


def test_a_spoken_favorites_is_the_slideshows_own_favorites_switch(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    monkeypatch.setattr(view.slideshows, "_is_favorite", lambda prompt_id: prompt_id == "id-tall-1")
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.region_slideshow("portrait")

    view._voice.on_command(CollectionCommand(FAVORITES_KEY, "portrait"))
    assert slideshow.hud_favorites_filter is True, (
        "on a Funestra the word favorites is the Favorites switch, which the HUD has a button for; opening "
        "the collection as a fresh slideshow would answer it with something else entirely")
    assert slideshow.pass_size() == 1

    view._voice.on_command(CollectionCommand(FAVORITES_KEY, "portrait"))
    assert slideshow.hud_favorites_filter is True, "said again, favorites stays on"

    assert view.run_spoken_command("portrait favorites off")
    assert slideshow.hud_favorites_filter is False


def test_a_spoken_fix_names_which_region_it_means(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("wide", 200, 100))
    portrait, landscape = view.region_slideshow("portrait"), view.region_slideshow("landscape")
    fixed = []
    monkeypatch.setattr(
        view.enhance, "fix_parts",
        lambda prompt_id, parts: (prompt_id,
                                  "fixing " + " ".join(p.name for p in parts),
                                  INFO))
    for slideshow in (portrait, landscape):
        monkeypatch.setattr(slideshow, "note_voice_run",
                            lambda pid, msg, *, kind, s=slideshow: fixed.append((s, pid, msg)))
    teeth = next(p for p in part_table() if p.name == "teeth")

    view._voice.on_command(SurfaceCommand([teeth], "landscape"))

    assert [entry[0] for entry in fixed] == [landscape], (
        "hosted, two slideshows run and neither is the active window, so the orientation word is the "
        "only thing that says which image")
    assert fixed[0][2] == "fixing teeth"


def test_a_lock_on_a_hosted_slideshow_opens_its_generate_tab(qtbot, tmp_path, monkeypatch):
    row = _image("id-tall-0", "a cat", 50, 1)
    view = GalleryView(database_of([row]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    opened, navigated = [], []
    monkeypatch.setattr(view.generate_pane, "load_selection",
                        lambda row, images, **kw: opened.append(row["prompt_id"]))
    real_link = view.follow_link

    def follow(prompt_id):
        navigated.append(prompt_id)
        real_link(prompt_id)

    monkeypatch.setattr(view, "follow_link", follow)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    slideshow = view.slideshows._region_slideshows["portrait"]

    slideshow.slideshow_toggle_lock()
    _the_funestra_says(slideshow, locked=True)
    slideshow.tick()

    assert opened == ["id-tall-0"], (
        "the item held, not a sibling of it: every seed of one set of settings shares a "
        "settings folder, so a tab picked by folder came up on the wrong image")
    assert navigated == ["id-tall-0"], (
        "landing on the item is what opens its tab, so the test spies on the link rather than "
        "swallowing it")

    slideshow.slideshow_toggle_lock()
    assert len(opened) == 1


def test_a_lock_on_a_hosted_slideshow_asks_the_room_to_show_this_app_once(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([_image("id-tall-0", "a cat", 50, 1)]),
                       fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    slideshow = view.slideshows._region_slideshows["portrait"]

    slideshow.slideshow_toggle_lock()
    _the_funestra_says(slideshow, locked=True)
    slideshow.tick()
    slideshow.slideshow_toggle_lock()
    _the_funestra_says(slideshow)
    slideshow.tick()

    told = tmp_path / "dashboard_cmd.txt"
    lines = told.read_text(encoding="utf-8").split() if told.exists() else []
    assert lines.count("origenerator_activate") == 1


def test_a_standalone_slideshow_lock_shows_its_item_in_core(qtbot, tmp_path, monkeypatch):
    row = _image("id-tall-0", "a cat", 50, 1)
    view = GalleryView(database_of([row]))
    qtbot.addWidget(view)
    view.refresh()
    opened = []
    monkeypatch.setattr(view.generate_pane, "load_selection",
                        lambda row, images, **kw: opened.append(row["prompt_id"]))
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    slideshow = view.slideshows.showing

    slideshow.slideshow_toggle_lock()
    slideshow.tick()

    assert slideshow.hud_is_favorite
    assert opened == ["id-tall-0"]
    assert view.selected_folder_key().startswith(view.library.folder_key_of(row) + "::")


def test_closing_the_gallery_closes_the_slideshow_it_opened(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([_image("id-tall-0", "a cat", 50, 1)]))
    qtbot.addWidget(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    slideshow = view.slideshows.showing

    view.close()

    assert not slideshow.is_showing()
    assert view.slideshows._live_slideshows == []


def test_a_closed_slideshow_ends_its_funestra_program_and_is_freed(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([_image("id-tall-0", "a cat", 50, 1)]))
    qtbot.addWidget(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))
    slideshow = view.slideshows.showing
    program = program_of(slideshow)

    slideshow.close()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert program.ended
    assert not shiboken6.isValid(slideshow), (
        "a slideshow closed and never freed keeps its timers and its reader for as long as the app runs")


def test_reset_on_a_slideshow_puts_the_side_back_how_it_started(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    monkeypatch.setattr(view.slideshows, "_is_favorite", lambda prompt_id: prompt_id == "id-tall-1")
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.slideshows._region_slideshows["portrait"]

    answer(slideshow, "favorites")
    slideshow._set.playlist.jump_to(1)
    slideshow.slideshow_toggle_lock()
    assert slideshow.hud_favorites_filter is True

    answer(slideshow, "reset")

    assert slideshow.hud_favorites_filter is False
    assert slideshow.pass_size() == 3
    assert slideshow._set.playlist.index == 0
    assert slideshow.locked is False


def _a_library_of_each_orientation(view, tmp_path, monkeypatch) -> dict:
    tall, wide = tmp_path / "tall.png", tmp_path / "wide.png"
    Image.new("RGB", (100, 200)).save(tall)
    Image.new("RGB", (200, 100)).save(wide)
    library = {
        "__all__::portrait": [{"prompt_id": "p-1", "thumbnail_path": str(tall)}],
        "__all__::landscape": [{"prompt_id": "l-1", "thumbnail_path": str(wide)}],
    }
    monkeypatch.setattr(view.slideshows, "rows_at", lambda key: library.get(key, []))
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)
    return library


def test_the_regions_open_on_the_whole_library_of_their_own_orientation(
        qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    library = _a_library_of_each_orientation(view, tmp_path, monkeypatch)

    open_both_orientations(view)

    for orientation in ("portrait", "landscape"):
        slideshow = view.region_slideshow(orientation)
        assert slideshow is not None
        assert slideshow.is_showing()
        assert slideshow.hud_order_label == "Shuffle"
        assert [str(item.path) for item in slideshow._set.playlist.items] == \
            [library[f"__all__::{orientation}"][0]["thumbnail_path"]]
    assert sorted(where for _slideshow, where in view.slideshows._live_slideshows) == [
        "__all__::landscape", "__all__::portrait"]


def test_a_video_asked_for_in_origenerator_mode_is_made_while_both_regions_play(
        qtbot, tmp_path, monkeypatch):
    client = _reroll_client()
    view = GalleryView(Database(tmp_path / "test.db"), fun_time=_session(), client=client)
    qtbot.addWidget(view)
    _a_library_of_each_orientation(view, tmp_path, monkeypatch)
    open_both_orientations(view)

    i2v = WORKFLOW_REGISTRY["wan22_i2v"]
    video = view._jobs.start_prepared("k", i2v, i2v.default_params())

    assert [call.args[1] for call in client.submit_job.call_args_list] == [video]


def _mine_and_another_sites(tmp_path) -> list[dict]:
    tall = tmp_path / "tall.png"
    Image.new("RGB", (100, 200)).save(tall)
    size = {"width": 720, "height": 1280}
    return [
        _row("mine", "sdxl_t2i", {"positive_prompt": "a", "seed": 1, **size},
             "sdxl_t2i_mine.png", thumbnail_path=str(tall)),
        _row("theirs", "outside image:a-site", {"positive_prompt": "b", "seed": 2, **size},
             "theirs.png", thumbnail_path=str(tall), source=GenerationSource.OUTSIDE,
             workflow_version="outside"),
    ]


def test_a_regions_library_leaves_out_what_other_sites_made(qtbot, tmp_path):
    view = _fun_time_view(qtbot, _mine_and_another_sites(tmp_path))
    view.refresh()

    played = view.slideshows.rows_at("__all__::portrait")

    assert [row["prompt_id"] for row in played] == ["mine"]


def test_a_regions_latest_leaves_out_what_other_sites_made(qtbot, tmp_path):
    view = _fun_time_view(qtbot, _mine_and_another_sites(tmp_path))
    view.refresh()

    played = view.slideshows.rows_at(f"{ALL_ITEMS_KEY}::portrait")

    assert [row["prompt_id"] for row in played] == ["mine"]


def test_the_gallery_goes_on_showing_what_other_sites_made(qtbot, tmp_path):
    view = _fun_time_view(qtbot, _mine_and_another_sites(tmp_path))
    view.refresh()

    latest = view._gallery_pane.rows_for_collection(f"{ALL_ITEMS_KEY}::portrait")
    everything = gallery.rows_under(view.group_for_key("__all__::portrait"))

    assert sorted(row["prompt_id"] for row in latest) == ["mine", "theirs"]
    assert sorted(row["prompt_id"] for row in everything) == ["mine", "theirs"]


def test_a_key_can_name_a_place_and_a_orientation_at_once(qtbot, tmp_path):
    tall, wide = tmp_path / "tall.png", tmp_path / "wide.png"
    Image.new("RGB", (100, 200)).save(tall)
    Image.new("RGB", (200, 100)).save(wide)
    rows = [
        _row("p-1", "sdxl_t2i", {"positive_prompt": "a", "seed": 1,
                                  "width": 720, "height": 1280},
             "sdxl_t2i_p1.png", thumbnail_path=str(tall)),
        _row("l-1", "sdxl_t2i", {"positive_prompt": "b", "seed": 2,
                                  "width": 1280, "height": 720},
             "sdxl_t2i_l1.png", thumbnail_path=str(wide)),
    ]
    view = _fun_time_view(qtbot, rows)
    view.refresh()

    portrait = [row["prompt_id"] for row in view.slideshows.rows_at("__all__::portrait")]
    landscape = [row["prompt_id"] for row in view.slideshows.rows_at("__all__::landscape")]
    assert portrait == ["p-1"]
    assert landscape == ["l-1"]
    assert set(portrait) | set(landscape) == {"p-1", "l-1"}


def test_reset_puts_a_region_back_on_the_library_not_on_its_own_folder(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    tall = tmp_path / "tall.png"
    Image.new("RGB", (100, 200)).save(tall)
    base = [(str(tall), "image", f"lib-{n}", str(tall)) for n in range(5)]
    monkeypatch.setattr(view.slideshows, "rows_at",
                        lambda key: ([_row_of(item) for item in base]
                                     if key == "__all__::portrait" else []))
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("folder", 100, 200, count=2))
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)
    slideshow = view.region_slideshow("portrait")
    assert slideshow.pass_size() == 2
    view.slideshows._live_slideshows = [(slideshow, "folder-a")]

    answer(slideshow, "reset")

    assert slideshow.pass_size() == len(base), (
        "the opening helper's stand-in hands back the folder's two items whatever rows it is "
        "given, so the items are stood in for again before the reset, or the library's rows "
        "would turn back into those two")
    assert slideshow.hud_order_label == "Shuffle"
    assert [where for _slideshow, where in view.slideshows._live_slideshows] == ["__all__::portrait"]


def test_latest_on_a_hosted_slideshows_hud_plays_its_side_newest_first(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    tall = tmp_path / "tall.png"
    Image.new("RGB", (100, 200)).save(tall)
    newest_first = [(str(tall), "image", f"new-{n}", str(tall)) for n in range(4)]
    monkeypatch.setattr(view.slideshows, "rows_at",
                        lambda key: ([_row_of(item) for item in newest_first]
                                     if key == "__recents__::portrait" else []))
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("folder", 100, 200, count=2))
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)
    slideshow = view.region_slideshow("portrait")

    answer(slideshow, "latest")

    playlist = slideshow._set.playlist
    assert [playlist.items[index][2] for index in playlist.order] == [
        "new-0", "new-1", "new-2", "new-3"]
    assert _lit(slideshow_hud_model("portrait", slideshow), "portrait_latest")
    assert not _lit(slideshow_hud_model("portrait", slideshow), "portrait_shuffle")
    assert not (tmp_path / "dashboard_cmd.txt").exists()


def test_reset_stays_local_when_a_slideshow_holds_no_region(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.slideshows.showing
    slideshow._set.playlist.jump_to(1)
    slideshow.slideshow_toggle_lock()

    slideshow.slideshow_reset()

    assert slideshow._set.playlist.index == 0
    assert slideshow.locked is False
    assert slideshow.pass_size() == 3


def _a_looping_video(tmp_path):
    webp = tmp_path / "loop.webp"
    frames = [Image.new("RGB", (64, 32), shade) for shade in ((10, 10, 10), (220, 220, 220))]
    frames[0].save(webp, save_all=True, append_images=frames[1:], duration=100, loop=0)
    still = tmp_path / "still.png"
    Image.new("RGB", (64, 32)).save(still)
    rows = [_row("v-1", "wan22_i2v",
                 {"positive_prompt": "a clip", "seed": 1,
                  "unet_high": "wan_high.safetensors", "unet_low": "wan_low.safetensors"},
                 "wan22_i2v_v1.mp4", thumbnail_path=str(still))]
    return rows, webp


def _moving_thumbnails(view):
    return [label for label in view.findChildren(QLabel)
            if label.movie() is not None
            and label.movie().state() == QMovie.MovieState.Running]


def test_omnipause_leaves_nothing_moving_anywhere_in_the_window(qtbot, tmp_path):
    rows, webp = _a_looping_video(tmp_path)
    view = _a_gallery_showing(webp)(database_of(rows), fun_time=_session())
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(view.toc.leaf_by_id["v-1"])
    assert _moving_thumbnails(view), "nothing was moving, so the sweep would prove nothing"

    view.set_room_paused(True)

    assert _moving_thumbnails(view) == [], (
        "swept rather than listed: a list of what moves has been wrong before, and a sweep "
        "cannot miss the next thing that is added")

    view.set_room_paused(False)
    assert _moving_thumbnails(view)


def test_omnipause_reaches_a_slideshow_the_region_map_does_not_answer_for(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.slideshows._live_slideshows[0][0]
    monkeypatch.setattr(view, "region_slideshow", lambda orientation: None)

    view.set_room_paused(True)

    assert slideshow.shown._paused is True, (
        "the freeze goes out to every slideshow this window has open, not only to the ones the "
        "region map calls visible")
    assert not _will_move_on(slideshow)


def test_a_frozen_slideshow_does_not_walk_past_an_unplayable_video(qtbot, tmp_path, monkeypatch):
    view = _fun_time_view(qtbot)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.region_slideshow("portrait")
    consume_command_file(slideshow.channel.command_file, uppercase=False)

    _the_funestra_says(slideshow, paused=True, idle=True)
    slideshow.tick()

    assert "NEXT" not in consume_command_file(slideshow.channel.command_file, uppercase=False)


def test_a_portrait_image_stands_beside_the_form_when_hosted(qtbot):
    tab = GenerateTab(None, database_of([]), fun_time=_session())
    qtbot.addWidget(tab)
    assert tab._media_split.orientation() == Qt.Orientation.Vertical

    tab._viewport._pixmap = QPixmap(400, 900)
    tab._reflow_for_the_media()

    assert tab._media_split.orientation() == Qt.Orientation.Horizontal, (
        "stacked in the Random Faves Browser's upright region, a portrait preview pushes every prompt "
        "field off the foot")
    assert tab._media_split.indexOf(tab._settings_pane) == 0, (
        "settings left, image right: the order they are read in")
    assert tab._media_split.indexOf(tab._viewport_pane) == 1


def test_a_landscape_image_stays_stacked_when_hosted(qtbot):
    tab = GenerateTab(None, database_of([]), fun_time=_session())
    qtbot.addWidget(tab)

    tab._viewport._pixmap = QPixmap(1200, 700)
    tab._reflow_for_the_media()

    assert tab._media_split.orientation() == Qt.Orientation.Vertical, (
        "a wide image beside a form gets a column too narrow to show it, and the form loses "
        "the width its prompt fields need")
    assert tab._media_split.indexOf(tab._viewport_pane) == 0


def test_stepping_between_a_portrait_and_a_landscape_image_turns_the_tab_each_time(
        qtbot, tmp_path):
    tall = tmp_path / "tall.png"
    Image.new("RGB", (400, 900)).save(tall)
    wide = tmp_path / "wide.png"
    Image.new("RGB", (1200, 700)).save(wide)
    tab = GenerateTab(None, database_of([]), fun_time=_session())
    qtbot.addWidget(tab)
    tab.resize(800, 1200)
    tab.show()

    tab._viewport.show_image(tall)
    assert tab._media_split.orientation() == Qt.Orientation.Horizontal, (
        "a portrait item opened in a tab already showing leaves its settings stacked under it")
    tab._viewport.show_image(wide)
    assert tab._media_split.orientation() == Qt.Orientation.Vertical


def test_a_panel_taken_into_a_session_stands_its_portrait_image_beside_the_form(qtbot):
    tab = GenerateTab(None, database_of([]))
    qtbot.addWidget(tab)
    tab._viewport._pixmap = QPixmap(400, 900)
    tab._reflow_for_the_media()

    tab.become_hosted(_session())

    assert tab._media_split.orientation() == Qt.Orientation.Horizontal
    assert tab._media_split.indexOf(tab._settings_pane) == 0


def test_a_panel_handed_back_from_a_session_stacks_its_portrait_image_over_the_form(qtbot):
    tab = GenerateTab(None, database_of([]), fun_time=_session())
    qtbot.addWidget(tab)
    tab._viewport._pixmap = QPixmap(400, 900)
    tab._reflow_for_the_media()

    tab.become_standalone()
    tab.refresh_media_layout()

    assert tab._media_split.orientation() == Qt.Orientation.Vertical
    assert tab._media_split.indexOf(tab._viewport_pane) == 0


def test_an_image_back_from_beside_the_form_takes_the_larger_share_again(qtbot):
    tab = GenerateTab(None, database_of([]), fun_time=_session())
    qtbot.addWidget(tab)
    tab.resize(600, 1000)
    tab._viewport._pixmap = QPixmap(1200, 700)
    tab.show()
    qtbot.wait(1)

    tab._viewport._pixmap = QPixmap(400, 900)
    tab._reflow_for_the_media()
    tab._viewport._pixmap = QPixmap(1200, 700)
    tab._reflow_for_the_media()
    qtbot.wait(1)

    media, settings = tab._media_split.sizes()
    assert media > settings, (
        "a landscape image after a portrait one in the same tab came back with a third of the "
        "column, where a fresh tab gives it two thirds")


def test_tabs_taken_into_a_session_lay_out_the_tabs_they_have_and_the_ones_opened_after(qtbot):
    tabs = GeneratePane(None, database_of([]))
    qtbot.addWidget(tabs)
    first = tabs.currentWidget()
    first._viewport._pixmap = QPixmap(400, 900)

    tabs.become_hosted(_session())
    later = tabs._add_subtab()
    later._viewport._pixmap = QPixmap(400, 900)
    later.refresh_media_layout()

    assert first._media_split.orientation() == Qt.Orientation.Horizontal
    assert later._media_split.orientation() == Qt.Orientation.Horizontal


def test_tabs_handed_back_from_a_session_stack_the_tabs_they_have_and_the_ones_opened_after(qtbot):
    tabs = GeneratePane(None, database_of([]), fun_time=_session())
    qtbot.addWidget(tabs)
    first = tabs.currentWidget()
    first._viewport._pixmap = QPixmap(400, 900)
    first.refresh_media_layout()

    tabs.become_standalone()
    later = tabs._add_subtab()
    later._viewport._pixmap = QPixmap(400, 900)
    later.refresh_media_layout()

    assert first._media_split.orientation() == Qt.Orientation.Vertical
    assert later._media_split.orientation() == Qt.Orientation.Vertical


def test_a_gallery_taken_into_a_session_stands_as_a_hosted_one_is_built(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)

    view.become_hosted(_session())

    built = _fun_time_view(qtbot)
    view.set_radio_enabled(True)
    view.set_mic_enabled(True)
    assert (view.radio_enabled(), view.mic_enabled()) == (False, False)
    assert (view.osr2.motion, view.osr2.driver) == (None, None)
    assert view._motion_pane.isHidden()
    assert not view.osr2.control.isEnabled()
    assert not built.osr2.control.isEnabled()
    assert view._motion_pane.isHidden()
    assert view._arrangement.folded
    assert built._arrangement.folded
    assert _placement(_shown(qtbot, view)) == _placement(_shown(qtbot, built)) == _FOLDED


def test_a_gallery_driving_the_device_lets_go_of_it_as_a_session_takes_it_over(qtbot):
    motion = _SignalMotion()
    view = GalleryView(database_of([]), shared=Shared(osr2_motion=motion))
    qtbot.addWidget(view)
    view.osr2.control.setChecked(True)
    assert motion.active

    view.become_hosted(_session())

    assert not motion.active
    assert motion.calls[-1] == ("stop",)


def test_a_gallery_a_session_never_took_over_stands_off_the_device_all_the_same(qtbot):
    motion = _SignalMotion()
    view = GalleryView(database_of([]), shared=Shared(osr2_motion=motion))
    qtbot.addWidget(view)
    view.osr2.control.setChecked(True)

    view.osr2.control.the_session_has_it(True)

    assert not motion.active, (
        "the takeover can miss, and a window that kept its switch keeps streaming into the one "
        "device the session is driving")
    assert not view.osr2.control.isEnabled()
    view.osr2.toggle()
    assert not motion.active


def test_a_gallery_drives_again_once_the_session_beside_it_lets_the_device_go(qtbot):
    motion = _SignalMotion()
    view = GalleryView(database_of([]), shared=Shared(osr2_motion=motion))
    qtbot.addWidget(view)
    view.osr2.control.the_session_has_it(True)

    view.osr2.control.the_session_has_it(False)
    view.osr2.toggle()

    assert motion.active


def test_a_gallery_handed_back_from_a_session_stands_as_a_standalone_one_is_built(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    built = GalleryView(database_of([]))
    qtbot.addWidget(built)
    view.become_hosted(_session())

    view.become_standalone()

    assert not view._arrangement.folded
    assert view.generate_pane.minimumWidth() == built.generate_pane.minimumWidth() == 0
    assert (_placement(_shown(qtbot, view, (1400, 900)))
            == _placement(_shown(qtbot, built, (1400, 900))) == _SIDE_BY_SIDE)


def test_a_gallery_taken_into_fun_time_goes_on_offering_separate_and_together(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    buttons = (view._tree.separate_button, view._tree.together_button)

    view.become_hosted(_session())
    hosted = [button.isVisibleTo(view) for button in buttons]
    view.become_standalone()

    assert hosted == [True, True]
    assert [button.isVisibleTo(view) for button in buttons] == [True, True]


def test_a_slideshow_of_both_orientations_started_in_fun_time_plays_each_orientation_on_its_satellite(
        qtbot, tmp_path, monkeypatch):
    orientations = {"tall": ({"width": 832, "height": 1216}, (100, 200)),
              "wide": ({"width": 1216, "height": 832}, (200, 100))}
    rows, items = [], []
    for n, name in enumerate(("tall", "wide", "tall")):
        params, size = orientations[name]
        still = tmp_path / f"{name}{n}.png"
        Image.new("RGB", size).save(still)
        rows.append(_row(f"id-{name}-{n}", "sdxl_t2i", params, f"{name}{n}.png"))
        items.append((str(still), "image", f"id-{name}-{n}", str(still)))
    view = GalleryView(database_of(rows), fun_time=_session())
    qtbot.addWidget(view)

    monkeypatch.setattr(view, "rows_to_play", lambda: rows)
    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: list(items))
    monkeypatch.setattr(view, "slideshow_subject", lambda: "a list of both orientations")
    view.refresh()
    view._tree.together_button.click()

    view.slideshows.start()
    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: [])
    open_both_orientations(view.slideshows)

    playing = {orientation: view.region_slideshow(orientation) for orientation in ("portrait", "landscape")}
    assert [slide.prompt_id for slide in playing["portrait"].whole_set()] == [
        "id-tall-0", "id-tall-2"]
    assert [slide.prompt_id for slide in playing["landscape"].whole_set()] == ["id-wide-1"]


def test_a_gallery_handed_back_from_a_session_draws_the_toc_as_it_was_left(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    view._tree.together_button.click()

    view.become_hosted(_session())
    hosted = view._tree.orientations
    view.become_standalone()

    assert (hosted, view._tree.orientations) == (TOGETHER, TOGETHER)


def test_a_gallery_handed_back_from_a_session_drives_its_own_device_again(qtbot):
    motion = _SignalMotion()
    view = GalleryView(database_of([]), shared=Shared(osr2_motion=motion))
    qtbot.addWidget(view)
    view.become_hosted(_session())

    view.become_standalone()
    view.osr2.control.setChecked(True)

    assert motion.active
    assert not view._motion_pane.isHidden()


def test_a_gallery_handed_back_from_a_session_answers_its_switch_words_itself_again(qtbot):
    radio = _FakeRadio()
    view = GalleryView(database_of([]), shared=Shared(radio=radio))
    qtbot.addWidget(view)
    view.show()
    view.become_hosted(_session())

    view.become_standalone()
    view._voice.on_command(AppCommand.RADIO_ON)

    assert view._app_buttons.radio.isChecked()
    assert radio.starts == 1


def test_a_gallery_handed_back_from_a_session_opens_its_next_slideshow_over_the_monitor(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    view.become_hosted(_session())

    view.become_standalone()
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))

    slideshow = view.slideshows.showing
    assert slideshow is not None
    assert view.region_slideshow("portrait") is None
    assert program_of(slideshow).window.shown


def test_a_gallery_handed_back_from_a_frozen_session_lets_its_thumbnails_move_again(qtbot, tmp_path):
    rows, webp = _a_looping_video(tmp_path)
    view = _a_gallery_showing(webp)(database_of(rows))
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(view.toc.leaf_by_id["v-1"])
    view.become_hosted(_session())
    view.set_room_paused(True)

    view.become_standalone()

    assert _moving_thumbnails(view)


def test_a_gallery_taken_into_a_session_stops_the_sound_device_and_mic_it_ran(qtbot):
    radio, motion = _FakeRadio(), _SignalMotion()
    view = GalleryView(database_of([]), shared=Shared(radio=radio, osr2_motion=motion))
    qtbot.addWidget(view)
    view._app_buttons.radio.setChecked(True)
    view.osr2.control.setChecked(True)
    view._app_buttons.mic.setChecked(True)
    listener = view._voice.listener
    assert motion.active
    assert listener.commands_on

    view.become_hosted(_session())

    assert radio.stops == 1
    assert not motion.active
    assert not listener.commands_on


def test_a_gallery_taken_into_a_session_opens_its_next_slideshow_on_a_region(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)

    view.become_hosted(_session())
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200))

    slideshow = view.region_slideshow("portrait")
    assert slideshow is not None
    assert slideshow.channel is view._fun_time.funestra("portrait")


def test_a_slideshow_up_when_the_gallery_is_taken_into_a_session_goes_on_on_its_orientations_side(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([_row(f"id-tall-{n}", "sdxl_t2i", {"width": 832, "height": 1216},
                                    f"tall{n}.png") for n in range(2)]))
    qtbot.addWidget(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=2))
    assert view.slideshow_showing_on() == "portrait"

    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: [])
    view.become_hosted(_session())
    open_both_orientations(view.slideshows)

    carried = view.region_slideshow("portrait")
    assert carried is not None
    assert [slide.prompt_id for slide in carried.whole_set()] == ["id-tall-0", "id-tall-1"]
    assert view.region_slideshow("landscape") is None


def test_a_slideshow_moved_onto_a_set_of_the_other_orientation_goes_on_as_that_set_in_a_session(
        qtbot, tmp_path, monkeypatch):
    sizes = {"wide": {"width": 1216, "height": 832}, "tall": {"width": 832, "height": 1216}}
    view = GalleryView(database_of([_row(f"id-{name}-{n}", "sdxl_t2i", size, f"{name}{n}.png")
                               for name, size in sizes.items() for n in range(2)]))
    qtbot.addWidget(view)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("wide", 200, 100, count=2))
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=2))

    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: [])
    view.become_hosted(_session())
    open_both_orientations(view.slideshows)

    carried = view.region_slideshow("portrait")
    assert carried is not None
    assert [slide.prompt_id for slide in carried.whole_set()] == ["id-tall-0", "id-tall-1"]
    assert carried.state().current in {"id-tall-0", "id-tall-1"}
    assert view.region_slideshow("landscape") is None


def test_a_slideshow_of_both_orientations_taken_into_a_session_goes_on_on_both_satellites(
        qtbot, tmp_path, monkeypatch):
    orientations = {"tall": ({"width": 832, "height": 1216}, (100, 200)),
              "wide": ({"width": 1216, "height": 832}, (200, 100))}
    rows, items = [], []
    for n, name in enumerate(("tall", "wide", "tall")):
        params, size = orientations[name]
        still = tmp_path / f"{name}{n}.png"
        Image.new("RGB", size).save(still)
        rows.append(_row(f"id-{name}-{n}", "sdxl_t2i", params, f"{name}{n}.png"))
        items.append((str(still), "image", f"id-{name}-{n}", str(still)))
    view = GalleryView(database_of(rows))
    qtbot.addWidget(view)
    monkeypatch.setattr(view, "rows_to_play", lambda: rows)
    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: list(items))
    monkeypatch.setattr(view, "slideshow_subject", lambda: "a list of both orientations")
    view.slideshows.start()
    assert view.slideshow_showing_on() == "both"

    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: [])
    view.become_hosted(_session())
    open_both_orientations(view.slideshows)

    carried = {orientation: view.region_slideshow(orientation) for orientation in ("portrait", "landscape")}
    assert [slide.prompt_id for slide in carried["portrait"].whole_set()] == [
        "id-tall-0", "id-tall-2"]
    assert [slide.prompt_id for slide in carried["landscape"].whole_set()] == ["id-wide-1"]


def test_a_gallery_taken_into_a_session_leaves_its_spoken_motion_words_to_the_session(qtbot):
    motion = _SignalMotion()
    view = GalleryView(database_of([]), shared=Shared(osr2_motion=motion))
    qtbot.addWidget(view)

    view.become_hosted(_session())
    view._voice.on_command(AppCommand.SPEED_UP)

    assert [call for call in motion.calls if isinstance(call, tuple) and call[0] == "speed"] == []


def test_a_gallery_taken_into_a_session_answers_its_switch_words_as_the_sessions(qtbot, monkeypatch):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    answers = []
    monkeypatch.setattr(view.slideshows, "note_voice_command",
                        lambda line, kind=None: answers.append((line, kind)))

    view.become_hosted(_session())
    for word in (AppCommand.RADIO_ON, AppCommand.DRIVE_ON, AppCommand.FUNSCRIPTS_ON,
                 AppCommand.MIC_OFF):
        view._voice.on_command(word)

    assert answers == [(f"{name} is the session's here", WARNING)
                       for name in ("Origenerator Radio", "OSR2", "FunScripts", "mic")]


def test_saying_funscripts_off_and_on_presses_the_funscript_button(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)

    view._voice.on_command(AppCommand.FUNSCRIPTS_OFF)
    off = view.osr2.control.funscripts_on
    view._voice.on_command(AppCommand.FUNSCRIPTS_ON)

    assert (off, view.osr2.control.funscripts_on) == (False, True)


def test_the_drive_word_says_so_while_a_session_beside_this_one_has_the_device(
        qtbot, monkeypatch):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    answers = []
    monkeypatch.setattr(view.slideshows, "note_voice_command",
                        lambda line, kind=None: answers.append((line, kind)))

    view.osr2.control.the_session_has_it(True)
    view._voice.on_command(AppCommand.DRIVE_ON)

    assert answers == [("OSR2 can't be switched here", WARNING)]


def _thick_borders(view):
    return [splitter.handle(index) for splitter in view.findChildren(PaneSplitter)
            for index in range(1, splitter.count())]


def test_a_hosted_gallery_holds_every_thick_border_still(qtbot):
    view = _fun_time_view(qtbot)

    borders = _thick_borders(view)
    assert borders
    assert not any(border.isEnabled() for border in borders)


def test_a_gallery_taken_into_a_session_holds_its_borders_until_handed_back(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    assert all(border.isEnabled() for border in _thick_borders(view))

    view.become_hosted(_session())
    assert not any(border.isEnabled() for border in _thick_borders(view))

    view.become_standalone()
    assert all(border.isEnabled() for border in _thick_borders(view))


def test_a_hosted_gallery_holds_its_borders_through_the_headset_and_back(qtbot):
    view = _fun_time_view(qtbot)
    in_a_headset = replace(_session(), frames_file=Path("frame.bin"),
                           input_file=Path("input.txt"))

    view.wear_the_room(in_a_headset)
    assert not any(border.isEnabled() for border in _thick_borders(view))

    view.wear_the_room(_session())
    assert not any(border.isEnabled() for border in _thick_borders(view))


def test_a_tab_opened_in_a_session_holds_its_border_still(qtbot):
    view = _fun_time_view(qtbot)

    opened = view.generate_pane._add_subtab()

    assert not opened._media_split.handle(1).isEnabled()


def test_a_gallery_taken_into_a_session_stands_its_open_portrait_tab_beside_the_form(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    tab = view.generate_pane.current_generate_tab()
    tab._viewport._pixmap = QPixmap(400, 900)

    view.become_hosted(_session())

    assert tab._media_split.orientation() == Qt.Orientation.Horizontal


def test_a_gallery_handed_back_from_a_session_stacks_its_open_portrait_tab_again(qtbot):
    view = GalleryView(database_of([]))
    qtbot.addWidget(view)
    tab = view.generate_pane.current_generate_tab()
    tab._viewport._pixmap = QPixmap(400, 900)
    view.become_hosted(_session())

    view.become_standalone()

    assert tab._media_split.orientation() == Qt.Orientation.Vertical


def test_standalone_never_stands_them_side_by_side(qtbot):
    tab = GenerateTab(None, database_of([]))
    qtbot.addWidget(tab)

    tab._viewport._pixmap = QPixmap(400, 900)
    tab._reflow_for_the_media()

    assert tab._media_split.orientation() == Qt.Orientation.Vertical, (
        "the pane is wide there, so stacking is right at any orientation")


def test_a_tab_coming_to_the_front_lays_out_for_its_own_image(qtbot):
    tabs = GeneratePane(None, database_of([]), fun_time=_session())
    qtbot.addWidget(tabs)
    portrait_tab = tabs.currentWidget()
    portrait_tab._viewport._pixmap = QPixmap(400, 900)
    portrait_tab.refresh_media_layout()
    assert portrait_tab._media_split.orientation() == Qt.Orientation.Horizontal

    tabs._add_subtab()
    landscape_tab = tabs.currentWidget()
    landscape_tab._viewport._pixmap = QPixmap(1200, 700)
    tabs.setCurrentWidget(portrait_tab)
    tabs.setCurrentWidget(landscape_tab)

    assert landscape_tab._media_split.orientation() == Qt.Orientation.Vertical, (
        "the orientation belongs to the tab, so switching to one holding a landscape image stands the "
        "panes back up")


def _hud_label_for(view):
    return view.slideshows._slideshow_actions("landscape").name_of


def test_the_slideshows_hud_names_the_item_the_way_this_app_does(qtbot):
    row = _image("p1", "a cat", 50, 1)
    view = _fun_time_view(qtbot, rows=[row])
    view.refresh()

    assert _hud_label_for(view)("p1") == (
        f"{gallery.folder_id(gallery.settings_folder_key(row))} 000")


def test_an_item_no_row_claims_is_named_nothing_at_all(qtbot):
    view = _fun_time_view(qtbot)
    view.refresh()
    assert _hud_label_for(view)("nobody") == ""
    assert _hud_label_for(view)("") == ""


def test_a_hosted_slideshows_hud_carries_the_media_pair_then_enhanceds_and_favorites(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    monkeypatch.setattr(view.slideshows, "_is_enhanced", lambda prompt_id: prompt_id == "id-tall-1")
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.slideshows._region_slideshows["portrait"]
    names = _published_names(slideshow)
    assert names[names.index("latest") + 1:names.index("latest") + 5] == [
        "media_videos", "media_images", "enhanced", "favorites"]

    answer(slideshow, "enhanced")

    assert slideshow.hud_enhanced_filter is True
    assert slideshow.pass_size() == 1
    model = slideshow_hud_model("portrait", slideshow)
    assert _lit(model, "portrait_enhanced")
    assert "Enhanceds" in model.title
    assert not (tmp_path / "dashboard_cmd.txt").exists()

    answer(slideshow, "enhanced")
    assert slideshow.pass_size() == 3


def test_a_spoken_enhanced_only_narrows_the_named_regions_slideshow(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    monkeypatch.setattr(view.slideshows, "_is_enhanced", lambda prompt_id: prompt_id == "id-tall-1")
    monkeypatch.setattr(view.slideshows, "_is_favorite", {"id-tall-1", "id-tall-2"}.__contains__)
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.region_slideshow("portrait")

    assert view.run_spoken_command("portrait enhanced only")
    assert slideshow.hud_enhanced_filter is True, (
        "hosted, a named orientation takes that region's slideshow, since two run at once and neither "
        "is the active window")
    assert slideshow.pass_size() == 1

    assert view.run_spoken_command("portrait favorites")
    assert (slideshow.hud_favorites_filter, slideshow.hud_enhanced_filter) == (True, True)

    assert view.run_spoken_command("portrait clear filter")
    assert (slideshow.hud_favorites_filter, slideshow.hud_enhanced_filter) == (True, True)
    assert slideshow.pass_size() == 1


def test_a_regions_reset_drops_the_enhanced_switch_with_the_rest(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session_with_dashboard(tmp_path))
    qtbot.addWidget(view)
    monkeypatch.setattr(view.slideshows, "_is_enhanced", lambda prompt_id: prompt_id == "id-tall-1")
    _open_slideshow(view, monkeypatch, tmp_path, _Slides("tall", 100, 200, count=3))
    slideshow = view.slideshows._region_slideshows["portrait"]
    slideshow.set_enhanced_filter(True)
    assert slideshow.hud_enhanced_filter is True

    slideshow.slideshow_reset()

    assert slideshow.hud_enhanced_filter is False

