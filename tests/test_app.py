from __future__ import annotations

import base64
import builtins
import json
import logging
import os
import runpy
import socket
import subprocess
import sys
import textwrap
import threading
from contextlib import ExitStack, closing, contextmanager, suppress
from pathlib import Path
from unittest.mock import DEFAULT, MagicMock, patch

import pytest
from app_support import loading_screen as launchers_screen
from app_support import origenerator_handoff as handoff
from app_support.testing import (
    app_id_claimed,
    exception_hooks_left_alone,
    logging_left_alone,
    no_taskbar_description,
    pinned_shortcuts_stamped,
    window_dressed,
)
from app_support.threading_utils import wait_until
from app_support.win32 import TaskbarApp
from PIL import Image
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QWidget
from shared_ui.colors import BLUE
from shared_ui.loading_relay import panel_said
from shared_ui.preview import Preview
from shared_ui.preview_taskbar import PREVIEW_LAUNCHER
from shared_ui.testing import alert_shown, brought_to_front

from origenerator import app_link, config, content, evolver_agreement, warm_gun_records
from origenerator.app import _arm_the_crash_log as unpatched_arm_the_crash_log
from origenerator.app import (
    _configure_logging,
    _init_windows_taskbar_identity,
    _open_the_loading,
    _refuse_a_library_of_its_own,
    _say_where_the_window_comes_up,
    _taskbar_identity,
    _the_preview_on_the_taskbar,
    _warm_voice_runtimes,
    main,
    resolve_comfyui_client_id,
)
from origenerator.app_state import AppState
from origenerator.boot_steps import HOSTED_BOOT_STEPS
from origenerator.branch_session import ENV_FLAG
from origenerator.comfyui_client import ComfyUIClient
from origenerator.config import STATE_DIR
from origenerator.db import Database, NewGeneration
from origenerator.fun_time_mode import TASKBAR_IDENTITY_FLAG
from origenerator.gui import off_thread
from origenerator.gui.loading_screen import loading_screen
from origenerator.gui.stylesheet import build_stylesheet
from origenerator.gui.window_monitor import the_window_on
from origenerator.inflight import in_flight_at
from origenerator.library_filing import saving_into_its_run_folder
from origenerator.opened_library import Library, reconnect_to_running_generations
from origenerator.output_places import OutputPlaces
from origenerator.workflows import WORKFLOW_REGISTRY
from tests.children import a_child_no_run_can_starve, run_python
from tests.comfyui_folders import SUITE_FOLDERS
from tests.hosted_launch import hosted_launch
from tests.loading_screens import opened_here
from tests.media_files import write_mp4_with_a_comment_tag

COMFYUI_DIR = Path("C:/x/ComfyUIApp/ComfyUI")
REPO_ROOT = Path(__file__).resolve().parent.parent


def test_configuring_logging_routes_what_qt_says_into_the_log(monkeypatch, tmp_path):
    installed = []
    monkeypatch.setattr("origenerator.qt_messages.install_qt_message_logging",
                        lambda: installed.append(True))

    with logging_left_alone():
        _configure_logging(tmp_path)

    assert installed == [True], (
        "a hosted launch's stderr goes nowhere and faulthandler cannot see a fail-fast abort, "
        "so what Qt says on its way down reaches the app's own log or nothing")


def test_the_log_is_the_root_loggers_so_the_shared_libraries_write_to_it_too(monkeypatch, tmp_path):
    monkeypatch.setattr("origenerator.qt_messages.install_qt_message_logging", lambda: None)

    with logging_left_alone() as configure, exception_hooks_left_alone():
        _configure_logging(tmp_path)

    assert configure.call_args.args == ("", tmp_path / "origenerator.log"), (
        "the family's rotating file log, on the root logger so the siblings' lines land in it too")


def test_a_log_file_that_cannot_be_opened_still_leaves_the_console(monkeypatch, tmp_path):
    monkeypatch.setattr("origenerator.qt_messages.install_qt_message_logging", lambda: None)
    to_the_console = []
    monkeypatch.setattr("logging.basicConfig", lambda **how: to_the_console.append(how))

    with logging_left_alone() as configure, exception_hooks_left_alone():
        configure.side_effect = OSError("the log file cannot be opened")
        _configure_logging(tmp_path)

    assert len(to_the_console) == 1, (
        "console logging still works if the file cannot be opened")


def test_an_error_nothing_catches_is_logged_and_the_app_keeps_running(tmp_path):
    state = tmp_path / "state"
    child = textwrap.dedent(f"""
        import sys
        from pathlib import Path
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from origenerator.app import _configure_logging
        app = QApplication(sys.argv[:1])
        _configure_logging(Path({str(state)!r}))
        def go_wrong():
            raise RuntimeError("an invented error no handler expects")
        QTimer.singleShot(0, go_wrong)
        QTimer.singleShot(100, app.quit)
        app.exec()
        print("still running", flush=True)
    """)
    ran = run_python(["-c", child], env=os.environ | {"QT_QPA_PLATFORM": "offscreen"})

    assert "still running" in ran.stdout, ran.stdout + ran.stderr
    logged = (state / "origenerator.log").read_text(encoding="utf-8")
    assert "an invented error no handler expects" in logged


def test_a_close_leaves_pyqts_own_cleanup_nothing_to_delete(tmp_path):
    said = tmp_path / "owned when the application went.json"

    _opened_and_closed_for_real("tests.real_close", said, tmp_path / "state")

    assert json.loads(said.read_text(encoding="utf-8")) == {}, (
        "as the QApplication's own wrapper is freed, PyQt deletes every QObject Python still "
        "owns while it walks sip's map of wrappers, and a deletion that makes enough new "
        "wrappers has sip rebuild that map under the walk, which then reads the memory it let "
        "go of; whether that faults depends on what the heap did with that memory, so what is "
        "held here is that nothing is left for the walk")


def _opened_and_closed_for_real(child: str, said: Path, state: Path) -> None:
    away_from_the_production_library = {
        name: value for name, value in os.environ.items() if name != ENV_FLAG}
    ran = run_python(
        ["-m", child, str(said)],
        env=away_from_the_production_library | {
            "QT_QPA_PLATFORM": "offscreen", "ORIGENERATOR_STATE_DIR": str(state)},
        logs=[state / "origenerator.log", state / "origenerator_crash.log"])
    assert ran.returncode == 0, ran.stdout + ran.stderr


def test_a_close_puts_the_window_away_before_comfyui_is_handed_the_queue(tmp_path):
    said = tmp_path / "when.json"

    _opened_and_closed_for_real("tests.real_close_handing_over", said, tmp_path / "state")

    when = json.loads(said.read_text(encoding="utf-8"))
    (asked_to_close,), (went,) = when["asked_to_close"], when["went"]
    asked_once_closing = [asked for asked in when["asked"] if asked > asked_to_close]
    assert asked_once_closing
    assert all(asked > went for asked in asked_once_closing), (
        "handing ComfyUI the queue can take many seconds, and a window still on screen meanwhile "
        "is a window frozen solid")


def test_a_video_the_app_opens_leaves_none_of_its_tags_in_its_output_or_its_log(tmp_path):
    tag = "an invented sentence standing in for a prompt"
    video = write_mp4_with_a_comment_tag(tmp_path / "scene one.mp4", tag)
    state = tmp_path / "state"
    child = textwrap.dedent(f"""
        import sys
        from pathlib import Path
        from PySide6.QtCore import QTimer, QUrl
        from PySide6.QtMultimedia import QMediaPlayer
        from PySide6.QtWidgets import QApplication
        from origenerator.app import _configure_logging
        app = QApplication(sys.argv[:1])
        _configure_logging(Path({str(state)!r}))
        Funestra = QMediaPlayer()
        opened = (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.InvalidMedia)
        Funestra.mediaStatusChanged.connect(lambda status: status in opened and app.quit())
        Funestra.setSource(QUrl.fromLocalFile({str(video)!r}))
        QTimer.singleShot(60_000, app.quit)
        app.exec()
        print("finished with", Funestra.mediaStatus().name, flush=True)
    """)
    rules_of_its_own = {"QT_LOGGING_RULES", "QT_LOGGING_CONF", "QT_FFMPEG_DEBUG"}
    env = {k: v for k, v in os.environ.items() if k not in rules_of_its_own} | {
        "QT_QPA_PLATFORM": "offscreen", "QT_MEDIA_BACKEND": "ffmpeg"}
    # FFmpeg's default log callback prints to stderr, so the readout is read from a child.
    ran = run_python(["-c", child], env=env)

    assert "finished with LoadedMedia" in ran.stdout, ran.stdout + ran.stderr
    written = ran.stdout + ran.stderr + (state / "origenerator.log").read_text(encoding="utf-8")
    assert tag not in written, (
        "the launcher keeps the app's stdout and stderr in its log, and Qt's Funestra had FFmpeg "
        "print a readout of every video it opened there, each of its tags included, a "
        "generated video's embedded prompt among them")


