from __future__ import annotations

import json
import logging
import random
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from app_support.logging_utils import configure_logging, install_exception_logging

from origenerator import (
    collection_notes,
    comfyui_folders,
    config,
    flick_finales,
    gallery,
    library_upkeep,
    places_backfill,
)
from origenerator.app_state import AppState
from origenerator.base_backfill import queue_base_renders
from origenerator.base_render_fold import TARGET_KEY as BASE_RENDER_TARGET_KEY
from origenerator.branch_session import is_branch_session
from origenerator.evolver_export import EvolverInbox
from origenerator.experiments.background import queue_experiments
from origenerator.experiments.policy import ExperimentPolicy
from origenerator.generation_state import GenerationSource
from origenerator.landed_while_away import running_trainings
from origenerator.qt_messages import install_qt_message_logging
from origenerator.single_instance import Copies
from origenerator.workflows import WORKFLOW_REGISTRY

logger = logging.getLogger(__name__)

RESERVED_SECONDS = 120


@dataclass(frozen=True)
class Turn:
    did: str
    holds_the_graphics_card: bool
    origenerator_open: bool = False


@dataclass(frozen=True)
class Machine:
    app_open: Callable[[], bool]
    keep_up_the_library: Callable[[], int]
    training_running: Callable[[], bool]
    comfyui_busy: Callable[[], bool]
    batches_due: Callable[[], bool]
    queue_batches: Callable[[], None]
    notes_due: Callable[[], bool]
    take_notes: Callable[[], None]


def _nothing_while_the_graphics_card_is_in_use(machine: Machine) -> Turn | None:
    if machine.training_running():
        return Turn("nothing to do while a fix is training", True)
    if machine.comfyui_busy():
        return Turn("nothing to do while ComfyUI is still working", False)
    return None


def take_a_turn(machine: Machine) -> Turn:
    if machine.app_open():
        return Turn("nothing to do while Origenerator is open", machine.training_running(),
                    origenerator_open=True)
    tidied = machine.keep_up_the_library()
    turn = _start_what_is_due(machine)
    return replace(turn, did=f"tidied the library; {turn.did}") if tidied else turn


def _start_what_is_due(machine: Machine) -> Turn:
    if machine.app_open():
        return Turn("nothing more to do now that Origenerator is open", machine.training_running())
    if (nothing := _nothing_while_the_graphics_card_is_in_use(machine)) is not None:
        return nothing
    if machine.batches_due():
        machine.queue_batches()
        return Turn("handed ComfyUI the work Origenerator left as it closed", machine.training_running())
    if machine.notes_due():
        machine.take_notes()
        return Turn("took notes on the collection", machine.training_running())
    return Turn("nothing to do", machine.training_running())


def _left_work() -> Path:
    return config.LIBRARY_STATE_DIR / "work left for while closed"


def leave_work_for_while_closed() -> None:
    _left_work().touch()


def forget_work_left() -> None:
    _left_work().unlink(missing_ok=True)


def work_left() -> bool:
    return _left_work().exists()


def queue_the_work_left(jobs, db, rows: list[dict], *, experiments_on: bool, finales_on: bool,
                        policy) -> int:
    queued = flick_finales.queue_finales(jobs, db, rows) if finales_on else 0
    if experiments_on:
        index = gallery.image_config_index_of(rows)
        queued += queue_experiments(rows, policy, lambda proposal: jobs.start_prepared(
            gallery.folder_key_for(proposal.workflow.name, proposal.params, index),
            proposal.workflow, proposal.params, source=GenerationSource.EXPERIMENT))
    return queued + queue_base_renders(rows, lambda workflow, params: jobs.start_prepared(
        f"base_render/{params[BASE_RENDER_TARGET_KEY]}", workflow, params,
        source=GenerationSource.BASE_RENDER))


def _comfyui_busy(client) -> bool:
    try:
        return bool(client.fetch_queue())
    except Exception as e:
        logger.info("ComfyUI could not be asked what it is doing: %s", e)
        return False


def _handed_over(db, client, queue: Callable[[object], int]) -> int:
    from PySide6.QtCore import QCoreApplication  # noqa: PLC0415
    from shared_ui.gui_thread_collection import the_application  # noqa: PLC0415

    from origenerator.gui.job_queue import JobQueue  # noqa: PLC0415

    _app = the_application(QCoreApplication, [])
    jobs = JobQueue(db, client)
    jobs.close()
    queued = queue(jobs)
    jobs.flush_to_server()
    return queued


def hand_comfyui_the_work_left(db, client, ui: AppState) -> None:
    def everything(jobs) -> int:
        return (queue_the_work_left(jobs, db, db.list_generations(),
                                      experiments_on=ui.get("experiments_enabled") is True,
                                      finales_on=flick_finales.SWITCHED_ON,
                                      policy=ExperimentPolicy(registry=WORKFLOW_REGISTRY,
                                                              rng=random.Random()))
                + places_backfill.queue_finding_for_the_absence(db, client))

    queued = _handed_over(db, client, everything)
    forget_work_left()
    logger.info("Handed ComfyUI %d run(s) Origenerator left for while it is closed", queued)


def _out_of_time(arguments: list[str]) -> Callable[[], bool]:
    if "--within" not in arguments:
        return lambda: False
    stop_at = time.monotonic() + float(arguments[arguments.index("--within") + 1]) - RESERVED_SECONDS
    return lambda: time.monotonic() >= stop_at


def main(arguments: list[str] | None = None) -> int:
    out_of_time = _out_of_time(sys.argv[1:] if arguments is None else arguments)
    if is_branch_session():
        print(json.dumps({"did": "nothing to do, since a preview leaves this to production",
                          "holds_the_graphics_card": False}))
        return 0
    configure_logging("", config.STATE_DIR / "origenerator.log")
    install_exception_logging(logger)
    install_qt_message_logging()
    from origenerator.comfyui_client import ComfyUIClient  # noqa: PLC0415
    from origenerator.db import Database  # noqa: PLC0415

    db = Database(config.LIBRARY_STATE_DIR / "origenerator.db")
    client = ComfyUIClient(folders=comfyui_folders.COMFYUI_FOLDERS,
                           job_name="Origenerator's work while closed")
    copies = Copies(config.LIBRARY_STATE_DIR)
    ui = AppState(config.UI_STATE_PATH)
    unmeant: list[str] = []

    def app_open() -> bool:
        return copies.one_holds_the_library() or copies.one_is_closing()

    turn = take_a_turn(Machine(
        app_open=app_open,
        keep_up_the_library=lambda: library_upkeep.keep_up(
            library_upkeep.the_library_here(db, EvolverInbox(), out_of_time), app_open=app_open,
            tell_of_changes=unmeant.append),
        training_running=lambda: bool(running_trainings()),
        comfyui_busy=lambda: _comfyui_busy(client), batches_due=work_left,
        queue_batches=lambda: hand_comfyui_the_work_left(db, client, ui),
        notes_due=lambda: collection_notes.are_due(db, config.COLLECTION_NOTES_PATH),
        take_notes=lambda: collection_notes.take_a_sitting(db, client, config.COLLECTION_NOTES_PATH)))
    print(json.dumps({"did": turn.did, "holds_the_graphics_card": turn.holds_the_graphics_card,
                      "unexpected_library_changes": unmeant, "origenerator_open": turn.origenerator_open}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
