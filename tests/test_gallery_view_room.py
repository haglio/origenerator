from __future__ import annotations

import pytest
from app_support.osr2_hold import PARK
from funestra.hud_osr2 import state_for
from funestra.main_hud import (
    OSR2_DRIVING,
    OSR2_PARKED,
    OSR2_RETRACTED,
)
from funestra.modes import Osr2State
from funestra.volume import VolumeHud
from PySide6.QtCore import (
    Qt,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QLineEdit,
    QWidget,
)

from origenerator import (
    script_on_the_funestra,
)
from origenerator.comfyui_client import ComfyUIClient
from origenerator.gui import (
    omnipause,
)
from origenerator.gui.gallery_view import GalleryView, Shared
from origenerator.gui.osr2_controls_state import osr2_controls_state
from origenerator.gui.seed_dropdown import SeedDropdown
from origenerator.voice.slideshow_commands import SlideshowCommand
from tests import gestures
from tests.comfyui_folders import SUITE_FOLDERS
from tests.gallery_view_support import (
    FakeActions,
    _a_slideshow_standing_on_its_own,
    _aim_slideshow,
    _click_the_running_tile,
    _comfyui_finishes,
    _double_click_slideshow,
    _FakeRadio,
    _image,
    _keys_are_the_gallerys,
    _on_screen,
    _open_leaf,
    _png_bytes,
    _press_ctrl_f,
    _press_escape,
    _reroll_client,
    _seeded_db,
    _select_first_leaf,
    _selected_folder,
    _shown_view_with_one_image,
    _SignalMotion,
    _tab_with_prompts,
    _viewport_of,
)
from tests.lit_switches import lit_in
from tests.own_funestra_support import VIEWPORT
from tests.real_db import database_of, keep_on_disk, keep_rows_on_disk, kept_file
from tests.slideshow_hud_support import (
    click,
    engine_of,
    funestra_of,
    press_key_on,
    tick_the_funestra,
)
from tests.test_fun_time_gallery import _session
from tests.test_script_on_the_funestra import SCRIPT, FakePlayer


class _FakeDriver:
    parked_by_the_pause = False

    def __init__(self):
        self.started = []
        self.stopped = 0
        self.active = False

    def start(self, player, actions):
        self.started.append((player, actions))
        self.active = True

    def stop(self):
        self.stopped += 1
        self.active = False

    def hand_over(self):
        self.stop()


class _SlideshowInFront:
    def osr2_drive_target(self):
        return None

    def osr2_readout(self, hand):
        return hand


def _in_front_of(view):
    front = _SlideshowInFront()
    view.osr2._slideshow_in_front = lambda: view._slideshow_in_front() or front
    return front


def _osr2_view(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), client=ComfyUIClient(folders=SUITE_FOLDERS), shared=Shared(osr2_motion=_SignalMotion()))
    qtbot.addWidget(view)
    driver = _FakeDriver()
    view.osr2.driver = driver
    view.osr2.control.script = driver
    return view, driver, _in_front_of(view)


def test_the_osr2_controls_control_group_is_the_apps_one_osr2_switch(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "player-A", "actions-A")

    view.osr2.control.set_state(OSR2_DRIVING)
    assert driver.started == [("player-A", "actions-A")]
    assert view.osr2.control.state() == OSR2_DRIVING

    view.osr2.control.set_state(OSR2_PARKED)
    assert driver.stopped == 1
    assert view.osr2.control.isChecked() is False


def test_parking_from_the_osr2_controls_stills_the_motion_at_home_and_keeps_the_device(qtbot):
    view, _driver, _panel = _osr2_view(qtbot)

    view.osr2.control.set_state(OSR2_PARKED)

    assert view.osr2.control.engaged() is True
    assert ("hold", OSR2_PARKED) in view.osr2.motion.calls
    assert view.osr2.control.state() == OSR2_PARKED


def test_a_hold_stands_the_funscript_down_and_puts_the_motion_on_the_device(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "player-A", "actions-A")
    view.osr2.control.set_state(OSR2_DRIVING)
    assert driver.started
    assert view.osr2.motion.active is False

    view.osr2.control.set_state(OSR2_PARKED)

    assert driver.stopped == 1, (
        "a script driving through a hold is the device ignoring the hold, which the OSR2 controls "
        "would then be lying about")
    assert view.osr2.motion.active is True
    assert ("hold", OSR2_PARKED) in view.osr2.motion.calls


def test_driving_after_a_hold_gives_the_script_the_device_back(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "player-A", "actions-A")
    view.osr2.control.set_state(OSR2_PARKED)

    view.osr2.control.set_state(OSR2_DRIVING)

    assert ("release",) in view.osr2.motion.calls
    assert driver.started[-1] == ("player-A", "actions-A")
    assert view.osr2.motion.active is False