@pytest.fixture(autouse=True)
def _keep_test_boots_out_of_the_checkouts_crash_log(monkeypatch):
    monkeypatch.setattr("origenerator.app._arm_the_crash_log", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _a_boot_leaves_the_suites_own_error_hooks_in_place():
    """pytest sets its thread hook once per run, so a boot that put the app's in
    its place would hide every later test's thread errors in a log."""
    with exception_hooks_left_alone():
        yield


def _the_copies(monkeypatch, claim, *, closing=False):
    copies = MagicMock()
    copies.claim_the_library.return_value = claim
    copies.one_is_closing.return_value = closing
    copies.claim_the_library_if_asked_to_end_the_other.return_value = None
    monkeypatch.setattr("origenerator.single_instance.Copies", MagicMock(return_value=copies))
    return copies


@pytest.fixture(autouse=True)
def _each_boot_finds_the_library_free(monkeypatch):
    _the_copies(monkeypatch, MagicMock())


def test_warming_the_voice_runtimes_reaches_for_both_and_survives_any_install(monkeypatch):
    # ctranslate2 and onnxruntime import cleanly only before Qt; a broken install raises OSError, not ImportError.
    real_import = builtins.__import__
    asked = []

    def recording(name, *args, **kwargs):
        asked.append(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", recording)
    _warm_voice_runtimes()

    assert {"ctranslate2", "onnxruntime"} <= set(asked)

    def broken(name, *args, **kwargs):
        if name in ("onnxruntime", "ctranslate2"):
            raise OSError("DLL initialization routine failed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", broken)
    _warm_voice_runtimes()


def test_resolve_client_id_mints_and_persists_when_absent(tmp_path):
    path = tmp_path / "ui.json"
    client_id = resolve_comfyui_client_id(AppState(path))

    assert client_id
    assert AppState(path).get("comfyui_client_id") == client_id


def test_resolve_client_id_reuses_the_persisted_value(tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("comfyui_client_id", "existing-id")

    assert resolve_comfyui_client_id(state) == "existing-id"


def test_resolve_client_id_replaces_a_non_string_value(tmp_path):
    state = AppState(tmp_path / "ui.json")
    state.set("comfyui_client_id", 12345)

    client_id = resolve_comfyui_client_id(state)

    assert isinstance(client_id, str)
    assert client_id


def test_client_id_is_stable_across_launches(tmp_path, qtbot):
    path = tmp_path / "ui.json"
    first = ComfyUIClient(client_id=resolve_comfyui_client_id(AppState(path)), folders=SUITE_FOLDERS)
    second = ComfyUIClient(client_id=resolve_comfyui_client_id(AppState(path)), folders=SUITE_FOLDERS)

    assert first.client_id == second.client_id


def test_init_windows_taskbar_identity_sets_aumid_and_stamps_only_the_pin_named_origenerator_in_full():
    with patch("origenerator.app.sys.platform", "win32"), \
         app_id_claimed() as mock_set_id, \
         pinned_shortcuts_stamped(return_value={}) as mock_stamp:
        _init_windows_taskbar_identity(None, None)

    mock_set_id.assert_called_once_with("Origenerator")
    mock_stamp.assert_called_once_with("Origenerator", ["Origenerator"])


def test_a_pin_windows_will_not_stamp_is_logged_and_the_launch_goes_on(caplog):
    refused = {Path("C:/pins/Origenerator.lnk"): OSError("IPersistFile::Save failed")}
    with patch("origenerator.app.sys.platform", "win32"), \
         app_id_claimed(), \
         pinned_shortcuts_stamped(return_value=refused), \
         caplog.at_level(logging.WARNING):
        _init_windows_taskbar_identity(None, None)

    assert "Could not stamp AppUserModelID" in caplog.text


def test_a_preview_claims_a_taskbar_button_of_its_own_and_leaves_the_pin_to_the_live_app():
    with patch("origenerator.app.sys.platform", "win32"), \
         app_id_claimed() as mock_set_id, \
         pinned_shortcuts_stamped(return_value={}) as mock_stamp:
        _init_windows_taskbar_identity(None, Preview(feature=None))

    mock_set_id.assert_called_once_with("Origenerator.Preview")
    mock_stamp.assert_called_once_with("Origenerator", ["Origenerator"])


def test_init_windows_taskbar_identity_noop_off_windows():
    with patch("origenerator.app.sys.platform", "linux"), \
         app_id_claimed() as mock_set_id, \
         pinned_shortcuts_stamped() as mock_stamp:
        _init_windows_taskbar_identity(None, None)

    mock_set_id.assert_not_called()
    mock_stamp.assert_not_called()


def test_main_shows_loading_screen_during_boot_and_takes_it_down_after_window(qapp):
    events = []

    loading = MagicMock()
    loading.accept.side_effect = lambda: events.append("loading.accept")

    window = MagicMock()
    window.show.side_effect = lambda: events.append("window.show")

    with patch("origenerator.app._init_windows_taskbar_identity"), \
         patch("origenerator.app._taskbar_identity", return_value=None), \
         patch("origenerator.gui.loading_screen.loading_screen",
               side_effect=lambda *a, **k: events.append("loading opened") or loading), \
         patch("origenerator.gui.core.Core", return_value=window), \
         patch("origenerator.comfyui_launcher.ensure_comfyui_server"), \
         patch("origenerator.app_state.AppState"), \
         patch("origenerator.db.Database"), \
         patch("origenerator.trash.Trash"), \
         patch("origenerator.importer.import_comfyui_output", return_value=0), \
         patch("origenerator.importer.merge_video_sidecar_rows", return_value=0), \
         patch("origenerator.importer.backfill_import_workflows", return_value=0), \
         patch("origenerator.importer.backfill_shared_thumbnails", return_value=0), \
         patch("origenerator.comfyui_client.ComfyUIClient"), \
         patch("PySide6.QtWidgets.QApplication.exec", return_value=0):
        assert main([]) == 0

    assert events == ["loading opened", "window.show", "loading.accept"]
    statuses = " ".join(str(c.args[0]) for c in loading.say.call_args_list)
    assert "ComfyUI server" in statuses


def test_the_taskbar_identity_is_claimed_before_any_window_exists(qapp):
    events = []

    def built(event):
        return MagicMock(side_effect=lambda *a, **k: events.append(event) or MagicMock())

    with _a_faked_boot([], **{
        "origenerator.app._init_windows_taskbar_identity": built("identity claimed"),
        "origenerator.app._say_what_evolver_no_longer_agrees_with": built("a warning could open"),
        "origenerator.gui.loading_screen.loading_screen": built("loading screen opened"),
        "origenerator.gui.core.Core": built("window built"),
    }):
        assert main([]) == 0

    assert events == ["identity claimed", "a warning could open", "loading screen opened",
                      "window built"], (
        "the launch claims the taskbar identity before any window exists, a warning box before "
        "the loading screen included")


def test_the_loading_screen_wears_the_taskbar_button_the_apps_windows_wear(qapp, tmp_path):
    button = TaskbarApp("Origenerator - preview of the example", tmp_path / "preview.ico",
                        "example relaunch command")
    screens = []

    with patch("origenerator.gui.loading_screen.LoadingProcess.open",
               side_effect=opened_here(screens)):
        _open_the_loading(None, qapp, MagicMock(), None,
                          MagicMock(wearing=("Example.App", button)))

    assert screens[0].wearing == ("Example.App", button)


def test_a_loading_screen_with_no_taskbar_identity_to_wear_wears_none(qapp):
    screens = []

    with patch("origenerator.gui.loading_screen.LoadingProcess.open",
               side_effect=opened_here(screens)):
        _open_the_loading(None, qapp, MagicMock(), None, None)

    assert screens[0].wearing == (None, None)


def _real_loading_screens(screens):
    return {"origenerator.gui.loading_screen.loading_screen": loading_screen,
            "origenerator.gui.loading_screen.LoadingProcess.open": opened_here(screens)}


def _saved_from(window: QWidget, tmp_path) -> AppState:
    window.show()
    state = AppState(tmp_path / "ui.json")
    state.set("window_geometry", base64.b64encode(bytes(window.saveGeometry())).decode("ascii"))
    window.close()
    return state


def test_a_launch_from_its_launcher_tells_its_loading_screen_the_monitor_its_window_comes_back_on(
        qapp, tmp_path, monkeypatch):
    place = launchers_screen.MeetingPlace(tmp_path / "screen", ())
    monkeypatch.setenv(launchers_screen.FOLDER, str(place.folder))
    window = QWidget()
    state = _saved_from(window, tmp_path)

    with _a_faked_boot([], **{"origenerator.app_state.AppState": lambda path: state}):
        assert main([]) == 0

    assert place.where_the_app_comes_up() == the_window_on(window.screen())


def test_a_launch_with_no_window_saved_has_its_loading_screen_forget_the_monitor_said_before(
        qapp, tmp_path, monkeypatch):
    place = launchers_screen.MeetingPlace(tmp_path / "screen", ())
    place.say_where_the_app_comes_up(launchers_screen.AppWindow(kept_on=(2560, 3, 1440, 3440)))
    monkeypatch.setenv(launchers_screen.FOLDER, str(place.folder))

    with _a_faked_boot([], **{"origenerator.app_state.AppState": lambda path: AppState(tmp_path / "ui.json")}):
        assert main([]) == 0

    assert place.where_the_app_comes_up() == launchers_screen.AppWindow()


def test_the_window_is_handed_where_the_next_launchs_loading_screen_meets_it(qapp, tmp_path, monkeypatch):
    place = launchers_screen.MeetingPlace(tmp_path / "screen", ())
    monkeypatch.setenv(launchers_screen.FOLDER, str(place.folder))
    window = MagicMock()

    with _a_faked_boot([], **{"origenerator.gui.core.Core": window}):
        assert main([]) == 0

    assert window.call_args.kwargs["launch"].next_launch == place


def test_a_launch_inside_a_fun_time_session_tells_no_loading_screen_anything(qapp, tmp_path, monkeypatch):
    place = launchers_screen.MeetingPlace(tmp_path / "screen", ())
    monkeypatch.setenv(launchers_screen.FOLDER, str(place.folder))
    _saved_from(QWidget(), tmp_path).save()

    next_launch = _say_where_the_window_comes_up(MagicMock(), tmp_path / "ui.json")

    assert (next_launch, place.where_the_app_comes_up()) == (None, None)


def test_a_finished_launch_takes_its_loading_screen_down(qapp):
    screens = []

    with _a_faked_boot([], **_real_loading_screens(screens)):
        assert main([]) == 0

    assert not screens[0].isVisible()


def test_a_launch_canceled_partway_finishes_the_step_in_hand_and_opens_nothing(qapp):
    screens = []
    ran = []
    window = MagicMock()

    def reconnect_then_cancel(*args, **kwargs):
        ran.append("reconcile_in_flight")
        screens[0].reject()
        return 0

    with _a_faked_boot(ran, passes={"reconcile_in_flight": MagicMock(side_effect=reconnect_then_cancel)},
                       **_real_loading_screens(screens),
                       **{"origenerator.gui.core.Core": window}):
        assert main([]) == 0

    assert ran[-1] == "reconcile_in_flight"
    window.assert_not_called()


def _canceled_while_reconnecting(screens):
    def reconnect_then_cancel(*args, **kwargs):
        screens[0].reject()
        return 0

    return {"reconcile_in_flight": MagicMock(side_effect=reconnect_then_cancel)}


def test_a_canceled_launch_takes_its_loading_screen_down(qapp):
    screens = []

    with _a_faked_boot([], passes=_canceled_while_reconnecting(screens),
                       **_real_loading_screens(screens)):
        assert main([]) == 0

    assert not screens[0].isVisible()


def test_a_canceled_launch_keeps_its_loading_screen_up_until_it_has_let_go_of_comfyui(qapp):
    screens = []
    seen = []
    client = MagicMock()
    client.wait.side_effect = lambda ms: seen.append(
        "screen up" if screens[0].isVisible() else "screen down")

    with _a_faked_boot([], passes=_canceled_while_reconnecting(screens),
                       **_real_loading_screens(screens),
                       **{"origenerator.comfyui_client.ComfyUIClient": MagicMock(return_value=client)}):
        assert main([]) == 0

    assert seen == ["screen up"]


def test_a_canceled_launch_lets_go_of_the_library_once_it_has_let_go_of_comfyui(
        qapp, monkeypatch):
    screens = []
    events = []
    claim = MagicMock()
    claim.let_go.side_effect = lambda: events.append("let go")
    _the_copies(monkeypatch, claim)
    client = MagicMock()
    client.wait.side_effect = lambda ms: events.append("disconnected")

    with _a_faked_boot([], passes=_canceled_while_reconnecting(screens),
                       **_real_loading_screens(screens),
                       **{"origenerator.comfyui_client.ComfyUIClient": MagicMock(return_value=client)}):
        assert main([]) == 0

    assert events == ["disconnected", "let go"]


def test_a_canceled_launch_says_in_the_log_that_it_ended_there(qapp):
    screens = []
    logger = MagicMock()

    with _a_faked_boot([], passes=_canceled_while_reconnecting(screens),
                       **_real_loading_screens(screens),
                       **{"origenerator.app._configure_logging": MagicMock(return_value=logger)}):
        assert main([]) == 0

    assert "Loading canceled from the loading screen" in [
        said.args[0] for said in logger.info.call_args_list]


def test_a_canceled_launch_takes_back_its_offer_to_fun_time(qapp, monkeypatch, tmp_path):
    own, everyday = tmp_path / "preview" / "state", tmp_path / "everyday" / "state"
    monkeypatch.setattr(config, "STATE_DIR", own)
    monkeypatch.setattr(config, "LIBRARY_STATE_DIR", everyday)
    screens = []

    with _a_faked_boot([], passes=_canceled_while_reconnecting(screens),
                       **_real_loading_screens(screens)):
        assert main([]) == 0

    assert not (own / handoff.OFFER).exists()
    assert not (everyday / handoff.OFFER).exists()


def test_a_launch_canceled_once_connected_to_comfyui_disconnects(qapp):
    screens = []
    client = MagicMock()
    def reject_the_screen_by_then_up():
        screens[0].reject()

    client.start.side_effect = reject_the_screen_by_then_up

    with _a_faked_boot([], **_real_loading_screens(screens),
                       **{"origenerator.comfyui_client.ComfyUIClient": MagicMock(return_value=client)}):
        assert main([]) == 0

    client.stop.assert_called_once_with()
    client.wait.assert_called_once()


def test_a_window_built_while_the_launch_was_canceled_is_put_away_unseen_as_a_quit_would(qapp):
    screens = []
    window = MagicMock()
    quit_through_the_loop = MagicMock()

    def built_as_the_cancel_comes_in(*args, **kwargs):
        screens[0].reject()
        return window

    with _a_faked_boot([], **_real_loading_screens(screens), **{
        "origenerator.gui.core.Core":
            MagicMock(side_effect=built_as_the_cancel_comes_in),
        "origenerator.app._run_the_loop_only_to_quit": quit_through_the_loop,
    }):
        assert main([]) == 0

    window.show.assert_not_called()
    window.close.assert_called_once_with()
    quit_through_the_loop.assert_called_once_with(qapp)


def _a_freeze_watch_saying_what_it_arms(events):
    freeze_watch = MagicMock()
    freeze_watch.end_the_process_if_the_close_sticks.side_effect = (
        lambda: events.append("armed to end the process"))
    freeze_watch.end_the_process_if_the_hand_over_sticks.side_effect = (
        lambda: events.append("armed to end the hand-over"))
    return freeze_watch


def _a_window_saying_when_it_hands_comfyui_its_work(events):
    window = MagicMock()
    window.hand_comfyui_what_runs_while_closed.side_effect = (
        lambda: events.append("handed ComfyUI its work"))
    return window


def test_a_window_put_away_unseen_ends_the_process_if_its_quit_sticks(qapp, monkeypatch):
    crash_log = object()
    monkeypatch.setattr("origenerator.app._arm_the_crash_log", lambda *a, **k: crash_log)
    screens = []
    events = []

    def built_as_the_cancel_comes_in(*args, **kwargs):
        screens[0].reject()
        return _a_window_saying_when_it_hands_comfyui_its_work(events)

    with _a_faked_boot([], **_real_loading_screens(screens), **{
        "origenerator.gui.core.Core":
            MagicMock(side_effect=built_as_the_cancel_comes_in),
        "origenerator.freeze_watch.watch_the_window":
            MagicMock(return_value=_a_freeze_watch_saying_what_it_arms(events)),
        "origenerator.app._run_the_loop_only_to_quit":
            MagicMock(side_effect=lambda app: events.append("quitting")),
    }):
        assert main([]) == 0

    assert events == ["armed to end the process", "quitting", "armed to end the hand-over",
                      "handed ComfyUI its work", "armed to end the process"]


def test_handing_comfyui_its_work_after_the_window_goes_has_a_deadline_of_its_own(
        qapp, monkeypatch):
    monkeypatch.setattr("origenerator.app._arm_the_crash_log", lambda *a, **k: object())
    events = []

    with _a_faked_boot([], **{
        "origenerator.gui.core.Core":
            MagicMock(return_value=_a_window_saying_when_it_hands_comfyui_its_work(events)),
        "origenerator.freeze_watch.watch_the_window":
            MagicMock(return_value=_a_freeze_watch_saying_what_it_arms(events)),
    }):
        assert main([]) == 0

    assert events == ["armed to end the hand-over", "handed ComfyUI its work",
                      "armed to end the process"]


def test_the_loop_run_only_to_quit_lets_go_of_everything_that_waits_on_a_quit():
    child = textwrap.dedent("""
        import sys
        from PySide6.QtWidgets import QApplication
        from origenerator.app import _run_the_loop_only_to_quit
        app = QApplication(sys.argv[:1])
        app.aboutToQuit.connect(lambda: print("the Funestra let go", flush=True))
        _run_the_loop_only_to_quit(app)
        print("the loop returned", flush=True)
    """)
    ran = run_python(["-c", child], env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})

    assert ran.stdout.splitlines() == ["the Funestra let go", "the loop returned"], ran.stderr


def test_main_fronts_the_window_after_the_splash_is_gone(qapp):
    """Windows passes a closing window's activation to the next window in the Z-order."""
    events = []

    loading = MagicMock()
    loading.accept.side_effect = lambda: events.append("loading.accept")

    window = MagicMock()
    window.show.side_effect = lambda: events.append("window.show")

    with patch("origenerator.app._init_windows_taskbar_identity"), \
         patch("origenerator.app._taskbar_identity", return_value=None), \
         patch("origenerator.gui.loading_screen.loading_screen", return_value=loading), \
         patch("origenerator.gui.core.Core", return_value=window), \
         brought_to_front(side_effect=lambda w: events.append(
                   "front:window" if w is window else "front:something else")), \
         patch("origenerator.comfyui_launcher.ensure_comfyui_server"), \
         patch("origenerator.app_state.AppState"), \
         patch("origenerator.db.Database"), \
         patch("origenerator.trash.Trash"), \
         patch("origenerator.importer.import_comfyui_output", return_value=0), \
         patch("origenerator.importer.merge_video_sidecar_rows", return_value=0), \
         patch("origenerator.importer.backfill_import_workflows", return_value=0), \
         patch("origenerator.importer.backfill_shared_thumbnails", return_value=0), \
         patch("origenerator.comfyui_client.ComfyUIClient"), \
         patch("PySide6.QtWidgets.QApplication.exec", return_value=0):
        assert main([]) == 0

    assert events == ["window.show", "loading.accept", "front:window"]


def test_a_hard_crash_writes_a_python_stack_to_the_state_dir(tmp_path):
    state = tmp_path / "state"
    child = textwrap.dedent(f"""
        import logging, sys
        sys.path.insert(0, {str(Path.cwd())!r})
        from pathlib import Path
        from origenerator.app import _arm_the_crash_log
        _arm_the_crash_log(Path({str(state)!r}), logging.getLogger("t"))
        def the_frame_that_died():
            import faulthandler
            faulthandler._sigsegv()
        the_frame_that_died()
    """)
    run_python(["-c", child])

    written = (state / "origenerator_crash.log").read_text(encoding="utf-8")
    assert "launched" in written
    assert "the_frame_that_died" in written


def test_a_crash_while_a_video_shows_names_the_item_it_was_showing(tmp_path):
    state = tmp_path / "state"
    child = textwrap.dedent(f"""
        import logging, os, sys
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        sys.path.insert(0, {str(Path.cwd())!r})
        from pathlib import Path
        from PySide6.QtWidgets import QApplication
        from origenerator.app import _arm_the_crash_log
        from origenerator.gui.viewport import Viewport
        _arm_the_crash_log(Path({str(state)!r}), logging.getLogger("t"))
        app = QApplication([])
        viewport = Viewport()
        viewport.show_video(Path({str(tmp_path / "video one.mp4")!r}), "item-one")
        viewport.show_video(Path({str(tmp_path / "video two.mp4")!r}), "item-two")
        import faulthandler
        faulthandler._sigabrt()
    """)
    run_python(["-c", child])

    written = (state / "origenerator_crash.log").read_text(encoding="utf-8")
    crash = written.index("Fatal Python error")
    assert written.rindex("item-two", 0, crash) > written.rindex("item-one", 0, crash)


def test_the_crash_log_keeps_what_earlier_runs_left(tmp_path):
    state = tmp_path / "state"
    state.mkdir(parents=True)
    (state / "origenerator_crash.log").write_text("older run\n", encoding="utf-8")

    unpatched_arm_the_crash_log(state, logging.getLogger("t"))

    assert "older run" in (state / "origenerator_crash.log").read_text(encoding="utf-8")


def test_an_unwritable_state_dir_costs_the_log_and_nothing_else(tmp_path):
    assert unpatched_arm_the_crash_log(tmp_path / "nope" / "\0bad", logging.getLogger("t")) is None


def test_arming_the_crash_log_hands_back_the_log_a_freeze_is_written_to(tmp_path):
    crash_log = unpatched_arm_the_crash_log(tmp_path, logging.getLogger("t"))

    assert Path(crash_log.name) == tmp_path / "origenerator_crash.log"
    assert not crash_log.closed


def test_the_window_is_watched_before_the_app_runs(qapp, monkeypatch):
    events = []
    crash_log = object()
    monkeypatch.setattr("origenerator.app._arm_the_crash_log", lambda *a, **k: crash_log)
    watch_the_window = MagicMock(
        side_effect=lambda app, log: events.append(("watching", app, log)))

    with _a_faked_boot([], **{
        "origenerator.freeze_watch.watch_the_window": watch_the_window,
        "PySide6.QtWidgets.QApplication.exec": MagicMock(
            side_effect=lambda: events.append("running") or 0),
    }):
        assert main([]) == 0

    assert events == [("watching", qapp, crash_log), "running"]


def test_main_connects_the_client_under_the_persisted_id(qapp):
    with patch("origenerator.app._init_windows_taskbar_identity"), \
         patch("origenerator.app._taskbar_identity", return_value=None), \
         patch("origenerator.gui.loading_screen.loading_screen"), \
         patch("origenerator.gui.core.Core"), \
         patch("origenerator.comfyui_launcher.ensure_comfyui_server"), \
         patch("origenerator.app_state.AppState"), \
         patch("origenerator.app.resolve_comfyui_client_id", return_value="persisted-id"), \
         patch("origenerator.db.Database"), \
         patch("origenerator.trash.Trash"), \
         patch("origenerator.importer.import_comfyui_output", return_value=0), \
         patch("origenerator.importer.merge_video_sidecar_rows", return_value=0), \
         patch("origenerator.importer.backfill_import_workflows", return_value=0), \
         patch("origenerator.importer.backfill_shared_thumbnails", return_value=0), \
         patch("origenerator.comfyui_client.ComfyUIClient") as mock_client, \
         patch("PySide6.QtWidgets.QApplication.exec", return_value=0):
        assert main([]) == 0

    assert mock_client.call_args.kwargs["client_id"] == "persisted-id"


def test_taskbar_identity_override_skips_the_pinned_shortcut_stamp():
    with patch("origenerator.app.sys.platform", "win32"), \
         app_id_claimed() as mock_set_id, \
         pinned_shortcuts_stamped() as mock_stamp:
        _init_windows_taskbar_identity("FunTime.App", None)

    mock_set_id.assert_called_once_with("FunTime.App")
    assert mock_stamp.call_args_list == [], (
        "the pinned shortcut belongs to the standalone launch and must keep activating that one")


def test_a_taskbar_identity_windows_refuses_still_stamps_the_pin():
    with (patch("origenerator.app.sys.platform", "win32"),
          app_id_claimed() as mock_set_id,
          pinned_shortcuts_stamped() as mock_stamp):
        mock_set_id.side_effect = OSError("refused")
        _init_windows_taskbar_identity(None, None)

    assert mock_stamp.call_count == 1, (
        "the pin is the standalone launch's own, and goes on activating it whatever became of the "
        "process's identity")


def test_a_preview_is_named_on_its_taskbar_button_by_the_feature_it_demos(tmp_path):
    app = _the_preview_on_the_taskbar(Preview(feature="the new seed row"), tmp_path)

    assert app.name == "Origenerator — preview of the new seed row"
    assert app.icon == tmp_path / "preview_icon.ico"
    assert app.icon.is_file()
    assert app.relaunch == f'wscript.exe "{REPO_ROOT / PREVIEW_LAUNCHER}"'


def test_the_live_app_leaves_its_button_to_its_pinned_shortcut(tmp_path):
    assert _the_preview_on_the_taskbar(None, tmp_path) is None


def test_a_hosted_boot_shows_every_window_under_the_sessions_taskbar_button(qapp):
    worn = []
    built = MagicMock()

    with window_dressed(side_effect=lambda hwnd, app_id, app: worn.append(app_id)), no_taskbar_description():
        with _a_faked_boot([], **{
            "origenerator.app._taskbar_identity": _taskbar_identity,
            "origenerator.gui.core.Core": built,
        }):
            assert main(hosted_launch(**{"--taskbar-identity": "FunTime.App.Preview"})) == 0

        window = QWidget()
        try:
            window.show()

            assert worn == ["FunTime.App.Preview"]
        finally:
            window.close()



def test_main_in_fun_time_mode_parks_the_window_and_threads_the_session(qapp):
    window = _a_window_whose_satellites_are_served()
    with patch("origenerator.app._init_windows_taskbar_identity"), \
         patch("origenerator.app._taskbar_identity", return_value=None), \
         patch("origenerator.gui.loading_screen.loading_screen"), \
         patch("origenerator.gui.core.Core",
               return_value=window) as mock_window, \
         patch("origenerator.comfyui_launcher.ensure_comfyui_server"), \
         patch("origenerator.app_state.AppState"), \
         patch("origenerator.db.Database"), \
         patch("origenerator.trash.Trash"), \
         patch("origenerator.importer.import_comfyui_output", return_value=0), \
         patch("origenerator.importer.merge_video_sidecar_rows", return_value=0), \
         patch("origenerator.importer.backfill_import_workflows", return_value=0), \
         patch("origenerator.importer.backfill_shared_thumbnails", return_value=0), \
         patch("origenerator.comfyui_client.ComfyUIClient"), \
         patch("PySide6.QtWidgets.QApplication.exec", return_value=0):
        assert main(hosted_launch(**{"--x": "5", "--y": "6", "--width": "700", "--height": "900"})) == 0

    session = mock_window.call_args.kwargs["fun_time"]
    assert (session.main_rect.x, session.main_rect.y) == (5, 6)
    assert (window.showMinimized.call_count, window.show.call_count) == (1, 0), (
        "parked until the session's own mode switch restores it: the session may be in Kino "
        "mode, where coming up over the Random Faves Browser is wrong")


def test_a_boot_hosted_in_the_headset_is_not_parked(qapp, tmp_path):
    window = MagicMock()

    with _a_faked_boot([], **{
        "origenerator.gui.core.Core": MagicMock(return_value=window),
    }):
        assert main(hosted_launch(headset=True, **{
            "--frames-file": str(tmp_path / "frame.bin"),
            "--input-file": str(tmp_path / "input.txt"),
        })) == 0

    assert not window.showMinimized.called, (
        "the room shows this window's frame there, and Qt draws nothing for a window Windows "
        "has unmapped: parked, it would hand over an empty frame")


def test_main_in_fun_time_mode_shows_no_splash(qapp):
    with patch("origenerator.app._init_windows_taskbar_identity"), \
         patch("origenerator.app._taskbar_identity", return_value=None), \
         patch("origenerator.gui.loading_screen.loading_screen") as mock_loading, \
         patch("origenerator.gui.core.Core"), \
         patch("origenerator.comfyui_launcher.ensure_comfyui_server"), \
         patch("origenerator.app_state.AppState"), \
         patch("origenerator.db.Database"), \
         patch("origenerator.trash.Trash"), \
         patch("origenerator.importer.import_comfyui_output", return_value=0), \
         patch("origenerator.importer.merge_video_sidecar_rows", return_value=0), \
         patch("origenerator.importer.backfill_import_workflows", return_value=0), \
         patch("origenerator.importer.backfill_shared_thumbnails", return_value=0), \
         patch("origenerator.comfyui_client.ComfyUIClient"), \
         patch("PySide6.QtWidgets.QApplication.exec", return_value=0):
        assert main(hosted_launch(**{"--x": "5", "--y": "6", "--width": "700", "--height": "900"})) == 0

    assert mock_loading.call_count == 0, (
        "the session's own loading screen owns the boot's feedback, and an always-on-top "
        "splash of this app's can outlive the session's reveal and sit over one of its "
        "Funestras")


def test_a_standalone_boot_watches_for_a_fun_time_session_until_it_quits(
        qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LIBRARY_STATE_DIR", tmp_path / "production" / "state")
    window = MagicMock()
    watch = MagicMock()
    with _a_faked_boot([], **{
        "origenerator.gui.core.Core": MagicMock(return_value=window),
        "origenerator.gui.fun_time_watch.FunTimeWatch": watch,
    }):
        assert main([]) == 0

    watch.assert_called_once_with(STATE_DIR, take_over=window.become_hosted,
                                  device_claimed=window.the_session_has_the_device,
                                  session_starting=window.a_session_is_starting,
                                  showing_on=window.slideshow_showing_on,
                                  library_state_dir=tmp_path / "production" / "state")
    watch.return_value.withdraw.assert_called_once_with()


def test_a_standalone_boot_offers_its_window_to_fun_time_before_building_it(
        qapp, monkeypatch, tmp_path):
    production = tmp_path / "production" / "state"
    monkeypatch.setattr(config, "LIBRARY_STATE_DIR", production)
    events = []

    with _a_faked_boot([], **{
        "app_support.origenerator_handoff.offer_this_process":
            MagicMock(side_effect=lambda *state_dirs, starting: events.append(
                ("offered", state_dirs, starting))),
        "origenerator.gui.core.Core":
            MagicMock(side_effect=lambda *a, **k: events.append("built") or MagicMock()),
    }):
        assert main([]) == 0

    assert events == [("offered", (STATE_DIR, production), True), "built"]


def test_a_boot_fun_time_launched_offers_its_window_to_nobody(qapp):
    offered = MagicMock()

    with _a_faked_boot([], **{
            "app_support.origenerator_handoff.offer_this_process": offered}):
        assert main(hosted_launch(**{"--x": "5", "--y": "6", "--width": "700", "--height": "900"})) == 0

    offered.assert_not_called()


def test_a_boot_fun_time_launched_leaves_what_is_in_front_to_the_session(qapp):
    window = MagicMock()
    fronted = MagicMock()

    with _a_faked_boot([], **{
        "origenerator.gui.core.Core": MagicMock(return_value=window),
        "shared_ui.foreground.bring_to_front": fronted,
    }):
        assert main(hosted_launch(**{"--x": "5", "--y": "6", "--width": "700", "--height": "900"})) == 0

    assert window not in [fronting.args[0] for fronting in fronted.call_args_list]


def test_a_window_a_session_took_while_it_was_being_built_is_neither_shown_nor_brought_forward(
        qapp):
    watch = MagicMock()
    watch.return_value.stands_its_offer.return_value = False
    window = MagicMock()
    fronted = MagicMock()

    with _a_faked_boot([], **{
        "origenerator.gui.fun_time_watch.FunTimeWatch": watch,
        "origenerator.gui.core.Core": MagicMock(return_value=window),
        "shared_ui.foreground.bring_to_front": fronted,
    }):
        assert main([]) == 0

    window.show.assert_not_called()
    assert window not in [fronting.args[0] for fronting in fronted.call_args_list]


def test_a_window_built_while_a_session_starts_is_neither_shown_nor_brought_forward(qapp):
    watch = MagicMock()
    watch.return_value.a_session_is_starting.return_value = True
    window = MagicMock()
    fronted = MagicMock()

    with _a_faked_boot([], **{
        "origenerator.gui.fun_time_watch.FunTimeWatch": watch,
        "origenerator.gui.core.Core": MagicMock(return_value=window),
        "shared_ui.foreground.bring_to_front": fronted,
    }):
        assert main([]) == 0

    window.show.assert_not_called()
    assert window not in [fronting.args[0] for fronting in fronted.call_args_list]


def test_a_boot_answers_a_clicked_toast_with_the_window_it_just_built(qapp):
    window = MagicMock()
    listener = MagicMock()
    with _a_faked_boot([], **{
        "origenerator.gui.core.Core": MagicMock(return_value=window),
        "origenerator.gui.link_listener.LinkListener": listener,
    }):
        assert main([]) == 0

    listener.return_value.answer_with.assert_called_once_with(window.go_to_generation)


def test_a_boot_reads_its_prompt_readers_ahead_before_it_builds_the_window(qapp):
    ran = []
    with _a_faked_boot(ran, **{
        "origenerator.prompt_tokens.read_ahead": MagicMock(
            side_effect=lambda: ran.append("reading ahead")),
        "origenerator.gui.core.Core":
            MagicMock(side_effect=lambda *a, **k: ran.append("Core") or MagicMock()),
    }):
        assert main([]) == 0

    assert ran.index("reading ahead") < ran.index("Core")


def test_a_boot_listens_for_clicked_toasts_before_its_slow_work_begins(qapp):
    ran = []
    with _a_faked_boot(ran, **{
        "origenerator.gui.link_listener.LinkListener":
            MagicMock(side_effect=lambda *a, **k: ran.append("listening") or MagicMock()),
        "origenerator.comfyui_launcher.ensure_comfyui_server":
            MagicMock(side_effect=lambda *a, **k: ran.append("ComfyUI")),
        "origenerator.gui.core.Core":
            MagicMock(side_effect=lambda *a, **k: ran.append("Core") or MagicMock()),
    }):
        assert main([]) == 0

    assert ran[0] == "listening", (
        "the listener stands from the launch's start, not from the window, since a launch is "
        "slow and a click during one would otherwise find nobody listening and start a second "
        "copy")


def test_a_window_handed_back_by_a_session_is_offered_to_the_next_one(qapp):
    window = MagicMock()
    watch = MagicMock()
    with _a_faked_boot([], **{
        "origenerator.gui.core.Core": MagicMock(return_value=window),
        "origenerator.gui.fun_time_watch.FunTimeWatch": watch,
    }):
        assert main([]) == 0

    window.handed_back.connect.assert_called_once_with(watch.return_value.renew)


def test_the_watch_hears_at_once_when_a_slideshow_moves(qapp):
    window = MagicMock()
    watch = MagicMock()
    with _a_faked_boot([], **{
        "origenerator.gui.core.Core": MagicMock(return_value=window),
        "origenerator.gui.fun_time_watch.FunTimeWatch": watch,
    }):
        assert main([]) == 0

    window.slideshows_moved.connect.assert_called_once_with(watch.return_value.slideshow_moved)


@pytest.fixture
def library(tmp_path, monkeypatch):
    state = tmp_path / "state"
    for name, path in (("STATE_DIR", state),
                       ("COMFYUI_LOG_DIR", tmp_path / "logs"),
                       ("THUMB_DIR", tmp_path / "thumbs"),
                       ("TRASH_DIR", state / "trash"),
                       ("PROJECT_DIR", tmp_path / "checkout")):
        path.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(config, name, path)
    (tmp_path / "output").mkdir()
    monkeypatch.setattr(config, "OUTPUT_PLACES", OutputPlaces.in_one_folder(tmp_path / "output"))
    monkeypatch.setattr(config, "DB_PATH", state / "origenerator.db")
    monkeypatch.setattr(config, "UI_STATE_PATH", state / "ui.json")
    return config.DB_PATH


def _boot(library_path, argv=()):
    with patch("origenerator.app._init_windows_taskbar_identity"), \
         patch("origenerator.app._taskbar_identity", return_value=None), \
         patch("origenerator.gui.loading_screen.loading_screen"), \
         patch("origenerator.gui.core.Core"), \
         patch("origenerator.comfyui_launcher.ensure_comfyui_server"), \
         patch("origenerator.comfyui_client.ComfyUIClient"), \
         patch("PySide6.QtWidgets.QApplication.exec", return_value=0):
        assert main(list(argv)) == 0
    return Database(library_path)


def test_the_launch_dresses_the_application_in_the_stylesheet(sheet_put_back_for_later_tests, library):
    # QToolTip popups are top-level widgets, so only the QApplication's sheet reaches them.

    qapp = sheet_put_back_for_later_tests
    qapp.setStyleSheet("")

    _boot(library)

    assert qapp.styleSheet() == build_stylesheet(), (
        "read back off the application, because the same call sitting in a comment reads "
        "identically to anything that only greps app.py for the line; and cleared first, so a "
        "sheet an earlier launch left on cannot answer for this one")


def test_the_launch_dresses_the_application_in_the_family_palette(qapp, library):
    prior = qapp.palette()
    desktop = QPalette(prior)
    desktop.setColor(QPalette.ColorRole.Highlight, QColor(210, 70, 54))
    qapp.setPalette(desktop)
    try:
        _boot(library)

        assert qapp.palette().color(QPalette.ColorRole.Highlight) == BLUE, (
            "the sheet dresses the widgets it names; the palette answers for the colors it names "
            "none of, and left to Qt those are the desktop's, which is how a selected word in "
            "this dark app came to be highlighted in the accent color the user picked for "
            "Windows")
    finally:
        qapp.setPalette(prior)


@pytest.fixture(autouse=True)
def _the_application_keeps_nothing_a_launch_hung_on_it(qapp):
    already = qapp.children()
    yield
    kept = {id(child) for child in already}
    for left in qapp.children():
        if id(left) not in kept and type(left).__module__.startswith("origenerator."):
            left.deleteLater()


def _every_answer_asked_for_since(already) -> bool:
    QApplication.processEvents()
    return off_thread.awaiting_answers <= already


_CORE = "origenerator.gui.core.Core"


_ASKED_OF_THE_LIBRARY = (
    ("origenerator.provenance", "read_which_commit_this_copy_runs"),
    ("origenerator.inflight", "reconcile_in_flight"),
)


@contextmanager
def _a_faked_boot(record, *, passes=None, **patches):
    targets = {
        "origenerator.app._init_windows_taskbar_identity": DEFAULT,
        "origenerator.app._taskbar_identity": None,
        "origenerator.comfyui_launcher.ensure_comfyui_server": DEFAULT,
        "origenerator.gui.loading_screen.loading_screen": DEFAULT,
        "origenerator.app_state.AppState": DEFAULT,
        "origenerator.db.Database": DEFAULT,
        "origenerator.trash.Trash": DEFAULT,
        "origenerator.comfyui_client.ComfyUIClient": DEFAULT,
        "PySide6.QtWidgets.QApplication.exec": 0,
    }
    passes = passes or {}
    already = frozenset(off_thread.awaiting_answers)
    with ExitStack() as stack:
        for target, value in targets.items():
            stack.enter_context(
                patch(target) if value is DEFAULT else patch(target, return_value=value))
        for module, name in _ASKED_OF_THE_LIBRARY:
            stack.enter_context(patch(
                f"{module}.{name}",
                passes.get(name, MagicMock(
                    side_effect=lambda *a, _n=name, **k: record.append(_n)))))
        for target, value in {_CORE: _a_core_that_serves_the_satellites_at_once(), **patches}.items():
            stack.enter_context(patch(target, value))
        try:
            yield
        finally:
            wait_until(lambda: _every_answer_asked_for_since(already))


def test_a_launch_asks_the_library_for_nothing_but_its_commit_and_the_runs_in_flight(qapp):
    ran, said = [], []
    screen = MagicMock()
    screen.say.side_effect = said.append

    with _a_faked_boot(ran, **{"origenerator.gui.loading_screen.loading_screen":
                               MagicMock(return_value=screen)}), \
         patch("origenerator.library_upkeep.keep_up") as keep_up:
        assert main([]) == 0

    assert ran == ["read_which_commit_this_copy_runs", "reconcile_in_flight"]
    keep_up.assert_not_called()


def test_a_runs_reconnect_that_fails_never_costs_the_launch(qapp):
    window = MagicMock()

    with _a_faked_boot([], passes={"reconcile_in_flight": MagicMock(side_effect=OSError("no answer"))},
                       **{_CORE: MagicMock(return_value=window)}):
        assert main([]) == 0

    window.show.assert_called_once()


def test_a_hosted_boot_restores_core_and_asks_comfyui_up_only_once_the_satellites_are_served(
        qapp, qtbot):
    ran = []
    window = MagicMock()
    window.restore_what_only_core_shows.side_effect = lambda: ran.append("restored Core")
    window.core_is_ready.side_effect = lambda: ran.append("Core is ready")

    with _a_faked_boot(ran, **{_CORE: MagicMock(return_value=window),
                               "origenerator.gui.job_queue.BRING_UP_COMFYUI": lambda: True}):
        assert main(hosted_launch()) == 0
        assert ran == []

        for (run,), _named in window.once_the_satellites_are_served.call_args_list:
            run()
        wait_until(lambda: "Core is ready" in ran, pump=QApplication.processEvents)

    assert ran == ["restored Core", "read_which_commit_this_copy_runs", "reconcile_in_flight",
                   "Core is ready"]


def _a_window_whose_satellites_are_served(**given):
    window = MagicMock(**given)
    window.once_the_satellites_are_served.side_effect = lambda run: run()
    return window


def _a_core_that_serves_the_satellites_at_once(window=None):
    window = window or _a_window_whose_satellites_are_served()

    def built(*_given, satellites_first=None, **_named):
        if satellites_first is not None:
            satellites_first.served()
        return window
    return MagicMock(side_effect=built)


def test_a_hosted_boot_shows_its_window_only_once_the_satellites_are_served(qapp):
    window = MagicMock()
    core = MagicMock(return_value=window)

    with _a_faked_boot([], **{_CORE: core,
                              "origenerator.gui.job_queue.BRING_UP_COMFYUI": lambda: True}):
        assert main(hosted_launch()) == 0

        assert core.call_args.kwargs["satellites_first"] is not None
        window.showMinimized.assert_not_called()
        for (run,), _named in window.once_the_satellites_are_served.call_args_list:
            run()
        window.showMinimized.assert_called_once()


def test_a_boot_outside_fun_time_serves_no_satellites_first(qapp):
    core = MagicMock()

    with _a_faked_boot([], **{_CORE: core}):
        assert main([]) == 0

    assert "satellites_first" not in core.call_args.kwargs


class _ComfyUIStillStarting:
    def __init__(self, comes_up=True):
        self.comes_up = comes_up
        self.asked = threading.Event()
        self.answer = threading.Event()

    def __call__(self):
        self.asked.set()
        self.answer.wait()
        return self.comes_up


def _a_boot_logged(argv) -> list[str]:
    logger = MagicMock()
    starting = _ComfyUIStillStarting()
    with _a_faked_boot([], **{
            "origenerator.gui.job_queue.BRING_UP_COMFYUI": starting,
            "origenerator.app._configure_logging": MagicMock(return_value=logger)}):
        try:
            assert main(argv) == 0
        finally:
            starting.answer.set()
    return [said.args[0] % said.args[1:] for said in logger.info.call_args_list]


def test_a_hosted_boot_logs_where_its_thread_stood_while_the_window_was_built(qapp):
    built = [line for line in _a_boot_logged(hosted_launch())
             if line.startswith("Boot: the window is built; ")]

    assert len(built) == 1
    assert " looks at the thread, and how many found it inside each function: " in built[0]


def test_a_boot_outside_fun_time_takes_no_looks_at_its_thread(qapp):
    assert not [line for line in _a_boot_logged([]) if "looks at the thread" in line]


def test_a_hosted_boot_says_core_is_ready_only_once_comfyui_answered_and_the_runs_were_reconnected(
        qapp, qtbot):
    ran = []
    starting = _ComfyUIStillStarting()
    window = _a_window_whose_satellites_are_served()
    window.core_is_ready.side_effect = lambda: ran.append("core is ready")

    try:
        with _a_faked_boot(ran, **{"origenerator.gui.core.Core": MagicMock(return_value=window),
                                   "origenerator.gui.job_queue.BRING_UP_COMFYUI": starting}):
            assert main(hosted_launch()) == 0
            wait_until(starting.asked.is_set, pump=QApplication.processEvents)
            assert "core is ready" not in ran
            starting.answer.set()
            wait_until(lambda: "core is ready" in ran, pump=QApplication.processEvents)
    finally:
        starting.answer.set()

    assert ran[-2:] == ["reconcile_in_flight", "core is ready"]


def test_a_hosted_boot_shows_fun_time_each_step_on_origenerators_own_loading_panel(qapp):
    listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    listener.bind(("127.0.0.1", 0))
    ready = []
    window = _a_window_whose_satellites_are_served()
    window.core_is_ready.side_effect = lambda: ready.append(True)

    with closing(listener), _a_faked_boot([], **{
            _CORE: _a_core_that_serves_the_satellites_at_once(window),
            "origenerator.gui.job_queue.BRING_UP_COMFYUI": lambda: True}):
        assert main([*hosted_launch(), "--loading-port", str(listener.getsockname()[1])]) == 0
        wait_until(lambda: ready, pump=QApplication.processEvents)
        listener.setblocking(False)
        panels = []
        with suppress(BlockingIOError):
            while True:
                panels.append(panel_said(listener.recv(65536).decode("utf-8")))

    assert [panel.status for panel in panels] == [step for step, _ in HOSTED_BOOT_STEPS]
    assert {panel.wordmark for panel in panels} == {"Origenerator"}
    assert all(panel.icon is not None for panel in panels)
    fractions = [panel.fraction for panel in panels]
    assert fractions == sorted(fractions)
    assert fractions[0] == 0.0


def test_the_entry_point_hands_the_process_whatever_main_gives_back():
    with patch("origenerator.app.main", return_value=7), \
         patch.object(sys, "argv", ["origenerator"]), pytest.raises(SystemExit) as exit_:
        runpy.run_module("origenerator", run_name="__main__")

    assert exit_.value.code == 7, (
        "the exit is the entry point's, not main's")


def test_a_real_boot_exits_with_the_code_the_qt_loop_returned(qapp):
    with _a_faked_boot([], **{"PySide6.QtWidgets.QApplication.exec": MagicMock(return_value=3)}), \
         patch.object(sys, "argv", ["origenerator"]), \
         pytest.raises(SystemExit) as exit_:
        runpy.run_module("origenerator", run_name="__main__")

    assert exit_.value.code == 3


def test_qt_is_handed_none_of_the_launch_contracts_flags(qapp):
    handed: list[list[str]] = []

    @contextmanager
    def application(argv):
        handed.append(list(argv))
        yield qapp

    with _a_faked_boot([], **{"shared_ui.application.application": application}), \
         patch.object(sys, "argv", ["origenerator", TASKBAR_IDENTITY_FLAG, "Sample.Identity"]):
        main()

    assert handed == [["origenerator"]], (
        "the launch contract parses this app's flags, and Qt reading them again could collide")


class _ComfyUIThatRestarted:
    def fetch_queue(self):
        return set()

    def fetch_history(self, prompt_id):
        return {}


def test_a_run_comfyui_finished_and_then_forgot_is_written_down_on_its_own_row(tmp_path):
    places = OutputPlaces(comfyui=tmp_path / "saves", images=tmp_path / "library" / "images",
                          videos=tmp_path / "library" / "videos",
                          scripts=tmp_path / "library" / "scripts",
                          audio=tmp_path / "library" / "sounds")
    workflow = WORKFLOW_REGISTRY["sdxl_t2i"]
    payload = saving_into_its_run_folder(workflow.build_api_payload(workflow.default_params()),
                                         places, "run-one")
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="run-one", workflow_name="sdxl_t2i", workflow_version="v1",
                         params_json="{}", workflow_json=json.dumps(payload)))
    db.update_generation("run-one", status="running")
    saved = places.run("run-one") / "image" / "sdxl_t2i_00001_.png"
    saved.parent.mkdir(parents=True)
    Image.new("RGB", (8, 8)).save(saved)
    library = Library(db=db, client=_ComfyUIThatRestarted(), places=places,
                      thumb_dir=tmp_path / "thumbs", inbox=None)

    reconnect_to_running_generations(library, logging.getLogger("tests.app"))

    [row] = db.list_generations()
    assert (row["prompt_id"], row["status"]) == ("run-one", "completed")
    assert json.loads(row["output_files"]) == [
        {"filename": "sdxl_t2i_00001_.png", "subfolder": "image", "type": "output"}]


def test_reconnecting_reconciles_only_the_runs_in_flight_when_the_library_opened(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "saves")
    db = Database(tmp_path / "test.db")
    for prompt_id in ("from-before", "this-session"):
        db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="sdxl_t2i",
                                           workflow_version="v1", params_json="{}",
                                           workflow_json="{}"))
    db.update_generation("from-before", status="running")
    library = Library(db=db, client=_ComfyUIThatRestarted(), places=places,
                      thumb_dir=tmp_path / "thumbs", inbox=None,
                      in_flight=in_flight_at(db))
    db.update_generation("this-session", status="running")

    reconnect_to_running_generations(library, logging.getLogger("tests.app"))

    assert [(row["prompt_id"], row["status"]) for row in db.list_generations()] == [
        ("this-session", "running")]



