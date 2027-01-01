from __future__ import annotations

import contextlib
import functools
import gc
import itertools
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest
import shiboken6
from app_support import library_trash
from app_support import win32 as windows_api
from app_support.testing import StandInWindows, keep_the_sites_chrome_in
from funestra.testing import the_beat_reaches_no_one
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, Signal, qInstallMessageHandler
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot
from shared_ui import alert as shared_alert
from shared_ui.app_wide_events import kept_as_they_were
from shared_ui.gui_thread_collection import collect_cycles_on_the_gui_thread
from shared_ui.testing import alert_shown, startup_watch_stood_in

from origenerator import (
    card_claim,
    config,
    enhance_presets,
    graphics_card,
    trash,
)
from origenerator.gallery import tree as gallery_tree
from origenerator.gui import (
    action_row,
    enhancements,
    flick_frames,
    funestra_program,
    funestra_slideshow,
    gallery_view,
    generation_job,
    job_queue,
    looping_preview,
    off_the_machine,
    omnipause,
    region_openings,
    slideshow_lock,
    square_buttons,
    two_screens,
    video_enhancement_job,
    viewport,
    voice_router,
    windows_together,
)
from origenerator.gui.combine_controller import CombineController
from origenerator.gui.funestra_asks import AsksFromTheFunestra
from origenerator.gui.gallery_view import GalleryView
from origenerator.gui.off_the_machine import (
    keep_out_of_windows,
    keep_silent,
    refuse_the_comfyui_on_this_machine,
    refuse_the_dialogs_nobody_can_answer,
    start_no_comfyui_on_this_machine,
)
from origenerator.osr2_beat_here import let_go_of_the_beat
from origenerator.video_enhancement import Enhanced
from origenerator.workflows import detail_parts
from tests import real_db
from tests.alert_windows import alerts_kept
from tests.his_monitors import HIS_TWO_MONITORS
from tests.own_funestra_support import FakeProgram, files_go_under
from tests.real_db import database_in

pytest_plugins = ("shared_ui.testing",)

graphics_card.NVIDIA_SMI = ("nvidia-smi-the-suite-never-runs",)
card_claim.CLAIM = Path(os.environ["ORIGENERATOR_STATE_DIR"]) / "graphics_card_claim.json"


@pytest.fixture(autouse=True)
def _unscaled_between_tests():
    """QT_SCALE_FACTOR is a process-global environment variable that Qt reads per widget, so a test that scales the app would scale every test after it."""
    before = os.environ.get("QT_SCALE_FACTOR")
    try:
        yield
    finally:
        if os.environ.get("QT_SCALE_FACTOR") != before:
            from origenerator import ui_scale  # noqa: PLC0415 (after Qt is up)
            ui_scale.draw_at(1.0)
        if before is None:
            os.environ.pop("QT_SCALE_FACTOR", None)
        else:
            os.environ["QT_SCALE_FACTOR"] = before

# Qt reads this as the QApplication is created, so it is set before pytest-qt's qapp fixture makes one.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


ARCH_TENSOR_NAMES = {
    "sdxl": ["conditioner.embedders.0.transformer.x", "model.diffusion_model.input_blocks.0.y"],
    "sd15": ["cond_stage_model.transformer.x", "model.diffusion_model.input_blocks.0.y"],
    "flux": ["double_blocks.0.img_attn.qkv.weight", "single_blocks.0.linear1.weight"],
    "qwen": ["transformer_blocks.0.attn.to_q.weight", "txt_norm.weight"],
    "wan": ["blocks.0.self_attn.q.weight", "patch_embedding.weight"],
    "wan_t2v": ["blocks.0.self_attn.q.weight", "patch_embedding.weight"],
    "wan_fun_control": ["blocks.0.self_attn.q.weight", "patch_embedding.weight",
                        "ref_conv.weight"],
    "wan_s2v": ["audio_injector.injector.0.k.weight", "blocks.0.self_attn.q.weight",
                "patch_embedding.weight"],
    "wan_animate": ["blocks.0.self_attn.q.weight", "pose_patch_embedding.weight",
                    "patch_embedding.weight"],
    "ltx": ["patchify_proj.weight", "transformer_blocks.0.attn1.to_q.weight"],
    "krea2": ["first.weight", "blocks.0.attn.wq.weight", "txtfusion.projector.weight"],
}
_ARCH_TENSOR_SHAPES = {"wan_t2v": {"patch_embedding.weight": [5120, 16, 1, 2, 2]}}


