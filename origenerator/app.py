# ruff: noqa: PLC0415
# Imports below are late on purpose: QT_SCALE_FACTOR must be set before Qt's platform plugin starts, and the voice runtimes load before Qt.
from __future__ import annotations

import contextlib
import os
import sys
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from app_support import origenerator_handoff
from app_support.pcloud.running import bring_up_pcloud
from app_support.process_identity import ProcessNamer
from app_support.processes import seconds_since_this_process_started
from shared_ui.preview import Preview, taskbar_identity

from origenerator import alert
from origenerator.boot_passes import MAINTENANCE, Library, run_maintenance
from origenerator.boot_steps import (
    BUILDING_THE_INTERFACE,
    CONNECTING,
    OPENING_THE_LIBRARY,
    STARTING_PCLOUD,
    STARTING_THE_SERVER,
    boot_steps,
    hosted_boot_steps,
)
from origenerator.branch_session import shown_as

_CLIENT_ID_KEY = "comfyui_client_id"


def resolve_comfyui_client_id(app_state) -> str:
    """ComfyUI sends a running prompt's messages only to the client id that submitted it."""
    stored = app_state.get(_CLIENT_ID_KEY)
    if isinstance(stored, str) and stored:
        return stored
    client_id = str(uuid.uuid4())
    app_state.set(_CLIENT_ID_KEY, client_id)
    app_state.save()
    return client_id


CHECKOUT = Path(__file__).resolve().parent.parent


def _the_preview_on_the_taskbar(preview: Preview | None, state_dir: Path):
    from shared_ui.preview_taskbar import preview_on_the_taskbar

    from origenerator.fun_time_mode import WINDOW_TITLE
    return preview_on_the_taskbar(WINDOW_TITLE, CHECKOUT / "icon.ico", preview, CHECKOUT, state_dir)


def _taskbar_identity(app, fun_time, preview: Preview | None, state_dir: Path):
    if sys.platform != "win32":
        return None
    from app_support.win32 import described_taskbar_app, dress_window

    from origenerator.gui.taskbar_identity import TaskbarIdentity
    from origenerator.win32 import APP_USER_MODEL_ID
    taskbar = TaskbarIdentity(app, taskbar_identity(APP_USER_MODEL_ID, preview),
                              _the_preview_on_the_taskbar(preview, state_dir),
                              dress=dress_window, described=described_taskbar_app)
    if fun_time is not None and fun_time.taskbar_identity:
        taskbar.join(fun_time.taskbar_identity)
    return taskbar


def _name_this_process() -> None:
    ProcessNamer("Origenerator", icon=CHECKOUT / "icon.ico").name_this_process(
        "Origenerator", interpreter="python.exe")


def _init_windows_taskbar_identity(identity: str | None, preview: Preview | None) -> None:
    """Windows groups the pinned shortcut and the window as one app only when both carry the same AppUserModelID."""
    if sys.platform != "win32":
        return
    from app_support.win32 import set_app_user_model_id, stamp_pinned_shortcuts

    from origenerator.win32 import APP_USER_MODEL_ID
    with contextlib.suppress(OSError):
        set_app_user_model_id(identity or taskbar_identity(APP_USER_MODEL_ID, preview))
    if identity is None:
        import logging

        log = logging.getLogger(__name__)
        for pin, refusal in stamp_pinned_shortcuts(APP_USER_MODEL_ID, ["Origenerator"]).items():
            if refusal is None:
                log.info("Stamped AppUserModelID on %s", pin)
            else:
                log.warning("Could not stamp AppUserModelID on %s: %s", pin, refusal)


def _warm_voice_runtimes() -> None:
    """ctranslate2 and onnxruntime fail with an access violation or DLL init error when imported after Qt; a broken install raises OSError."""
    for module in ("onnxruntime", "ctranslate2"):
        with contextlib.suppress(Exception):
            __import__(module)