class TestAnOverlayShortOfAKey:
    SHORT = ("detail_fix_parts", "speech_python")

    def test_the_launch_stops_and_no_window_is_built(self, qapp):
        window = MagicMock()

        with _a_faked_boot([], **{
            "origenerator.gui.core.Core": MagicMock(return_value=window),
            "origenerator.content.missing_overlay_keys": MagicMock(return_value=self.SHORT),
            "shared_ui.alert.show_alert": MagicMock(),
        }):
            code = main([])

        assert code != 0
        window.show.assert_not_called()
        window.showMinimized.assert_not_called()

    def test_it_names_every_missing_key_and_the_file_to_put_them_in(
            self, qapp, tmp_path, monkeypatch):
        monkeypatch.setattr(content, "LOCAL_CONTENT", tmp_path / "content.local.json")
        told = MagicMock()

        with _a_faked_boot([], **{
            "origenerator.content.missing_overlay_keys": MagicMock(return_value=self.SHORT),
            "shared_ui.alert.show_alert": told,
        }):
            main([])

        said = " ".join(str(arg) for arg in told.call_args.args)
        for key in self.SHORT:
            assert key in said, (
                "the overlay is git-ignored and kept by hand, so it does not gain a key when the "
                "app does: every missing one is named")
        assert "content.local.json" in said
        assert "content.example.json" in said
        assert "can be left empty to switch that feature off" in said

    def test_a_hosted_session_is_told_without_a_dialog_over_it(self, qapp, capsys):
        told = MagicMock()

        with _a_faked_boot([], **{
            "origenerator.content.missing_overlay_keys": MagicMock(return_value=self.SHORT),
            "shared_ui.alert.show_alert": told,
        }):
            code = main(hosted_launch(**{"--x": "5", "--y": "6", "--width": "700", "--height": "900"}))

        assert code != 0
        assert told.call_args_list == [], (
            "hosted, nobody is at this window to dismiss a dialog, and it would sit over one of "
            "the session's Funestras")
        printed = capsys.readouterr().err
        for key in self.SHORT:
            assert key in printed, (
                "said on the console the launcher redirects, since nothing is logged yet: logging is configured from "
                "config, which is what a missing key stops from importing")

    def test_a_complete_overlay_says_nothing_and_boots(self, qapp):
        told = MagicMock()
        window = MagicMock()

        with _a_faked_boot([], **{
            "origenerator.gui.core.Core": MagicMock(return_value=window),
            "shared_ui.alert.show_alert": told,
        }):
            assert main([]) == 0

        told.assert_not_called()
        window.show.assert_called_once()