def _logging(log, name, inner):
    def logged(*args):
        log.append(name)
        return inner(*args)
    return logged


def _handoff_log(view, driver):
    log = []
    for name, owner, method in (("script takes", driver, "start"),
                                ("script lets go", driver, "stop"),
                                ("motion takes", view.osr2.motion, "start"),
                                ("motion lets go", view.osr2.motion, "hand_over")):
        setattr(owner, method, _logging(log, name, getattr(owner, method)))
    return log


def test_the_motion_lets_go_before_the_script_takes_the_device(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "player-A", "actions-A")
    view.osr2.control.set_state(OSR2_PARKED)
    log = _handoff_log(view, driver)

    view.osr2.control.set_state(OSR2_DRIVING)

    assert log == ["motion lets go", "script takes"], (
        "each driver puts back what it found when it took the device, the OSR2's auto setting among it, so one that takes over before "
        "the other has let go finds it already taken, and later puts that back")


def test_the_script_lets_go_before_the_motion_takes_the_device(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "player-A", "actions-A")
    view.osr2.control.set_state(OSR2_DRIVING)
    log = _handoff_log(view, driver)

    view.osr2.control.set_state(OSR2_PARKED)

    assert log == ["script lets go", "motion takes"]


def test_every_osr2_controls_drawing_over_the_device_hears_that_it_was_re_aimed(qtbot):
    view, _driver, _tab = _osr2_view(qtbot)
    heard = []
    view.osr2.control.settled.connect(lambda: heard.append(True))

    view.osr2.control.set_state(OSR2_DRIVING)

    assert heard


def test_global_toggle_drives_the_front_video_and_untoggling_stops(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "player-A", "actions-A")

    view.osr2.control.setChecked(True)
    assert driver.started == [("player-A", "actions-A")]

    view.osr2.control.setChecked(False)
    assert driver.stopped == 1


def test_toggle_on_with_no_video_shown_moves_instead(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: None

    view.osr2.control.setChecked(True)
    assert driver.started == []
    assert view.osr2.motion.active

    view.osr2.control.setChecked(False)
    assert view.osr2.motion.held == OSR2_PARKED


def test_space_pauses_the_room_as_fun_time_does_and_leaves_the_osr2_switch_alone(qtbot):
    view, _driver, _tab = _osr2_view(qtbot)
    _on_screen(qtbot, view, 1400, 900)
    view.osr2.control.setChecked(True)

    gestures.press_key(view, Qt.Key.Key_Space)

    assert (omnipause.frozen(), view.osr2.control.isChecked()) == (True, True)
    gestures.press_key(view, Qt.Key.Key_Space)
    assert omnipause.frozen() is True, "as in Fun Time, only Esc plays the room again"


def test_space_after_a_click_in_the_generate_pane_pauses_rather_than_pressing_it_again(qtbot):
    view, _driver, _panel = _osr2_view(qtbot)
    section = next(iter(_tab_with_prompts(view)._param_form._sections.values()))
    _on_screen(qtbot, view, 1400, 900)
    gestures.click(section._header, section._header.rect().center())
    folded = section.is_collapsed()
    assert QApplication.focusWidget() is section._header

    gestures.press_key(view, Qt.Key.Key_Space)

    assert omnipause.frozen() is True
    assert section.is_collapsed() == folded


def test_browsing_to_a_new_video_retargets_the_running_driver(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "pA", "aA")
    view.osr2.control.setChecked(True)
    assert driver.started[-1] == ("pA", "aA")

    tab.osr2_drive_target = lambda: ("B.mp4", "pB", "aB")
    view.osr2.reconcile()
    assert driver.started[-1] == ("pB", "aB")


def test_cores_preview_leaves_the_osr2_to_the_robot_hand_whatever_video_it_shows(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), client=ComfyUIClient(folders=SUITE_FOLDERS), shared=Shared(osr2_motion=_SignalMotion()))
    qtbot.addWidget(view)
    driver = _FakeDriver()
    view.osr2.driver = driver

    view.osr2.control.setChecked(True)

    assert driver.started == []
    assert view.osr2.motion.active, (
        "only a slideshow's Funestra drives the OSR2 from a funscript, as in Fun Time, where "
        "Core drives nothing")


def test_the_control_state_round_trips_for_persistence(qtbot):
    view, _driver, _panel = _osr2_view(qtbot)
    assert view.osr2.state() == OSR2_PARKED

    for state in (OSR2_PARKED, OSR2_DRIVING):
        view.osr2.restore_state(state)
        assert view.osr2.state() == state, state


def test_a_session_saved_under_retracted_or_control_off_reopens_parked(qtbot):
    view, _driver, _panel = _osr2_view(qtbot)

    for saved in (OSR2_RETRACTED, "control_off"):
        view.osr2.restore_state(saved)
        assert view.osr2.state() == OSR2_PARKED, saved


