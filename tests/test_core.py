from __future__ import annotations

import base64
import json
import sys
import threading
import weakref
import winsound
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import patch
from xml.etree import ElementTree

import pytest
import shiboken6
from app_support import loading_screen as launchers_screen
from app_support.file_channel import read_key_values, write_whole
from app_support.frame_channel import _HEADER
from app_support.threading_utils import wait_until
from funestra.file_channel import append_command
from funestra.hud_place import HudPlace
from funestra.main_hud import OSR2_DRIVING, OSR2_PARKED
from funestra.osr2_visualizer import DRIVEN_BY_ROBOT_HAND
from funestra.robot_hand import WaveformShape
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
from shared_ui.hard_to_miss import FadedBackground
from shared_ui.preview import Preview
from shared_ui.testing import questions_answered

from origenerator import (
    action_settings,
    app_link,
    downtime,
    flick_finales,
    gallery,
    osr2,
    toast_raising,
    ui_scale,
)
from origenerator.app_state import AppState
from origenerator.branch_session import ENV_FLAG
from origenerator.comfyui_client import ComfyUIClient
from origenerator.db import Database, NewGeneration
from origenerator.fun_time_bridge import FunTimeBridge
from origenerator.fun_time_mode import CORE_READY, FunestraChannel, FunTimeSession, Rect
from origenerator.gallery.collection import ALL_ITEMS_KEY
from origenerator.gallery.geometries import BOTH, SEPARATE, TOGETHER
from origenerator.generation_state import GenerationSource
from origenerator.gui import core, toasts
from origenerator.gui.core import (
    SESSION_UI_STATE,
    Core,
    Launch,
    OwnedBy,
    SatellitesServedFirst,
)
from origenerator.gui.inflight import ALREADY_MAKING_ONE_TIP
from origenerator.gui.panes import PaneSplitter
from origenerator.gui.prompt_field import PROMPT_HEIGHTS
from origenerator.gui.satellites_first import LONGEST_WAIT_S
from origenerator.gui.taskbar_identity import TaskbarIdentity
from origenerator.gui.window_monitor import the_window_on
from origenerator.item_geometry import geometry_key
from origenerator.media import MediaType
from origenerator.run_toast import RunOutcome
from origenerator.slideshow import SlideshowFilters, SlideshowState
from origenerator.voice.app_commands import AppCommand
from origenerator.workflows import WORKFLOW_REGISTRY
from tests.comfyui_folders import SUITE_FOLDERS
from tests.gallery_view_support import _collection, _select_first_leaf, _selected_folder
from tests.his_monitors import (
    LANDSCAPE_MONITOR,
    PORTRAIT_MONITOR,
    TASKBAR,
)
from tests.osr2_seat_support import SeatedSlideshow
from tests.real_db import keep_on_disk
from tests.shown_as_windows import shown_as_windows
from tests.test_combine import _listed_under_recent

_CTRL_ALT = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier


_ONE_AT_A_TIME: list = []


def _window(qtbot, tmp_path, app_state=None, *, fun_time=None, launch=None,
            satellites_first=None):
    _the_window_before_goes()
    win = Core(
        ComfyUIClient(folders=SUITE_FOLDERS),
        Database(tmp_path / "t.db"),
        app_state or AppState(tmp_path / "ui.json"),
        fun_time=fun_time,
        launch=launch,
        satellites_first=satellites_first,
    )
    qtbot.addWidget(win)
    _ONE_AT_A_TIME.append(weakref.ref(win))
    return win


def _the_window_before_goes():
    """A restart is a new process, so the window closed before it is gone by then; under Qt for Python two Cores alive at once crash the run a few hundred tests later."""
    while _ONE_AT_A_TIME:
        before = _ONE_AT_A_TIME.pop()()
        if before is not None and shiboken6.isValid(before):
            before.close()
            shiboken6.delete(before)


def _is_a_method_of_its_owner(named) -> bool:
    method = named.its_own if isinstance(named, OwnedBy) else named
    owner = getattr(sys.modules[method.__module__], method.__qualname__.split(".")[0], None)
    return getattr(owner, method.__name__, None) is method


def test_every_saved_preference_is_read_and_put_back_by_its_owners_own_methods():
    named_some_other_way = [
        key for key, read, put_back in SESSION_UI_STATE
        if not (_is_a_method_of_its_owner(read) and _is_a_method_of_its_owner(put_back))]

    assert named_some_other_way == [], (
        "the pair is named as its owner's own methods rather than by name, so a half-wired "
        "preference is an import error and the dead-code check can still see who calls them")


_SAVED_KEYS = (
    "generate_tabs", "toc_shapes", "open_folders", "gallery_folder", "gallery_selection",
    "gallery_combine", "osr2_enabled", "max_intensity", "motion", "experiments_enabled",
    "audio_enabled", "mic_enabled", "enhance_settings", "search_sort", "slideshows",
    "session_slideshows", "how_many", "request_auto_generate",
)


def test_every_key_a_session_was_saved_under_is_still_read_back():
    read_back = {key for key, _read, _put_back in SESSION_UI_STATE}

    assert [key for key in _SAVED_KEYS if key not in read_back] == [], (
        "the session's keys never change, \"generate_tabs\" included: a key renamed in"
        " SESSION_UI_STATE leaves every session saved under the old one opening without that"
        " setting")


def test_a_preview_on_its_own_is_titled_for_the_feature_it_demos(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, launch=Launch(preview=Preview(feature="the new seed row")))

    assert win.windowTitle() == "Origenerator \u2014 preview of the new seed row"


def test_no_part_of_the_window_flashes_up_as_a_window_of_its_own_while_it_is_built(
        qtbot, tmp_path):
    with shown_as_windows() as shown:
        _window(qtbot, tmp_path)

    assert shown == []


def _faded_backgrounds(window):
    return [faded for faded in window.findChildren(FadedBackground) if faded.isVisible()]


def _quit_shortcut(win):
    seq = QKeySequence("Ctrl+Alt+Q")
    for shortcut in win.findChildren(QShortcut):
        if shortcut.key() == seq:
            return shortcut
    raise AssertionError("window has no Ctrl+Alt+Q shortcut")


def _close_from_the_title_bar(win):
    QApplication.sendEvent(win.windowHandle(), QCloseEvent())


def _answer_the_close_question(monkeypatch, button):
    return questions_answered(monkeypatch, button)


def test_quit_shortcut_fires_from_anywhere_in_the_app(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    assert _quit_shortcut(win).context() == Qt.ShortcutContext.ApplicationShortcut


def test_saying_quit_asks_first_since_it_may_be_misheard(qtbot, tmp_path, monkeypatch):
    asked = _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()

    win._gallery_view._voice.on_command(AppCommand.QUIT)

    assert [question.text for question in asked] == ["Are you sure you want to quit Origenerator?"]
    assert win.isVisible()


def test_saying_quit_and_answering_yes_closes_it(qtbot, tmp_path, monkeypatch):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.Yes)
    win = _window(qtbot, tmp_path)
    win.show()

    win._gallery_view._voice.on_command(AppCommand.QUIT)

    assert not win.isVisible()


def test_ctrl_alt_q_closes_it_without_asking(qtbot, tmp_path, monkeypatch):
    asked = _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()

    _quit_shortcut(win).activated.emit()

    assert asked == []
    assert not win.isVisible()


def test_the_power_button_asks_first_and_closes_on_yes(
        qtbot, tmp_path, monkeypatch):
    asked = _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.Yes)
    win = _window(qtbot, tmp_path)
    win.show()

    win._gallery_view._app_buttons.power.click()

    assert len(asked) == 1
    assert not win.isVisible()


def test_closing_it_from_its_title_bar_asks_first(qtbot, tmp_path, monkeypatch):
    asked = _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()

    _close_from_the_title_bar(win)

    assert len(asked) == 1
    assert win.isVisible()


def test_the_question_names_origenerator_in_full_since_its_title_is_cut_short(
        qtbot, tmp_path, monkeypatch):
    asked = _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()

    _close_from_the_title_bar(win)

    assert asked[0].text == "Are you sure you want to quit Origenerator?"


def test_the_close_question_sounds_the_alert(qtbot, tmp_path, monkeypatch, alert_sounds):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()

    _close_from_the_title_bar(win)

    assert alert_sounds == [winsound.MB_ICONEXCLAMATION]


def test_the_window_behind_the_close_question_fades_out(qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    with qtbot.waitExposed(win):
        win.show()
    faded_while_asked = []
    questions_answered(monkeypatch, QMessageBox.StandardButton.No,
                       lambda _box: faded_while_asked.extend(_faded_backgrounds(win)))

    _close_from_the_title_bar(win)

    assert [faded.geometry() for faded in faded_while_asked] == [win.geometry()]


def test_the_slideshow_window_darkens_too_behind_the_close_question(qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    win.show()
    slideshow_window = QRect(1920, 0, 1080, 1920)
    monkeypatch.setattr(win._gallery_view.slideshows, "where_its_windows_show",
                        lambda: [slideshow_window])
    faded_while_asked = []
    questions_answered(monkeypatch, QMessageBox.StandardButton.No,
                       lambda _box: faded_while_asked.extend(_faded_backgrounds(win)))

    _close_from_the_title_bar(win)

    assert slideshow_window in [faded.geometry() for faded in faded_while_asked]


def test_ctrl_alt_q_closes_without_asking(qtbot, tmp_path, monkeypatch):
    asked = _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()

    _quit_shortcut(win).activated.emit()

    assert asked == []
    assert not win.isVisible()


def test_ctrl_alt_q_in_a_slideshow_takes_the_slideshow_down_with_the_app(
        qtbot, tmp_path, monkeypatch):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.Yes)
    db = Database(tmp_path / "t.db")
    _completed_image(db)
    keep_on_disk(db)
    win = _window(qtbot, tmp_path)
    win.show()
    win._gallery_view.refresh()
    _select_first_leaf(win._gallery_view)
    win._gallery_view.slideshows.start()
    slideshow = win._gallery_view.slideshows.showing

    slideshow.shown.asked("key|q|ctrl+alt", 0.0)

    assert not win.isVisible()
    assert not slideshow.is_showing()


def test_closing_it_takes_down_the_action_setter_tool_it_opened(qtbot, tmp_path, monkeypatch):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.Yes)
    win = _window(qtbot, tmp_path)
    win.show()
    setter_tool = QWidget()
    qtbot.addWidget(setter_tool)
    setter_tool.show()

    _close_from_the_title_bar(win)

    assert not setter_tool.isVisible()


def test_saying_no_keeps_the_action_setter_tool_open(qtbot, tmp_path, monkeypatch):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()
    setter_tool = QWidget()
    qtbot.addWidget(setter_tool)
    setter_tool.show()

    _close_from_the_title_bar(win)

    assert setter_tool.isVisible()


def test_saying_no_hands_comfyui_nothing(qtbot, tmp_path, monkeypatch):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()

    with patch.object(type(win._gallery_view._jobs), "flush_to_server") as flush:
        _close_from_the_title_bar(win)

    flush.assert_not_called()


def test_saying_yes_closes_it_and_keeps_the_session(qtbot, tmp_path, monkeypatch):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.Yes)
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))
    win.show()
    win._gallery_view.select_generation("xyz")

    _close_from_the_title_bar(win)

    assert not win.isVisible()
    assert AppState(path).get("gallery_selection") == "xyz"


def test_ctrl_alt_q_answered_yes_quits_keeping_the_session(qtbot, tmp_path, monkeypatch):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.Yes)
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))
    win._gallery_view.select_generation("xyz")

    _quit_shortcut(win).activated.emit()

    assert AppState(path).get("gallery_selection") == "xyz"


