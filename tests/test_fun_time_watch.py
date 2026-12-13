from __future__ import annotations

import os
import subprocess
import sys
import threading

from app_support import origenerator_handoff as handoff
from app_support.bell import ring
from app_support.file_channel import retried_while_held, write_whole
from app_support.threading_utils import wait_until
from app_support.win32 import process_started
from PySide6.QtWidgets import QApplication

from origenerator.fun_time_mode import Rect
from origenerator.gui import fun_time_watch
from origenerator.gui.fun_time_watch import FunTimeWatch


def _takeover(state_dir, *, pid):
    handoff.hand_over(state_dir, pid=pid, args=[
        "--fun-time", "--x", "0", "--y", "206", "--width", "853", "--height", "1234"])


def _claim(state_dir, *, pid, created_at=None):
    created = handoff.this_process().created_at if created_at is None else created_at
    (state_dir / handoff.SESSION).write_text(f"{pid} {created}", encoding="utf-8")
    ring(state_dir / handoff.SESSION)


def test_an_open_app_offers_itself_to_a_session_by_its_process(tmp_path):
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None)

    assert (tmp_path / handoff.OFFER).read_text(encoding="utf-8").split() == [
        str(os.getpid()), str(handoff.this_process().created_at)]
    watch.withdraw()


def test_a_takeover_for_this_app_hands_it_the_session_and_withdraws_the_offer(qtbot, tmp_path):
    taken = []
    watch = FunTimeWatch(tmp_path, take_over=taken.append)

    _takeover(tmp_path, pid=os.getpid())
    wait_until(lambda: bool(taken), pump=QApplication.processEvents)

    assert [session.main_rect for session in taken] == [Rect(0, 206, 853, 1234)]
    assert not (tmp_path / handoff.OFFER).exists()
    _takeover(tmp_path, pid=os.getpid())
    qtbot.wait(600)
    assert len(taken) == 1
    assert (tmp_path / handoff.TAKEOVER).exists()
    watch.withdraw()


def test_a_session_that_asked_while_the_window_was_being_built_takes_it_at_once(tmp_path):
    taken = []
    _takeover(tmp_path, pid=os.getpid())

    watch = FunTimeWatch(tmp_path, take_over=taken.append)

    assert [session.main_rect for session in taken] == [Rect(0, 206, 853, 1234)]
    assert not watch.stands_its_offer()


def test_an_app_handed_back_offers_itself_to_the_next_session(qtbot, tmp_path):
    taken = []
    watch = FunTimeWatch(tmp_path, take_over=taken.append)
    _takeover(tmp_path, pid=os.getpid())
    wait_until(lambda: len(taken) == 1, pump=QApplication.processEvents)

    watch.renew()

    assert (tmp_path / handoff.OFFER).exists()
    _takeover(tmp_path, pid=os.getpid())
    wait_until(lambda: len(taken) == 2, pump=QApplication.processEvents)
    watch.withdraw()


def test_a_window_opening_beside_a_live_session_is_told_the_device_is_taken(tmp_path):
    _claim(tmp_path, pid=os.getpid())
    said = []

    watch = FunTimeWatch(tmp_path, take_over=lambda session: None,
                         device_claimed=said.append)

    assert said == [True]
    watch.withdraw()


def test_a_session_starting_beside_an_open_window_takes_the_device_from_it(qtbot, tmp_path):
    said = []
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None,
                         device_claimed=said.append)

    _claim(tmp_path, pid=os.getpid())
    wait_until(lambda: said[-1] is True, pump=QApplication.processEvents)

    retried_while_held((tmp_path / handoff.SESSION).unlink)
    ring(tmp_path / handoff.SESSION)
    wait_until(lambda: said[-1] is False, pump=QApplication.processEvents)
    watch.withdraw()


def _preview_and_production(tmp_path):
    preview, production = tmp_path / "preview", tmp_path / "production"
    preview.mkdir()
    production.mkdir()
    return preview, production