def test_a_session_saved_by_the_on_off_switch_reopens_driving_or_parked(qtbot):
    view, _driver, _panel = _osr2_view(qtbot)

    reopened = {}
    for saved in (True, False):
        view.osr2.restore_state(saved)
        reopened[saved] = view.osr2.state()

    assert reopened == {True: OSR2_DRIVING, False: OSR2_PARKED}, (
        "\"osr2_enabled\" still reads the True or False the switch held before it had four"
        " states, True as driving")


def _radio_view(qtbot):
    radio = _FakeRadio()
    view = GalleryView(database_of([]), actions=FakeActions(), shared=Shared(radio=radio))
    qtbot.addWidget(view)
    return view, radio


def test_a_radio_switch_put_back_on_before_the_window_is_up_waits_for_it_to_show(qtbot):
    view, radio = _radio_view(qtbot)

    view.set_radio_enabled(True)
    assert radio.starts == 0, "the loading screen is still up while the window is built"

    view.show()
    assert radio.starts == 1


def test_the_radio_switch_tunes_the_radio_in_and_silences_it(qtbot):
    view, radio = _radio_view(qtbot)
    view.show()
    assert (radio.starts, radio.stops) == (0, 0)

    view._app_buttons.radio.setChecked(True)
    assert radio.starts == 1

    view._app_buttons.radio.setChecked(False)
    assert radio.stops == 1


def test_the_radio_switch_round_trips_for_persistence(qtbot):
    view, radio = _radio_view(qtbot)
    view.show()
    assert view.radio_enabled() is False

    view.set_radio_enabled(True)

    assert view.radio_enabled() is True
    assert view._app_buttons.radio.isChecked()
    assert radio.starts == 1


def test_the_rooms_pause_reaches_the_radio_and_the_motion(qtbot):
    radio, motion = _FakeRadio(), _SignalMotion()
    view = GalleryView(database_of([]), actions=FakeActions(), shared=Shared(radio=radio, osr2_motion=motion))
    qtbot.addWidget(view)

    view.set_room_paused(True)
    assert (radio.frozen, motion.frozen) == (True, True)

    view.set_room_paused(False)
    assert (radio.frozen, motion.frozen) == (False, False)


def test_the_rooms_pause_stops_the_slideshows_funestra_driving_the_osr2(qtbot, monkeypatch):
    asked = []
    monkeypatch.setattr(script_on_the_funestra, "ask_the_broker", asked.append)
    view = GalleryView(database_of([]), actions=FakeActions(), shared=Shared(osr2_motion=_SignalMotion()))
    qtbot.addWidget(view)
    player = FakePlayer(pos=100)
    _in_front_of(view).osr2_drive_target = lambda: ("A.mp4", player, SCRIPT)
    view.osr2.control.setChecked(True)

    view.set_room_paused(True)

    assert player.told[-1] == ("drives", False)
    assert asked[-1] == PARK


def test_a_double_click_plays_the_visible_folder_in_its_own_order(qtbot, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    rows = [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2),
            _image("i3", "a cat", 50, 3)]
    view = GalleryView(database_of(rows), actions=FakeActions())
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    view._on_thumbnail_clicked("i2")

    slideshow = _double_click_slideshow(view, qtbot)

    listed = view._gallery_pane.listed_prompt_ids()
    at = listed.index("i2")
    assert slideshow._set.playlist.current()[2] == "i2"
    assert slideshow._set.playlist.in_play_order() == [
        (kept_file(f"sdxl_t2i_{pid}.png"), "image", pid, None)
        for pid in listed[at:] + listed[:at]]
    slideshow.close()


def test_a_double_click_while_populate_runs_opens_on_the_shown_image_alone(
        qtbot, tmp_path):
    client = _reroll_client()
    db = _seeded_db(tmp_path)
    keep_on_disk(db)
    view = GalleryView(db, client=client)
    qtbot.addWidget(view)
    view.refresh()
    key = _select_first_leaf(view)
    view._buttons.populate.click()
    _click_the_running_tile(view)
    job = view._live_jobs[key]
    landed = job.prompt_id
    _comfyui_finishes(client, job)

    slideshow = _viewport_of(view).open_fullscreen()
    funestra_of(slideshow.shown)

    assert [slide.prompt_id for slide in slideshow._set.playlist.in_play_order()] == [landed]
    assert view.enhance.run_of(view.row_for(landed)) is None
    press_key_on(slideshow, Qt.Key.Key_Down)
    press_key_on(slideshow, Qt.Key.Key_Down)
    assert view.enhance.run_of(view.row_for(landed)) is not None
    slideshow.close()