class TestACopyThatWouldStartALibraryOfItsOwn:
    def test_it_stops_before_it_opens_a_database(self, qapp, monkeypatch):
        monkeypatch.setattr(config, "STARTS_A_LIBRARY_OF_ITS_OWN", True)
        opened = MagicMock()

        with _a_faked_boot([], **{
            "origenerator.db.Database": opened,
            "shared_ui.alert.show_alert": MagicMock(),
        }):
            code = main([])

        assert opened.call_args_list == [], (
            "a database opened from here would be one of its own, beside the library's shared "
            "thumbnails and Trash")
        assert code != 0

    def test_it_says_where_it_runs_from_and_how_a_branch_is_started(self, qapp, monkeypatch):
        monkeypatch.setattr(config, "STARTS_A_LIBRARY_OF_ITS_OWN", True)
        told = MagicMock()

        with _a_faked_boot([], **{"shared_ui.alert.show_alert": told}):
            main([])

        said = " ".join(str(arg) for arg in told.call_args.args)
        assert str(config.PROJECT_DIR) in said
        assert "launch_preview_branch.vbs" in said


class TestWhenEvolverHasBeenRenamedUnderUs:
    SAID = ("the mark a half-written copy wears: this app has A, Evolver has B",)

    def test_the_launch_says_what_disagrees_and_still_opens(self, qapp):
        told = MagicMock()
        window = MagicMock()

        with _a_faked_boot([], **{
            "origenerator.gui.core.Core": MagicMock(return_value=window),
            "origenerator.evolver_agreement.disagreements": MagicMock(return_value=self.SAID),
            "shared_ui.alert.show_alert": told,
        }):
            assert main([]) == 0, (
                "said, not refused: nothing else about this app is wrong, and a launch declined "
                "over a copy's name would cost far more than the sends it protects")

        assert told.call_args is not None, (
            "a rename on either side left half-written copies read as whole with both apps silent, and "
            "the test that holds the two together skips wherever no Evolver sits beside the "
            "checkout, which is every run of this repo's gate, so the launch says what disagrees")
        said = " ".join(str(arg) for arg in told.call_args.args)
        assert "the mark a half-written copy wears" in said
        window.show.assert_called_once()

    def test_a_hosted_session_is_told_without_a_dialog_over_it(self, qapp, capsys):
        told = MagicMock()

        with _a_faked_boot([], **{
            "origenerator.evolver_agreement.disagreements": MagicMock(return_value=self.SAID),
            "shared_ui.alert.show_alert": told,
        }):
            main(hosted_launch(**{"--x": "5", "--y": "6", "--width": "700", "--height": "900"}))

        told.assert_not_called()
        assert "the mark a half-written copy wears" in capsys.readouterr().err

    def test_with_no_evolver_beside_the_checkout_the_launch_says_nothing(self, qapp):
        assert not (evolver_agreement.evolver_checkout() / evolver_agreement.CONTRACT).exists(), (
            "the suite's example settings name no real checkouts, so no Evolver sits beside this "
            "one and the launch has nothing to disagree with: this control never compares two "
            "real apps, which is why it needs no stand-in")
        told = MagicMock()

        with _a_faked_boot([], **{
            "origenerator.gui.core.Core": MagicMock(),
            "shared_ui.alert.show_alert": told,
        }):
            assert main([]) == 0

        told.assert_not_called()


