from __future__ import annotations

import logging
import os
import sys
import time
from collections.abc import Callable
from typing import NamedTuple

from app_support.logging_utils import configure_logging, install_exception_logging

from origenerator import app_link, fix_training, look_training, lora_training
from origenerator.comfyui_api import ComfyUIApi
from origenerator.comfyui_folders import COMFYUI_FOLDERS
from origenerator.config import (
    COMFYUI_HOST,
    COMFYUI_PORT,
    LIBRARY_STATE_DIR,
    OUTPUT_PLACES,
    STATE_DIR,
    THUMB_DIR,
)
from origenerator.db import Database
from origenerator.generation_state import GenerationStatus
from origenerator.inflight import finish_what_landed, take_in_what_landed
from origenerator.output_places import OutputFolders
from origenerator.run_toast import Toast, outcome_of_row, toast_for
from origenerator.single_instance import Copies
from origenerator.toast_raising import raise_toast

logger = logging.getLogger(__name__)

POLL_SECONDS = 15.0

PATIENCE_FOR_THE_LONGEST_RUN_SECONDS = 4 * 60 * 60

THIS_LIBRARY = OutputFolders(OUTPUT_PLACES, THUMB_DIR)

CARRIES_THE_IDENTITY = "ORIGENERATOR_TOAST_IDENTITY"


def runs_left_in_flight(db) -> list[dict]:
    return [row for row in reversed(db.list_generations())
            if row.get("status") == GenerationStatus.RUNNING]


def take_what_landed(db, api, row: dict, folders: OutputFolders) -> Toast | None:
    if not take_in_what_landed(db, api, row, folders):
        return None
    landed = db.get_generation(row["prompt_id"]) or row
    toast = toast_for(outcome_of_row(landed, ok=True, seconds=landed.get("duration_seconds")))
    finish_what_landed(db, row["prompt_id"], folders)
    return toast


def training_toast(job: dict) -> Toast | None:
    trainer = lora_training.trainer_of(job)
    status = lora_training.read_status(job) or {}
    return toast_for(lora_training.outcome_of(
        job, ok=status.get("state") == "done",
        seconds=None if trainer is None else lora_training.time_taken(job, trainer)))


def running_trainings() -> list[dict]:
    return fix_training.running_trainings() + look_training.running_trainings()


def _training_ended(job: dict, announce) -> bool:
    trainer = lora_training.trainer_of(job)
    if trainer is not None and trainer.running():
        return False
    if (toast := training_toast(job)) is not None:
        announce(toast)
    return True


class Waiting(NamedTuple):
    sleep: Callable[[float], object] = time.sleep
    folders: OutputFolders = THIS_LIBRARY
    patience_seconds: float = PATIENCE_FOR_THE_LONGEST_RUN_SECONDS
    trainings: list | None = None


def watch(db, api, *, announce, app_is_running, waiting: Waiting | None = None) -> None:
    sleep, folders, patience_seconds, trainings = waiting or Waiting()
    training = list(running_trainings() if trainings is None else trainings)
    giving_up_at = time.monotonic() + patience_seconds
    while not app_is_running():
        training = [job for job in training if not _training_ended(job, announce)]
        in_flight = runs_left_in_flight(db)
        if not in_flight and not training:
            logger.info("Stopped waiting: every run left in flight has landed")
            return
        for row in in_flight:
            try:
                toast = take_what_landed(db, api, row, folders)
            except Exception as e:
                logger.warning("Could not take in %s: %s", row.get("prompt_id"), e)
                continue
            if toast is not None:
                announce(toast)
        if time.monotonic() >= giving_up_at:
            logger.info("Stopped waiting: gave up on %d run(s) still in flight",
                        len(runs_left_in_flight(db)))
            return
        sleep(POLL_SECONDS)
    logger.info("Stopped waiting: Origenerator is open again")


def hand_over_what_is_in_flight(db, identity: str, *, spawn=None) -> bool:
    if not runs_left_in_flight(db) and not running_trainings():
        return False
    (spawn or _start_a_watcher)(identity)
    return True


def _start_a_watcher(identity: str) -> None:
    import subprocess  # noqa: PLC0415
    try:
        watcher = subprocess.Popen(
            [str(app_link.windowless_interpreter()), "-m", __name__, identity],
            cwd=str(app_link.CHECKOUT),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as e:
        logger.warning("Nothing will wait out the runs still in flight: %s", e)
        return
    logger.info("Process %d waits out the runs still in flight", watcher.pid)


def _log_into_the_apps_file() -> None:
    configure_logging("", STATE_DIR / "origenerator.log")
    install_exception_logging(logger)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    identity = argv[0] if argv else os.environ.get(CARRIES_THE_IDENTITY, "")
    if not identity:
        return 2
    _log_into_the_apps_file()
    db = Database(LIBRARY_STATE_DIR / "origenerator.db")
    watch(db, ComfyUIApi(COMFYUI_HOST, COMFYUI_PORT, folders=COMFYUI_FOLDERS),
          announce=lambda toast: raise_toast(identity, toast),
          app_is_running=Copies(LIBRARY_STATE_DIR).one_holds_the_library)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