def test_a_double_click_on_an_image_from_another_folder_opens_that_folder(
        qtbot, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    rows = [_image("a1", "a cat", 50, 1), _image("b1", "a dog", 50, 1),
            _image("b2", "a dog", 50, 2)]
    view = GalleryView(database_of(rows))
    qtbot.addWidget(view)
    view.refresh()
    view._tree.setCurrentItem(view.toc.leaf_by_id["b1"])
    folder_b = view.listed_prompt_ids()
    view._tree.setCurrentItem(view.toc.leaf_by_id["a1"])

    slideshow = view.slideshows.open_in_its_folder(("b1.png", "image"), "b1")

    assert [slide.prompt_id for slide in slideshow._set.playlist.in_play_order()] == folder_b
    assert slideshow._set.playlist.current().prompt_id == "b1"
    slideshow.close()


def test_stepping_a_double_clicked_slideshow_re_aims_the_osr2(qtbot):
    view, driver, _panel = _osr2_view(qtbot)
    view.osr2.control.setChecked(True)
    slideshow = _double_click_slideshow(view, qtbot, target=("A.mp4", "pA", "aA"))
    assert driver.started[-1] == ("pA", "aA")

    _aim_slideshow(view, slideshow, ("B.mp4", "pB", "aB"))
    assert driver.started[-1] == ("pB", "aB")
    slideshow.close()


def test_a_slideshow_opened_with_the_switch_off_drives_nothing(qtbot):
    view, driver, _panel = _osr2_view(qtbot)
    slideshow = _double_click_slideshow(view, qtbot, target=("A.mp4", "pA", "aA"))

    assert driver.started == []
    slideshow.close()



def test_the_video_in_front_is_the_front_tab_s_while_no_slideshow_is_up(qtbot):
    view, _driver, _front = _osr2_view(qtbot)
    tab = view.generate_pane.current_generate_tab()
    tab.video_on_screen = lambda: "alpha-1"

    assert view.video_in_front() == "alpha-1"


def test_a_slideshow_up_is_what_is_in_front_of_the_tab(qtbot):
    view, _driver, _front = _osr2_view(qtbot)
    tab = view.generate_pane.current_generate_tab()
    tab.video_on_screen = lambda: "alpha-1"
    slideshow = _double_click_slideshow(view, qtbot)
    slideshow.video_on_screen = lambda: "beta-1"

    assert view.video_in_front() == "beta-1"
    slideshow.close()
    assert view.video_in_front() == "alpha-1"



def _populating_view(qtbot, monkeypatch, rows):
    view = GalleryView(database_of(rows), actions=FakeActions(), client=ComfyUIClient(folders=SUITE_FOLDERS), shared=Shared(osr2_motion=_SignalMotion()))
    qtbot.addWidget(view)
    view.refresh()
    _open_leaf(view)
    key = _selected_folder(view)
    monkeypatch.setattr(view._populate, "is_active", lambda k: k == key)
    return view, key


def test_double_clicking_a_generating_preview_opens_it_fullscreen(qtbot, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    view, _key = _populating_view(qtbot, monkeypatch, [_image("i1", "a cat", 50, 1)])
    tab = view.generate_pane.current_generate_tab()
    tab._viewport.show_frame(_png_bytes())

    win = tab._viewport.open_fullscreen()

    assert win is not None
    assert view.slideshows.showing is win
    assert [slide.prompt_id for slide in win.whole_set()] == ["i1"], (
        "even in a folder Populate is filling, a double-click means this one, bigger, and no second "
        "slideshow: watching the frames come in is what fullscreen is for")
    win.close()


def test_a_funscript_coming_into_view_takes_the_device_off_the_motion(qtbot, monkeypatch):
    view, _key = _populating_view(qtbot, monkeypatch, [_image("i1", "a cat", 50, 1)])
    driver = _FakeDriver()
    view.osr2.driver = driver
    tab = _in_front_of(view)

    view.osr2.control.setChecked(True)
    assert view.osr2.motion.active
    assert driver.started == []

    tab.osr2_drive_target = lambda: ("A.mp4", "pA", "aA")
    view.osr2.reconcile()

    assert driver.started == [("pA", "aA")]
    assert not view.osr2.motion.active


def test_a_slideshow_standing_on_its_own_plays_the_radio_while_its_image_is_up(
        qtbot, monkeypatch):
    radio = _FakeRadio()
    _view, slideshow = _a_slideshow_standing_on_its_own(qtbot, monkeypatch, radio=radio)
    engine_of(slideshow).showing_image = True

    tick_the_funestra(slideshow)
    slideshow.tick()

    assert radio.held[-1].ticked == (True, 100, False)


def test_a_move_of_a_standing_slideshows_volume_turns_the_radio_on(qtbot, monkeypatch):
    radio = _FakeRadio()
    view, slideshow = _a_slideshow_standing_on_its_own(qtbot, monkeypatch, radio=radio)
    view.show()

    slideshow._actions.volume_moved(VolumeHud(volume=40, muted=False))

    assert view._app_buttons.radio.isChecked()
    assert radio.starts == 1


def test_the_next_standing_slideshow_opens_at_the_volume_the_last_was_left_at(
        qtbot, monkeypatch):
    view, slideshow = _a_slideshow_standing_on_its_own(qtbot, monkeypatch, radio=_FakeRadio())
    slideshow._actions.volume_moved(VolumeHud(volume=40, muted=False))
    slideshow.close()

    view.slideshows.start()

    funestra_of(view.slideshows.showing)
    engine = engine_of(view.slideshows.showing)
    assert (engine.volume, engine.muted) == (40, False)


def test_a_standing_slideshows_volume_comes_back_after_a_restart(qtbot, monkeypatch):
    first, slideshow = _a_slideshow_standing_on_its_own(qtbot, monkeypatch, radio=_FakeRadio())
    slideshow._actions.volume_moved(VolumeHud(volume=40, muted=True))
    saved = first.slideshows.remembered()

    second = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), actions=FakeActions(), client=ComfyUIClient(folders=SUITE_FOLDERS), shared=Shared(radio=_FakeRadio()))
    qtbot.addWidget(second)
    second.slideshows.remember(saved)
    second.refresh()
    _open_leaf(second)
    second.slideshows.start()

    funestra_of(second.slideshows.showing)
    engine = engine_of(second.slideshows.showing)
    assert (engine.volume, engine.muted) == (40, True)