class TestASecondCopy:
    @pytest.fixture(autouse=True)
    def another_copy_holds_the_library(self, monkeypatch):
        _the_copies(monkeypatch, None)

    def test_it_asks_whether_to_end_the_other_copy_and_left_running_starts_nothing(self, qapp, monkeypatch):
        copies = _the_copies(monkeypatch, None)
        comfyui = MagicMock()
        window = MagicMock()

        with _a_faked_boot([], **{
            "origenerator.comfyui_launcher.ensure_comfyui_server": comfyui,
            "origenerator.gui.core.Core": window,
        }):
            code = main([])

        assert code == 1
        copies.claim_the_library_if_asked_to_end_the_other.assert_called_once_with()
        comfyui.assert_not_called()
        window.assert_not_called()

    def test_one_started_by_a_click_on_a_toast_leaves_it_to_that_copy_without_a_word(
            self, qapp, monkeypatch):
        monkeypatch.setenv(app_link.CARRIED_IN, "alpha-1")
        told = MagicMock()
        window = MagicMock()

        with _a_faked_boot([], **{
            "shared_ui.alert.show_alert": told,
            "origenerator.gui.core.Core": window,
        }):
            code = main([])

        assert code == 0
        told.assert_not_called()
        window.assert_not_called()

    def test_the_copy_fun_time_starts_opens_even_while_another_boots(self, qapp):
        told = MagicMock()
        window = MagicMock()

        with _a_faked_boot([], **{
            "shared_ui.alert.show_alert": told,
            "origenerator.gui.core.Core": window,
        }):
            code = main(hosted_launch(**{"--x": "5", "--y": "6", "--width": "700", "--height": "900"}))

        assert code == 0
        told.assert_not_called()
        window.assert_called_once()