class ModelTree:
    def __init__(self, root):
        self.root = root

    def add_bytes(self, category, name, body):
        path = self.root / "models" / category / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return path

    def add(self, category, name, *, arch=None, lora=False, metadata=None):
        path = self.root / "models" / category / name
        path.parent.mkdir(parents=True, exist_ok=True)
        names = list(ARCH_TENSOR_NAMES[arch]) if arch else ["unknown.weight"]
        if lora:
            names = [f"{name}.lora_A.weight" for name in names]
        shapes = _ARCH_TENSOR_SHAPES.get(arch, {})
        header = json.dumps({
            **({"__metadata__": metadata} if metadata is not None else {}),
            **{n: {"dtype": "F16", "shape": shapes.get(n, [1]), "data_offsets": [0, 2]}
               for n in names},
        }).encode()
        path.write_bytes(struct.pack("<Q", len(header)) + header + b"\x00\x00")
        return path


@pytest.fixture
def sheet_put_back_for_later_tests(qapp):
    prior = qapp.styleSheet()
    yield qapp
    qapp.setStyleSheet(prior)


@pytest.fixture(autouse=True, scope="session")
def _the_example_actions_loras_are_installed():
    models = ModelTree(config.COMFYUI_DIR)
    for name in ("example-action-high.safetensors", "example-action-low.safetensors"):
        models.add_bytes("loras", name, b"")


@pytest.fixture
def installed_models(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "COMFYUI_DIR", tmp_path)
    return ModelTree(tmp_path)


def _kept_by_stem_in(tmp_path, monkeypatch, path_name: str):
    path = tmp_path / f"{path_name}.json"
    monkeypatch.setattr(config, path_name, path)

    def write(kept: dict) -> None:
        path.write_text(json.dumps(kept), encoding="utf-8")

    return write


@pytest.fixture
def titled_models(tmp_path, monkeypatch):
    return _kept_by_stem_in(tmp_path, monkeypatch, "MODEL_TITLES_PATH")


@pytest.fixture
def worded_loras(tmp_path, monkeypatch):
    return _kept_by_stem_in(tmp_path, monkeypatch, "TRIGGER_WORDS_PATH")


@pytest.fixture
def recorded_base_models(tmp_path, monkeypatch):
    return _kept_by_stem_in(tmp_path, monkeypatch, "BASE_MODELS_PATH")


@pytest.fixture
def described_models(tmp_path, monkeypatch):
    return _kept_by_stem_in(tmp_path, monkeypatch, "MODEL_DESCRIPTIONS_PATH")


@pytest.fixture
def recommended_loras(tmp_path, monkeypatch):
    return _kept_by_stem_in(tmp_path, monkeypatch, "LORA_RECOMMENDATIONS_PATH")


class FakeCommandAndRequestListener(QObject):
    error = Signal(str)
    heard = Signal(str)
    missed = Signal(str)
    not_caught = Signal()
    unsure = Signal(object)
    request = Signal(object)

    def __init__(self, *, command_matcher=None, bare_matcher=None, dictation=None,
                 phrases=()):
        super().__init__()
        self.commands_on = False
        self._matcher = command_matcher
        self._bare_matcher = bare_matcher
        self._dictation = dictation
        self._execute = None

    def start_commands(self, execute):
        self.commands_on = True
        self._execute = execute

    def stop_commands(self):
        self.commands_on = False
        self._execute = None

    def close(self):
        self.stop_commands()

    def speak_command(self, text):
        if not self.commands_on:
            return None
        matched = self._bare_matcher(text) if self._bare_matcher else None
        if matched is None and self._matcher is not None:
            matched = self._matcher(text)
        if matched is not None:
            self._execute(matched)
        return matched

    def bare_command(self, text):
        return self._bare_matcher(text) if self._bare_matcher is not None else None

    def accept(self):
        return False

    def speak(self, text):
        spoken = self.push_dictation(text)
        if spoken is not None:
            self.request.emit(spoken)
            return spoken
        return self.speak_command(text)

    def push_dictation(self, text, spoken_at=None):
        return (self._dictation.push(text, spoken_at=spoken_at)
                if self._dictation is not None else None)

    @property
    def taking_a_request(self):
        return self._dictation is not None and self._dictation.listening

    def drop_the_request(self):
        if self._dictation is not None:
            self._dictation.reset()