def test_a_preview_is_told_the_device_is_taken_by_a_claim_on_the_production_copy(
        qtbot, tmp_path):
    preview, production = _preview_and_production(tmp_path)
    said = []
    watch = FunTimeWatch(preview, take_over=lambda session: None,
                         device_claimed=said.append, library_state_dir=production)

    _claim(production, pid=os.getpid())
    wait_until(lambda: said[-1] is True, pump=QApplication.processEvents)

    watch.withdraw()


def test_a_preview_offers_itself_in_the_production_copy_s_state_where_every_session_looks(
        tmp_path):
    preview, production = _preview_and_production(tmp_path)

    watch = FunTimeWatch(preview, take_over=lambda session: None, library_state_dir=production)

    assert (production / handoff.OFFER).read_text(encoding="utf-8").split() == [
        str(os.getpid()), str(handoff.this_process().created_at)]
    watch.withdraw()


def test_a_session_that_found_the_offer_in_the_production_copy_s_state_takes_the_preview(
        qtbot, tmp_path):
    preview, production = _preview_and_production(tmp_path)
    taken = []
    watch = FunTimeWatch(preview, take_over=taken.append, library_state_dir=production)

    _takeover(production, pid=os.getpid())
    wait_until(lambda: bool(taken), pump=QApplication.processEvents)

    assert [session.main_rect for session in taken] == [Rect(0, 206, 853, 1234)]
    assert not (preview / handoff.OFFER).exists()
    assert not (production / handoff.OFFER).exists()
    watch.withdraw()


def test_a_claim_left_by_a_session_that_died_holds_nothing(qtbot, tmp_path):
    said = []
    _claim(tmp_path, pid=os.getpid(), created_at=handoff.this_process().created_at - 1)
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None,
                         device_claimed=said.append)

    assert said == [False]
    watch.withdraw()


def _offered_by_this_process(state_dir):
    return handoff.the_offer_in(state_dir) == handoff.Offer(handoff.this_process(), starting=False)


def test_an_offer_deleted_under_an_open_window_is_put_back(qtbot, tmp_path):
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None)
    offer = tmp_path / handoff.OFFER

    retried_while_held(offer.unlink)
    ring(offer)
    wait_until(lambda: _offered_by_this_process(tmp_path), pump=QApplication.processEvents)

    watch.withdraw()


def test_an_offer_another_instance_overwrote_is_taken_back(qtbot, tmp_path):
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None)
    offer = tmp_path / handoff.OFFER

    write_whole(offer, "999999 12345")
    ring(offer)
    wait_until(lambda: _offered_by_this_process(tmp_path), pump=QApplication.processEvents)

    watch.withdraw()


def test_a_window_taken_over_stops_standing_its_offer(qtbot, tmp_path):
    taken = []
    watch = FunTimeWatch(tmp_path, take_over=taken.append)
    _takeover(tmp_path, pid=os.getpid())
    wait_until(lambda: bool(taken), pump=QApplication.processEvents)

    qtbot.wait(600)

    assert not (tmp_path / handoff.OFFER).exists()
    watch.withdraw()


def test_an_offer_another_instance_overwrote_is_recorded_when_it_is_taken_back(
        qtbot, tmp_path, caplog):
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None)
    offer = tmp_path / handoff.OFFER

    with caplog.at_level("INFO", logger="origenerator.gui.fun_time_watch"):
        caplog.clear()
        write_whole(offer, "999999 12345")
        ring(offer)
        wait_until(lambda: _offered_by_this_process(tmp_path), pump=QApplication.processEvents)

    assert [record.message for record in caplog.records] == [
        "The offer to Fun Time named someone else; standing ours again"]
    watch.withdraw()


def test_an_offer_simply_missing_is_put_back_without_a_word(qtbot, tmp_path, caplog):
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None)
    offer = tmp_path / handoff.OFFER

    with caplog.at_level("INFO", logger="origenerator.gui.fun_time_watch"):
        caplog.clear()
        retried_while_held(offer.unlink)
        ring(offer)
        wait_until(offer.exists, pump=QApplication.processEvents)

    assert caplog.records == []
    watch.withdraw()