def _configure_logging(state_dir: Path):
    import logging

    from app_support.logging_utils import configure_logging, install_exception_logging

    from origenerator.qt_messages import install_qt_message_logging

    try:
        configure_logging("", state_dir / "origenerator.log", console=True)
    except OSError:
        logging.basicConfig(level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    install_qt_message_logging()
    logger = logging.getLogger(__name__)
    install_exception_logging(logger)
    return logger


def _log_the_check_to_stderr():
    import logging

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return logging.getLogger(__name__)


def _arm_the_crash_log(state_dir: Path, logger):
    import faulthandler
    from datetime import UTC, datetime

    from origenerator import crash_notes

    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        stream = open(  # noqa: SIM115
            state_dir / "origenerator_crash.log", "a", encoding="utf-8")
        launched = datetime.now(UTC).astimezone().isoformat(timespec="seconds")
        stream.write(f"\n=== launched {launched} ===\n")
        stream.flush()
        faulthandler.enable(file=stream, all_threads=True)
        crash_notes.write_notes_to(stream)
    except Exception as e:
        logger.warning("Crash log unavailable: %s", e)
        return None
    return stream


WAITING_FOR_THE_OTHER_COPY = "Waiting for the other copy to finish closing..."
def _say_where_the_window_comes_up(fun_time, ui_state_path: Path):
    from app_support.loading_screen import meeting_place

    from origenerator.app_state import AppState
    from origenerator.gui.window_monitor import GEOMETRY_KEY, the_window_saved_in

    next_launch = None if fun_time is not None else meeting_place(os.environ)
    if next_launch is not None:
        next_launch.say_where_the_app_comes_up(the_window_saved_in(AppState(ui_state_path).get(GEOMETRY_KEY)))
    return next_launch


def _open_the_loading(fun_time, app, logger, preview, taskbar):
    from origenerator.gui.loading_screen import Loading, loading_screen

    if fun_time is not None:
        return Loading(app, logger, None)
    app_id, button = (None, None) if taskbar is None else taskbar.wearing
    screen = loading_screen(CHECKOUT / "icon.ico", preview, boot_steps(MAINTENANCE),
                            app_id=app_id, taskbar=button)
    return Loading(app, logger, screen)


def _build_window(client, library, app_state, boot, next_launch):
    from origenerator.gui.core import Core, Launch, SatellitesServedFirst

    launch = Launch(boot.preview, boot.taskbar, next_launch)
    if boot.fun_time is None:
        return Core(client, library.db, app_state, launch=launch, inbox=library.inbox)
    from origenerator.where_the_time_went import LooksAtAThread, read_seconds, spent_between

    began = read_seconds()
    watching_the_build = contextlib.ExitStack()
    watched = []

    def the_satellites_have_their_lists() -> None:
        boot.logger.info("Boot: the Satellites have their lists; since what they play was "
                         "begun %s", spent_between(began, read_seconds()))
        watched.append((read_seconds(), watching_the_build.enter_context(
            LooksAtAThread(threading.get_ident()))))

    def the_window_is_built() -> None:
        watching_the_build.close()
        for served_at, looks in watched:
            boot.logger.info("Boot: the window is built; %s; %s",
                             spent_between(served_at, read_seconds()), looks.said_in_one_line())

    window = Core(client, library.db, app_state, fun_time=boot.fun_time, launch=launch,
                  inbox=library.inbox,
                  satellites_first=SatellitesServedFirst(served=the_satellites_have_their_lists))
    boot.logger.info("Boot: what the Satellites play is built; %s",
                     spent_between(began, read_seconds()))
    window.once_the_satellites_are_served(the_window_is_built)
    if not boot.fun_time.in_a_headset:
        window.once_the_satellites_are_served(window.showMinimized)
    return window


def _put_away_unseen(window, app, crash_log) -> None:
    window.close()
    freeze_watch = None
    if crash_log is not None:
        from origenerator.freeze_watch import watch_the_window
        freeze_watch = watch_the_window(app, crash_log)
        freeze_watch.end_the_process_if_the_close_sticks()
    _run_the_loop_only_to_quit(app)
    _hand_comfyui_what_runs_while_closed(window, freeze_watch)


def _hand_comfyui_what_runs_while_closed(window, freeze_watch) -> None:
    if freeze_watch is not None:
        freeze_watch.end_the_process_if_the_hand_over_sticks()
    window.hand_comfyui_what_runs_while_closed()
    if freeze_watch is not None:
        freeze_watch.end_the_process_if_the_close_sticks()


def _run_the_loop_only_to_quit(app) -> None:
    from origenerator.gui.deferred import defer

    defer(app, app.quit)
    app.exec()


def _disconnect(client) -> None:
    client.stop()
    client.wait(3000)


def _watch_for_fun_time(window, state_dir, library_state_dir):
    from origenerator.gui.fun_time_watch import FunTimeWatch

    watch = FunTimeWatch(state_dir, take_over=window.become_hosted,
                         device_claimed=window.the_session_has_the_device,
                         showing_on=window.slideshow_showing_on,
                         library_state_dir=library_state_dir)
    window.handed_back.connect(watch.renew)
    return watch


def _refuse_an_incomplete_overlay(missing: tuple[str, ...], fun_time) -> int:
    from origenerator.content import EXAMPLE_CONTENT, LOCAL_CONTENT

    message = (
        f"{LOCAL_CONTENT} is missing {len(missing)} key(s) this version needs:\n\n"
        + "\n".join(f"    {key}" for key in missing)
        + f"\n\nCopy them from {EXAMPLE_CONTENT.name}. A key can be left empty "
          "to switch that feature off."
    )
    print(f"Origenerator: {message}", file=sys.stderr)
    if fun_time is None:
        alert.error("Origenerator: incomplete content overlay", message, a_session_can_work_on=True)
    return 1


def _refuse_a_library_of_its_own(checkout: Path, fun_time) -> int:
    message = (
        f"This copy runs from {checkout}, which is not the production Origenerator's "
        "folder, and it was not started as a preview, so it would open a gallery of "
        "its own beside yours. It does not start. A branch's copy starts with the "
        "launch_preview_branch.vbs in its folder."
    )
    print(f"Origenerator: {message}", file=sys.stderr)
    if fun_time is None:
        alert.error("Origenerator: not the production copy", message, a_session_can_work_on=False)
    return 1


def _say_what_evolver_no_longer_agrees_with(fun_time) -> None:
    from origenerator import evolver_agreement

    said = evolver_agreement.disagreements(
        evolver_agreement.our_side(), evolver_agreement.evolver_checkout())
    if not said:
        return
    message = ("Origenerator and Evolver no longer agree about the hand-off, so a "
               "sent video may arrive where nothing reads it:\n\n"
               + "\n".join(f"    {line}" for line in said))
    print(f"Origenerator: {message}", file=sys.stderr)
    if fun_time is None:
        alert.error("Origenerator: Evolver has moved", message, a_session_can_work_on=True)


def _nobody_shown(_step: str) -> None:
    pass


def what_fun_time_is_shown(fun_time, preview: Preview | None) -> Callable[[str], None]:
    if fun_time is None or fun_time.loading_port is None:
        return _nobody_shown
    from shared_ui.loading_relay import LoadingRelay

    return LoadingRelay.to_port(fun_time.loading_port, wordmark="Origenerator",
                                icon=CHECKOUT / "icon.ico", preview=preview,
                                steps=hosted_boot_steps(MAINTENANCE)).say


def watch_the_startup(log, preview: Preview | None, state_dir: Path):
    from shared_ui.preview_icon import icon_file
    from shared_ui.startup_watch import StartupWatch

    from origenerator.alert import ICON_FILE, WORK_ON_THIS

    return StartupWatch("Origenerator", log=log, icon=icon_file(ICON_FILE, preview, state_dir),
                        work_on_this=WORK_ON_THIS)


@dataclass
class Boot:
    app: object
    fun_time: object
    preview: Preview | None
    taskbar: object
    logger: object
    state_dir: Path
    library_state_dir: Path
    loading: object = None
    claim: object = None
    crash_log: object = None
    clicked_toasts: object = None
    watch: object = None
    freeze_watch: object = None
    behind: object = None
    shows_fun_time: Callable[[str], None] = _nobody_shown
    startup: object = None

    @property
    def waits_for_comfyui(self) -> bool:
        return self.fun_time is None

    def start_comfyui_first(self) -> None:
        if not self.waits_for_comfyui:
            return
        from origenerator import comfyui_launcher
        from origenerator.config import COMFYUI_DIR, COMFYUI_HOST, COMFYUI_PORT

        self.say(STARTING_THE_SERVER)
        comfyui_launcher.ensure_comfyui_server(
            self.logger, comfyui_launcher.Address(COMFYUI_HOST, COMFYUI_PORT), COMFYUI_DIR,
            on_status=self.say, pump_events=self.app.processEvents,
        )

    def bring_up_pcloud_first(self) -> None:
        if not self.waits_for_comfyui:
            return
        from origenerator.config import NON_AI_DIR, VR_DIR

        folders = [NON_AI_DIR, *(() if VR_DIR is None else (VR_DIR,))]
        from origenerator.gui.loading_screen import LoadingCanceled

        if not bring_up_pcloud(folders, log=self.logger.info,
                               on_starting=lambda: self.say(STARTING_PCLOUD),
                               canceled=self._canceled_while_waiting):
            raise LoadingCanceled

    def _canceled_while_waiting(self) -> bool:
        from origenerator.gui.loading_screen import LoadingCanceled

        try:
            self.stop_if_canceled()
        except LoadingCanceled:
            return True
        return False

    def maintenance_before_the_window(self):
        return MAINTENANCE if self.waits_for_comfyui else ()

    def finish_core_behind(self, library: Library, window) -> None:
        if self.waits_for_comfyui:
            return
        from origenerator.gui.behind_the_window import (
            WorkBehindTheWindow,
            finish_core_behind_the_window,
        )

        self.behind = WorkBehindTheWindow()
        window.once_the_satellites_are_served(partial(
            finish_core_behind_the_window, library, self.logger, owner=self.app, behind=self.behind,
            say=self._say_behind_the_window,
            tidied=window.restore_what_only_core_shows, then=window.core_is_ready))

    def _say_behind_the_window(self, step: str) -> None:
        self.logger.info(step)
        self.shows_fun_time(step)

    def say(self, step: str) -> None:
        if self.loading is None:
            self.loading = _open_the_loading(self.fun_time, self.app, self.logger,
                                             self.preview, self.taskbar)
            if self.startup is not None:
                self.startup.reached()
        self.loading.say(step)
        self.shows_fun_time(step)

    def stop_if_canceled(self) -> None:
        self.loading.stop_if_canceled()

    def done(self) -> None:
        if self.loading is not None:
            self.loading.done()

    def claim_the_library(self, copies) -> int | None:
        self.logger.info("Startup step: %s took %.1fs", "starting Python and loading Origenerator's code",
                         seconds_since_this_process_started())
        self.claim = copies.claim_the_library()
        if self.fun_time is None:
            refused = None if self.claim is not None else self._claim_what_another_copy_holds(copies)
            if refused is not None:
                return refused
            self._watch_the_startup()
        if self.claim is not None:
            self.claim.closes_with(self.app)
        return None

    def _claim_what_another_copy_holds(self, copies) -> int | None:
        from origenerator.app_link import made_for_a_click

        if copies.one_is_closing():
            self.logger.info("Another copy is closing; waiting for it to let go of the library")
            self.say(WAITING_FOR_THE_OTHER_COPY)
            self.claim = copies.claim_the_library_once_the_closing_one_lets_go()
            if self.claim is not None:
                return None
        elif made_for_a_click():
            self.logger.info("Another copy of Origenerator is already running; the click is left to it")
            return 0
        self.done()
        self.loading = None
        self.logger.warning("Another copy of Origenerator is already running")
        self.claim = copies.claim_the_library_if_asked_to_end_the_other()
        if self.claim is None:
            self.logger.warning("Left the other copy of Origenerator running; not starting")
            return 1
        self.logger.info("Ended the other copy of Origenerator; starting in its place")
        return None

    def _watch_the_startup(self) -> None:
        self.startup = watch_the_startup(self.logger.error, self.preview, self.state_dir)
        if self.loading is not None:
            self.startup.reached()

    def offer_to_fun_time(self) -> None:
        if self.fun_time is None:
            origenerator_handoff.offer_this_process(self.state_dir, self.library_state_dir,
                                                    starting=True)

    def arm_the_crash_log(self) -> None:
        self.crash_log = _arm_the_crash_log(self.state_dir, self.logger)

    def listen_for_clicked_toasts(self, checkout: Path) -> None:
        from origenerator.gui.link_listener import LinkListener

        self.clicked_toasts = LinkListener(checkout=checkout, parent=self.app)

    def show(self, window) -> None:
        if self.fun_time is None:
            self.watch = _watch_for_fun_time(window, self.state_dir, self.library_state_dir)
        still_offered = self.watch is not None and self.watch.stands_its_offer()
        if still_offered:
            window.show()
        self.done()
        if still_offered:
            from shared_ui.foreground import bring_to_front
            bring_to_front(window)
        self.clicked_toasts.answer_with(window.go_to_generation)

    def run(self) -> int:
        from origenerator.freeze_watch import watch_the_window

        self.freeze_watch = (None if self.crash_log is None
                             else watch_the_window(self.app, self.crash_log))
        return self.app.exec()

    def cancel(self, window, client) -> int:
        self.logger.info("Loading canceled from the loading screen")
        if window is not None:
            _put_away_unseen(window, self.app, self.crash_log)
        _disconnect(client)
        origenerator_handoff.withdraw_the_offer(self.state_dir, self.library_state_dir)
        if self.claim is not None:
            self.claim.let_go()
        self.done()
        return 0

    def close(self, window, client) -> None:
        if self.behind is not None:
            self.behind.wait_for_the_tidying()
        if self.watch is not None:
            self.watch.withdraw()
        _hand_comfyui_what_runs_while_closed(window, self.freeze_watch)
        _disconnect(client)
        if self.claim is not None:
            self.claim.let_go()


def _check_the_launch(logger) -> int:
    from origenerator import app_state, comfyui_client, db  # noqa: F401
    from origenerator.gui import core  # noqa: F401

    logger.info("Launch check passed (%s)", sys.executable)
    return 0


def main(argv: list[str] | None = None) -> int:
    from origenerator.fun_time_mode import parse_app_args

    words = sys.argv[1:] if argv is None else argv
    app_args = parse_app_args(words)
    if app_args.rehearse:
        from origenerator.fun_time_mode import REHEARSE_FLAG
        from origenerator.hosted_rehearsal import rehearse
        return rehearse([word for word in words if word != REHEARSE_FLAG])
    fun_time = app_args.fun_time
    if fun_time is not None:
        from origenerator.ui_scale import apply_room_scale
        apply_room_scale(in_a_headset=fun_time.in_a_headset)
    _warm_voice_runtimes()
    preview = shown_as(CHECKOUT)
    _init_windows_taskbar_identity(fun_time and fun_time.taskbar_identity, preview)
    _name_this_process()

    from shared_ui.application import application

    with application(sys.argv[:1]) as app:
        return _boot_and_run(app, app_args, preview)


def _open_the_library(boot, client) -> Library:
    from origenerator.config import COMFYUI_LOG_DIR, DB_PATH, OUTPUT_PLACES, THUMB_DIR
    from origenerator.db import Database
    from origenerator.evolver_export import default_inbox
    from origenerator.inflight import in_flight_at
    from origenerator.warm_gun_records import PhoneRecords

    boot.say(OPENING_THE_LIBRARY)
    boot.logger.info("Library: %s", DB_PATH)
    db = Database(DB_PATH)
    library = Library(db=db, client=client, places=OUTPUT_PLACES, thumb_dir=THUMB_DIR,
                      log_dir=COMFYUI_LOG_DIR, inbox=default_inbox(), in_flight=in_flight_at(db))
    run_maintenance(library, boot.maintenance_before_the_window(), boot.say, boot.logger)
    PhoneRecords.of_this_library(db, preview=boot.preview is not None).watch()
    return library


def _boot_and_run(app, app_args, preview) -> int:
    fun_time = app_args.fun_time
    from origenerator.content import missing_overlay_keys
    missing = missing_overlay_keys()
    if missing:
        return _refuse_an_incomplete_overlay(missing, fun_time)

    from origenerator import config
    from origenerator.comfyui_folders import COMFYUI_FOLDERS
    from origenerator.config import (
        COMFYUI_HOST,
        COMFYUI_PORT,
        LIBRARY_STATE_DIR,
        PRODUCTION_CHECKOUT,
        STATE_DIR,
        UI_STATE_PATH,
    )

    if config.STARTS_A_LIBRARY_OF_ITS_OWN:
        return _refuse_a_library_of_its_own(config.PROJECT_DIR, fun_time)

    logger = (_log_the_check_to_stderr() if app_args.check_launch
              else _configure_logging(STATE_DIR))
    _say_what_evolver_no_longer_agrees_with(fun_time)
    from origenerator.gui.stylesheet import dress_application
    dress_application(app, preview)
    taskbar = _taskbar_identity(app, fun_time, preview, STATE_DIR)
    if app_args.check_launch:
        return _check_the_launch(logger)
    from origenerator.prompt_tokens import read_ahead
    read_ahead()

    next_launch = _say_where_the_window_comes_up(fun_time, UI_STATE_PATH)
    from origenerator.single_instance import Copies
    boot = Boot(app, fun_time, preview, taskbar, logger, STATE_DIR, LIBRARY_STATE_DIR,
                shows_fun_time=what_fun_time_is_shown(fun_time, preview))
    refused = boot.claim_the_library(Copies(LIBRARY_STATE_DIR))
    if refused is not None:
        return refused
    boot.offer_to_fun_time()
    boot.arm_the_crash_log()
    boot.listen_for_clicked_toasts(PRODUCTION_CHECKOUT)

    from origenerator.app_state import AppState
    app_state = AppState(UI_STATE_PATH)

    from origenerator.comfyui_client import ComfyUIClient
    client = ComfyUIClient(
        host=COMFYUI_HOST, port=COMFYUI_PORT,
        client_id=resolve_comfyui_client_id(app_state),
        folders=COMFYUI_FOLDERS,
    )

    from origenerator.gui.loading_screen import LoadingCanceled
    window = None
    try:
        boot.start_comfyui_first()
        boot.bring_up_pcloud_first()
        library = _open_the_library(boot, client)

        boot.say(CONNECTING)
        client.start()

        boot.say(BUILDING_THE_INTERFACE)
        window = _build_window(client, library, app_state, boot, next_launch)
        boot.stop_if_canceled()
    except LoadingCanceled:
        return boot.cancel(window, client)

    boot.finish_core_behind(library, window)
    boot.show(window)
    exit_code = boot.run()
    boot.close(window, client)
    from origenerator.landed_while_away import hand_over_what_is_in_flight
    from origenerator.win32 import APP_USER_MODEL_ID
    hand_over_what_is_in_flight(library.db, taskbar_identity(APP_USER_MODEL_ID, preview))
    return exit_code