class FakeHearing(QObject):
    said = Signal(str, float)
    missed_it = Signal(object, float)
    failed = Signal(str)

    def __init__(self, says="no hat"):
        super().__init__()
        self.says = says
        self.started = False
        self.stopped = False
        self.closed = False

    def hear(self, spoken_at=0.0):
        self.said.emit(self.says, spoken_at)

    def doubt(self, miss, spoken_at=0.0):
        self.missed_it.emit(miss, spoken_at)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def close(self):
        self.stop()
        self.closed = True


def keep_the_microphone_shut(setattr) -> None:
    setattr(voice_router, "CommandAndRequestListener", FakeCommandAndRequestListener)


@pytest.fixture(autouse=True)
def _never_open_his_signed_in_chrome_for_sites(monkeypatch, tmp_path):
    keep_the_sites_chrome_in(tmp_path / "haglio", monkeypatch)


@pytest.fixture(autouse=True)
def _no_real_mic(monkeypatch):
    keep_the_microphone_shut(monkeypatch.setattr)


@pytest.fixture(autouse=True, scope="session")
def _never_reach_the_comfyui_on_this_machine():
    with pytest.MonkeyPatch.context() as patch:
        refuse_the_comfyui_on_this_machine(patch.setattr)
        yield


@pytest.fixture(autouse=True, scope="session")
def _never_start_the_comfyui_on_this_machine():
    with pytest.MonkeyPatch.context() as patch:
        start_no_comfyui_on_this_machine(patch.setattr)
        yield


keep_off_the_device = off_the_machine.keep_off_the_device


def finish_every_job_on_the_tests_own_thread(setattr) -> None:
    setattr(generation_job, "run_off_thread", lambda work, done, *, owner: done(work()))
    for off_the_window_thread in ("hand_over_off_the_window_thread",
                                  "save_off_the_window_thread"):
        setattr(job_queue, off_the_window_thread, lambda work, done, *, owner: done(work()))


def start_no_funestra_program(setattr) -> None:
    def started(folder, wearing):
        program = FakeProgram(folder, wearing)
        program.start()
        return program

    setattr(funestra_program, "_started", started)
    setattr(AsksFromTheFunestra, "start", lambda self: None)


@pytest.fixture(autouse=True)
def _no_test_runs_topaz(monkeypatch):
    monkeypatch.setattr(video_enhancement_job, "enhancing_on_this_machine",
                        lambda params, comfyui, stopped: lambda: Enhanced(why_not="no Topaz here"))


@pytest.fixture(autouse=True)
def _every_test_starts_drawn_standalone(qapp):
    square_buttons.draw_in_fun_time(False)


def stand_on_his_two_monitors(setattr) -> None:
    setattr(two_screens, "screens", lambda: list(HIS_TWO_MONITORS))


@pytest.fixture(autouse=True)
def _every_test_files_a_sites_items_by_its_own_settings():
    gallery_tree.filed.cache_clear()


@pytest.fixture(autouse=True)
def _every_test_runs_on_his_two_monitors(monkeypatch):
    stand_on_his_two_monitors(monkeypatch.setattr)


