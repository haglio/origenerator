from __future__ import annotations

import json
import logging
import os
import re
import time
from unittest.mock import MagicMock

import pytest
from app_support.file_channel import append_command, publish_whole, read_key_values, write_flag
from app_support.threading_utils import wait_until
from funestra.file_channel import consume_command_file
from funestra.funestra_verbs import play_file
from funestra.hud_place import HudPlace
from funestra.hud_placement import HudCorner
from funestra.playlist import PlaylistItem, read_playlist
from funestra.radio import radio_file_for, read_radio
from funestra.satellite_hud import parse_hud
from PIL import Image
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox
from shared_ui.message_shape import (
    HEARD_MARK,
    INFO,
    mark_of_a_message_said_now,
    shows_beside_his_words,
)

from origenerator import fun_time_mode as contract
from origenerator.fun_time_bridge import (
    ORIGENERATOR_MODE,
    FunTimeBridge,
    ask_for_origenerator_mode,
    tell_of_a_lock,
)
from origenerator.fun_time_mode import FunestraChannel, FunTimeSession, Rect
from origenerator.gallery.collection import FAVORITES_KEY
from origenerator.gallery.geometries import LANDSCAPE, PORTRAIT
from origenerator.gui import omnipause, slideshow_director
from origenerator.gui.gallery_view import GalleryView
from origenerator.gui.hud_queue import CANCEL, OPEN
from origenerator.gui.slideshow_clip_seconds import DEFAULT_S
from origenerator.osr2_controls_commands import spelled_for
from origenerator.slideshow_buttons import answer
from tests.gallery_view_support import (
    FakeActions,
    _answer_confirmation,
    _click_the_running_tile,
    _comfyui_finishes,
    _image,
    _png_bytes,
    _reroll_client,
    _row,
    _running_reroll,
    _seeded_db,
    _viewport_of,
)
from tests.qt_exec import faking_exec
from tests.real_db import database_of, keep_on_disk
from tests.test_funestra_slideshow import _says
from tests.test_slideshow_hud import _inflight


def _session(tmp_path):
    return FunTimeSession(
        main_rect=Rect(0, 206, 853, 1234),
        command_file=tmp_path / "origenerator_cmd.txt",
        paused_file=tmp_path / "origenerator_paused.txt",
        status_file=tmp_path / "origenerator_status.txt",
        dashboard_cmd_file=tmp_path / "dashboard_cmd.txt",
    )


def _as_items(rows):
    return [row if isinstance(row, tuple)
            else (f"{row['prompt_id']}.png", "image", row["prompt_id"], None)
            for row in rows]


def _view_with_bridge(qtbot, tmp_path, rows=()):
    view = GalleryView(database_of(list(rows)), fun_time=_funestras_session(tmp_path))
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view)
    return view, bridge


def _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path, count=3):
    items = []
    for n in range(count):
        still = tmp_path / f"tall{n}.png"
        Image.new("RGB", (100, 200)).save(still)
        items.append((str(still), "image", f"id{n}", str(still)))
    monkeypatch.setattr(view, "rows_to_play",
                        lambda: [_row_of(item) for item in items])
    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: list(items))
    monkeypatch.setattr(view, "slideshow_subject", lambda: "a folder")
    view.slideshows.start()
    view.fill_the_region("portrait")
    return view.region_slideshow("portrait")