def test_a_launch_while_another_copy_closes_waits_for_it_on_its_loading_screen_and_opens(
        qapp, monkeypatch):
    screens = []
    said_while_waiting = []
    claim = MagicMock()
    copies = _the_copies(monkeypatch, None, closing=True)

    def the_closing_copy_lets_go():
        said_while_waiting.append(screens[0].panel.status)
        return claim

    copies.claim_the_library_once_the_closing_one_lets_go.side_effect = the_closing_copy_lets_go
    window = MagicMock()
    logger = MagicMock()

    with _a_faked_boot([], **_real_loading_screens(screens), **{
        "origenerator.gui.core.Core": MagicMock(return_value=window),
        "origenerator.app._configure_logging": MagicMock(return_value=logger),
    }):
        assert main([]) == 0

    assert "Another copy is closing; waiting for it to let go of the library" in [
        said.args[0] for said in logger.info.call_args_list]
    assert said_while_waiting == ["Waiting for the other copy to finish closing..."]
    assert len(screens) == 1
    window.show.assert_called_once()
    claim.let_go.assert_called_once()


def test_a_launch_canceled_while_it_waits_for_the_other_copy_opens_nothing_and_lets_go(
        qapp, monkeypatch):
    screens = []
    claim = MagicMock()
    copies = _the_copies(monkeypatch, None, closing=True)

    def canceled_while_the_other_copy_closes():
        screens[0].reject()
        return claim

    copies.claim_the_library_once_the_closing_one_lets_go.side_effect = (
        canceled_while_the_other_copy_closes)
    window = MagicMock()

    with _a_faked_boot([], **_real_loading_screens(screens), **{
        "origenerator.gui.core.Core": window,
    }):
        assert main([]) == 0

    window.assert_not_called()
    claim.let_go.assert_called_once()
    assert not screens[0].isVisible()