@pytest.fixture(autouse=True, scope="session")
def _never_count_in_fun_times_own_watch_statistics(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(slideshow_lock, "WATCH_STATS",
                      tmp_path_factory.mktemp("fun_time_state") / "watch_stats.json")
        yield


@pytest.fixture(autouse=True)
def _never_take_the_real_device(monkeypatch):
    keep_off_the_device(monkeypatch.setattr)
    start_no_funestra_program(monkeypatch.setattr)
    finish_every_job_on_the_tests_own_thread(monkeypatch.setattr)


@pytest.fixture(scope="session")
def _a_folder_for_each_test(tmp_path_factory):
    run = tmp_path_factory.mktemp("each_test")
    return (run / str(number) for number in itertools.count())


@pytest.fixture
def _this_tests_own_folder(_a_folder_for_each_test) -> Path:
    folder = next(_a_folder_for_each_test)
    folder.mkdir()
    return folder


@pytest.fixture(autouse=True)
def _each_funestras_files_in_this_tests_own_folder(_this_tests_own_folder):
    files_go_under(_this_tests_own_folder / "funestras")


@pytest.fixture(autouse=True)
def _real_databases_in_this_tests_own_folder(monkeypatch, _this_tests_own_folder):
    monkeypatch.setattr(real_db, "THIS_TESTS_FOLDER", _this_tests_own_folder)


class _NoDesktopWatch:
    def __init__(self, _on_foreground) -> None:
        pass

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass


@pytest.fixture(autouse=True)
def _no_startup_watch_closes_the_test_run():
    with startup_watch_stood_in():
        yield


@pytest.fixture(autouse=True)
def _never_watch_or_restyle_his_windows(monkeypatch):
    monkeypatch.setattr(windows_together, "watch_the_foreground", _NoDesktopWatch)
    monkeypatch.setattr(windows_together, "Win32Windows", StandInWindows)


@pytest.fixture(autouse=True)
def _never_name_this_app_to_the_real_windows(monkeypatch, _this_tests_own_folder):
    appdata = _this_tests_own_folder / "appdata"
    appdata.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(appdata))
    keep_out_of_windows(monkeypatch.setattr)


@pytest.fixture(autouse=True)
def _never_ask_the_real_evolver_to_delete_anything(monkeypatch):
    monkeypatch.setattr(gallery_view, "delete_through_evolver", lambda _videos: None)


@pytest.fixture(autouse=True)
def _never_bring_a_real_record_into_a_tests_gallery(monkeypatch):
    monkeypatch.setattr(gallery_view.outside_videos, "bring_in_one", lambda *_args, **_kw: False)


@pytest.fixture(autouse=True)
def _no_app_wide_handler_outlives_its_test():
    with kept_as_they_were():
        yield


@pytest.fixture(autouse=True)
def alert_sounds(monkeypatch):
    return keep_silent(monkeypatch.setattr)




def refuse_past_the_fallback(name):
    def blocked(*_args, **_kwargs):
        pytest.fail(f"{name} was raised with nothing to answer it. If the window is the "
                    "behavior under test, patch it in the test (shared_ui.testing.alert_shown).")
    return blocked


@pytest.fixture(autouse=True)
def _no_alert_nobody_can_answer(monkeypatch):
    for owner, name in ((shared_alert, "show_alert"), (windows_api, "show_error_popup")):
        monkeypatch.setattr(owner, name, refuse_past_the_fallback(f"{owner.__name__}.{name}"))


@pytest.fixture(autouse=True, scope="session")
def _only_files_of_this_run_go_to_the_trash(tmp_path_factory):
    folders = (tmp_path_factory.getbasetemp(), config.LIBRARY_ROOT.parent)

    def only_of_this_run(move):
        def moving(path, *to):
            if not any(Path(path).is_relative_to(folder) for folder in folders):
                pytest.fail(f"{path} is outside this run's own folders, so no test may move it.")
            return move(path, *to)
        return moving
    with pytest.MonkeyPatch.context() as patch:
        for owner, name in ((trash, "_move"), (library_trash, "to_the_trash")):
            patch.setattr(owner, name, only_of_this_run(getattr(owner, name)))
        yield


@pytest.fixture(autouse=True)
def _no_dialog_nobody_can_answer(monkeypatch):
    refuse_the_dialogs_nobody_can_answer(monkeypatch.setattr)


@pytest.fixture
def alerts():
    with alerts_kept() as kept:
        yield kept


@pytest.fixture
def alerts_answered_by():
    with contextlib.ExitStack() as answering:
        yield lambda answer: answering.enter_context(alert_shown(side_effect=answer))


@pytest.fixture(autouse=True)
def _enhance_presets_of_the_tests_own(monkeypatch, _this_tests_own_folder):
    monkeypatch.setattr(enhance_presets, "PRESETS_PATH",
                        _this_tests_own_folder / "enhance_presets.json")