def test_side_verbs_drive_the_slideshow_holding_that_region(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    _told(tmp_path, "portrait")

    append_command(tmp_path / "origenerator_cmd.txt", "PORTRAIT_NEXT")
    bridge._tick()

    assert _told(tmp_path, "portrait") == ["LOCK_OFF", "NEXT"]


def test_a_verb_for_an_empty_region_is_dropped(qtbot, tmp_path):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    append_command(tmp_path / "origenerator_cmd.txt", "LANDSCAPE_TRASH")

    bridge._tick()

    assert not (tmp_path / "origenerator_cmd.txt").exists()
    assert view.region_slideshow("landscape") is None


def test_lock_verb_locks_the_slide(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)

    append_command(tmp_path / "origenerator_cmd.txt", "PORTRAIT_LOCK")
    bridge._tick()

    assert _lock_told(tmp_path) == "LOCK_ON"


def _lock_told(tmp_path) -> str | None:
    locks = [verb.split()[0] for verb in _told(tmp_path, "portrait") if verb.startswith("LOCK_")]
    return locks[-1] if locks else None


def _the_funestra_says_it_locked(slideshow) -> None:
    _says(slideshow, video=str(slideshow._set.playlist.current().path), locked=True)
    slideshow.tick()


def test_the_spoken_lock_and_unlock_each_leave_the_slide_the_way_they_name(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    _told(tmp_path, "portrait")
    asked = []

    for line in ("portrait_lock_on", "portrait_lock_on", "portrait_lock_off",
                 "portrait_lock_off"):
        _press(bridge, tmp_path, line)
        asked.append(_lock_told(tmp_path))

    assert asked == ["LOCK_ON", "LOCK_ON", "LOCK_OFF", "LOCK_OFF"]


def test_reset_verb_puts_the_side_back_how_it_started(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    slideshow._set.playlist.jump_to(2)
    slideshow.slideshow_toggle_lock()
    _the_funestra_says_it_locked(slideshow)
    _told(tmp_path, "portrait")

    append_command(tmp_path / "origenerator_cmd.txt", "PORTRAIT_RESET")
    bridge._tick()

    assert _lock_told(tmp_path) == "LOCK_OFF"
    assert slideshow._set.playlist.index == 0


def test_the_order_verbs_play_the_side_newest_first_or_shuffled(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    still = str(tmp_path / "tall.png")
    library = {key: [(still, "image", f"{key}-{n}", still) for n in range(3)]
               for key in ("__recents__::portrait", "__all__::portrait")}
    monkeypatch.setattr(view.slideshows, "rows_at",
                        lambda key: [_row_of(item) for item in library.get(key, [])])
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)
    orders = []

    for verb in ("PORTRAIT_LATEST", "PORTRAIT_SHUFFLE"):
        append_command(tmp_path / "origenerator_cmd.txt", f"{verb}")
        bridge._tick()
        orders.append((slideshow.hud_order_label, slideshow._set.playlist.current()[2].split("-")[0]))

    assert orders == [("Latest", "__recents__::portrait"),
                      ("Shuffle", "__all__::portrait")]


def test_a_spoken_phrase_from_the_session_runs_here(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    spoken = []
    monkeypatch.setattr(view, "run_spoken_command",
                        lambda text, said_at: spoken.append((text, said_at)))

    append_command(tmp_path / "origenerator_cmd.txt", "LANDSCAPE_SAY:favorites\nPORTRAIT_SAY:fix teeth")
    bridge._tick()

    assert spoken == [("landscape favorites", None), ("portrait fix teeth", None)], (
        "the session owns the room's microphone and sends the words themselves: only this app's "
        "own vocabulary knows its collections and its parts")


def test_a_spoken_phrase_said_to_no_side_runs_here_as_it_was_said(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    spoken = []
    monkeypatch.setattr(view, "run_spoken_command",
                        lambda text, said_at: spoken.append((text, said_at)))

    append_command(tmp_path / "origenerator_cmd.txt", "SAY:populate on")
    bridge._tick()

    assert spoken == [("populate on", None)]


def _five_seconds_ago() -> tuple[float, float]:
    return time.time() - 5.0, time.monotonic() - 5.0


def test_a_spoken_phrase_goes_with_when_the_session_heard_it_said(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    commanded = []
    monkeypatch.setattr(view._voice, "on_command",
                        lambda matched, said_at=None: commanded.append(said_at))
    five_seconds_ago, on_this_clock = _five_seconds_ago()

    append_command(tmp_path / "origenerator_cmd.txt", f"PORTRAIT_SAY:fix teeth @{five_seconds_ago:.3f}")
    bridge._tick()

    assert commanded == [pytest.approx(on_this_clock, abs=0.1)]


class _SaidOverShow:
    def __init__(self, *, moved_on_by_itself=False):
        self.done = []
        self.action_presses = self
        self.moved_on_by_itself = moved_on_by_itself

    def moved_on_by_itself_since(self, said_at):
        return self.moved_on_by_itself

    def slideshow_step(self, delta, *, verb=None):
        self.done.append(("step", delta))

    def back_to_what_was_said_over(self, said_at):
        self.done.append(("back to", said_at))

    def slideshow_cull(self):
        self.done.append(("trash",))

    def strike_the_one_on_screen(self):
        self.done.append(("wrong action",))

    def set_locked(self, locked):
        self.done.append(("locked", locked))

    def slideshow_more_seeds(self):
        self.done.append(("more seeds",))

    def slideshow_step_version(self, step):
        self.done.append(("version", step))

    def slideshow_step_fix(self, step):
        self.done.append(("fix", step))


@pytest.mark.parametrize(("said", "done"), [
    ("trash", ("trash",)), ("wrong_action", ("wrong action",)), ("more_seeds", ("more seeds",)),
    ("cycle_version", ("version", -1)), ("cycle_version_back", ("version", 1)),
    ("next_fix", ("fix", 1)), ("prev_fix", ("fix", -1))])
def test_a_word_about_the_slide_goes_back_to_the_slide_it_was_said_over_first(
        qtbot, tmp_path, monkeypatch, said, done):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    show = _SaidOverShow()
    monkeypatch.setattr(view, "region_slideshow", lambda geometry: show)
    five_seconds_ago, on_this_clock = _five_seconds_ago()

    append_command(tmp_path / "origenerator_cmd.txt", f"portrait_{said} @{five_seconds_ago:.3f}")
    bridge._tick()

    assert show.done == [("back to", pytest.approx(on_this_clock, abs=0.1)), done]


class _AnsweringShow(_SaidOverShow):
    def set_media(self, kept):
        self.done.append(("media", mark_of_a_message_said_now()))


class _ShowingBesideHisWords(_SaidOverShow):
    def set_media(self, kept):
        self.done.append(("media", shows_beside_his_words(INFO)))


def test_a_line_fun_time_says_he_said_aloud_is_answered_with_the_microphone(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    show = _AnsweringShow()
    monkeypatch.setattr(view, "region_slideshow", lambda geometry: show)

    _press(bridge, tmp_path, "portrait_media_videos @100.000"
                             f"{contract.declaration()['heard_suffix']}")

    assert show.done == [("media", HEARD_MARK)]


def test_a_line_fun_time_says_he_said_aloud_with_no_time_is_answered_with_the_microphone(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    show = _AnsweringShow()
    monkeypatch.setattr(view, "region_slideshow", lambda geometry: show)

    _press(bridge, tmp_path, f"portrait_media_videos{contract.declaration()['heard_suffix']}")

    assert show.done == [("media", HEARD_MARK)]


def test_a_line_fun_time_says_he_said_aloud_leaves_his_words_alone_on_the_screen(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    show = _ShowingBesideHisWords()
    monkeypatch.setattr(view, "region_slideshow", lambda geometry: show)

    _press(bridge, tmp_path, f"portrait_media_videos{contract.declaration()['heard_suffix']}")

    assert show.done == [("media", False)]


def test_a_line_pressed_with_its_time_is_answered_without_the_microphone(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    show = _AnsweringShow()
    monkeypatch.setattr(view, "region_slideshow", lambda geometry: show)

    _press(bridge, tmp_path, "portrait_media_videos @100.000")

    assert show.done == [("media", "")]


def test_a_command_said_to_a_satellite_is_answered_with_the_microphone(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    answered = []
    monkeypatch.setattr(view.slideshows, "set_enhanced_filter",
                        lambda geometry, on: answered.append(mark_of_a_message_said_now()))

    _press(bridge, tmp_path, "PORTRAIT_SAY:enhanced only @100.000")

    assert answered == [HEARD_MARK]


def test_the_word_heard_said_as_part_of_a_request_stays_in_the_request(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    spoken = []
    monkeypatch.setattr(view, "run_spoken_command",
                        lambda text, said_at: spoken.append(text))

    _press(bridge, tmp_path, "PORTRAIT_SAY:the words he heard @100.000")

    assert spoken == ["portrait the words he heard"]


@pytest.mark.parametrize(("pressed", "delta"), [("next", 1), ("prev", -1)])
@pytest.mark.parametrize("moved_on_by_itself", [False, True])
def test_a_step_pressed_on_a_slide_the_show_has_since_left_by_itself_is_already_done(
        qtbot, tmp_path, monkeypatch, pressed, delta, moved_on_by_itself):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    show = _SaidOverShow(moved_on_by_itself=moved_on_by_itself)
    monkeypatch.setattr(view, "region_slideshow", lambda geometry: show)

    append_command(tmp_path / "origenerator_cmd.txt", f"portrait_{pressed} @100.000")
    bridge._tick()

    assert show.done == ([] if moved_on_by_itself else [("step", delta)])


def test_a_lock_the_session_sends_is_taken_on_the_slide_it_brought_back(qtbot, tmp_path,
                                                                        monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    show = _SaidOverShow()
    monkeypatch.setattr(view, "region_slideshow", lambda geometry: show)

    append_command(tmp_path / "origenerator_cmd.txt", f"portrait_lock_on @{time.time() - 5.0:.3f}")
    bridge._tick()

    assert show.done == [("locked", True)]


def test_a_spoken_phrase_is_matched_by_this_apps_own_vocabulary(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    played = []
    monkeypatch.setattr(view.slideshows, "play_collection", played.append)

    append_command(tmp_path / "origenerator_cmd.txt", "LANDSCAPE_SAY:favorites")
    bridge._tick()

    assert [(c.collection_key, c.geometry) for c in played] == [(FAVORITES_KEY, "landscape")]


def test_a_side_handed_over_on_its_own_is_filled_on_its_own(qtbot, tmp_path, monkeypatch):
    filled = []
    monkeypatch.setattr(GalleryView, "fill_the_region", lambda _view, geometry: filled.append(geometry))
    _view, bridge = _view_with_bridge(qtbot, tmp_path)

    append_command(tmp_path / "origenerator_cmd.txt", "portrait_open_slideshow")
    bridge._tick()

    assert filled == ["portrait"], (
        "each of the session's Satellite Funestras goes into Origenerator mode by itself, so the "
        "session hands this app one side at a time")


def test_release_asks_for_the_app_back_from_the_session(qtbot, tmp_path):
    _view, bridge = _view_with_bridge(qtbot, tmp_path)
    released = []
    bridge.released.connect(lambda: released.append(True))

    append_command(tmp_path / "origenerator_cmd.txt", "RELEASE")
    bridge._tick()

    assert released == [True]


def test_a_released_bridge_answers_the_session_no_further(qtbot, tmp_path, monkeypatch):
    paused = []
    monkeypatch.setattr(GalleryView, "fill_the_region", lambda _view, geometry: paused.append("filled"))
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    monkeypatch.setattr(view, "set_room_paused", paused.append)

    write_flag(tmp_path / "origenerator_paused.txt", True)
    append_command(tmp_path / "origenerator_cmd.txt", "RELEASE\nportrait_open_slideshow")
    bridge._tick()

    assert paused == []
    assert not (tmp_path / "origenerator_status.txt").exists()


def test_close_slideshows_clears_both_regions(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)

    append_command(tmp_path / "origenerator_cmd.txt", "CLOSE_SLIDESHOWS")
    bridge._tick()

    assert not slideshow.is_showing()
    assert view.region_slideshow("portrait") is None


def test_omnipause_stops_the_gallerys_own_moving_thumbnails(qtbot, tmp_path):
    _view, bridge = _view_with_bridge(qtbot, tmp_path)
    assert omnipause.frozen() is False

    write_flag(tmp_path / "origenerator_paused.txt", True)
    bridge._tick()
    assert omnipause.frozen() is True

    write_flag(tmp_path / "origenerator_paused.txt", False)
    bridge._tick()
    assert omnipause.frozen() is False


def _published_status(tmp_path):
    return read_key_values(tmp_path / "origenerator_status.txt")


def test_the_status_file_says_this_app_is_up_and_core_is_ready(qtbot, tmp_path):
    _view, bridge = _view_with_bridge(qtbot, tmp_path)

    bridge._tick()

    assert _published_status(tmp_path) == {contract.UP: "1", contract.CORE_READY: "1"}


def test_a_region_that_cannot_be_filled_tells_the_session_why_in_the_status_file(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_session(tmp_path))
    qtbot.addWidget(view)

    def it_breaks(_geometry):
        raise TypeError("example_rows() got an unexpected keyword argument 'example'")

    monkeypatch.setattr(view, "fill_the_region", it_breaks)
    bridge = FunTimeBridge(view._fun_time, view, parent=view)
    append_command(tmp_path / "origenerator_cmd.txt", f"{PORTRAIT}_{contract.OPEN_SLIDESHOW}")

    with pytest.raises(TypeError):
        bridge._tick()

    assert _published_status(tmp_path)[contract.START_FAILED] == (
        "TypeError: example_rows() got an unexpected keyword argument 'example'"), (
        "Fun Time waits for both Satellites' slideshows; told nothing, it waits out its "
        "whole budget and cannot say what went wrong")


def test_a_status_file_cleared_under_it_is_written_again(qtbot, tmp_path):
    _view, bridge = _view_with_bridge(qtbot, tmp_path)
    bridge._tick()
    (tmp_path / "origenerator_status.txt").unlink()

    bridge._tick()

    assert _published_status(tmp_path) == {contract.UP: "1", contract.CORE_READY: "1"}


def test_a_bridge_whose_core_waits_on_comfyui_says_it_is_up_and_core_is_not_ready(
        qtbot, tmp_path):
    view = GalleryView(database_of([]), fun_time=_session(tmp_path))
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view, core_ready=False)

    bridge._tick()

    assert _published_status(tmp_path) == {contract.UP: "1", contract.CORE_READY: "0"}


def test_core_ready_goes_out_once_core_is_ready(qtbot, tmp_path):
    view = GalleryView(database_of([]), fun_time=_session(tmp_path))
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view, core_ready=False)
    bridge._tick()

    bridge.core_is_ready()

    assert _published_status(tmp_path) == {contract.UP: "1", contract.CORE_READY: "1"}


def test_the_log_says_when_fun_time_was_told_each_thing_once(qtbot, tmp_path, caplog):
    view = GalleryView(database_of([]), fun_time=_session(tmp_path))
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view, core_ready=False)

    with caplog.at_level(logging.INFO, logger="origenerator.fun_time_bridge"):
        bridge._tick()
        bridge._tick()
        bridge.core_is_ready()
        bridge._tick()

    assert [record.getMessage() for record in caplog.records
            if record.getMessage().startswith("Told Fun Time: ")] == [
        f"Told Fun Time: {contract.UP}=1 {contract.CORE_READY}=0",
        f"Told Fun Time: {contract.UP}=1 {contract.CORE_READY}=1"]


def test_a_spoken_request_from_the_session_is_collected_here(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    begun = []
    monkeypatch.setattr(view._voice, "_begin_request",
                        lambda target, spoken, geometry=None: begun.append((spoken.text, geometry)))

    append_command(tmp_path / "origenerator_cmd.txt", "PORTRAIT_SAY:request no feet")
    bridge._tick()
    assert not begun

    append_command(tmp_path / "origenerator_cmd.txt", "PORTRAIT_SAY:submit")
    bridge._tick()

    assert begun == [("no feet", "portrait")], (
        "the words are matched here against this app's own vocabulary: the session cannot know "
        "which collections this TOC has or which detail parts have detectors installed")
    assert slideshow is view.region_slideshow("portrait")


def test_the_words_of_a_request_are_not_read_as_commands(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    played = []
    monkeypatch.setattr(view.slideshows, "play_collection", played.append)
    monkeypatch.setattr(view._voice, "_begin_request", lambda *a, **kw: None)

    append_command(tmp_path / "origenerator_cmd.txt", "PORTRAIT_SAY:request no feet\nPORTRAIT_SAY:favorites\nPORTRAIT_SAY:submit")
    bridge._tick()

    assert played == []


def _the_room_was_told(tmp_path) -> list[str]:
    return consume_command_file(tmp_path / "dashboard_cmd.txt", uppercase=False)


def _said_to_this_app(bridge, tmp_path, *lines: str) -> None:
    for line in lines:
        append_command(tmp_path / "origenerator_cmd.txt", line)
    bridge._tick()


def test_the_room_is_told_a_request_has_opened_on_the_side_it_was_said_to(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)

    _said_to_this_app(bridge, tmp_path, "PORTRAIT_SAY:request")

    assert _the_room_was_told(tmp_path) == ["portrait_request_open"]


@pytest.mark.parametrize("ending", ["submit", "cancel"])
def test_the_room_is_told_the_request_is_over_once_it_is_submitted_or_canceled(
        qtbot, tmp_path, monkeypatch, ending):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    monkeypatch.setattr(view._voice, "_begin_request", lambda *a, **kw: None)
    _said_to_this_app(bridge, tmp_path, "PORTRAIT_SAY:request", "PORTRAIT_SAY:no feet")

    _said_to_this_app(bridge, tmp_path, f"PORTRAIT_SAY:{ending}")

    told = _the_room_was_told(tmp_path)
    assert told == ["portrait_request_open", "portrait_request_closed"]
    assert set(told) <= set(contract.declaration()["request_lines"])


def test_a_request_said_in_one_breath_leaves_the_room_nothing_to_hear(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    monkeypatch.setattr(view._voice, "_begin_request", lambda *a, **kw: None)

    _said_to_this_app(bridge, tmp_path, "PORTRAIT_SAY:request no feet submit")

    assert _the_room_was_told(tmp_path) == []


def _press(bridge, tmp_path, line: str) -> None:
    append_command(tmp_path / "origenerator_cmd.txt", f"{line}")
    bridge._tick()


def test_a_funestras_filter_presses_reach_the_slideshow_on_that_side(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    monkeypatch.setattr(view.slideshows, "_is_favorite", lambda prompt_id: prompt_id == "id1")
    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)

    _press(bridge, tmp_path, "portrait_favorites")

    assert slideshow.hud_favorites_filter is True
    assert slideshow.pass_size() == 1


def test_a_press_on_a_funestras_clip_seconds_set_the_slideshow_on_that_side(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)

    _press(bridge, tmp_path, "portrait_clip_seconds_up")
    assert slideshow.clip_seconds == DEFAULT_S + 1

    _press(bridge, tmp_path, "portrait_clip_seconds_down")
    assert slideshow.clip_seconds == DEFAULT_S


def test_a_thumbnail_press_carries_its_path_through_the_colon_in_it(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    jumps = []
    monkeypatch.setattr(slideshow, "show_item", lambda path, *, lock=False: jumps.append((path, lock)))

    _press(bridge, tmp_path, r"portrait_lock_video|C:\fixtures\scene one.png")

    assert jumps == [(r"C:\fixtures\scene one.png", True)]


def test_a_press_no_slideshow_answers_is_dropped_on_the_log(qtbot, tmp_path, monkeypatch, caplog):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)

    _press(bridge, tmp_path, "portrait_made_up_press")

    assert "portrait_made_up_press" in caplog.text
    assert not (tmp_path / "origenerator_cmd.txt").exists()


def _funestras_session(tmp_path):
    def channel(geometry):
        return FunestraChannel(
            playlist=tmp_path / f"{geometry}.tsv",
            command_file=tmp_path / f"{geometry}_cmd.txt",
            status_file=tmp_path / f"{geometry}_status.txt",
            hud_file=tmp_path / f"origenerator_{geometry}_hud.json",
        )
    session = _session(tmp_path)
    return FunTimeSession(
        main_rect=session.main_rect,
        command_file=session.command_file,
        paused_file=session.paused_file, status_file=session.status_file,
        dashboard_cmd_file=session.dashboard_cmd_file,
        portrait_funestra=channel("portrait"), landscape_funestra=channel("landscape"),
    )


def test_a_session_that_hands_over_its_funestras_gets_both_sides_on_them(
        qtbot, tmp_path, monkeypatch):
    def no_window(*args, **kwargs):
        raise AssertionError("a Funestra of this app's own opened over a region")

    monkeypatch.setattr(slideshow_director, "OnItsOwnFunestra", no_window)
    view = GalleryView(database_of([]), fun_time=_funestras_session(tmp_path))
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view)
    tall, wide = tmp_path / "tall.png", tmp_path / "wide.png"
    Image.new("RGB", (100, 200)).save(tall)
    Image.new("RGB", (200, 100)).save(wide)
    library = {"__all__::portrait": [(str(tall), "image", "id-tall", str(tall))],
               "__all__::landscape": [(str(wide), "image", "id-wide", str(wide))]}
    monkeypatch.setattr(view.slideshows, "rows_at",
                        lambda key: [_row_of(item) for item in library.get(key, [])])
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)

    _press(bridge, tmp_path, "portrait_open_slideshow")
    _press(bridge, tmp_path, "landscape_open_slideshow")

    assert [str(item.path) for item in read_playlist(tmp_path / "portrait.tsv")] == [str(tall)]
    assert [str(item.path) for item in read_playlist(tmp_path / "landscape.tsv")] == [str(wide)]
    assert view.region_slideshow("portrait").is_showing()


class _MinimizedCore:
    def isVisible(self) -> bool:
        return True

    def isMinimized(self) -> bool:
        return True


def test_the_document_names_each_press_on_the_job_queue_a_funestra_draws():
    lines = contract.declaration()["command_lines"]

    assert {"portrait_foot_press|{x}|{y}", "landscape_foot_wheel|{steps}|{x}|{y}"} <= set(lines)


def test_a_press_on_the_job_queue_a_funestra_draws_reaches_that_job(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_funestras_session(tmp_path))
    qtbot.addWidget(view)
    monkeypatch.setattr(view, "window", _MinimizedCore)
    bridge = FunTimeBridge(view._fun_time, view, parent=view)
    tall = tmp_path / "tall.png"
    Image.new("RGB", (100, 200)).save(tall)
    monkeypatch.setattr(view.slideshows, "rows_at", lambda key: [_row_of(
        (str(tall), "image", "id-tall", str(tall)))] if key == "__all__::portrait" else [])
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)
    _press(bridge, tmp_path, "portrait_open_slideshow")
    shown = view.region_slideshow("portrait").shown
    stopped = []
    shown.set_queue([_inflight("j1", cancel=lambda: stopped.append("j1"), typical_seconds=30)])
    x, y, width, height = shown.queue_foot.pointer.where(f"{CANCEL}|j1")

    _press(bridge, tmp_path, f"portrait_foot_press|{x + width // 2}|{y + height // 2}")

    assert stopped == ["j1"]


def test_the_document_names_a_right_click_on_the_job_queue_a_funestra_draws():
    lines = contract.declaration()["command_lines"]

    assert {"portrait_foot_menu|{x}|{y}", "landscape_foot_menu|{x}|{y}"} <= set(lines)


def test_cancel_all_below_on_the_job_queue_a_funestra_draws_cancels_the_jobs_under_the_row(
        qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_funestras_session(tmp_path))
    qtbot.addWidget(view)
    monkeypatch.setattr(view, "window", _MinimizedCore)
    bridge = FunTimeBridge(view._fun_time, view, parent=view)
    tall = tmp_path / "tall.png"
    Image.new("RGB", (100, 200)).save(tall)
    monkeypatch.setattr(view.slideshows, "rows_at", lambda key: [_row_of(
        (str(tall), "image", "id-tall", str(tall)))] if key == "__all__::portrait" else [])
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)
    _press(bridge, tmp_path, "portrait_open_slideshow")
    shown = view.region_slideshow("portrait").shown
    stopped = []
    jobs = [_inflight(key, cancel=lambda key=key: stopped.append(key), typical_seconds=30)
            for key in ("j1", "j2", "j3")]
    monkeypatch.setattr(view.job_queue, "items", lambda rows=None, requests=None: jobs)
    shown.set_queue(jobs)
    faking_exec(monkeypatch, QMenu, lambda menu, *_a: next(
        action for action in menu.actions() if action.text() == "Cancel all below"))
    _answer_confirmation(monkeypatch, QMessageBox.StandardButton.Yes)
    x, y, width, height = shown.queue_foot.pointer.where(f"{OPEN}|j1")

    _press(bridge, tmp_path, f"portrait_foot_menu|{x + width // 2}|{y + height // 2}")

    assert stopped == ["j3", "j2"]


def _stills(tmp_path, prefix, count, size):
    items = []
    for n in range(count):
        path = tmp_path / f"{prefix}-{n}.png"
        Image.new("RGB", size).save(path)
        items.append((str(path), "image", f"id-{prefix}-{n}", str(path)))
    return items


def _row_of(item) -> dict:
    return {"prompt_id": item[2], "output_files": "[]", "thumbnail_path": item[3]}


def _items_of(rows) -> list:
    return [(row["thumbnail_path"], "image", row["prompt_id"], row["thumbnail_path"])
            for row in rows]


def _funestras_playing_their_libraries(qtbot, tmp_path, monkeypatch):
    view = GalleryView(database_of([]), fun_time=_funestras_session(tmp_path))
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view)
    library = {"__all__::landscape": _stills(tmp_path, "library-wide", 3, (200, 100)),
               "__all__::portrait": _stills(tmp_path, "library-tall", 1, (100, 200))}
    monkeypatch.setattr(view.slideshows, "rows_at",
                        lambda key: [_row_of(item) for item in library.get(key, [])])
    monkeypatch.setattr(view.slideshows, "items_of", _items_of)
    _press(bridge, tmp_path, "portrait_open_slideshow")
    _press(bridge, tmp_path, "landscape_open_slideshow")
    for geometry in ("landscape", "portrait"):
        _told(tmp_path, geometry)
    return view


def _told(tmp_path, geometry):
    return consume_command_file(tmp_path / f"{geometry}_cmd.txt", uppercase=False)


def test_a_preview_double_click_takes_over_the_funestra_of_its_geometry_for_good(
        qtbot, tmp_path, monkeypatch):
    view = _funestras_playing_their_libraries(qtbot, tmp_path, monkeypatch)
    folder = _stills(tmp_path, "scene-wide", 2, (200, 100))
    clicked = folder[1]
    monkeypatch.setattr(view, "listed_prompt_ids", lambda: [item[2] for item in folder])
    monkeypatch.setattr(view.library.reading, "row_for", lambda pid: next(
        (_row_of(item) for item in folder if item[2] == pid), None))
    monkeypatch.setattr(view.slideshows, "items_of", lambda rows: [
        row if isinstance(row, tuple)
        else (row["thumbnail_path"], "image", row["prompt_id"], row["thumbnail_path"])
        for row in rows])

    view.slideshows.open_in_its_folder((clicked[0], "image"), clicked[2])

    played = [str(item.path) for item in read_playlist(tmp_path / "landscape.tsv")]
    assert played == [clicked[0], folder[0][0]]
    told = _told(tmp_path, "landscape")
    assert [verb for verb in told if verb.startswith("SET_PACE")][-1] == \
        f"SET_PACE {DEFAULT_S}"
    hud = parse_hud((tmp_path / "origenerator_landscape_hud.json").read_text(encoding="utf-8"))
    assert hud.corner.path == clicked[0]
    assert _told(tmp_path, "portrait") == []


def test_a_double_click_over_frames_of_no_run_in_flight_leaves_the_funestras_alone(
        qtbot, tmp_path, monkeypatch):
    view = _funestras_playing_their_libraries(qtbot, tmp_path, monkeypatch)
    playing = (tmp_path / "landscape.tsv").read_text(encoding="utf-8")

    assert view.slideshows.open_on_preview(None, None) is None

    assert (tmp_path / "landscape.tsv").read_text(encoding="utf-8") == playing
    assert _told(tmp_path, "landscape") == []
    assert _told(tmp_path, "portrait") == []


def _a_run_watched_on_a_funestra(qtbot, tmp_path, *, alone_in_its_folder=False, tall=False):
    db = _seeded_db(tmp_path)
    keep_on_disk(db)
    if tall:
        params = json.loads(db.get_generation("orig")["params_json"])
        db.set_params_json("orig", json.dumps({**params, "width": 720, "height": 1280}))
    client = _reroll_client()
    view = GalleryView(db, client=client, fun_time=_funestras_session(tmp_path))
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view)
    view.refresh()
    _press(bridge, tmp_path, "portrait_open_slideshow")
    _press(bridge, tmp_path, "landscape_open_slideshow")
    _key, job = _running_reroll(view, PORTRAIT if tall else LANDSCAPE)
    if alone_in_its_folder:
        db.delete_generation("orig")
    view.refresh()
    _click_the_running_tile(view)
    client.preview_image.emit(job.prompt_id, _png_bytes())
    _viewport_of(view).open_fullscreen()
    return client, job


def test_a_run_alone_in_its_folder_double_clicked_goes_to_the_funestra_of_its_geometry(
        qtbot, tmp_path):
    _a_run_watched_on_a_funestra(qtbot, tmp_path, alone_in_its_folder=True, tall=True)

    shown = read_playlist(tmp_path / "portrait.tsv")[0].path
    assert shown.is_file()
    assert shown.read_bytes() == _png_bytes()


def test_a_run_watched_on_a_funestra_is_held_there_while_it_is_made_still_moving(
        qtbot, tmp_path):
    _a_run_watched_on_a_funestra(qtbot, tmp_path)

    told = _told(tmp_path, "landscape")
    holds = [verb for verb in told if verb in ("HOLD_ON", "HOLD_OFF")]
    assert (holds[-1], "SET_PACE 0" in told) == ("HOLD_ON", False)


def test_a_run_watched_on_a_funestra_lands_there_as_its_finished_item(
        qtbot, tmp_path):
    client, job = _a_run_watched_on_a_funestra(qtbot, tmp_path)
    _told(tmp_path, "landscape")

    finished = PlaylistItem(_comfyui_finishes(client, job))

    assert play_file(finished) in _told(tmp_path, "landscape")
    assert read_playlist(tmp_path / "landscape.tsv")[0].path == finished.path


def test_a_run_watched_on_a_funestra_lands_at_the_clip_seconds(qtbot, tmp_path):
    client, job = _a_run_watched_on_a_funestra(qtbot, tmp_path)
    _told(tmp_path, "landscape")

    _comfyui_finishes(client, job)

    paces = [verb for verb in _told(tmp_path, "landscape") if verb.startswith("SET_PACE")]
    assert paces[-1] == f"SET_PACE {DEFAULT_S}"


def test_the_sessions_loop_key_reaches_the_slideshow_on_that_side(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)

    _told(tmp_path, "portrait")

    _press(bridge, tmp_path, "portrait_loop")
    assert _lock_told(tmp_path) == "LOCK_ON", (
        "a slideshow of items no library maps has nothing to loop, so the press is the lock")

    _the_funestra_says_it_locked(slideshow)
    _press(bridge, tmp_path, "portrait_loop")
    assert _lock_told(tmp_path) == "LOCK_OFF"


def test_the_maps_own_verbs_all_reach_the_slideshow(qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    dropped = []
    monkeypatch.setattr(bridge, "_apply_geometry", lambda geometry, action, argument, line, said_at:
                        dropped.append(line) if not answer(view.region_slideshow(geometry), action, argument)
                        else None)

    for verb in ("portrait_seed_loop", "portrait_action_loop", "portrait_no_loop",
                 "portrait_more_seeds", "portrait_nav_right", "portrait_cycle_seed"):
        _press(bridge, tmp_path, verb)

    assert dropped == []


def test_a_rows_filter_press_is_spelled_the_other_way_round_and_still_reaches_the_slideshow(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    asked = []
    monkeypatch.setattr(slideshow.action_presses, "filter", asked.append)

    _press(bridge, tmp_path, "filter_portrait_red_fox")

    assert asked == ["red_fox"]


def test_a_verb_said_to_neither_side_is_dropped_on_the_log(qtbot, tmp_path, caplog):
    _view, bridge = _view_with_bridge(qtbot, tmp_path)

    _press(bridge, tmp_path, "sideways_next")

    assert "Unknown Fun Time verb dropped: sideways_next" in caplog.text


def _told_on_a_fresh_bridge(tmp_path, line: str) -> None:
    session = _session(tmp_path)
    gallery_with_every_answer = MagicMock()
    bridge = FunTimeBridge(session, gallery_with_every_answer)
    append_command(session.command_file, f"{line}")
    bridge._tick()


def _a_line_like(template: str, tmp_path) -> str:
    return template.format(
        file=r"C:\library\scene one.png", row="alpha", words="favorites",
        waits_at=r"C:\library\trash\scene one.png",
        corner="lower_right", on="1", has="1", x="10", y="5", steps="-1",
        frames=str(tmp_path / "frame.bin"), input=str(tmp_path / "input.txt"))


def test_every_line_the_published_document_names_is_answered_here(qtbot, tmp_path, caplog):
    document = contract.declaration()
    assert document["command_case_blind"]

    for template in document["command_lines"]:
        line = _a_line_like(template, tmp_path)
        for spelled in (line.lower(), line.upper()):
            _told_on_a_fresh_bridge(tmp_path, spelled)

    assert "dropped" not in caplog.text


def test_a_host_matches_each_line_the_document_names_by_its_published_pattern(tmp_path):
    document = contract.declaration()
    lines = [_a_line_like(template, tmp_path) for template in document["command_lines"]]

    unmatched = [spelled
                 for line, pattern in zip(lines, document["command_patterns"], strict=True)
                 for spelled in (line.lower(), line.upper())
                 if not re.fullmatch(pattern, spelled)]

    assert unmatched == []


def _said_aloud(template: str, tmp_path) -> str:
    said_at = contract.declaration()["said_at_suffix"].format(
        said_at_epoch_seconds="1761390000.250")
    return _a_line_like(template, tmp_path) + ("" if "|" in template else said_at)


def _heard(template: str, tmp_path) -> str:
    heard = contract.declaration()["heard_suffix"]
    return _said_aloud(template, tmp_path) + ("" if "|" in template or ":" in template else heard)


def test_a_host_matches_each_line_fun_time_says_he_said_aloud_by_its_published_pattern(
        tmp_path):
    document = contract.declaration()
    lines = [_heard(template, tmp_path) for template in document["command_lines"]]

    unmatched = [line for line, pattern in zip(lines, document["command_patterns"], strict=True)
                 if not re.fullmatch(pattern, line)]

    assert unmatched == []


def test_every_line_fun_time_says_he_said_aloud_is_answered(qtbot, tmp_path, caplog):
    for template in contract.declaration()["command_lines"]:
        _told_on_a_fresh_bridge(tmp_path, _heard(template, tmp_path))

    assert "dropped" not in caplog.text


def test_every_line_said_aloud_is_answered_with_when_it_was_said_on_its_end(
        qtbot, tmp_path, caplog):
    for template in contract.declaration()["command_lines"]:
        _told_on_a_fresh_bridge(tmp_path, _said_aloud(template, tmp_path))

    assert "dropped" not in caplog.text


def test_a_host_matches_each_line_said_aloud_with_its_time_by_its_published_pattern(tmp_path):
    document = contract.declaration()
    lines = [_said_aloud(template, tmp_path) for template in document["command_lines"]]

    unmatched = [line for line, pattern in zip(lines, document["command_patterns"], strict=True)
                 if not re.fullmatch(pattern, line)]

    assert unmatched == []


@pytest.mark.parametrize("line", ["sideways_next", "GO_TO|", "portrait_say:", "HAND_OVER||"])
def test_a_line_naming_nothing_here_or_carrying_nothing_where_it_must_matches_no_pattern(line):
    assert not any(re.fullmatch(pattern, line)
                   for pattern in contract.declaration()["command_patterns"])


def test_a_clip_the_session_names_lands_the_gallery_on_the_generation_it_copies(
        qtbot, tmp_path):
    view, bridge = _view_with_bridge(qtbot, tmp_path, rows=[
        _image("i1", "a cat", 50, 1),
        _row("v7", "wan22_i2v", {"seed": 7}, "wan22_i2v_00007_.mp4")])
    view.refresh()

    _press(bridge, tmp_path, r"GO_TO|C:\library\genau\clips\wan22_i2v_00007__topaz.mp4")

    assert view.selected_prompt_ids() == ["v7"]


def test_a_clip_this_app_did_not_make_leaves_the_gallery_where_it_stands(qtbot, tmp_path):
    view, bridge = _view_with_bridge(qtbot, tmp_path, rows=[
        _image("i1", "a cat", 50, 1),
        _row("v7", "wan22_i2v", {"seed": 7}, "wan22_i2v_00007_.mp4")])
    view.refresh()
    view.follow_link("i1")

    _press(bridge, tmp_path, r"GO_TO|C:\library\genau\clips\scene one 0012.mp4")

    assert view.selected_prompt_ids() == ["i1"]
    assert _the_room_was_told(tmp_path) == [], (
        "Genau's folder holds the videos carved by hand as well: one of those is none of this "
        "app's to show")


def test_a_clip_the_session_names_that_this_app_made_asks_the_room_to_show_this_app(
        qtbot, tmp_path):
    view, bridge = _view_with_bridge(qtbot, tmp_path, rows=[
        _image("i1", "a cat", 50, 1),
        _row("v7", "wan22_i2v", {"seed": 7}, "wan22_i2v_00007_.mp4")])
    view.refresh()

    _press(bridge, tmp_path, r"GO_TO|C:\library\videos\wan22_i2v_00007_.mp4")

    assert _the_room_was_told(tmp_path) == ["origenerator_activate"]


def test_a_video_the_session_sends_to_trash_goes_to_this_apps_trash(qtbot, tmp_path):
    actions = FakeActions()
    view = GalleryView(database_of([]), fun_time=_session(tmp_path), actions=actions)
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view)

    _press(bridge, tmp_path, r"TRASH_FILE|C:\library\upscaled\portrait\site\scene one.mp4")

    assert actions.trashed_files == [r"C:\library\upscaled\portrait\site\scene one.mp4"]


def test_a_video_genau_already_moved_to_its_trash_goes_to_this_apps_trash_from_there(
        qtbot, tmp_path):
    actions = FakeActions()
    view = GalleryView(database_of([]), fun_time=_session(tmp_path), actions=actions)
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view)

    _press(bridge, tmp_path,
           r"TRASH_FILE|C:\library\genau\flicks\2D\AI\loop.mp4|C:\library\genau\trash\2D\AI\loop.mp4")

    assert actions.trashed_files == [(r"C:\library\genau\flicks\2D\AI\loop.mp4",
                                      r"C:\library\genau\trash\2D\AI\loop.mp4")]


def test_the_session_says_where_each_sides_hud_sits(qtbot, tmp_path):

    view, bridge = _view_with_bridge(qtbot, tmp_path)

    append_command(view._fun_time.command_file, "portrait_hud_corner|lower_right\nportrait_hud_minimized|1")
    bridge._drain_commands()

    assert view.hud_place("portrait") == HudPlace(corner=HudCorner.LOWER_RIGHT, minimized=True), (
        "the keys that move a HUD are the room's, so the session keeps where each side's HUD sits "
        "and tells this app")
    assert view.hud_place("landscape") == HudPlace()


def test_the_session_says_which_funestra_has_the_osr2_and_the_slideshow_there_hears_it(
        qtbot, tmp_path, monkeypatch):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    append_command(view._fun_time.command_file, "portrait_osr2|1")
    bridge._drain_commands()

    slideshow = _open_portrait_slideshow(qtbot, view, monkeypatch, tmp_path)
    assert slideshow.transport.has_osr2 is True

    append_command(view._fun_time.command_file, "portrait_osr2|0")
    bridge._drain_commands()

    assert slideshow.transport.has_osr2 is False


def _radio_videos(tmp_path, count=6):
    videos = tmp_path / "radio"
    videos.mkdir()
    for index in range(count):
        (videos / f"clip{index}.mp4").touch()
    return videos


def _view_with_funestras_and_bridge(qtbot, tmp_path):
    view = GalleryView(database_of([]), fun_time=_funestras_session(tmp_path))
    qtbot.addWidget(view)
    bridge = FunTimeBridge(view._fun_time, view, parent=view, radio_folders=(_radio_videos(tmp_path),))
    return view, bridge


def _stations_dealt(tmp_path) -> list[int]:
    return [len(read_radio(radio_file_for(tmp_path / f"{geometry}.tsv")))
            for geometry in ("portrait", "landscape")]


def test_the_moment_this_app_is_up_each_funestra_it_was_handed_is_dealt_its_radio(
        qtbot, tmp_path):
    _view, bridge = _view_with_funestras_and_bridge(qtbot, tmp_path)
    assert not radio_file_for(tmp_path / "portrait.tsv").exists()

    bridge._tick()

    assert _stations_dealt(tmp_path) == [3, 3], (
        "dealt the moment this app is up: the stations play on out of earshot from then, so an "
        "image tunes in wherever its station has got to")


def test_the_radio_is_dealt_once_however_often_this_app_says_it_is_up(qtbot, tmp_path):
    _view, bridge = _view_with_funestras_and_bridge(qtbot, tmp_path)
    bridge._tick()
    dealt = radio_file_for(tmp_path / "portrait.tsv").read_text(encoding="utf-8")
    (tmp_path / "origenerator_status.txt").unlink()

    for _ in range(5):
        bridge._tick()

    assert radio_file_for(tmp_path / "portrait.tsv").read_text(encoding="utf-8") == dealt


def test_an_app_handed_back_takes_its_funestras_radio_with_it(qtbot, tmp_path):
    _view, bridge = _view_with_funestras_and_bridge(qtbot, tmp_path)
    bridge._tick()

    bridge._apply(contract.RELEASE)

    assert not radio_file_for(tmp_path / "portrait.tsv").exists()
    assert not radio_file_for(tmp_path / "landscape.tsv").exists()


def test_an_app_closing_takes_its_funestras_radio_with_it(qtbot, tmp_path):
    _view, bridge = _view_with_funestras_and_bridge(qtbot, tmp_path)
    bridge._tick()

    bridge.take_the_radio_back()

    assert _stations_dealt(tmp_path) == [0, 0]
    assert not radio_file_for(tmp_path / "portrait.tsv").exists()


def test_asking_the_room_for_the_mode_writes_it_on_the_dashboard_channel(tmp_path):
    channel = tmp_path / "dashboard_cmd.txt"

    ask_for_origenerator_mode(channel)

    assert consume_command_file(channel) == [ORIGENERATOR_MODE.upper()]


def test_a_session_that_names_no_dashboard_channel_is_not_asked_for_the_mode():
    ask_for_origenerator_mode(None)


def test_a_lock_the_session_could_not_be_told_of_is_said_to_be_untold(tmp_path):
    in_the_way = tmp_path / "a file where the folder would be"
    in_the_way.write_text("x", encoding="utf-8")

    assert tell_of_a_lock(tmp_path / "dashboard_cmd.txt", "portrait", "scene one.mp4") is True
    assert tell_of_a_lock(in_the_way / "dashboard_cmd.txt", "portrait", "scene one.mp4") is False
    assert tell_of_a_lock(None, "portrait", "scene one.mp4") is False


class _GalleryAsked:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def fill_the_region(self, geometry: str) -> None:
        self.asked.append(("fill", geometry))

    def run_spoken_command(self, text: str, said_at) -> None:
        self.asked.append(("say", text))

    def taking_a_request(self) -> bool:
        return False

    def region_slideshow(self, geometry: str):
        return None

    def set_room_paused(self, paused: bool) -> None:
        self.asked.append(("paused", str(paused)))


def _fill(geometry: str) -> str:
    return spelled_for(geometry, contract.OPEN_SLIDESHOW)


def test_before_core_is_built_a_satellite_gets_its_list_and_what_needs_core_waits_in_order(
        qtbot, tmp_path):
    gallery = _GalleryAsked()
    bridge = FunTimeBridge(_session(tmp_path), gallery, core_built=False)
    append_command(tmp_path / "origenerator_cmd.txt", f"{_fill('portrait')}\nLANDSCAPE_SAY:favorites\n{_fill('landscape')}")

    bridge._tick()

    assert gallery.asked == [("fill", "portrait")], (
        "a word for Core met a window that was not built, or ran ahead of what was asked before it")

    bridge.core_is_built()

    assert gallery.asked == [("fill", "portrait"), ("say", "landscape favorites"),
                             ("fill", "landscape")]


def test_a_tick_reads_the_paused_flag_again_only_once_fun_time_has_replaced_it(qtbot, tmp_path):
    gallery = _GalleryAsked()
    paused_flag = tmp_path / "origenerator_paused.txt"
    write_flag(paused_flag, False)
    long_ago = paused_flag.stat().st_mtime_ns - 3_600_000_000_000
    os.utime(paused_flag, ns=(long_ago, long_ago))
    bridge = FunTimeBridge(_session(tmp_path), gallery)
    bridge._tick()
    with paused_flag.open("r+", encoding="utf-8") as in_place:
        in_place.write("1")
    os.utime(paused_flag, ns=(long_ago, long_ago))

    bridge._tick()
    bridge._tick()
    unread = list(gallery.asked)
    publish_whole(paused_flag, "1")
    bridge._tick()

    assert (unread, gallery.asked) == ([], [("paused", "True")])


def test_a_bridge_whose_core_is_built_holds_nothing_back(qtbot, tmp_path):
    gallery = _GalleryAsked()
    bridge = FunTimeBridge(_session(tmp_path), gallery)
    append_command(tmp_path / "origenerator_cmd.txt", "LANDSCAPE_SAY:favorites")

    bridge._tick()

    assert gallery.asked == [("say", "landscape favorites")]


def test_the_bridge_leaves_its_command_file_alone_until_fun_time_sends_a_command(qtbot, tmp_path):
    _view, bridge = _view_with_bridge(qtbot, tmp_path)
    bridge._tick()
    (tmp_path / "origenerator_cmd.txt").write_text("LANDSCAPE_TRASH" + chr(10), encoding="utf-8")

    bridge._tick()
    left_alone = (tmp_path / "origenerator_cmd.txt").exists()
    append_command(tmp_path / "origenerator_cmd.txt", "PORTRAIT_NEXT")
    bridge._tick()

    assert (left_alone, (tmp_path / "origenerator_cmd.txt").exists()) == (True, False)


def test_the_bridge_answers_a_command_the_moment_fun_time_sends_it(qtbot, tmp_path):
    _view, bridge = _view_with_bridge(qtbot, tmp_path)
    bridge._tick()

    append_command(tmp_path / "origenerator_cmd.txt", "PORTRAIT_NEXT")

    wait_until(lambda: not (tmp_path / "origenerator_cmd.txt").exists(), pump=QApplication.processEvents)


def test_the_bridge_takes_the_pause_the_moment_fun_time_sets_it(qtbot, tmp_path):
    _view, bridge = _view_with_bridge(qtbot, tmp_path)
    bridge._tick()

    write_flag(tmp_path / "origenerator_paused.txt", True)

    wait_until(omnipause.frozen, pump=QApplication.processEvents)
    write_flag(tmp_path / "origenerator_paused.txt", False)
    wait_until(lambda: not omnipause.frozen(), pump=QApplication.processEvents)


@pytest.mark.parametrize(("verb", "held"), [("MAIN_NAV_PLAY", False), ("MAIN_NAV_HOLD", True)])
def test_a_press_on_the_main_funestras_nav_map_plays_that_item_there(
        qtbot, tmp_path, monkeypatch, verb, held):
    view, bridge = _view_with_bridge(qtbot, tmp_path)
    played = []
    monkeypatch.setattr(view.slideshows, "play_on_the_main_funestra",
                        lambda path, *, held: played.append((path, held)))

    _press(bridge, tmp_path, rf"{verb}|C:\made\up\video one.mp4")

    assert played == [(r"C:\made\up\video one.mp4", held)]