_CLEAR_OF_THE_HUD = (VIEWPORT[0] * 3 // 4, VIEWPORT[1] * 3 // 4)


def _click_the_slide(slideshow):
    click(slideshow, _CLEAR_OF_THE_HUD)


def test_a_click_on_a_slideshow_pauses_the_device_the_sound_and_the_slides_with_it(
        qtbot, monkeypatch):
    radio, motion = _FakeRadio(), _SignalMotion()
    _view, slideshow = _a_slideshow_standing_on_its_own(qtbot, monkeypatch, radio=radio,
                                                        osr2_motion=motion)

    _click_the_slide(slideshow)
    assert (slideshow.shown._paused, motion.frozen, radio.frozen, omnipause.frozen()) == (
        True, True, True, True)

    _click_the_slide(slideshow)
    assert (slideshow.shown._paused, motion.frozen, radio.frozen, omnipause.frozen()) == (
        False, False, False, False)
    slideshow.close()


def test_stop_slideshow_on_a_paused_slideshow_leaves_the_room_paused(qtbot, monkeypatch):
    radio, motion = _FakeRadio(), _SignalMotion()
    view, slideshow = _a_slideshow_standing_on_its_own(qtbot, monkeypatch, radio=radio,
                                                        osr2_motion=motion)
    _click_the_slide(slideshow)

    view.slideshows.run_slideshow_command(SlideshowCommand.STOP, None)

    assert (motion.frozen, radio.frozen, omnipause.frozen()) == (True, True, True)
    slideshow.close()


def test_closing_a_slideshow_leaves_the_motion_running(qtbot, monkeypatch):
    keep_rows_on_disk(monkeypatch)
    view, _key = _populating_view(qtbot, monkeypatch, [_image("i1", "a cat", 50, 1)])
    view.slideshows.start()
    view.osr2.control.setChecked(True)
    view.slideshows.showing.close()
    assert view.osr2.motion.active


def test_esc_holds_a_running_motion_still(qtbot, monkeypatch):
    view, _key = _populating_view(qtbot, monkeypatch, [_image("i1", "a cat", 50, 1)])
    # Qt's active window outlives the test that opened it.
    monkeypatch.setattr(view.keys, "other_window_owns_keys", lambda: False)
    view.osr2.control.setChecked(True)
    assert view.osr2.motion.active
    assert view.keys.handle_escape(Qt.KeyboardModifier.NoModifier) is True
    assert view.osr2.motion.frozen


def test_the_motion_keys_work_in_core_too(qtbot, monkeypatch):
    view, _key = _populating_view(qtbot, monkeypatch, [_image("i1", "a cat", 50, 1)])
    _on_screen(qtbot, view, 1400, 900)
    monkeypatch.setattr(view.osr2, "robot_hand_drives", lambda: True)

    gestures.press_key(view, Qt.Key.Key_L)

    assert ("speed", 5) in view.osr2.motion.calls


def test_the_number_pads_7_and_9_change_the_travel_as_the_row_above_the_letters_does(
        qtbot, monkeypatch):
    view, _key = _populating_view(qtbot, monkeypatch, [_image("i1", "a cat", 50, 1)])
    _on_screen(qtbot, view, 1400, 900)

    gestures.press_key(view, Qt.Key.Key_9, Qt.KeyboardModifier.KeypadModifier)

    assert ("amplitude", 10) in view.osr2.motion.calls


def test_watching_a_video_fullscreen_drives_nothing_with_the_toggle_off(qtbot):
    view, driver, _panel = _osr2_view(qtbot)
    assert not view.osr2.control.isChecked()

    slideshow = _double_click_slideshow(view, qtbot, target=("F.mp4", "pF", "aF"))

    assert driver.started == []
    slideshow.close()


def test_turning_the_toggle_on_over_an_open_slideshow_drives_its_video(qtbot):
    view, driver, _panel = _osr2_view(qtbot)
    slideshow = _double_click_slideshow(view, qtbot, target=("F.mp4", "pF", "aF"))

    view.osr2.control.setChecked(True)

    assert driver.started[-1] == ("pF", "aF")
    slideshow.close()


def test_untoggling_while_a_slideshows_video_drives_stops_the_device(qtbot):
    view, driver, _panel = _osr2_view(qtbot)
    view.osr2.control.setChecked(True)
    slideshow = _double_click_slideshow(view, qtbot, target=("F.mp4", "pF", "aF"))
    assert driver.started

    view.osr2.control.setChecked(False)

    assert driver.stopped >= 1
    slideshow.close()


def test_closing_the_slideshow_stops_driving_with_no_tab_video_behind_it(qtbot):
    view, driver, _panel = _osr2_view(qtbot)
    view.osr2.control.setChecked(True)
    slideshow = _double_click_slideshow(view, qtbot, target=("F.mp4", "pF", "aF"))
    assert driver.started

    slideshow.close()

    assert driver.stopped >= 1


def test_a_slideshows_scripted_video_takes_the_osr2_and_closing_it_hands_it_back(qtbot):
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), client=ComfyUIClient(folders=SUITE_FOLDERS), shared=Shared(osr2_motion=_SignalMotion()))
    qtbot.addWidget(view)
    driver = _FakeDriver()
    view.osr2.driver = driver
    view.osr2.control.setChecked(True)

    slideshow = _double_click_slideshow(view, qtbot, target=("F.mp4", "pF", "aF"))
    assert driver.started[-1] == ("pF", "aF")
    assert not view.osr2.motion.active

    slideshow.close()
    assert driver.stopped >= 1
    assert view.osr2.motion.active