def test_the_offer_made_while_starting_becomes_the_plain_one_without_a_word(tmp_path, caplog):
    handoff.offer_this_process(tmp_path, starting=True)

    with caplog.at_level("INFO", logger="origenerator.gui.fun_time_watch"):
        watch = FunTimeWatch(tmp_path, take_over=lambda session: None)

    assert (tmp_path / handoff.OFFER).read_text(encoding="utf-8").split() == [
        str(os.getpid()), str(handoff.this_process().created_at)]
    assert caplog.records == []
    watch.withdraw()


def test_a_takeover_arriving_is_recorded(qtbot, tmp_path, caplog):
    taken = []
    watch = FunTimeWatch(tmp_path, take_over=taken.append)

    with caplog.at_level("INFO", logger="origenerator.gui.fun_time_watch"):
        caplog.clear()
        _takeover(tmp_path, pid=os.getpid())
        wait_until(lambda: bool(taken), pump=QApplication.processEvents)

    assert "A Fun Time session asked for this window" in caplog.text
    watch.withdraw()


def _marked(state_dir):
    return handoff.the_orientation_shown_in(state_dir, by=handoff.this_process())


def test_an_open_app_says_beside_its_offer_which_side_its_slideshow_is_showing_on(tmp_path):
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None,
                         showing_on=lambda: "portrait")

    assert _marked(tmp_path) == "portrait"
    watch.withdraw()


def test_the_slideshow_mark_follows_the_slideshow_from_monitor_to_monitor(qtbot, tmp_path):
    on = [None]
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None, showing_on=lambda: on[0])
    assert _marked(tmp_path) is None

    for on[0] in ("landscape", "portrait", None):
        watch.slideshow_moved()
        wait_until(lambda: _marked(tmp_path) == on[0], pump=QApplication.processEvents)
    watch.withdraw()


def test_a_reader_partway_through_the_slideshow_mark_reads_it_whole_as_it_was(tmp_path):
    on = ["landscape"]
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None, showing_on=lambda: on[0])
    mark = tmp_path / handoff.SHOWING
    as_it_was = mark.read_text(encoding="utf-8")

    with mark.open(encoding="utf-8") as partway:
        on[0] = "portrait"
        watch.renew()
        assert partway.read() == as_it_was
    watch.renew()
    assert _marked(tmp_path) == "portrait"

    with mark.open(encoding="utf-8"):
        on[0] = None
        watch.renew()
    watch.renew()
    assert _marked(tmp_path) is None
    watch.withdraw()


def test_a_window_taken_over_takes_its_slideshow_mark_down_with_its_offer(qtbot, tmp_path):
    taken = []
    watch = FunTimeWatch(tmp_path, take_over=taken.append, showing_on=lambda: "portrait")

    _takeover(tmp_path, pid=os.getpid())
    wait_until(lambda: bool(taken), pump=QApplication.processEvents)

    assert _marked(tmp_path) is None
    watch.withdraw()


def test_a_preview_marks_its_slideshow_in_the_everyday_copy_s_state_too(tmp_path):
    preview, everyday = _preview_and_production(tmp_path)

    watch = FunTimeWatch(preview, take_over=lambda session: None,
                         showing_on=lambda: "landscape", library_state_dir=everyday)

    assert _marked(everyday) == _marked(preview) == "landscape"
    watch.withdraw()


def test_a_window_showing_no_slideshow_takes_down_its_own_mark_and_leaves_another_windows(
        qtbot, tmp_path):
    on = ["portrait"]
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None, showing_on=lambda: on[0])
    on[0] = None
    watch.slideshow_moved()
    wait_until(lambda: not (tmp_path / handoff.SHOWING).exists(), pump=QApplication.processEvents)
    (tmp_path / handoff.SHOWING).write_text("3 4 landscape", encoding="utf-8")

    watch._answer_the_session()

    assert (tmp_path / handoff.SHOWING).read_text(encoding="utf-8") == "3 4 landscape"
    watch.withdraw()