def pytest_collection_finish(session):
    """gc.freeze moves the import graph out of the full gc.collect() each test's reap runs; collection finish is before pytest-qt's QApplication exists, so no widget is frozen alive. CPython still promotes a cycle made after the freeze through the generations and reaps it in a full collect."""
    gc.collect()
    gc.freeze()


_WIDGET_TAIL_ALLOWANCE_TWICE_THE_26_TO_27_MEASURED = 50


class _DeferredDeleteCounter(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.seen = 0

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.DeferredDelete:
            self.seen += 1
        return False


def _deliver_deferred_deletes() -> int:
    counter = _DeferredDeleteCounter()
    app = QApplication.instance()
    app.installEventFilter(counter)
    try:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    finally:
        app.removeEventFilter(counter)
    return counter.seen


def _deliver_the_deletions_already_scheduled():
    """A posted deleteLater is delivered only while an event loop spins, and PyQt queues a further deleteLater for each slot object of a destroyed sender, so deliver rounds until one deletes nothing."""
    if QApplication.instance() is None:
        return
    QCoreApplication.sendPostedEvents()
    while _deliver_deferred_deletes():
        QCoreApplication.sendPostedEvents()


def _widgets_something_still_holds() -> int:
    _deliver_the_deletions_already_scheduled()
    gc.collect()
    return len(QApplication.allWidgets())


@pytest.fixture(autouse=True, scope="session")
def _the_live_widget_count_stays_flat():
    before = len(QApplication.allWidgets()) if QApplication.instance() else 0
    yield
    if QApplication.instance() is None:
        return
    grown = _widgets_something_still_holds() - before
    assert grown <= _WIDGET_TAIL_ALLOWANCE_TWICE_THE_26_TO_27_MEASURED, (
        f"{grown} more live widgets at session end than at start: the "
        f"per-test reap is no longer keeping the live object count flat. "
        f"Still alive: {_windows_still_alive_and_the_tests_that_left_them()}"
    )


_TEST_THAT_FIRST_LEFT_EACH_WINDOW: dict[int, str] = {}


def _windows_left_alive() -> dict[int, QWidget]:
    return {shiboken6.getCppPointer(widget)[0]: widget
            for widget in QApplication.allWidgets() if widget.parentWidget() is None}


def _note_the_windows_left_alive_by(test: str) -> None:
    left_before = dict(_TEST_THAT_FIRST_LEFT_EACH_WINDOW)
    _TEST_THAT_FIRST_LEFT_EACH_WINDOW.clear()
    _TEST_THAT_FIRST_LEFT_EACH_WINDOW.update(
        (address, left_before.get(address, test)) for address in _windows_left_alive())


def _windows_still_alive_and_the_tests_that_left_them() -> str:
    return "; ".join(
        f"{type(window).__name__} with {len(window.findChildren(QWidget))} widgets inside, "
        f"left by {_TEST_THAT_FIRST_LEFT_EACH_WINDOW.get(address, 'no test seen')}"
        for address, window in _windows_left_alive().items())


def _refuse_to_run_the_app_every_test_shares(*_args):
    raise AssertionError(
        "quitting the app every test shares leaves the tests after this one waiting on timers that "
        "never fire: emit aboutToQuit, or run the loop in a program of its own with run_python")


@pytest.fixture(scope="session", autouse=True)
def _the_app_every_test_shares_is_never_run_and_quit():
    run = QApplication.exec
    QApplication.exec = staticmethod(_refuse_to_run_the_app_every_test_shares)
    yield
    QApplication.exec = run


@pytest.fixture(scope="session")
def _widgets_registered_this_test():
    """pytest-qt holds registered widgets weakly and spins the event loop once more after the test body, so a collection landing inside a shown gallery's paint frees the tree under it."""
    held = []
    register = QtBot.addWidget

    def register_and_hold(bot, widget, **kwargs):
        register(bot, widget, **kwargs)
        held.append(widget)

    QtBot.addWidget = register_and_hold
    yield held
    QtBot.addWidget = register


@pytest.fixture(autouse=True)
def _collect_widgets_between_tests(request, _widgets_registered_this_test):
    """Widgets form reference cycles whose C++ objects linger until the cyclic collector runs; collect after each test, then deliver the deletions, and drain again at each test's start because pytest releases the last test's fixtures after every teardown hook; left to pile up across a full run, they corrupt Qt's heap."""
    _deliver_the_deletions_already_scheduled()
    yield
    # By now pytest-qt has closed what the test registered, so letting go of it here cannot free anything Qt is still drawing.
    _widgets_registered_this_test.clear()
    gc.collect()
    _deliver_the_deletions_already_scheduled()
    _note_the_windows_left_alive_by(request.node.nodeid)


def _alive(widget_ref):
    widget = widget_ref()
    return widget if widget is not None and shiboken6.isValid(widget) else None


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item):
    """pytest-qt closes every widget a test registered, and closing one a close already deleted (a slideshow's window deletes itself on close) raises; this suite holds each registered widget, so pytest-qt's weak reference to it never lets it go."""
    item.qt_widgets = [(functools.partial(_alive, widget_ref), before_close)
                       for widget_ref, before_close in getattr(item, "qt_widgets", [])]
    return (yield)