def test_the_slideshows_funestra_taking_the_script_turn_hands_it_the_osr2(qtbot):
    view, driver, _front = _osr2_view(qtbot)
    view.osr2.control.setChecked(True)
    slideshow = _double_click_slideshow(view, qtbot)
    assert driver.started == []

    slideshow.osr2_drive_target = lambda: ("F.mp4", "pF", "aF")
    slideshow.script_turn_changed.emit()

    assert driver.started[-1] == ("pF", "aF")
    slideshow.close()


def _driving_the_device(qtbot):
    view, _driver, tab = _osr2_view(qtbot)
    _keys_are_the_gallerys(view)
    tab.osr2_drive_target = lambda: ("A.mp4", "pA", "aA")
    view.osr2.control.setChecked(True)
    return view


def test_esc_pauses_the_room_with_the_focus_inside_a_tab(qtbot):
    view = _driving_the_device(qtbot)
    view.keys.gallery_owns_keys = lambda **_kw: False

    assert _press_escape(view) is True, (
        "the driven video usually lives in the focused Generate tab, where the gallery does not own "
        "Delete and Undo")
    assert omnipause.frozen()
    assert view.osr2.control.isChecked()


def test_a_click_on_a_tabs_viewport_pauses_the_room_and_a_second_plays_it_again(qtbot, tmp_path):
    view, _db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    viewport = _tab_with_prompts(view)._viewport

    QTest.mousePress(viewport, Qt.MouseButton.LeftButton)
    paused_by_the_first = omnipause.frozen()
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton)

    assert (paused_by_the_first, omnipause.frozen()) == (True, False)


def _a_seed_box() -> SeedDropdown:
    return SeedDropdown(list, lambda _prompt_id: None)


def _typing_in_a_text_field(qtbot, monkeypatch, make_field):
    field = make_field()
    qtbot.addWidget(field)
    # Offscreen, Qt's focusWidget answers None however the focus was set.
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: field))


def test_esc_leaves_an_open_find_its_own_key(qtbot, tmp_path, monkeypatch):
    view, _db, _file = _shown_view_with_one_image(qtbot, tmp_path)
    positive, _negative = _tab_with_prompts(view).prompt_fields()
    positive.setPlainText("a cat")
    _press_ctrl_f(view, monkeypatch)
    assert view._find_bar.isVisible()

    assert view.keys.handle_escape(Qt.KeyboardModifier.NoModifier) is False
    assert not omnipause.frozen()