def _watch_hearing_starts(state_dir, **with_):
    said = []
    return FunTimeWatch(state_dir, take_over=with_.pop("take_over", lambda session: None),
                        session_starting=said.append, **with_), said


def test_a_session_starting_beside_an_open_window_has_it_leave_the_screen(qtbot, tmp_path):
    watch, said = _watch_hearing_starts(tmp_path)

    handoff.say_a_session_is_starting(tmp_path)
    wait_until(lambda: bool(said), pump=QApplication.processEvents)

    assert said == [True]
    watch.withdraw()


def test_a_window_comes_back_once_the_start_it_left_the_screen_for_is_over(qtbot, tmp_path):
    watch, said = _watch_hearing_starts(tmp_path)
    handoff.say_a_session_is_starting(tmp_path)
    wait_until(lambda: said == [True], pump=QApplication.processEvents)

    handoff.the_start_is_over(tmp_path)
    wait_until(lambda: len(said) == 2, pump=QApplication.processEvents)

    assert said == [True, False]
    watch.withdraw()


def test_a_window_comes_back_when_the_start_dies_without_a_word(qtbot, tmp_path):
    starting = subprocess.Popen([sys._base_executable, "-c", "input()"], stdin=subprocess.PIPE)
    (tmp_path / handoff.STARTING).write_text(
        f"{starting.pid} {process_started(starting.pid)}", encoding="utf-8")
    watch, said = _watch_hearing_starts(tmp_path)
    assert said == [True]

    starting.communicate(b"\n")
    wait_until(lambda: len(said) == 2, pump=QApplication.processEvents)

    assert said == [True, False]
    watch.withdraw()


def test_a_window_taken_over_is_not_brought_back_by_the_end_of_the_start(qtbot, tmp_path):
    taken = []
    _watch, said = _watch_hearing_starts(tmp_path, take_over=taken.append)
    handoff.say_a_session_is_starting(tmp_path)
    _takeover(tmp_path, pid=os.getpid())
    wait_until(lambda: bool(taken), pump=QApplication.processEvents)

    handoff.the_start_is_over(tmp_path)
    QApplication.processEvents()

    assert False not in said


def test_a_window_handed_back_is_told_of_the_next_start_afresh(qtbot, tmp_path):
    taken = []
    watch, said = _watch_hearing_starts(tmp_path, take_over=taken.append)
    handoff.say_a_session_is_starting(tmp_path)
    _takeover(tmp_path, pid=os.getpid())
    wait_until(lambda: bool(taken), pump=QApplication.processEvents)
    said.clear()

    watch.renew()

    assert said == [True]
    assert watch.a_session_is_starting()
    watch.withdraw()


def test_a_session_that_ends_without_a_word_frees_the_device(qtbot, tmp_path):
    session = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                               stdin=subprocess.PIPE)
    said = []
    watch = FunTimeWatch(tmp_path, take_over=lambda found: None, device_claimed=said.append)
    _claim(tmp_path, pid=session.pid, created_at=process_started(session.pid))
    wait_until(lambda: said[-1] is True, pump=QApplication.processEvents)

    session.stdin.close()
    session.wait()
    wait_until(lambda: said[-1] is False, pump=QApplication.processEvents)

    watch.withdraw()


def test_a_look_at_the_files_that_hangs_leaves_the_window_answering(qapp, tmp_path, monkeypatch):
    hanging, released = threading.Event(), threading.Event()

    def a_slow_disk(state_dir, *, pid):
        if threading.current_thread() is not threading.main_thread():
            hanging.set()
            released.wait()

    monkeypatch.setattr(fun_time_watch, "take_the_takeover", a_slow_disk)
    watch = FunTimeWatch(tmp_path, take_over=lambda session: None)
    try:
        wait_until(hanging.is_set, pump=QApplication.processEvents)
    finally:
        released.set()
    watch.withdraw()