def test_windows_signing_out_closes_it_without_asking(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()

    QApplication.closeAllWindows()  # what Qt does as Windows ends the session

    assert not win.isVisible()


def test_a_window_fun_time_launched_closes_when_the_session_ends_without_asking(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_fun_time_session())
    win.show()

    _close_from_the_title_bar(win)

    assert not win.isVisible()


def test_a_fun_time_session_ending_makes_no_sound(qtbot, tmp_path, alert_sounds):
    win = _window(qtbot, tmp_path, fun_time=_fun_time_session())
    win.show()

    _close_from_the_title_bar(win)

    assert alert_sounds == []


def test_ctrl_alt_q_in_a_fun_time_session_quits_without_asking(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_fun_time_session())
    win.show()

    _quit_shortcut(win).activated.emit()

    assert not win.isVisible()


def test_the_window_says_when_the_gallerys_slideshows_move(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    heard: list[bool] = []
    win.slideshows_moved.connect(lambda: heard.append(True))

    win._gallery_view._slideshows_moved()

    assert heard == [True]


def test_a_window_a_session_handed_back_asks_again(qtbot, tmp_path, monkeypatch):
    asked = _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()
    win.become_hosted(_fun_time_session())
    win.become_standalone()

    _close_from_the_title_bar(win)

    assert len(asked) == 1


@pytest.fixture
def reminders(monkeypatch):
    asked = []
    monkeypatch.setattr(osr2, "ask_for_the_turn_off_reminder", lambda: asked.append(True))
    return asked


def test_closing_it_on_its_own_asks_the_broker_to_remind_him_to_turn_the_osr2_off(
        qtbot, tmp_path, monkeypatch, reminders):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.Yes)
    win = _window(qtbot, tmp_path)
    win.show()

    _close_from_the_title_bar(win)

    assert reminders == [True]


def test_saying_yes_to_the_power_button_reminds_him_to_turn_the_osr2_off(
        qtbot, tmp_path, monkeypatch, reminders):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.Yes)
    win = _window(qtbot, tmp_path)
    win.show()

    win._gallery_view._app_buttons.power.click()

    assert reminders == [True]


def test_ctrl_alt_q_closes_it_without_asking_and_without_a_reminder(
        qtbot, tmp_path, monkeypatch, reminders):
    win = _window(qtbot, tmp_path)
    win.show()

    _quit_shortcut(win).activated.emit()

    assert reminders == []


def test_windows_signing_out_closes_it_without_a_reminder(qtbot, tmp_path, reminders):
    win = _window(qtbot, tmp_path)
    win.show()

    QApplication.closeAllWindows()

    assert reminders == []


def test_a_close_he_calls_off_asks_for_no_reminder(qtbot, tmp_path, monkeypatch, reminders):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.No)
    win = _window(qtbot, tmp_path)
    win.show()

    _close_from_the_title_bar(win)

    assert reminders == []


def test_a_window_fun_time_closes_leaves_the_reminder_to_fun_time(qtbot, tmp_path, reminders):
    win = _window(qtbot, tmp_path, fun_time=_fun_time_session())
    win.show()

    _close_from_the_title_bar(win)

    assert reminders == []


def test_a_window_a_session_handed_back_asks_for_the_reminder_when_it_closes(
        qtbot, tmp_path, monkeypatch, reminders):
    _answer_the_close_question(monkeypatch, QMessageBox.StandardButton.Yes)
    win = _window(qtbot, tmp_path)
    win.show()
    win.become_hosted(_fun_time_session())
    win.become_standalone()

    _close_from_the_title_bar(win)

    assert reminders == [True]