@pytest.mark.parametrize("make_field", [QLineEdit, _a_seed_box], ids=["a line", "the Seed box"])
@pytest.mark.parametrize("paused", [False, True], ids=["a playing room", "a paused room"])
def test_esc_in_a_text_field_is_the_fields_own_even_with_the_osr2_moving(
        qtbot, monkeypatch, paused, make_field):
    view = _driving_the_device(qtbot)
    view.set_room_paused(paused)
    _typing_in_a_text_field(qtbot, monkeypatch, make_field)

    assert _press_escape(view) is False
    assert omnipause.frozen() is paused


def test_the_osr2_controls_tooltip_says_nothing_of_esc(qtbot):
    view, _driver, _panel = _osr2_view(qtbot)
    assert "Esc" not in view._osr2_controls.toolTip()


def test_esc_defers_to_a_fullscreen_window(qtbot, monkeypatch):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "pA", "aA")
    view.osr2.control.setChecked(True)
    fullscreen = QWidget()
    qtbot.addWidget(fullscreen)
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: fullscreen))

    handled = _press_escape(view)

    assert handled is False
    assert driver.stopped == 0


def test_another_active_window_owns_the_keys(qtbot, monkeypatch):
    view, _driver, _panel = _osr2_view(qtbot)
    # Qt's active window outlives the test that opened it.
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: None))
    assert view.keys.other_window_owns_keys() is False

    other = QWidget()
    qtbot.addWidget(other)
    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: other))
    assert view.keys.other_window_owns_keys() is True

    monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: None))
    monkeypatch.setattr(QApplication, "activePopupWidget", staticmethod(lambda: other))
    assert view.keys.other_window_owns_keys() is True

    monkeypatch.setattr(QApplication, "activePopupWidget", staticmethod(lambda: None))
    monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: other))
    assert view.keys.other_window_owns_keys() is True


def _a_gallery_with_its_slideshow_in_front(qtbot, tmp_path, monkeypatch):
    db = _seeded_db(tmp_path)
    keep_on_disk(db)
    radio = _FakeRadio()
    view = GalleryView(db, client=_reroll_client(), shared=Shared(radio=radio))
    qtbot.addWidget(view)
    view.refresh()
    _select_first_leaf(view)
    view.show()
    view._app_buttons.radio.setChecked(True)
    view.slideshows.start()
    slideshow = view.slideshows.showing
    return view, radio, slideshow


def test_esc_at_a_standalone_slideshow_pauses_the_whole_room_and_leaves_it_up(
        qtbot, tmp_path, monkeypatch):
    view, radio, slideshow = _a_gallery_with_its_slideshow_in_front(qtbot, tmp_path, monkeypatch)

    press_key_on(slideshow, Qt.Key.Key_Escape)

    assert omnipause.frozen()
    assert radio.frozen
    assert view.slideshows.showing is slideshow
    assert slideshow.is_showing()
    assert view._app_buttons.radio.isChecked()


def test_esc_at_a_standalone_slideshow_has_cores_osr2_line_say_parked_until_a_second_plays(
        qtbot, tmp_path, monkeypatch):
    view, _radio, slideshow = _a_gallery_with_its_slideshow_in_front(qtbot, tmp_path, monkeypatch)
    view.osr2.control.setChecked(True)

    press_key_on(slideshow, Qt.Key.Key_Escape)
    assert _cores_osr2_line(view) == OSR2_PARKED

    press_key_on(slideshow, Qt.Key.Key_Escape)
    assert _cores_osr2_line(view) == Osr2State.ROBOT_HAND


def _cores_osr2_line(view):
    situation = view._osr2_controls.situation()
    device = osr2_controls_state(view.osr2.motion, situation)
    return state_for(device.osr2, situation.control, paused=device.paused)


def _press_escape_at_the_gallery(view):
    if not view.isActiveWindow():
        view.show()
        view.activateWindow()
        QTest.qWaitForWindowActive(view)
    gestures.press_key(view, Qt.Key.Key_Escape)


def test_esc_in_the_gallery_pauses_the_whole_room_and_a_second_plays_it_again(
        qtbot, tmp_path, monkeypatch):
    view, radio, key = _startable_view(qtbot, tmp_path, monkeypatch)
    del view.keys.other_window_owns_keys
    view._toggle_populate(True)
    view._app_buttons.radio.setChecked(True)

    _press_escape_at_the_gallery(view)
    assert omnipause.frozen()
    assert radio.frozen
    assert view._populate.is_active(key)
    assert view._app_buttons.radio.isChecked()

    _press_escape_at_the_gallery(view)
    assert not omnipause.frozen()
    assert not radio.frozen


def test_esc_in_the_gallery_lights_the_sound_switch_yellow_and_a_second_blue_again(
        qtbot, tmp_path, monkeypatch):
    view, _bed, _key = _startable_view(qtbot, tmp_path, monkeypatch)
    del view.keys.other_window_owns_keys
    view._app_buttons.radio.setChecked(True)

    _press_escape_at_the_gallery(view)
    assert lit_in(view._app_buttons.radio) == "yellow"

    _press_escape_at_the_gallery(view)
    assert lit_in(view._app_buttons.radio) == "blue"