@pytest.hookimpl(hookwrapper=True)
def pytest_timeout_cancel_timer(item):
    """pytest-timeout leaves each test's cancel timer on the test once it has run, and every later collection walks them."""
    yield
    vars(item).pop("cancel_timeout", None)


def _print_qt_message(_kind, _context, message):
    print(message, file=sys.stderr)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_thread_hop: leave the gallery's off-thread work on its pool thread")
    qInstallMessageHandler(_print_qt_message)


@pytest.fixture
def db(tmp_path):
    return database_in(tmp_path)


@pytest.fixture(autouse=True)
def _off_thread_work_runs_inline(request, monkeypatch):
    if request.node.get_closest_marker("real_thread_hop"):
        return

    monkeypatch.setattr(GalleryView, "off_thread",
                        lambda self, work, done: done(work()))
    for module in (action_row, viewport, funestra_slideshow, enhancements, region_openings,
                   flick_frames):
        monkeypatch.setattr(module, "run_off_thread",
                            lambda work, done, *, owner: done(work()))
    monkeypatch.setattr(CombineController, "_after_painting",
                        lambda self, work: work())
    monkeypatch.setattr(GalleryView, "_after_painting", lambda self, work: work())


@pytest.fixture(autouse=True)
def _thumbnails_start_at_once(monkeypatch):
    monkeypatch.setattr(looping_preview, "STAGGER_SPAN_MS", 0)


@pytest.fixture(autouse=True)
def _previews_start_running():
    omnipause.freeze(False)
    yield
    omnipause.freeze(False)


@pytest.fixture(autouse=True)
def _no_mouse_button_left_held():
    """QTest carries pressed buttons from one event to the next, so a drag whose QDrag.exec is stood in for leaves its button held for the next test."""
    yield
    if QApplication.instance() is None:
        return
    stand_in = QWidget()
    for button in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton,
                   Qt.MouseButton.RightButton):
        QTest.mouseRelease(stand_in, button)


@pytest.fixture(autouse=True, scope="session")
def _cycles_collected_on_the_gui_thread_as_the_app_collects_them(qapp):
    collection = collect_cycles_on_the_gui_thread(qapp)
    yield
    collection.stop()


@pytest.fixture(autouse=True, scope="session")
def _context_menus_open_on_release(qapp):
    """Offscreen, Qt opens a context menu on the press; Windows opens it on the release."""
    qapp.styleHints().setContextMenuTrigger(Qt.ContextMenuTrigger.Release)


@pytest.fixture(autouse=True)
def _no_outline_detector_but_the_ones_a_test_installs(monkeypatch):
    monkeypatch.setattr(detail_parts, "list_outline_detector_files", list)


@pytest.fixture
def another_program():
    program = subprocess.Popen([sys._base_executable, "-c", "import time; time.sleep(120)"],
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    yield program
    program.kill()
    program.wait()


@pytest.fixture(autouse=True)
def _every_test_hears_the_osr2_beat_on_a_port_of_its_own_and_tells_it_to_no_one(monkeypatch):
    the_beat_reaches_no_one(monkeypatch.setenv)
    yield
    let_go_of_the_beat()