def test_opening_a_config_fills_the_resting_tab(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    tabs = win._gallery_view.generate_pane
    assert tabs.count() == 1

    tabs.open_config("wan22_i2v", {"positive_prompt": "hi"})

    assert tabs.count() == 1
    tab = tabs.currentWidget()
    assert tab._workflow_dropdown.currentData() == "wan22_i2v"
    assert tab._param_form.get_values()["positive_prompt"] == "hi"


def test_restores_generate_tabs_from_app_state(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("generate_tabs", {"tabs": [
        {"config": {"workflow_name": "sdxl_t2i", "params": {}, "seed_is_random": True}},
        {"config": {"workflow_name": "wan22_i2v", "params": {}, "seed_is_random": True}},
    ], "current": 2})
    win = _window(qtbot, tmp_path, state)

    tabs = win._gallery_view.generate_pane.generate_tabs()
    assert len(tabs) == 2
    assert tabs[1]._workflow_dropdown.currentData() == "wan22_i2v"


def _two_saved_generate_tabs(tmp_path) -> AppState:
    state = AppState(tmp_path / "ui.json")
    state.set("generate_tabs", {"tabs": [
        {"config": {"workflow_name": "sdxl_t2i", "params": {}, "seed_is_random": True}},
        {"config": {"workflow_name": "wan22_i2v", "params": {}, "seed_is_random": True}},
    ], "current": 2})
    return state


def _workflows_of_its_generate_tabs(win) -> list[str]:
    return [tab._workflow_dropdown.currentData()
            for tab in win._gallery_view.generate_pane.generate_tabs()]


def test_a_window_fun_time_started_leaves_its_generate_tabs_for_behind_the_window(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path, _two_saved_generate_tabs(tmp_path),
                  fun_time=_fun_time_session())

    assert "wan22_i2v" not in _workflows_of_its_generate_tabs(win), (
        "the Satellites wait for this window, and only Core shows the Generate tabs")

    win.restore_what_only_core_shows()

    assert _workflows_of_its_generate_tabs(win) == ["sdxl_t2i", "wan22_i2v"]


def test_saving_before_the_generate_tabs_are_back_keeps_the_ones_that_were_saved(
        qtbot, tmp_path):
    saved = _two_saved_generate_tabs(tmp_path)
    saved.save()
    win = _window(qtbot, tmp_path, saved, fun_time=_fun_time_session())

    win._persist_session()

    kept = AppState(tmp_path / "ui.json").get("generate_tabs")["tabs"]
    assert [tab["config"]["workflow_name"] for tab in kept] == ["sdxl_t2i", "wan22_i2v"], (
        "a save in the seconds before Core restores them would lose his tabs for good")


def test_the_session_saved_every_few_seconds_is_written_off_the_window_thread(
        qtbot, tmp_path, monkeypatch):
    saved_to = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path)
    handed = []
    monkeypatch.setattr(win, "_off_the_window_thread", handed.append)

    win._persist_session_or_try_again_next_time()
    written_at_once = saved_to.exists()
    for write in handed:
        write()

    assert (written_at_once, saved_to.exists()) == (False, True)


@pytest.mark.parametrize("saved", [OSR2_PARKED, OSR2_DRIVING])
def test_reopens_in_the_osr2_control_state_it_was_left_in(qtbot, tmp_path, saved):
    state = AppState(tmp_path / "ui.json")
    state.set("osr2_enabled", saved)
    win = _window(qtbot, tmp_path, state)
    assert win._gallery_view.osr2.control.state() == saved


def test_a_window_reopened_driving_moves_the_osr2_only_once_it_shows(qtbot, tmp_path, monkeypatch):
    state = AppState(tmp_path / "ui.json")
    state.set("osr2_enabled", OSR2_DRIVING)
    win = _window(qtbot, tmp_path, state)
    driving = win._gallery_view.osr2
    monkeypatch.setattr(driving, "_slideshow_in_front", lambda: SeatedSlideshow(tmp_path))
    driving.reconcile()
    assert driving.control.source() is None, "the OSR2 moved while the loading screen was still up"

    win.show()
    assert driving.control.source() == DRIVEN_BY_ROBOT_HAND


def test_persists_the_osr2_control_state_on_close(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    win = _window(qtbot, tmp_path, state)
    win._gallery_view.osr2.control.set_state(OSR2_DRIVING)

    win.close()
    assert state.get("osr2_enabled") == OSR2_DRIVING


def test_reopens_with_the_osr2_held_to_the_max_intensity_it_was_left_at(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("max_intensity", 35)
    win = _window(qtbot, tmp_path, state)
    assert win._gallery_view.osr2.control.max_intensity == 35


def test_persists_the_max_intensity_on_close(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    win = _window(qtbot, tmp_path, state)
    win._gallery_view.osr2.control.set_max_intensity(35)

    win.close()
    assert state.get("max_intensity") == 35


def test_a_border_dragged_between_the_panes_is_where_it_was_left_after_a_restart(
        qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _shown_at_the_same_size(qtbot, _window(qtbot, tmp_path, AppState(path)))
    panes = first._gallery_view._arrangement.panes
    panes.moveSplitter(panes.sizes()[0] - 150, 1)
    dragged = panes.sizes()
    first.close()

    reopened = _shown_at_the_same_size(qtbot, _window(qtbot, tmp_path, AppState(path)))

    assert reopened._gallery_view._arrangement.panes.sizes() == dragged


@pytest.mark.parametrize("border", [
    "panes", "folder_panes", "left_column", "left_pane_sections", "browser_and_enhance",
    "side_sections",
])
def test_every_border_dragged_in_the_window_is_where_it_was_left_after_a_restart(
        qtbot, tmp_path, border):
    path = tmp_path / "ui.json"
    first = _shown_at_the_same_size(qtbot, _window(qtbot, tmp_path, AppState(path)))
    dragged = _drag_the_first_open_handle(first._gallery_view.findChild(PaneSplitter, border))
    first.close()

    reopened = _shown_at_the_same_size(qtbot, _window(qtbot, tmp_path, AppState(path)))

    assert reopened._gallery_view.findChild(PaneSplitter, border).sizes() == dragged


def test_a_border_never_dragged_is_not_remembered(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    _shown_at_the_same_size(qtbot, _window(qtbot, tmp_path, AppState(path))).close()

    assert AppState(path).get("pane_sizes") == {}


def _drag_the_first_open_handle(splitter: PaneSplitter, by: int = 20) -> list[int]:
    index = next(i for i in range(1, splitter.count())
                 if splitter.widget(i - 1).isVisible() and splitter.widget(i).isVisible())
    before = splitter.sizes()
    splitter.moveSplitter(sum(before[:index]) - by, index)
    assert splitter.sizes() != before
    return splitter.sizes()


def _shown_at_the_same_size(qtbot, win):
    win.setGeometry(40, 50, 1600, 1600)
    with qtbot.waitExposed(win):
        win.show()
    return win


def test_the_robot_hand_reopens_at_the_speed_amp_center_and_shape_it_was_left_at(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    robot_hand = first._gallery_view.osr2.robot_hand
    robot_hand.settings = replace(robot_hand.settings, amplitude=60, speed=70, center=40,
                                  waveform=WaveformShape.TRIANGLE.value)
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    settings = reopened._gallery_view.osr2.robot_hand.settings
    assert (settings.speed, settings.amplitude, settings.center, settings.waveform) == (
        70, 60, 40, WaveformShape.TRIANGLE.value)


def test_the_robot_hand_reopens_human_inspired_when_it_was_left_human_inspired(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    robot_hand = first._gallery_view.osr2.robot_hand
    robot_hand.settings = replace(robot_hand.settings, learned=True)
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    assert reopened._gallery_view.osr2.robot_hand.settings.learned


def test_restores_the_radio_switch_from_app_state(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("audio_enabled", True)
    win = _window(qtbot, tmp_path, state)
    assert win._gallery_view.radio_enabled() is True, (
        "the radio's switch is saved under the name it had before it was the radio: a saved "
        "session keeps the word it was written with")


def test_persists_the_radio_switch_on_close(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    win = _window(qtbot, tmp_path, state)
    win._gallery_view.set_radio_enabled(True)

    win.close()
    assert state.get("audio_enabled") is True


def test_the_app_opens_listening(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    assert win._gallery_view.mic_enabled() is True, (
        "spoken commands are worth nothing unheard, and a switch to remember before speaking is one "
        "found out about by talking to an app that was not listening; the other switches open off "
        "because each of them spends something: the GPU, the device, the room's sound. Listening "
        "spends nothing until it hears something")


def test_restores_a_closed_mic_from_app_state(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("mic_enabled", False)
    win = _window(qtbot, tmp_path, state)
    assert win._gallery_view.mic_enabled() is False


def test_persists_the_mic_switch_on_close(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    win = _window(qtbot, tmp_path, state)
    win._gallery_view.set_mic_enabled(False)

    win.close()
    assert state.get("mic_enabled") is False


def test_restores_the_experiments_switch_from_app_state(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("experiments_enabled", True)
    win = _window(qtbot, tmp_path, state)
    assert win._gallery_view.experiments_enabled() is True


def test_persists_the_experiments_switch_on_close(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    win = _window(qtbot, tmp_path, state)
    win._gallery_view.set_experiments_enabled(True)

    win.close()
    assert state.get("experiments_enabled") is True


@pytest.fixture
def forget_prompt_heights():
    yield PROMPT_HEIGHTS
    PROMPT_HEIGHTS.restore({})


def test_restores_the_dragged_prompt_heights_from_app_state(
    qtbot, tmp_path, forget_prompt_heights
):
    state = AppState(tmp_path / "ui.json")
    state.set("prompt_heights", {"positive_prompt": 260})
    state.set("generate_tabs", {"tabs": [
        {"config": {"workflow_name": "sdxl_t2i", "params": {}, "seed_is_random": True}},
    ], "current": 0})
    win = _window(qtbot, tmp_path, state)

    assert forget_prompt_heights.height("positive_prompt") == 260
    tab = win._gallery_view.generate_pane.widget(0)
    assert tab._param_form is not None, (
        "the resting tab lays out no form until a workflow is picked, so a restored tab is what "
        "makes a form at launch")
    assert tab._param_form._widgets["positive_prompt"].boxes()[0].height() == 260


def test_persists_the_dragged_prompt_heights_on_close(
    qtbot, tmp_path, forget_prompt_heights
):
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))
    forget_prompt_heights.set_height("positive_prompt", 300)

    win.close()

    assert AppState(path).get("prompt_heights") == {"positive_prompt": 300}


class _QueueSpyClient(ComfyUIClient):
    def __init__(self):
        super().__init__(folders=SUITE_FOLDERS)
        self.canceled = []
        self.submitted = []
        self.submitted_on = []
        self.interrupted = []

    def cancel_prompt(self, prompt_id):
        self.canceled.append(prompt_id)

    def interrupt(self, prompt_id=None):
        self.interrupted.append(prompt_id)

    def submit_job(self, payload, prompt_id):
        self.submitted.append(prompt_id)
        self.submitted_on.append(threading.current_thread())
        return prompt_id


def _completed_image(db, prompt_id="g-1", prompt="a cat", seed=1, **params):
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name="sdxl_t2i", workflow_version="v002",
        positive_prompt=prompt, seed=seed,
        params_json=json.dumps(dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(),
                                    positive_prompt=prompt, seed=seed, **params)),
        workflow_json="{}",
    ))
    db.update_generation(
        prompt_id, status="completed",
        output_files=json.dumps([{"filename": f"{prompt_id}.png", "subfolder": ""}]),
    )


def test_the_slideshow_up_after_a_relaunch_comes_back_on_enhanced_only(
        qtbot, tmp_path, monkeypatch):
    db = Database(tmp_path / "t.db")
    _completed_image(db, enhance=True)
    keep_on_disk(db)
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first._gallery_view.refresh()
    _select_first_leaf(first._gallery_view)
    first._gallery_view.slideshows.start()
    first._gallery_view.slideshows.showing.set_enhanced_filter(True)

    first.close()
    second = _window(qtbot, tmp_path, AppState(path))
    second._gallery_view.refresh()
    second._gallery_view.slideshows.two_screens.core_is_up.emit()

    slideshow = second._gallery_view.slideshows.showing
    assert slideshow.hud_enhanced_filter


def test_once_closed_the_app_hands_comfyui_the_experiments_to_run_while_away(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    _completed_image(db)
    client = _QueueSpyClient()
    win = Core(client, db, AppState(tmp_path / "ui.json"))
    qtbot.addWidget(win)
    win._gallery_view.set_experiments_enabled(True)
    win.close()
    win.hand_comfyui_what_runs_while_closed()
    assert client.submitted == []

    downtime.hand_comfyui_the_work_left(db, client, AppState(tmp_path / "ui.json"))

    queued = [r for r in db.list_generations() if r.get("source") == "experiment"]
    assert client.submitted
    assert {r["prompt_id"] for r in queued} == set(client.submitted)
    assert all(r.get("status") == "running" for r in queued)


def _waiting_image(db, prompt_id):
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name="sdxl_t2i",
        workflow_version=WORKFLOW_REGISTRY["sdxl_t2i"].version, positive_prompt="a cat", seed=1,
        params_json=json.dumps(dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(),
                                    positive_prompt="a cat", seed=1)),
        workflow_json="{}",
    ))
    db.update_generation(prompt_id, status="pending")


def test_once_the_window_has_gone_comfyui_is_asked_with_nothing_of_the_windows_running(
        qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    for prompt_id in ("first", "second"):
        _waiting_image(db, prompt_id)
    client = _QueueSpyClient()
    win = Core(client, db, AppState(tmp_path / "ui.json"))
    qtbot.addWidget(win)
    asked_while_open = len(client.submitted_on)

    win.close()
    win.hand_comfyui_what_runs_while_closed()

    asked_once_closed = client.submitted_on[asked_while_open:]
    assert asked_once_closed
    assert set(asked_once_closed) == {threading.main_thread()}, (
        "once the window has gone its events are a closed window's: a click on a toast would put it "
        "back on screen")


def test_with_the_switch_off_the_closed_apps_turn_runs_no_experiments(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    _completed_image(db)
    client = _QueueSpyClient()
    win = Core(client, db, AppState(tmp_path / "ui.json"))
    qtbot.addWidget(win)
    win.close()
    win.hand_comfyui_what_runs_while_closed()

    downtime.hand_comfyui_the_work_left(db, client, AppState(tmp_path / "ui.json"))

    assert [r for r in db.list_generations() if r.get("source") == "experiment"] == []


def test_a_closing_branch_session_queues_nothing(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_FLAG, "1")
    db = Database(tmp_path / "t.db")
    _completed_image(db)
    client = _QueueSpyClient()
    state = AppState(tmp_path / "ui.json")
    state.set("experiments_enabled", True)
    win = Core(client, db, state)
    qtbot.addWidget(win)

    win.close()
    win.hand_comfyui_what_runs_while_closed()

    assert client.submitted == [], (
        "a preview's saved state is seeded from production's, the experiments switch included, and it "
        "still queues none: a preview shares the same ComfyUI, so a batch queued as it closes "
        "would outlive it as work the production app can neither see nor cancel")
    assert [r for r in db.list_generations() if r.get("source") == "experiment"] == []


def test_opening_clears_the_experiments_the_last_absence_left_queued(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    db.insert_generation(NewGeneration(
        prompt_id="exp-1", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json=json.dumps({"positive_prompt": "x", "seed": 1}),
        workflow_json="{}", source="experiment",
    ))
    db.update_generation("exp-1", status="running")
    client = _QueueSpyClient()

    win = Core(client, db, AppState(tmp_path / "ui.json"))
    qtbot.addWidget(win)

    assert client.canceled == ["exp-1"]
    assert client.interrupted == ["exp-1"], (
        "one may be mid-render, and taking it out of the queue alone would not stop it")
    assert db.get_generation("exp-1") is None
    assert win._gallery_view._live_jobs == {}


def _a_video_for_a_genau_flick_being_made(db) -> None:
    for prompt_id in ("flick", "finale"):
        db.insert_generation(NewGeneration(
            prompt_id=prompt_id, workflow_name="sdxl_t2i", workflow_version="v002",
            params_json=json.dumps({"positive_prompt": "x", "seed": 1}), workflow_json="{}"))
    db.update_generation("flick", status="completed")
    db.update_generation("finale", status="running")
    db.fill_in(flick_finales.FINALE_COLUMN, {"flick": "finale"})


def test_opening_drops_a_video_for_a_genau_flick_still_being_made(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    _a_video_for_a_genau_flick_being_made(db)
    client = _QueueSpyClient()

    win = Core(client, db, AppState(tmp_path / "ui.json"))
    qtbot.addWidget(win)

    assert (client.canceled, db.get_generation("finale")) == (["finale"], None)
    assert db.get_generation("flick")[flick_finales.FINALE_COLUMN] is None


def test_an_opening_branch_session_clears_nothing(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_FLAG, "1")
    monkeypatch.setattr(downtime.config, "LIBRARY_STATE_DIR", tmp_path)
    downtime.leave_work_for_while_closed()
    db = Database(tmp_path / "t.db")
    db.insert_generation(NewGeneration(
        prompt_id="exp-1", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json=json.dumps({"positive_prompt": "x", "seed": 1}),
        workflow_json="{}", source="experiment",
    ))
    db.update_generation("exp-1", status="running")
    _a_video_for_a_genau_flick_being_made(db)
    client = _QueueSpyClient()

    win = Core(client, db, AppState(tmp_path / "ui.json"))
    qtbot.addWidget(win)

    assert (client.canceled, downtime.work_left()) == ([], True), (
        "a preview leaves alone the experiments the production app queued and the work it left "
        "for while closed: that work outlives the preview, and only the app that queued it can "
        "account for it")
    assert client.interrupted == []
    assert db.get_generation("exp-1") is not None


def test_opening_keeps_the_saved_folder_even_with_experiments_waiting(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("gallery_folder", "__recents__")
    db = Database(tmp_path / "t.db")
    db.insert_generation(NewGeneration(
        prompt_id="exp-1", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json=json.dumps({"positive_prompt": "x", "seed": 1}),
        workflow_json="{}", source="experiment",
    ))
    db.update_generation(
        "exp-1", status="completed",
        output_files=json.dumps([{"filename": "exp.png", "subfolder": ""}]),
    )
    win = Core(ComfyUIClient(folders=SUITE_FOLDERS), db, state)
    qtbot.addWidget(win)

    view = win._gallery_view
    view.refresh()
    assert view._tree.currentItem() is _collection(view, ALL_ITEMS_KEY), (
        "where the user left off is where the app reopens: the count on the collection's row "
        "already says experiments are waiting")


def test_reconnects_a_running_reroll_after_restore(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    params = dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(),
                  seed=99, positive_prompt="a cat")
    db.insert_generation(NewGeneration(
        prompt_id="rr", workflow_name="sdxl_t2i", workflow_version="v",
        positive_prompt="a cat", seed=99,
        params_json=json.dumps(params), workflow_json="{}",
    ))
    db.update_generation("rr", status="running")

    win = _window(qtbot, tmp_path)

    key = gallery.settings_folder_key(db.get_generation("rr"))
    assert key in win._gallery_view._live_jobs


def test_reconnects_a_running_i2v_reroll_by_its_frame_config(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    img_params = dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(),
                      seed=1, positive_prompt="a face")
    db.insert_generation(NewGeneration(
        prompt_id="img", workflow_name="sdxl_t2i", workflow_version="v",
        positive_prompt="a face", seed=1,
        params_json=json.dumps(img_params), workflow_json="{}",
    ))
    db.update_generation(
        "img", status="completed",
        output_files=json.dumps([{"filename": "sdxl_t2i_img.png"}]),
    )
    vid_params = dict(WORKFLOW_REGISTRY["wan22_i2v"].default_params(),
                      seed=7, positive_prompt="", input_image="sdxl_t2i_img.png [output]")
    db.insert_generation(NewGeneration(
        prompt_id="rr", workflow_name="wan22_i2v", workflow_version="v",
        positive_prompt="", seed=7,
        params_json=json.dumps(vid_params), workflow_json="{}",
    ))
    db.update_generation("rr", status="running")

    win = _window(qtbot, tmp_path)

    index = gallery.build_image_config_index([db.get_generation("img")])
    key = gallery.settings_folder_key(db.get_generation("rr"), index)
    assert key in win._gallery_view._live_jobs


def _a_restart_with_a_video_of_an_image_still_running(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    img_params = dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(),
                      seed=1, positive_prompt="a face")
    db.insert_generation(NewGeneration(prompt_id="img", workflow_name="sdxl_t2i",
                         workflow_version=WORKFLOW_REGISTRY["sdxl_t2i"].version,
                         positive_prompt="a face", seed=1,
                         params_json=json.dumps(img_params), workflow_json="{}"))
    db.update_generation("img", status="completed",
                         output_files=json.dumps([{"filename": "sdxl_t2i_img.png"}]))
    vid_params = dict(WORKFLOW_REGISTRY["wan22_i2v"].default_params(),
                      seed=7, positive_prompt="", input_image="sdxl_t2i_img.png [output]")
    db.insert_generation(NewGeneration(prompt_id="rr", workflow_name="wan22_i2v",
                         workflow_version=WORKFLOW_REGISTRY["wan22_i2v"].version,
                         positive_prompt="", seed=7,
                         params_json=json.dumps(vid_params), workflow_json="{}"))
    db.update_generation("rr", status="running")
    state = AppState(tmp_path / "ui.json")
    state.set("generate_tabs", {"tabs": [
        {"config": {"workflow_name": "wan22_i2v", "params": vid_params, "seed_is_random": True},
         "title": None, "launched_runs": ["rr"]},
    ], "current": 0})
    return _window(qtbot, tmp_path, state)


def test_reconnected_reroll_lights_its_tabs_generate_button(qtbot, tmp_path):
    win = _a_restart_with_a_video_of_an_image_still_running(qtbot, tmp_path)
    win._gallery_view.refresh()

    tab = win._gallery_view.generate_pane.current_generate_tab()
    assert tab._generating is True


def test_the_rebuild_after_a_restart_holds_the_running_folders_generate(qtbot, tmp_path):
    win = _a_restart_with_a_video_of_an_image_still_running(qtbot, tmp_path)
    tab = win._gallery_view.generate_pane.current_generate_tab()

    win._gallery_view.refresh()

    assert (tab._generate_pair.isEnabled(), tab._generate_btn.toolTip()) == (
        False, ALREADY_MAKING_ONE_TIP), (
        "each rebuild sets the front tab's Generate against the runs in flight, so once the"
        " gallery is built after a restart, a run picked up again holds its folder's Generate as"
        " already making one")


def test_reconnected_job_resumes_its_persisted_progress_on_the_bar(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    params = dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(), seed=1, positive_prompt="a cat")
    db.insert_generation(NewGeneration(prompt_id="rr", workflow_name="sdxl_t2i", workflow_version="v",
                         positive_prompt="a cat", seed=1,
                         params_json=json.dumps(params), workflow_json="{}"))
    db.update_generation("rr", status="running", progress_json=json.dumps(
        {"last_progress": [30, 50],
         "tracker": {"total": 50, "banked": 0, "stage_max": 50, "last_value": 30}}))

    win = _window(qtbot, tmp_path)

    item = next(it for it in win._gallery_view.job_queue.items() if it.key == "rr")
    assert item.reading.progress == (30, 50)


def test_restores_gallery_folder_from_app_state(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("gallery_folder", "image/sdxl_t2i")
    win = _window(qtbot, tmp_path, state)

    assert win._gallery_view.selected_folder() == "image/sdxl_t2i"


def test_close_event_persists_session(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))
    tabs = win._gallery_view.generate_pane
    tabs.currentWidget().prefill("sdxl_t2i", {})
    tabs.open_config("wan22_i2v", {"positive_prompt": "x"})
    win._gallery_view.select_folder("image/sdxl_t2i")

    win.close()

    reloaded = AppState(path)
    saved = reloaded.get("generate_tabs")["tabs"]
    assert [t["config"]["workflow_name"] for t in saved] == ["sdxl_t2i", "wan22_i2v"]
    assert reloaded.get("gallery_folder") == "image/sdxl_t2i"


def test_restores_gallery_selection_from_app_state(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("gallery_selection", "abc123")
    win = _window(qtbot, tmp_path, state)
    assert win._gallery_view.selected_generation() == "abc123"


def test_close_event_persists_gallery_selection(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))
    win._gallery_view.select_generation("xyz")

    win.close()

    assert AppState(path).get("gallery_selection") == "xyz"


def _select_where_the_gallery_has_drawn_the_library(win, prompt_id):
    gallery = win._gallery_view
    gallery.refresh()
    gallery.select_generation(prompt_id)
    gallery.refresh(only_if_moved=True)


def test_a_crash_reopens_where_the_user_was_because_the_session_is_saved_as_it_changes(
        qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(core, "SESSION_PERSIST_INTERVAL_MS", 10)
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))

    _select_where_the_gallery_has_drawn_the_library(win, "xyz")

    qtbot.waitUntil(lambda: AppState(path).get("gallery_selection") == "xyz", timeout=30_000)


def test_a_session_save_the_disk_refuses_is_tried_again_rather_than_ending_the_app(
        qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(core, "SESSION_PERSIST_INTERVAL_MS", 10)
    path = tmp_path / "ui.json"
    refusals = [PermissionError("the state file is open in another program")]

    def write_once_the_disk_allows(to, text):
        if refusals:
            raise refusals.pop()
        write_whole(to, text)

    win = _window(qtbot, tmp_path, AppState(path, write=write_once_the_disk_allows))

    _select_where_the_gallery_has_drawn_the_library(win, "xyz")

    qtbot.waitUntil(lambda: AppState(path).get("gallery_selection") == "xyz", timeout=30_000)
    assert not refusals


def test_default_window_is_not_maximized(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    assert not win.isMaximized()


def test_closing_hands_comfyui_the_queue_it_was_holding(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    with patch.object(type(win._gallery_view._jobs), "flush_to_server") as flush:
        win.close()
        win.hand_comfyui_what_runs_while_closed()

    assert flush.call_args_list == [((), {})], (
        "the queue holds work back for the sake of somebody watching, and closing the app ends "
        "every one of those reasons: ComfyUI outlives it and works through the rest alone")


def test_a_window_closed_without_ever_being_shown_leaves_the_saved_geometry_as_it_was(
        qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first.showMaximized()
    first.close()
    saved = AppState(path).get("window_geometry")

    never_shown = _window(qtbot, tmp_path, AppState(path))
    never_shown.close()

    assert AppState(path).get("window_geometry") == saved


def test_close_event_persists_window_geometry(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))
    win.showMaximized()

    win.close()

    assert isinstance(AppState(path).get("window_geometry"), str)


def test_a_geometry_blob_that_no_longer_decodes_costs_the_size_not_the_launch(
        qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first.showMaximized()
    first.close()
    hand_edited = AppState(path)
    hand_edited.set("window_geometry", "not base64 at all")
    hand_edited.save()

    reopened = _window(qtbot, tmp_path, AppState(path), fun_time=_headset_session(tmp_path))

    assert not reopened.isMaximized()


def _least_width_once_shown_and_laid_out(win) -> int:
    win.show()
    return max(win.minimumWidth(), win.minimumSizeHint().width())


def test_window_can_shrink_to_tile_into_a_monitor_half(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    effective_min_width = _least_width_once_shown_and_laid_out(win)
    assert effective_min_width <= 704, (
        "a tiling window manager snaps windows into a third of a 2560 pixel monitor (about 853) "
        "or half of a 1440 pixel portrait monitor (about 720); the window with its frame (about "
        "16 more) must fit the smaller, so its least width stays under about 704")


def test_window_still_tiles_while_showing_an_images_versions(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    db = win._gallery_view._db
    db.insert_generation(NewGeneration(prompt_id="img1", workflow_name="sdxl_t2i",
                         workflow_version="v002", params_json="{}", workflow_json="{}"))
    db.update_generation(
        "img1", status="completed",
        output_files=json.dumps([
            {"filename": "image_enhance_00001_.png", "subfolder": "image"},
            {"filename": "sdxl_t2i_img1.png", "subfolder": "image"},
        ]),
        original_files=json.dumps([{"filename": "sdxl_t2i_img1.png",
                                    "subfolder": "image"}]),
        enhance_history=json.dumps([{"filename": "image_enhance_00001_.png",
                                     "params": {"enhance_scale": 2.0,
                                                "enhance_steps": 20}}]),
    )
    row = db.get_generation("img1")
    win._gallery_view.generate_pane.current_generate_tab().show_saved_generation(row, [row])

    effective_min_width = _least_width_once_shown_and_laid_out(win)
    assert effective_min_width <= 704


def test_window_still_tiles_with_a_generate_tab_open(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win._gallery_view.generate_pane.open_config("wan22_i2v", {"positive_prompt": "x"})
    effective_min_width = _least_width_once_shown_and_laid_out(win)
    assert effective_min_width <= 704


def test_generate_inflight_shows_on_latest_and_reveals_its_folder(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    gv = win._gallery_view
    tabs = gv.generate_pane
    tabs._client.submit_job = lambda payload, prompt_id: prompt_id
    tabs._client.fetch_history = lambda prompt_id: {}
    tab = tabs.current_generate_tab()
    tab._workflow_dropdown.setCurrentIndex(tab._workflow_dropdown.findData("sdxl_t2i"))
    tab._param_form.set_values({"seed": 2, "positive_prompt": "a dog"})
    tab._on_generate()
    (folder_key,) = list(gv._live_jobs)
    pid = gv._live_jobs[folder_key].prompt_id

    gv._tree.setCurrentItem(_collection(gv, ALL_ITEMS_KEY))
    assert pid in gv._gallery_pane._inflight_tiles

    gv._gallery_pane._on_inflight_clicked(pid)
    assert _selected_folder(gv) == folder_key


def test_running_generate_job_shows_on_latest_after_restart(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    vid_params = dict(WORKFLOW_REGISTRY["wan22_i2v"].default_params(),
                      seed=7, positive_prompt="x", input_image="img.png")
    db.insert_generation(NewGeneration(prompt_id="vid_run", workflow_name="wan22_i2v",
                         workflow_version="v", positive_prompt="x", seed=7,
                         params_json=json.dumps(vid_params),
                         workflow_json=json.dumps({"1": {"inputs": {}}})))
    db.update_generation("vid_run", status="running")
    state = AppState(tmp_path / "ui.json")
    state.set("generate_tabs", {"tabs": [
        {"config": {"workflow_name": "wan22_i2v", "params": vid_params, "seed_is_random": True},
         "title": None},
    ], "current": 1})
    state.set("gallery_folder", "__recents__")
    win = _window(qtbot, tmp_path, state)

    gv = win._gallery_view
    gv.refresh()
    gv._tree.setCurrentItem(_collection(gv, ALL_ITEMS_KEY))
    assert "vid_run" in gv._gallery_pane._inflight_tiles


def _seed_combine_db(tmp_path, videos=("vid",)):
    db = Database(tmp_path / "t.db")
    db.insert_generation(NewGeneration(prompt_id="img", workflow_name="sdxl_t2i", workflow_version="v",
                         positive_prompt="a dog", seed=1,
                         params_json=json.dumps({"positive_prompt": "a dog", "seed": 1}),
                         workflow_json="{}"))
    db.update_generation("img", status="completed",
                         output_files=json.dumps([{"filename": "sdxl_img.png"}]))
    for video in videos:
        db.insert_generation(NewGeneration(prompt_id=video, workflow_name="wan22_i2v", workflow_version="v",
                             positive_prompt="dance", seed=42,
                             params_json=json.dumps(dict(
                                 WORKFLOW_REGISTRY["wan22_i2v"].default_params(), seed=42)),
                             workflow_json="{}"))
        db.update_generation(video, status="completed",
                             output_files=json.dumps([{"filename": f"wan22_i2v_{video}.mp4"}]))


def test_close_event_persists_combine_selection(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    _seed_combine_db(tmp_path)
    win = _window(qtbot, tmp_path, AppState(path))
    win._gallery_view.combine.widget.image_zone.set_item("img")
    win._gallery_view.combine.widget.video_zone.set_item("vid")

    win.close()

    saved = AppState(path).get("gallery_combine")
    assert saved["image"] == "img"
    assert saved["videos"] == {action_settings.VIDEO: "vid"}


def test_restores_combine_selection_from_app_state(qtbot, tmp_path):
    _seed_combine_db(tmp_path)
    state = AppState(tmp_path / "ui.json")
    state.set("gallery_combine", {"image": "img", "video": "vid"})

    win = _window(qtbot, tmp_path, state)

    assert win._gallery_view.combine.widget.image_zone.current_id() == "img"
    assert win._gallery_view.combine.widget.video_zone.current_id() == "vid"


def test_a_combine_selection_saved_before_the_lane_was_kept_still_restores(qtbot, tmp_path):
    _seed_combine_db(tmp_path)
    state = AppState(tmp_path / "ui.json")
    state.set("gallery_combine", ["img", "vid"])

    win = _window(qtbot, tmp_path, state)

    assert win._gallery_view.combine.widget.image_zone.current_id() == "img"
    assert win._gallery_view.combine.widget.video_zone.current_id() == "vid"


def test_how_many_generate_makes_at_once_survives_close_and_reopen(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first._gallery_view.generate_pane.set_how_many(8)
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    tab = reopened._gallery_view.generate_pane.current_generate_tab()
    assert tab._how_many.how_many() == 8


def test_the_requests_auto_generate_survives_close_and_reopen(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first._gallery_view.generate_pane.set_request_auto_generate(True)
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    assert reopened._gallery_view.generate_pane.request_auto_generate()


def test_a_saved_how_many_the_dropdown_does_not_offer_opens_on_one(qtbot, tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("how_many", 7)

    win = _window(qtbot, tmp_path, state)

    assert win._gallery_view.generate_pane.how_many() == 1


def test_a_tabs_open_and_shut_sections_come_back_after_a_restart(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    tab = first._gallery_view.generate_pane.currentWidget()
    tab.prefill("sdxl_t2i", {})
    sections = tab._param_form._sections
    assert (sections["Prompts & seed"].is_collapsed(), sections["Size"].is_collapsed()) == (False, True)
    sections["Prompts & seed"]._header.click()
    sections["Size"]._header.click()
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    sections = reopened._gallery_view.generate_pane.currentWidget()._param_form._sections
    assert (sections["Prompts & seed"].is_collapsed(), sections["Size"].is_collapsed()) == (True, False)


def test_a_tabs_enhancements_and_details_come_back_folded(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    tab = first._gallery_view.generate_pane.currentWidget()
    tab.prefill("sdxl_t2i", {})
    tab._enhancements.set_collapsed(True)
    tab._metadata_section.set_folded(True)
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    tab = reopened._gallery_view.generate_pane.currentWidget()
    assert (tab._enhancements.is_collapsed(), tab._metadata_section.is_folded()) == (True, True)


def test_a_tabs_link_sections_come_back_folded_as_they_were_left(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    tab = first._gallery_view.generate_pane.currentWidget()
    tab.prefill("sdxl_t2i", {})
    left = {"Links": True}
    tab._related.set_folds(left)
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    assert reopened._gallery_view.generate_pane.currentWidget()._related.folds() == left


def test_a_tabs_border_under_its_preview_is_where_it_was_left_after_a_restart(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _shown_at_the_same_size(qtbot, _window(qtbot, tmp_path, AppState(path)))
    first._gallery_view.generate_pane.currentWidget().prefill("sdxl_t2i", {})
    dragged = _drag_the_first_open_handle(
        first._gallery_view.generate_pane.currentWidget()._media_split)
    first.close()

    reopened = _shown_at_the_same_size(qtbot, _window(qtbot, tmp_path, AppState(path)))

    assert reopened._gallery_view.generate_pane.currentWidget()._media_split.sizes() == dragged


def test_the_toc_reopens_together_when_it_was_closed_together(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first._gallery_view._tree.together_button.click()
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    assert reopened._gallery_view._tree.geometries == (BOTH,)


def test_a_folder_left_open_on_together_is_open_again_after_a_restart(qtbot, tmp_path):
    _seed_combine_db(tmp_path)
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first._gallery_view.refresh()
    first._gallery_view._tree.together_button.click()
    folder = geometry_key("image/sdxl_t2i", BOTH)
    first._gallery_view._tree.setCurrentItem(first._gallery_view.toc.item_for(folder))
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))
    reopened._gallery_view.refresh()

    assert reopened._gallery_view.selected_folder_key() == folder


def test_the_videos_folder_left_open_is_open_on_its_videos_after_a_restart(qtbot, tmp_path):
    _seed_combine_db(tmp_path)
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    view = first._gallery_view
    view.refresh()
    videos = geometry_key(MediaType.VIDEO, SEPARATE[1])
    view._tree.setCurrentItem(view.toc.item_for(videos))
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))
    reopened._gallery_view.refresh()

    assert reopened._gallery_view.selected_folder_key() == videos
    assert reopened._gallery_view.listed_prompt_ids() == ["vid"]


def test_a_folder_left_open_in_the_toc_is_open_after_a_restart(qtbot, tmp_path):
    _seed_combine_db(tmp_path)
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first._gallery_view.refresh()
    first._gallery_view._tree.together_button.click()
    folder = geometry_key("image/sdxl_t2i", BOTH)
    first._gallery_view.toc.item_for(folder).setExpanded(True)
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))
    reopened._gallery_view.refresh()

    assert reopened._gallery_view.toc.item_for(folder).isExpanded()


def test_combine_selection_survives_close_and_reopen(qtbot, tmp_path):
    _seed_combine_db(tmp_path)
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first._gallery_view.combine.widget.image_zone.set_item("img")
    first._gallery_view.combine.widget.video_zone.set_item("vid")
    first._gallery_view.combine.widget._genau_radio.setChecked(True)
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    combine = reopened._gallery_view.combine.widget
    assert combine.image_zone.current_id() == "img"
    assert combine.selected_intent() == action_settings.GENAU, (
        "the lane matters as much as the drop zones: it is which videos the next Generate is "
        "answered from, and which lane's dropped video the drop zone shows")
    assert combine.video_zone.current_id() is None
    combine._video_radio.setChecked(True)
    assert combine.video_zone.current_id() == "vid"


def test_the_videos_recent_lists_come_back_after_close_and_reopen(qtbot, tmp_path):
    _seed_combine_db(tmp_path, videos=("vid", "vid2"))
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first._gallery_view.combine.widget.video_zone.set_item("vid")
    first._gallery_view.combine.widget.video_zone.set_item("vid2")
    first.close()

    reopened = _window(qtbot, tmp_path, AppState(path))

    combine = reopened._gallery_view.combine.widget
    assert combine.video_zone.current_id() == "vid2"
    assert _listed_under_recent(combine) == ["vid2", "vid"]


def _fun_time_session(main=(10, 20, 800, 600)):
    return FunTimeSession(
        main_rect=Rect(*main),
        command_file=None, paused_file=None, status_file=None,
        dashboard_cmd_file=None,
    )


def _hosted_with_a_channel(tmp_path):
    return replace(_fun_time_session(), command_file=tmp_path / "origenerator_cmd.txt")


def _say(win, tmp_path, verb: str) -> None:
    append_command(tmp_path / "origenerator_cmd.txt", verb)
    (bridge,) = win.findChildren(FunTimeBridge)
    bridge._tick()


def _headset_session(tmp_path, main=(10, 20, 200, 100)):
    return replace(_fun_time_session(main),
                   frames_file=tmp_path / "frame.bin",
                   input_file=tmp_path / "input.txt")


def test_a_window_hosted_in_the_headset_is_shown_rather_than_parked(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_headset_session(tmp_path))

    assert not win.isMinimized(), (
        "shown, because Qt draws nothing for a window Windows has unmapped; the suite's Qt "
        "draws a minimized window all the same, so the state is what this pins")
    assert win.hands_its_window_over is not None


def test_a_takeover_by_the_monitors_shrinks_the_window_to_the_hud_scale(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    win.become_hosted(_fun_time_session())

    assert ui_scale.active_scale() == ui_scale.HOSTED_SCALE


def test_a_takeover_by_the_headset_draws_at_the_desktop_scale(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    win.become_hosted(_headset_session(tmp_path))

    assert ui_scale.active_scale() == 1.0


def _watched_sight(monkeypatch):
    seen = []
    monkeypatch.setattr(core, "keep_out_of_sight",
                        lambda hwnd: seen.append(("out of sight", hwnd)))
    monkeypatch.setattr(core, "bring_back_into_sight",
                        lambda hwnd: seen.append(("in sight", hwnd)))
    return seen


def test_a_window_a_room_in_the_headset_has_is_off_the_monitors(
        qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    seen = _watched_sight(monkeypatch)

    win.become_hosted(_headset_session(tmp_path))

    assert seen == [("out of sight", int(win.winId()))], (
        "out of sight, because the user is not in front of it")


def test_a_window_the_monitors_take_back_is_in_sight_again(
        qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    win.become_hosted(_headset_session(tmp_path))
    seen = _watched_sight(monkeypatch)

    win.become_standalone()

    assert seen == [("in sight", int(win.winId()))], (
        "parked out of sight it would come back from the taskbar invisible")


def test_a_window_hosted_on_the_monitors_hands_no_frame_over(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_fun_time_session())

    assert win.hands_its_window_over is None, (
        "there the window itself is what is seen, so a frame written every tick would be work "
        "for nobody")


def test_a_session_crossing_into_the_headset_asks_for_the_window(qtbot, tmp_path):
    win = Core(
        ComfyUIClient(folders=SUITE_FOLDERS), Database(tmp_path / "t.db"), AppState(tmp_path / "ui.json"),
        fun_time=_hosted_with_a_channel(tmp_path),
    )
    qtbot.addWidget(win)
    assert win.hands_its_window_over is None

    _say(win, tmp_path, f"HAND_OVER|{tmp_path / 'frame.bin'}|{tmp_path / 'input.txt'}")
    assert win.hands_its_window_over is not None

    assert not win.isMinimized()


def test_a_session_crossing_back_to_the_monitors_takes_the_window_back(qtbot, tmp_path):
    win = Core(
        ComfyUIClient(folders=SUITE_FOLDERS), Database(tmp_path / "t.db"), AppState(tmp_path / "ui.json"),
        fun_time=_hosted_with_a_channel(tmp_path),
    )
    qtbot.addWidget(win)
    _say(win, tmp_path, f"HAND_OVER|{tmp_path / 'frame.bin'}|{tmp_path / 'input.txt'}")
    assert win.hands_its_window_over is not None

    _say(win, tmp_path, "TAKE_BACK")
    assert win.hands_its_window_over is None

    assert win.isMinimized()


def _frame_published(frames_file) -> tuple[int, int]:
    _sequence, _token, width, height = _HEADER.unpack_from(
        frames_file.read_bytes(), 0)
    return width, height


def _headset_tick(win) -> None:
    win.hands_its_window_over._tick()


def test_a_crossing_leaves_the_panes_side_by_side(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_hosted_with_a_channel(tmp_path))
    assert win._gallery_view._arrangement.folded, "it did not open folded"

    _say(win, tmp_path, f"HAND_OVER|{tmp_path / 'frame.bin'}|{tmp_path / 'input.txt'}")
    assert win.hands_its_window_over is not None

    assert not win._gallery_view._arrangement.folded, "the room got the upright fold"


def test_a_crossing_takes_the_presses_the_room_writes(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_hosted_with_a_channel(tmp_path))
    presses = tmp_path / "input.txt"

    _say(win, tmp_path, f"HAND_OVER|{tmp_path / 'frame.bin'}|{presses}")
    assert win.hands_its_window_over is not None
    _headset_tick(win)
    wait_until(lambda: _frame_published(tmp_path / "frame.bin") != (0, 0))
    append_command(presses, "hover 10 10")

    wait_until(lambda: not _presses_still_waiting_in(presses))


def _presses_still_waiting_in(presses) -> bool:
    try:
        return bool(presses.read_text(encoding="utf-8").strip())
    except FileNotFoundError:
        return False
    except PermissionError:
        return _a_file_windows_will_not_open_is_one_the_reader_is_still_taking()


def _a_file_windows_will_not_open_is_one_the_reader_is_still_taking() -> bool:
    return True


def test_a_window_parked_on_the_monitors_is_up_again_once_it_crosses(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_hosted_with_a_channel(tmp_path))
    win.showMinimized()
    frames = tmp_path / "frame.bin"

    _say(win, tmp_path, f"HAND_OVER|{frames}|{tmp_path / 'input.txt'}")
    assert win.hands_its_window_over is not None

    assert not win.isMinimized(), "the room was handed a window Windows had unmapped"
    _headset_tick(win)
    wait_until(lambda: _frame_published(frames) != (0, 0))


def test_a_window_launched_hosted_on_the_monitors_still_crosses_into_the_headset(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_hosted_with_a_channel(tmp_path))
    qtbot.addWidget(win)
    assert win.hands_its_window_over is None

    _say(win, tmp_path, f"HAND_OVER|{tmp_path / 'frame.bin'}|{tmp_path / 'input.txt'}")
    assert win.hands_its_window_over is not None


def _publishing_status(tmp_path):
    return replace(_fun_time_session(), status_file=tmp_path / "origenerator_status.txt")


def _core_ready_published(qtbot, tmp_path, value):
    status = tmp_path / "origenerator_status.txt"
    qtbot.waitUntil(lambda: status.exists()
                    and read_key_values(status).get(CORE_READY) == value, timeout=3000)


def test_a_window_launched_hosted_says_core_is_not_ready_until_comfyui_has_answered(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_publishing_status(tmp_path))
    _core_ready_published(qtbot, tmp_path, "0")

    win.core_is_ready()

    _core_ready_published(qtbot, tmp_path, "1")


def test_a_standalone_window_taken_into_a_session_says_core_is_ready(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    win.become_hosted(_publishing_status(tmp_path))

    _core_ready_published(qtbot, tmp_path, "1")


def test_crossing_into_the_headset_grows_the_window_back_to_desktop_size(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.become_hosted(_hosted_with_a_channel(tmp_path))
    assert ui_scale.active_scale() == ui_scale.HOSTED_SCALE

    _say(win, tmp_path, f"HAND_OVER|{tmp_path / 'frame.bin'}|{tmp_path / 'input.txt'}")
    assert win.hands_its_window_over is not None

    assert ui_scale.active_scale() == 1.0

    _say(win, tmp_path, "TAKE_BACK")
    assert win.hands_its_window_over is None

    assert ui_scale.active_scale() == ui_scale.HOSTED_SCALE


def _in_device_pixels(win) -> tuple[int, int, int, int]:
    ratio = win.devicePixelRatioF()
    geo = win.geometry()
    return tuple(round(length * ratio) for length in (geo.x(), geo.y(), geo.width(), geo.height()))


def test_a_window_hosted_on_the_monitors_is_at_the_sessions_rect_in_device_pixels(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    monitors = _hosted_with_a_channel(tmp_path)

    win.become_hosted(monitors)

    assert win.devicePixelRatioF() != 1.0
    assert _in_device_pixels(win) == (10, 20, 800, 600)


def test_crossing_into_the_headset_takes_the_window_off_the_sessions_rect(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    monitors = _hosted_with_a_channel(tmp_path)
    win.become_hosted(monitors)
    assert _in_device_pixels(win) == (10, 20, 800, 600)

    _say(win, tmp_path, f"HAND_OVER|{tmp_path / 'frame.bin'}|{tmp_path / 'input.txt'}")
    assert win.hands_its_window_over is not None

    assert win.size() == LANDSCAPE_MONITOR.adjusted(0, 0, 0, -TASKBAR).size()


def test_a_takeover_by_a_headset_session_starts_handing_the_window_over(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    win.become_hosted(_headset_session(tmp_path))
    handing_over = win.hands_its_window_over

    assert handing_over is not None
    assert not win.isMinimized()

    win.become_standalone()

    assert win.hands_its_window_over is None


def test_a_window_hosted_in_the_headset_is_not_put_at_the_sessions_rect(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    session = _headset_session(tmp_path)

    win.become_hosted(session)

    assert (win.width(), win.height()) != (session.main_rect.width,
                                           session.main_rect.height)


def test_a_window_hosted_in_the_headset_is_as_big_as_core_standing_alone_on_its_monitor(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.resize(400, 300)

    win.become_hosted(_headset_session(tmp_path))

    assert win.size() == LANDSCAPE_MONITOR.adjusted(0, 0, 0, -TASKBAR).size()


def test_fun_time_window_is_frameless_topmost_at_the_named_rect(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_fun_time_session())
    assert win.windowFlags() & Qt.WindowType.FramelessWindowHint, (
        "frameless so the client area is the rect Fun Time named")
    assert win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint, (
        "in the topmost layer where every managed window lives: Fun Time decides who within the "
        "layer is in front")
    assert _in_device_pixels(win) == (10, 20, 800, 600)
    assert win._gallery_view._fun_time is not None


def test_fun_time_window_leaves_the_saved_geometry_alone(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    state = AppState(path)
    state.set("window_geometry", "c3RhbmRhbG9uZQ==")
    state.save()
    win = _window(qtbot, tmp_path, state, fun_time=_fun_time_session())
    win.close()
    assert AppState(path).get("window_geometry") == "c3RhbmRhbG9uZQ=="


def test_a_window_launched_in_a_headset_comes_back_as_it_was_left(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first.showMaximized()
    first.close()

    in_the_headset = _window(qtbot, tmp_path, AppState(path), fun_time=_headset_session(tmp_path))

    assert in_the_headset.isMaximized(), (
        "a headset names no rect for the window, so the saved geometry is put back as it is "
        "for a window of its own")


def test_saving_the_session_tells_the_next_launchs_loading_screen_the_monitor_the_window_is_on(
        qtbot, tmp_path):
    next_launch = launchers_screen.MeetingPlace(tmp_path / "screen", ())
    win = _window(qtbot, tmp_path, launch=Launch(next_launch=next_launch))
    win.show()

    win.close()

    assert next_launch.where_the_app_comes_up() == the_window_on(win.screen())


def test_a_fun_time_window_tells_the_next_launchs_loading_screen_nothing(qtbot, tmp_path):
    next_launch = launchers_screen.MeetingPlace(tmp_path / "screen", ())
    win = _window(qtbot, tmp_path, fun_time=_fun_time_session(),
                   launch=Launch(next_launch=next_launch))
    win.show()

    win.close()

    assert next_launch.where_the_app_comes_up() is None


def test_a_hosted_window_wires_the_sessions_channels_to_its_own_gallery(qtbot, tmp_path):
    session = _fun_time_session()
    win = _window(qtbot, tmp_path, fun_time=session)

    bridges = win.findChildren(FunTimeBridge)
    assert len(bridges) == 1
    assert bridges[0].parent() is win


def test_a_standalone_window_has_no_session_bridge(qtbot, tmp_path):
    assert _window(qtbot, tmp_path).findChildren(FunTimeBridge) == []


def test_a_long_run_ending_reaches_the_desktop(qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    said = []
    monkeypatch.setattr(toast_raising, "show",
                        lambda app_id, xml, **_filing: said.append(xml))

    win._gallery_view._jobs.run_ended.emit(
        RunOutcome(kind="Video", display_name="I2V WAN 2.2", seconds=252.0,
                   ok=True, source=GenerationSource.GENERATED, generation="alpha-1"))

    assert len(said) == 1, (
        "the whole chain, because every link in it is one the app has no other reason to have: "
        "the queue's news leaves the gallery, the window hands it to the toasts, and Windows "
        "shows it wherever the user has got to")
    toast = ElementTree.fromstring(said[0])
    assert [text.text for text in toast.findall("./visual/binding/text")] == \
        ["Video ready", "I2V WAN 2.2 · 4:12"]
    assert app_link.generation_in(toast.get("launch")) == "alpha-1"


def test_a_video_watched_in_the_window_takes_its_toast_back(qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    filed, taken_back = [], []
    monkeypatch.setattr(toast_raising, "show",
                        lambda app_id, xml, **filing: filed.append(filing["tag"]))
    monkeypatch.setattr(toast_raising, "take_back",
                        lambda app_id, **filing: taken_back.append(filing["tag"]))
    monkeypatch.setattr(toasts, "app_in_front", lambda: True)
    monkeypatch.setattr(toasts, "seconds_since_he_was_here", lambda: 0.0)
    win._gallery_view._jobs.run_ended.emit(
        RunOutcome(kind="Video", display_name="I2V WAN 2.2", seconds=252.0,
                   ok=True, source=GenerationSource.GENERATED, generation="alpha-1"))
    front_tab = win._gallery_view.generate_pane.current_generate_tab()
    monkeypatch.setattr(front_tab, "video_on_screen", lambda: "alpha-1")

    win._toasts.look()

    assert taken_back == filed


def test_answering_a_toast_brings_the_window_forward_and_opens_the_item(
        qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    win.showMinimized()
    fronted, went = [], []
    monkeypatch.setattr(core, "bring_to_front", fronted.append)
    monkeypatch.setattr(win._gallery_view, "follow_link", went.append)

    win.go_to_generation("alpha-1")

    assert not win.isMinimized()
    assert fronted == [win]
    assert went == ["alpha-1"]


def test_answering_a_toast_for_an_item_that_has_since_gone_still_comes_forward(
        qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    fronted = []
    monkeypatch.setattr(core, "bring_to_front", fronted.append)

    win.go_to_generation("no-such-generation")

    assert fronted == [win], (
        "a toast waits in Windows' notification center until it is answered, which can be after "
        "the item it announced was deleted")
    assert win._gallery_view.selected_prompt_id() is None


def test_answering_a_toast_in_a_session_asks_the_room_for_origenerator_mode(
        qtbot, tmp_path, monkeypatch):
    session = replace(_fun_time_session(), dashboard_cmd_file=tmp_path / "dashboard.txt")
    win = Core(ComfyUIClient(folders=SUITE_FOLDERS), Database(tmp_path / "t.db"),
               AppState(tmp_path / "ui.json"), fun_time=session)
    qtbot.addWidget(win)
    fronted, went = [], []
    monkeypatch.setattr(core, "bring_to_front", fronted.append)
    monkeypatch.setattr(win._gallery_view, "follow_link", went.append)

    win.go_to_generation("alpha-1")

    assert (tmp_path / "dashboard.txt").exists(), (
        "the session parks this window under its Funestras in video mode, so anything that has to "
        "be seen here asks for the mode before it shows anything")
    assert (tmp_path / "dashboard.txt").read_text(encoding="utf-8").strip() == \
        "origenerator_activate"
    assert fronted == [], (
        "hosted, the window is the session's to show: taking the foreground for it would put it "
        "over the room")
    assert went == ["alpha-1"]


def test_a_session_that_named_no_channel_still_opens_the_item(qtbot, tmp_path, monkeypatch):
    win = Core(ComfyUIClient(folders=SUITE_FOLDERS), Database(tmp_path / "t.db"),
               AppState(tmp_path / "ui.json"), fun_time=_fun_time_session())
    qtbot.addWidget(win)
    went = []
    monkeypatch.setattr(win._gallery_view, "follow_link", went.append)

    win.go_to_generation("alpha-1")

    assert went == ["alpha-1"]


def test_both_ends_of_a_session_taking_this_window_are_recorded(qtbot, tmp_path, caplog):
    win = _window(qtbot, tmp_path)

    with caplog.at_level("INFO", logger="origenerator.gui.core"):
        caplog.clear()
        win.become_hosted(_fun_time_session())
        win.become_standalone()

    assert [record.message for record in caplog.records
            if record.name == "origenerator.gui.core"] == [
        ("Taken into a Fun Time session; the OSR2 and the appliance switches are "
         "the session's from here"),
        "Handed back by the Fun Time session; standalone again"], (
        "with neither transition said, a log could not tell a window a session had taken from "
        "one it had missed, and those behave differently")


def test_a_window_beside_a_live_session_may_not_drive_the_device(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    win.the_session_has_the_device(True)

    assert not win._gallery_view.osr2.control.isEnabled()


def test_a_window_names_the_side_its_gallerys_slideshow_is_showing_on(
        qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    assert win.slideshow_showing_on() is None

    monkeypatch.setattr(win._gallery_view.slideshows, "slideshow_showing_on",
                        lambda: "portrait")

    assert win.slideshow_showing_on() == "portrait"


def test_a_window_fun_time_takes_over_is_off_the_screen_before_the_gallery_is_rearranged_for_it(
        qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    win.show()
    shown_meanwhile = []
    rearranged = win._gallery_view.become_hosted
    monkeypatch.setattr(win._gallery_view, "become_hosted", lambda session: (
        shown_meanwhile.append(win.isVisible()), rearranged(session)))

    win.become_hosted(_fun_time_session())

    assert shown_meanwhile == [False]
    assert win.isMinimized()


def test_a_window_is_out_of_sight_while_a_session_starts_and_back_where_it_was_if_the_start_ends(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()
    stood_at = win.geometry()

    win.a_session_is_starting(True)
    assert not win.isVisible()

    win.a_session_is_starting(False)
    assert win.isVisible()
    assert win.geometry() == stood_at


def test_a_minimized_window_comes_back_minimized_from_a_start_that_ended(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.showMinimized()

    win.a_session_is_starting(True)
    win.a_session_is_starting(False)

    assert win.isMinimized()


def test_a_window_that_left_for_a_start_stands_in_sight_once_the_session_hands_it_back(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()
    win.a_session_is_starting(True)
    win.become_hosted(_fun_time_session())

    win.become_standalone()

    assert win.isVisible()
    assert not win.isMinimized()


def test_a_standalone_window_taken_into_a_session_is_hosted_at_the_rect_it_names(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    win.become_hosted(_fun_time_session())

    assert win.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    assert _in_device_pixels(win) == (10, 20, 800, 600)
    assert [bridge.parent() for bridge in win.findChildren(FunTimeBridge)] == [win]
    assert win._gallery_view._fun_time is not None


def test_a_window_taken_into_a_session_draws_at_the_sessions_size(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()

    win.become_hosted(_fun_time_session())
    win.showNormal()

    qtbot.waitUntil(lambda: win.devicePixelRatio() == pytest.approx(ui_scale.HOSTED_SCALE))
    assert ui_scale.active_scale() == pytest.approx(ui_scale.HOSTED_SCALE)


def test_a_scale_set_by_hand_is_kept_when_the_window_is_taken_over(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("QT_SCALE_FACTOR", "1.25")
    win = _window(qtbot, tmp_path)

    win.become_hosted(_fun_time_session())

    assert ui_scale.active_scale() == 1.25


def test_the_standalone_geometry_is_kept_through_a_session_that_took_the_window(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))
    win.show()
    win.setGeometry(100, 120, 900, 700)
    standalone = base64.b64encode(bytes(win.saveGeometry())).decode("ascii")

    win.become_hosted(_fun_time_session())
    win.close()

    assert AppState(path).get("window_geometry") == standalone


def test_the_standalone_switches_are_kept_through_a_session_that_took_the_window(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))
    view = win._gallery_view
    view.set_radio_enabled(True)
    view.osr2.control.set_state(OSR2_DRIVING)
    view.set_mic_enabled(True)
    view.osr2.control.set_max_intensity(35)

    win.become_hosted(_fun_time_session())
    win.close()

    saved = AppState(path)
    assert [saved.get(key) for key in (
        "audio_enabled", "osr2_enabled", "mic_enabled", "max_intensity")] == [
        True, OSR2_DRIVING, True, 35]


@pytest.fixture
def taskbar_buttons(qapp):
    worn: list[str] = []
    taskbar = TaskbarIdentity(qapp, "Origenerator", None,
                              dress=lambda hwnd, app_id, app: worn.append(app_id),
                              described=lambda app_id: None)
    return taskbar, worn


def test_a_window_taken_into_a_session_shows_under_the_sessions_taskbar_button(
        qtbot, tmp_path, taskbar_buttons):
    taskbar, worn = taskbar_buttons
    win = _window(qtbot, tmp_path, launch=Launch(taskbar=taskbar))
    win.show()

    win.become_hosted(replace(_fun_time_session(), taskbar_identity="FunTime.App"))

    assert worn[-1] == "FunTime.App"


def test_a_window_handed_back_from_a_session_shows_under_its_own_taskbar_button(
        qtbot, tmp_path, taskbar_buttons):
    taskbar, worn = taskbar_buttons
    win = _window(qtbot, tmp_path, launch=Launch(taskbar=taskbar))
    win.show()
    win.become_hosted(replace(_fun_time_session(), taskbar_identity="FunTime.App"))

    win.become_standalone()

    assert worn[-1] == "Origenerator"


def test_a_window_a_session_launched_leaves_the_standalone_slideshows_as_it_found_them(
        qtbot, tmp_path):
    path = tmp_path / "ui.json"
    kept = {"tabs": {"landscape": {"corner": "upper_right", "minimized": True}}}
    state = AppState(path)
    state.set("slideshows", kept)
    state.save()

    win = _window(qtbot, tmp_path, AppState(path), fun_time=_fun_time_session())
    assert win._gallery_view.slideshows.hud_place("landscape") == HudPlace()
    win.close()

    assert AppState(path).get("slideshows") == kept


@pytest.mark.parametrize("hosted", [True, False], ids=["in a session", "on its own"])
def test_a_window_keeps_what_each_sessions_region_was_left_on_from_one_launch_to_the_next(
        qtbot, tmp_path, hosted):
    path = tmp_path / "ui.json"
    kept = json.loads(json.dumps({"portrait": {
        "state": SlideshowState(current="g5", locked=True, location="__all__::portrait").saved(),
        "filters": SlideshowFilters(favorites=True).saved()}}))
    state = AppState(path)
    state.set("session_slideshows", kept)
    state.save()

    win = _window(qtbot, tmp_path, AppState(path),
                  fun_time=_fun_time_session() if hosted else None)
    assert json.loads(json.dumps(win._gallery_view.slideshows.remembered_regions())) == kept
    win.close()

    assert AppState(path).get("session_slideshows") == kept


def test_a_window_a_session_launched_leaves_the_saved_borders_as_it_found_them(
        qtbot, tmp_path):
    path = tmp_path / "ui.json"
    kept = {"panes": [600, 400]}
    state = AppState(path)
    state.set("pane_sizes", kept)
    state.save()

    win = _window(qtbot, tmp_path, AppState(path), fun_time=_fun_time_session())
    win.close()

    assert AppState(path).get("pane_sizes") == kept


def test_a_window_a_session_takes_keeps_the_borders_it_was_dragged_to(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    win = _window(qtbot, tmp_path, AppState(path))
    win.setGeometry(QApplication.primaryScreen().availableGeometry())
    with qtbot.waitExposed(win):
        win.show()
    dragged = _drag_the_first_open_handle(win._gallery_view.findChild(PaneSplitter, "panes"))
    win.become_hosted(_fun_time_session())

    win.close()

    assert AppState(path).get("pane_sizes")["panes"] == dragged


def test_a_window_handed_back_from_a_session_puts_its_dragged_borders_back(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.setGeometry(QApplication.primaryScreen().availableGeometry())
    with qtbot.waitExposed(win):
        win.show()
    panes = win._gallery_view.findChild(PaneSplitter, "panes")
    dragged = _drag_the_first_open_handle(panes, by=100)
    win.become_hosted(_fun_time_session())

    win.become_standalone()
    QApplication.sendPostedEvents()

    sizes = panes.sizes()
    assert sizes[0] / sum(sizes) == pytest.approx(dragged[0] / sum(dragged), abs=0.01)


def test_a_window_a_session_launched_leaves_the_saved_motion_as_it_found_it(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    kept = {"speed": 70, "amplitude": 60, "center": 40, "shape": "triangle",
            "human_inspired": True}
    state = AppState(path)
    state.set("motion", kept)
    state.save()

    win = _window(qtbot, tmp_path, AppState(path), fun_time=_fun_time_session())
    win.close()

    assert AppState(path).get("motion") == kept


def test_a_window_fun_time_launched_draws_together_where_it_was_left_on_together(
        qtbot, tmp_path):
    path = tmp_path / "ui.json"
    state = AppState(path)
    state.set("toc_shapes", [BOTH])
    state.save()

    win = _window(qtbot, tmp_path, AppState(path), fun_time=_fun_time_session())
    assert win._gallery_view._tree.geometries == TOGETHER
    win.close()

    assert AppState(path).get("toc_shapes") == [BOTH]


def test_a_window_a_session_launched_keeps_the_folders_left_open_on_together(qtbot, tmp_path):
    _seed_combine_db(tmp_path)
    path = tmp_path / "ui.json"
    folder = geometry_key("image/sdxl_t2i", BOTH)
    state = AppState(path)
    state.set("toc_shapes", [BOTH])
    state.set("open_folders", [folder])
    state.save()

    win = _window(qtbot, tmp_path, AppState(path), fun_time=_fun_time_session())
    win._gallery_view.refresh()
    win.close()

    assert folder in AppState(path).get("open_folders")


def test_a_window_handed_back_from_fun_time_fills_its_monitor_again(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.become_hosted(_fun_time_session())

    win.become_standalone()

    assert (_fills(win, LANDSCAPE_MONITOR),
            bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint),
            win._gallery_view._fun_time) == (True, True, None)


def test_a_window_handed_back_from_a_session_keeps_its_title_bar_buttons(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    buttons = win.windowFlags() & (Qt.WindowType.WindowCloseButtonHint
                                   | Qt.WindowType.WindowMinimizeButtonHint
                                   | Qt.WindowType.WindowMaximizeButtonHint)
    win.become_hosted(_fun_time_session())

    win.become_standalone()

    assert win.windowFlags() & buttons == buttons


def test_a_window_in_a_headset_keeps_its_title_bar_buttons(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_headset_session(tmp_path))

    assert win.windowFlags() & Qt.WindowType.WindowCloseButtonHint


def test_a_window_found_open_is_open_again_once_the_session_hands_it_back(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()
    win.become_hosted(_fun_time_session())

    win.become_standalone()

    assert win.isVisible()
    assert not win.isMinimized()


def test_a_window_found_minimized_is_minimized_again_once_the_session_hands_it_back(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.showMinimized()
    win.become_hosted(_fun_time_session())

    win.become_standalone()

    assert win.isMinimized()


def test_a_window_the_session_minimized_is_shown_before_it_is_put_back_where_it_was_found(
        qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    win.showMaximized()
    win.become_hosted(_fun_time_session())
    shown_when_put_back = []
    monkeypatch.setattr(win, "restoreGeometry", lambda geometry: shown_when_put_back.append(
        win.isVisible() and not win.isMinimized()))

    win.become_standalone()

    assert shown_when_put_back == [True]


def test_a_window_is_out_of_sight_while_it_is_put_back_where_it_was_found(
        qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    win.show()
    win.become_hosted(_fun_time_session())
    seen = []

    @contextmanager
    def watched(hwnd):
        seen.append(("out of sight", hwnd))
        yield
        seen.append(("in sight", hwnd))

    monkeypatch.setattr(core, "out_of_sight", watched)
    monkeypatch.setattr(win, "restoreGeometry", lambda geometry: seen.append(("put back", None)))

    win.become_standalone()

    hwnd = int(win.winId())
    assert seen == [("out of sight", hwnd), ("put back", None), ("in sight", hwnd)]


def test_a_session_releasing_the_window_it_took_hands_it_back(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.become_hosted(_fun_time_session())

    win.findChildren(FunTimeBridge)[0].released.emit()

    assert win._gallery_view._fun_time is None
    qtbot.waitUntil(lambda: win.findChildren(FunTimeBridge) == [])


def test_a_window_handed_back_listens_again_but_leaves_the_device_off(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    view = win._gallery_view
    view.set_mic_enabled(True)
    view.osr2.control.set_state(OSR2_DRIVING)
    win.become_hosted(_fun_time_session())

    win.become_standalone()

    assert (view.mic_enabled(), view.osr2.control.state()) == (True, OSR2_PARKED)


@pytest.mark.parametrize("left_on", [True, False])
def test_the_radio_is_as_it_was_left_once_fun_time_hands_the_window_back_and_at_the_next_launch(
        qtbot, tmp_path, left_on):
    win = _window(qtbot, tmp_path)
    view = win._gallery_view
    view.set_radio_enabled(left_on)
    win.become_hosted(_fun_time_session())
    in_fun_time = view.radio_enabled()

    win.become_standalone()
    handed_back = view.radio_enabled()
    win.close()

    assert (in_fun_time, handed_back) == (False, left_on)
    assert _window(qtbot, tmp_path)._gallery_view.radio_enabled() is left_on


def test_a_window_handed_back_says_so_for_the_next_session_to_take(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.become_hosted(_fun_time_session())

    with qtbot.waitSignal(win.handed_back, timeout=1000):
        win.become_standalone()


def test_a_window_handed_back_can_be_taken_by_the_next_session(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.become_hosted(_fun_time_session())
    win.become_standalone()

    win.become_hosted(_fun_time_session())
    win.become_standalone()

    assert _fills(win, LANDSCAPE_MONITOR)
    assert not win._gallery_view._arrangement.folded
    qtbot.waitUntil(lambda: win.findChildren(FunTimeBridge) == [])


def test_a_window_built_after_a_close_is_the_only_one_alive_as_after_a_real_restart(qtbot, tmp_path):
    first = _window(qtbot, tmp_path)
    first.close()

    _window(qtbot, tmp_path)

    assert not shiboken6.isValid(first)
def _fills(win, monitor) -> bool:
    return win.geometry() == monitor.adjusted(0, 0, 0, -TASKBAR)


def test_on_its_own_core_fills_the_landscape_monitor_above_the_taskbar_with_no_title_bar(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    assert (_fills(win, LANDSCAPE_MONITOR),
            bool(win.windowFlags() & Qt.WindowType.FramelessWindowHint)) == (True, True)


def test_core_on_its_own_stays_on_top_until_an_omnipause(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()
    on_top = bool(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)

    win._gallery_view.set_room_paused(True)

    assert (on_top, bool(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)) == (True, False)


def test_core_in_a_session_leaves_its_place_on_top_to_the_session_through_an_omnipause(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()
    win.become_hosted(_fun_time_session())

    win._gallery_view.set_room_paused(True)

    assert win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint


def test_a_switch_sends_core_to_the_portrait_monitor_and_keeps_it_showing(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()

    win._gallery_view._app_buttons.switch.click()

    assert (_fills(win, PORTRAIT_MONITOR), win.isVisible()) == (True, True)


def test_core_comes_back_on_the_monitor_it_was_switched_to(qtbot, tmp_path):
    path = tmp_path / "ui.json"
    first = _window(qtbot, tmp_path, AppState(path))
    first._gallery_view._app_buttons.switch.click()
    first.close()

    assert _fills(_window(qtbot, tmp_path, AppState(path)), PORTRAIT_MONITOR)


def test_core_handed_back_from_a_session_fills_its_monitor_again(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()
    win.become_hosted(_fun_time_session())

    win.become_standalone()

    assert (_fills(win, LANDSCAPE_MONITOR), win.isVisible(),
            bool(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)) == (True, True, True)


def test_core_in_a_session_stays_at_the_sessions_rect_through_a_switch(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_fun_time_session())

    win._sides.switch()

    assert _in_device_pixels(win) == (10, 20, 800, 600)


def _times_core_said_it_was_up(win) -> list:
    said = []
    win._sides.core_is_up.connect(lambda: said.append(True))
    return said


def test_core_shown_on_its_own_says_it_is_up_so_the_slideshow_can_come_up_beside_it(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    said = _times_core_said_it_was_up(win)

    win.show()

    assert said == [True]


def test_core_shown_in_a_session_does_not_say_it_is_up(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, fun_time=_fun_time_session())
    said = _times_core_said_it_was_up(win)

    win.show()

    assert said == []


def test_core_handed_back_from_a_session_says_it_is_up_again(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    win.show()
    win.become_hosted(_fun_time_session())
    said = _times_core_said_it_was_up(win)

    win.become_standalone()

    assert said


def test_on_two_monitors_core_wears_its_logo_and_name_at_its_top_left(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    title = win._title
    win.show()
    gallery_pane, generate_pane = win._gallery_view._scroll, win._gallery_view.generate_pane
    assert (title.isHidden(), title.name.text(), title.mapTo(win, QPoint(0, 0)).x() < 20,
            title.mapTo(win, QPoint(0, 0)).y() < 20) == (False, "Origenerator", True, True)
    assert title.mapTo(win, QPoint(title.width(), 0)).x() <= gallery_pane.mapTo(win, QPoint(0, 0)).x(), (
        "the name pushes down only what is in the left pane; the Gallery pane and the Generate "
        "pane keep their full height beside it")
    assert generate_pane.mapTo(win, QPoint(0, 0)).y() < title.mapTo(win, QPoint(0, title.height())).y()


def test_hovering_a_previews_name_says_which_preview_it_is(qtbot, tmp_path):
    win = _window(qtbot, tmp_path, launch=Launch(preview=Preview(feature="a made-up feature")))

    assert win._title.toolTip() == "Origenerator — preview of a made-up feature"


def test_core_taken_into_a_session_takes_its_name_off(qtbot, tmp_path):
    win = _window(qtbot, tmp_path)

    win.become_hosted(_fun_time_session())

    assert win._title.isHidden()




def _indexed_for_search(win) -> list[str]:
    return list(win._gallery_view.search.index._entries)


def _read_for_the_satellites(win) -> list[str]:
    return [row["prompt_id"] for row in win._gallery_view.library.reading.rows]


def _hosted_with_two_satellites(tmp_path):
    def channel(geometry):
        return FunestraChannel(*(tmp_path / f"{geometry}_{part}" for part in
                                 ("playlist.tsv", "cmd.txt", "status.txt", "hud.json")))
    return replace(_fun_time_session(), portrait_funestra=channel("portrait"),
                   landscape_funestra=channel("landscape"))


def _until(condition):
    wait_until(condition, pump=QApplication.processEvents)


def _hosted_serving_the_satellites_first(qtbot, tmp_path, *, session=None, **serving):
    _completed_image(Database(tmp_path / "t.db"))
    return _window(qtbot, tmp_path, fun_time=session or _hosted_with_two_satellites(tmp_path),
                   satellites_first=SatellitesServedFirst(**serving))


def test_a_window_serving_the_satellites_first_reads_what_they_play_before_the_rest_is_built(
        qtbot, tmp_path):
    win = _hosted_serving_the_satellites_first(qtbot, tmp_path)

    assert _read_for_the_satellites(win) == ["g-1"]
    assert not win.rest_built, (
        "building the window took the seconds the Satellites spent waiting for their lists")


def test_each_satellites_list_fills_before_the_rest_of_the_window_is_built(
        qtbot, tmp_path, monkeypatch):
    win = _hosted_serving_the_satellites_first(qtbot, tmp_path)
    still = tmp_path / "made-up.png"
    Image.new("RGB", (100, 200)).save(still)
    monkeypatch.setattr(win._gallery_view.slideshows, "items_of",
                        lambda rows: [(str(still), "image", "g-1", str(still))])
    assert not win.rest_built

    filled = []
    for geometry in ("portrait", "landscape"):
        win._gallery_view.fill_the_region(geometry)
        filled.append(win._gallery_view.region_slideshow(geometry) is not None)

    assert filled == [True, True], (
        "a list that cannot be made until the whole window is built leaves the Satellite dark "
        "and Fun Time waiting two minutes for it")
    _until(lambda: win.rest_built)


def test_a_window_serving_the_satellites_first_builds_the_rest_once_they_have_their_lists(
        qtbot, tmp_path, monkeypatch):
    seen_as_they_were_served = []
    win = _hosted_serving_the_satellites_first(
        qtbot, tmp_path, served=lambda: seen_as_they_were_served.append(win.rest_built))

    with monkeypatch.context() as while_both_play:
        while_both_play.setattr(win._gallery_view.slideshows, "region_slideshow",
                                lambda geometry: object())

        _until(lambda: win.rest_built and _indexed_for_search(win) == ["g-1"])

    assert seen_as_they_were_served == [False]


def test_a_window_serving_the_satellites_first_builds_the_rest_a_piece_a_turn(qtbot, tmp_path):
    turns = []
    win = _hosted_serving_the_satellites_first(qtbot, tmp_path, session=_fun_time_session(),
                                               later=turns.append)
    win._satellites_first.look()

    turns.pop(0)()

    assert not win.rest_built, (
        "the whole rest built in one turn held the window still for seconds as it opened")
    while turns:
        turns.pop(0)()
    assert (win.rest_built, _indexed_for_search(win)) == (True, ["g-1"])


def test_a_window_serving_the_satellites_first_builds_the_rest_when_the_wait_is_over(
        qtbot, tmp_path):
    at = [0.0]
    win = _hosted_serving_the_satellites_first(qtbot, tmp_path, now=lambda: at[0])

    at[0] = LONGEST_WAIT_S

    _until(lambda: win.rest_built and _indexed_for_search(win) == ["g-1"])


def test_what_waits_for_the_satellites_runs_after_the_rest_is_built_and_drawn(qtbot, tmp_path):
    win = _hosted_serving_the_satellites_first(qtbot, tmp_path, session=_fun_time_session())
    found = []

    win.once_the_satellites_are_served(lambda: found.append(_indexed_for_search(win)))

    _until(lambda: found == [["g-1"]])


def test_a_window_closed_before_the_satellites_were_served_is_built_whole_to_close(
        qtbot, tmp_path):
    win = _hosted_serving_the_satellites_first(qtbot, tmp_path)

    win.close()

    assert win.rest_built


def test_a_window_never_told_to_serve_the_satellites_first_runs_what_waits_at_once(
        qtbot, tmp_path):
    win = _window(qtbot, tmp_path)
    ran = []

    win.once_the_satellites_are_served(lambda: ran.append("ran"))

    assert ran == ["ran"]


def test_core_coming_to_the_front_tells_the_windows_that_come_with_it(qtbot, tmp_path,
                                                                       monkeypatch):
    win = _window(qtbot, tmp_path)
    told = []
    monkeypatch.setattr(win._together, "core_came_to_the_front", lambda: told.append(True))
    monkeypatch.setattr(win, "isActiveWindow", lambda: True)
    QApplication.sendEvent(win, QEvent(QEvent.Type.ActivationChange))
    assert told == [True]


def test_core_losing_the_front_tells_nothing(qtbot, tmp_path, monkeypatch):
    win = _window(qtbot, tmp_path)
    told = []
    monkeypatch.setattr(win._together, "core_came_to_the_front", lambda: told.append(True))
    monkeypatch.setattr(win, "isActiveWindow", lambda: False)
    QApplication.sendEvent(win, QEvent(QEvent.Type.ActivationChange))
    assert told == []