def _startable_view(qtbot, tmp_path, monkeypatch):
    db = _seeded_db(tmp_path)
    keep_on_disk(db)
    radio = _FakeRadio()
    view = GalleryView(db, client=_reroll_client(), shared=Shared(radio=radio))
    qtbot.addWidget(view)
    _keys_are_the_gallerys(view)
    view.refresh()
    return view, radio, _select_first_leaf(view)


def test_esc_on_a_freshly_opened_app_pauses_the_room_rather_than_starting_anything(
        qtbot, tmp_path, monkeypatch):
    view, radio, key = _startable_view(qtbot, tmp_path, monkeypatch)
    del view.keys.other_window_owns_keys

    _press_escape_at_the_gallery(view)

    assert omnipause.frozen()
    assert view.slideshows.showing is None
    assert radio.starts == 0
    assert not view._populate.is_active(key)
    assert not view.osr2.control.isChecked()


def test_shift_esc_in_core_pauses_the_room_and_turns_the_osr2_off_as_fun_time_does(
        qtbot, tmp_path, monkeypatch):
    view, _radio, _key = _startable_view(qtbot, tmp_path, monkeypatch)
    _viewport_of(view).show_frame(_png_bytes())
    view.show()
    view.activateWindow()
    QTest.qWaitForWindowActive(view)

    view.osr2.control.setChecked(True)

    gestures.press_key(view, Qt.Key.Key_Escape, Qt.KeyboardModifier.ShiftModifier)

    assert (view.slideshows.showing, omnipause.frozen(), view.osr2.control.isChecked()) == (
        None, True, False)


def test_esc_leaves_the_mic_listening(qtbot, tmp_path, monkeypatch):
    view, _bed, _key = _startable_view(qtbot, tmp_path, monkeypatch)
    del view.keys.other_window_owns_keys
    view._app_buttons.mic.setChecked(True)

    _press_escape_at_the_gallery(view)

    assert omnipause.frozen()
    assert view._app_buttons.mic.isChecked(), (
        "speaking is how anything gets going again without reaching for the keyboard")
    assert view._voice.listener.commands_on


def test_a_reconcile_with_nothing_changed_leaves_the_driver_running(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "player-A", "actions-A")
    view.osr2.control.set_state(OSR2_DRIVING)

    view.osr2.reconcile()

    assert driver.started == [("player-A", "actions-A")]


def test_the_same_video_on_a_new_player_re_aims_the_driver(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "player-A", "actions-A")
    view.osr2.control.set_state(OSR2_DRIVING)

    tab.osr2_drive_target = lambda: ("A.mp4", "player-B", "actions-A")
    view.osr2.reconcile()

    assert driver.started[-1] == ("player-B", "actions-A")


def test_a_listener_reconciling_on_the_settled_signal_does_not_land_back_in_the_reconcile(qtbot):
    view, driver, tab = _osr2_view(qtbot)
    tab.osr2_drive_target = lambda: ("A.mp4", "player-A", "actions-A")
    heard = []
    view.osr2.control.settled.connect(lambda: heard.append(view.osr2.reconcile()))

    view.osr2.control.set_state(OSR2_DRIVING)

    assert heard
    assert driver.started == [("player-A", "actions-A")]


def test_quitting_lets_go_of_the_script_the_motion_and_the_radio(qtbot):
    radio = _FakeRadio()
    view = GalleryView(database_of([_image("i1", "a cat", 50, 1)]), shared=Shared(osr2_motion=_SignalMotion(), radio=radio))
    qtbot.addWidget(view)
    view.osr2.driver.start(FakePlayer(), SCRIPT)
    view.osr2.motion.active = True

    QApplication.instance().aboutToQuit.emit()

    assert not view.osr2.driver.active
    assert not view.osr2.motion.active
    assert radio.stops == 1


def test_a_hosted_gallery_says_its_mic_is_off_since_the_session_owns_the_room_s_microphone(qtbot):
    view = GalleryView(database_of([]), fun_time=_session())
    qtbot.addWidget(view)

    assert view.mic_enabled() is False, (
        "two listeners on one microphone are two transcriptions of every utterance")


def test_enter_in_core_accepts_what_the_mic_was_not_sure_of_as_fun_time_does(
        qtbot, tmp_path, monkeypatch):
    view, _radio, _key = _startable_view(qtbot, tmp_path, monkeypatch)
    accepted = []
    monkeypatch.setattr(view._voice, "accept", lambda: accepted.append(True) or True)
    view.show()
    view.activateWindow()
    QTest.qWaitForWindowActive(view)

    gestures.press_key(view, Qt.Key.Key_Return)

    assert accepted == [True]