def test_a_launch_that_waited_in_vain_takes_its_loading_screen_down_before_saying_so(
        qapp, monkeypatch):
    screens = []
    seen = []
    copies = _the_copies(monkeypatch, None, closing=True)
    copies.claim_the_library_once_the_closing_one_lets_go.return_value = None
    copies.claim_the_library_if_asked_to_end_the_other.side_effect = lambda: seen.append(
        "screen up" if screens[0].isVisible() else "screen down")

    with _a_faked_boot([], **_real_loading_screens(screens)):
        assert main([]) == 1

    assert seen == ["screen down"]


def test_a_click_that_waited_in_vain_for_a_closing_copy_is_told_why_nothing_opened(
        qapp, monkeypatch):
    monkeypatch.setenv(app_link.CARRIED_IN, "alpha-1")
    copies = _the_copies(monkeypatch, None, closing=True)
    copies.claim_the_library_once_the_closing_one_lets_go.return_value = None

    with _a_faked_boot([]):
        assert main([]) == 1

    copies.claim_the_library_if_asked_to_end_the_other.assert_called_once_with()


def test_the_claim_is_on_the_library_a_preview_shares_with_the_production_copy(
        qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LIBRARY_STATE_DIR", tmp_path / "production" / "state")
    copies = MagicMock()
    monkeypatch.setattr("origenerator.single_instance.Copies", copies)

    with _a_faked_boot([]):
        assert main([]) == 0

    copies.assert_called_once_with(tmp_path / "production" / "state")


def test_a_copy_hears_clicks_where_production_origenerators_handler_hands_them(
        qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "PRODUCTION_CHECKOUT", tmp_path / "production")
    listener = MagicMock()

    with _a_faked_boot([], **{"origenerator.gui.link_listener.LinkListener": listener}):
        assert main([]) == 0

    assert listener.call_args.kwargs["checkout"] == tmp_path / "production"


def test_the_claim_says_the_copy_is_closing_ahead_of_every_quit_step_the_window_adds(
        qapp, monkeypatch):
    events = []
    claim = MagicMock()
    claim.closes_with.side_effect = lambda app: events.append(("closes with", app))
    _the_copies(monkeypatch, claim)

    with _a_faked_boot([], **{
        "origenerator.gui.core.Core":
            MagicMock(side_effect=lambda *a, **k: events.append("built") or MagicMock()),
    }):
        assert main([]) == 0

    assert events == [("closes with", qapp), "built"]


def test_a_closed_copy_lets_go_of_the_library_once_disconnected_and_before_handing_its_runs_on(
        qapp, monkeypatch):
    events = []
    claim = MagicMock()
    claim.let_go.side_effect = lambda: events.append("let go")
    _the_copies(monkeypatch, claim)
    client = MagicMock()
    client.wait.side_effect = lambda ms: events.append("disconnected")

    with _a_faked_boot([], **{
        "origenerator.comfyui_client.ComfyUIClient": MagicMock(return_value=client),
        "origenerator.landed_while_away.hand_over_what_is_in_flight":
            MagicMock(side_effect=lambda *a: events.append("handed on")),
    }):
        assert main([]) == 0

    assert events == ["disconnected", "let go", "handed on"]


_A_COPY_ON_A_LIBRARY_OF_ITS_OWN = """
import os, sys
os.environ["ORIGENERATOR_STATE_DIR"] = {state!r}
os.environ.pop("ORIGENERATOR_BRANCH_SESSION", None)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, {repo!r})
from app_support import haglio_settings
from pathlib import Path
haglio_settings.run_on(haglio_settings.example_inside(Path({state!r})), Path({state!r}), os.environ)
from origenerator import content
content.LOCAL_CONTENT = content.EXAMPLE_CONTENT
from unittest.mock import MagicMock, patch
from PySide6.QtCore import QTimer
from origenerator import app

def built(*args, **kwargs):
    print("MARK opened", flush=True)
    return MagicMock()

def disconnected(client):
    print("MARK closing", flush=True)
    sys.stdin.readline()

with patch("origenerator.app._warm_voice_runtimes"), \\
        patch("origenerator.app._name_this_process"), \\
        patch("origenerator.app._init_windows_taskbar_identity"), \\
        patch("origenerator.gui.link_listener.LinkListener"), \\
        patch("origenerator.app._taskbar_identity", return_value=None), \\
        patch("origenerator.comfyui_launcher.ensure_comfyui_server"), \\
        patch("origenerator.app._disconnect", disconnected), \\
        patch("origenerator.comfyui_client.ComfyUIClient"), \\
        patch("origenerator.gui.loading_screen.loading_screen"), \\
        patch("origenerator.gui.core.Core", built), \\
        patch("origenerator.freeze_watch.watch_the_window",
              lambda app, crash_log: QTimer.singleShot(0, app.quit)), \\
        patch("shared_ui.second_copy.warn_offering",
              lambda title, message, **_how: print("MARK refused", flush=True)
              if "already running" in message else None):
    app.main([])
print("MARK main returned", flush=True)
sys.stdin.readline()
"""


def _the_first_line_with(stream, *wanted):
    return next((line.strip() for line in stream if any(words in line for words in wanted)), "")


def test_reopening_while_the_last_copy_is_still_closing_opens_before_its_process_ends(tmp_path):
    def a_copy(log):
        script = _A_COPY_ON_A_LIBRARY_OF_ITS_OWN.format(state=str(tmp_path / "state"),
                                                         repo=str(REPO_ROOT))
        return subprocess.Popen([sys.executable, "-c", script], cwd=REPO_ROOT,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                text=True, encoding="utf-8", errors="replace",
                                **a_child_no_run_can_starve())

    with open(tmp_path / "first.log", "w", encoding="utf-8") as first_log, \
            open(tmp_path / "second.log", "w", encoding="utf-8") as second_log:
        first = a_copy(first_log)
        try:
            assert _the_first_line_with(first.stdout, "MARK") == "MARK opened"
            assert _the_first_line_with(first.stdout, "MARK") == "MARK closing"
            second = a_copy(second_log)
            try:
                assert "Another copy is closing; waiting for it to let go" in _the_first_line_with(
                    second.stdout, "Another copy is closing", "MARK")
                first.stdin.write("\n")
                first.stdin.flush()
                assert _the_first_line_with(first.stdout, "MARK") == "MARK main returned"

                assert _the_first_line_with(second.stdout, "MARK") == "MARK opened"
                assert first.poll() is None
            finally:
                second.communicate("\n\n", timeout=60)
        finally:
            first.communicate("\n\n", timeout=60)


def test_the_launch_check_stops_short_of_the_database_comfyui_and_any_window(qapp, monkeypatch):
    monkeypatch.setattr("origenerator.single_instance.Copies", MagicMock())
    database, comfyui, window = MagicMock(), MagicMock(), MagicMock()

    with _a_faked_boot([], **{"origenerator.db.Database": database,
                              "origenerator.comfyui_launcher.ensure_comfyui_server": comfyui,
                              "origenerator.gui.core.Core": window}):
        main(["--check-launch"])

    assert (database.call_count, comfyui.call_count, window.call_count) == (0, 0, 0), (
        "a hosting session's suite runs the real launch command through this check to prove the "
        "launch works, so it stops short of the database, ComfyUI and any window, and a run "
        "costs the machine next to nothing")


def test_the_launch_check_claims_nothing_so_it_passes_beside_a_running_copy(
        qapp, monkeypatch):
    copies = MagicMock()
    monkeypatch.setattr("origenerator.single_instance.Copies", copies)

    with _a_faked_boot([]):
        assert main(["--check-launch"]) == 0

    copies.assert_not_called()


def test_the_launch_check_is_no_launch_in_the_crash_log(qapp, monkeypatch):
    armed = MagicMock()
    monkeypatch.setattr("origenerator.app._arm_the_crash_log", armed)

    with _a_faked_boot([]):
        assert main(["--check-launch"]) == 0

    armed.assert_not_called()


def test_the_launch_check_tells_only_the_program_that_asked_for_it(qapp, monkeypatch):
    logging_set_up = MagicMock()
    monkeypatch.setattr("origenerator.app._configure_logging", logging_set_up)
    monkeypatch.setattr(sys, "excepthook", sys.__excepthook__)

    with _a_faked_boot([]):
        assert main(["--check-launch"]) == 0

    assert (logging_set_up.call_count, sys.excepthook) == (0, sys.__excepthook__), (
        "a preview's launch check runs this checkout with other copies of the shared code, so "
        "what stops it goes to the stderr Fun Time reads, never into this checkout's log")


def test_the_launch_watches_the_gallery_for_the_phones_file_as_it_opens_the_library(
        library, monkeypatch):
    watched = []

    class _Watching:
        def __init__(self, db):
            self.db = db

        def watch(self):
            watched.append(self.db.path)

    monkeypatch.setattr(warm_gun_records.PhoneRecords, "of_this_library",
                        classmethod(lambda _cls, db, *, preview: _Watching(db)))

    _boot(library)

    assert watched == [library]


def test_the_window_refusing_a_copy_that_is_not_the_production_one_offers_no_work_on_this(qapp):
    with alert_shown() as shown:
        assert _refuse_a_library_of_its_own(Path("C:/made-up/origenerator"), None) == 1

    assert shown.call_args.kwargs["work_on_this"] is None
