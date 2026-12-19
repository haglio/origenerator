from __future__ import annotations

import logging

from origenerator import config, gallery
from origenerator.base_render_fold import fold_base_render
from origenerator.completion import extract_completion, mark_generation_completed
from origenerator.gallery.output import is_in_progress
from origenerator.gallery.signatures import parse_params
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.library_filing import saved_in_its_run_folder
from origenerator.output_places import OutputFolders
from origenerator.starting_frames import FrameFolders, give_starting_frame
from origenerator.workflows import WORKFLOW_REGISTRY, this_copy_has_the_form_of

logger = logging.getLogger(__name__)


def drop_in_flight(db, client, source: str, noun: str) -> int:
    return len(drop_runs(db, client, [row for row in db.list_generations()
                                      if row.get("source") == source], noun))


def drop_runs(db, client, rows: list[dict], noun: str) -> set[str]:
    dropped = set()
    for row in rows:
        if not is_in_progress(row):
            continue
        prompt_id = row["prompt_id"]
        try:
            client.cancel_prompt(prompt_id)
            client.interrupt(prompt_id)
        except Exception as e:
            logger.warning("Could not dequeue %s %s: %s", noun, prompt_id, e)
            continue
        db.delete_generation(prompt_id)
        dropped.add(prompt_id)
    if dropped:
        logger.info("Dropped %d queued %s(s) — the app is open", len(dropped), noun)
    return dropped


def in_flight_at(db) -> frozenset[str]:
    return frozenset(row["prompt_id"] for row in _running(db))


def reconcile_in_flight(db, client, folders: OutputFolders, *,
                        among: frozenset[str] | None = None) -> dict:
    return _reconcile(db, client, [row for row in _running(db)
                                   if this_copy_has_the_form_of(row)
                                   and (among is None or row["prompt_id"] in among)],
                      folders, "in-flight generations")


def _running(db) -> list[dict]:
    return [row for row in db.list_generations() if row.get("status") == GenerationStatus.RUNNING]


def _reconcile(db, client, rows: list[dict], folders: OutputFolders, what: str) -> dict:
    summary = {"finalized": 0, "running": 0, "cleared": 0}
    if not rows:
        return summary
    try:
        queued = client.fetch_queue()
    except Exception as e:
        logger.warning("Could not read ComfyUI queue; leaving in-flight rows as-is: %s", e)
        summary["running"] = len(rows)
        return summary

    for row in rows:
        summary[_reconcile_row(db, client, row, queued, folders)] += 1
    logger.info(
        "Reconciled %s: %d finalized, %d still running, %d cleared",
        what, summary["finalized"], summary["running"], summary["cleared"],
    )
    return summary


def take_in_what_landed(db, client, row, folders: OutputFolders) -> bool:
    workflow = WORKFLOW_REGISTRY.get(row.get("workflow_name") or "")
    history = _safe_history(client, row["prompt_id"]) if workflow is not None else {}
    return _record(db, row, workflow, history, folders)


def take_in_what_its_folder_holds(db, row, folders: OutputFolders) -> bool:
    workflow = WORKFLOW_REGISTRY.get(row.get("workflow_name") or "")
    saved = saved_in_its_run_folder(parse_params(row.get("workflow_json")), folders.places,
                                    row["prompt_id"])
    return _record(db, row, workflow, saved, folders)


def _record(db, row, workflow, history: dict, folders: OutputFolders) -> bool:
    if workflow is None or not history:
        return False
    prompt_id = row["prompt_id"]
    files, thumb, duration = extract_completion(
        workflow, history, folders, prompt_id, params=parse_params(row.get("params_json")))
    if not files:
        return False
    mark_generation_completed(db, prompt_id, files, thumb, duration)
    return True


def finish_what_landed(db, prompt_id: str, folders: OutputFolders) -> None:
    landed = db.get_generation(prompt_id)
    try:
        if landed.get("workflow_name") in gallery.ENHANCING_WORKFLOWS:
            gallery.fold_enhancement(db, landed)
        elif landed["source"] == GenerationSource.BASE_RENDER:
            fold_base_render(db, landed)
        else:
            give_starting_frame(db, prompt_id, folders.places,
                                FrameFolders(config.STARTING_FRAMES_DIR, folders.thumb_dir))
    except Exception:
        logger.warning("Finishing %s, which landed while Origenerator was closed, is left to the "
                       "library's upkeep", prompt_id, exc_info=True)


def _reconcile_row(db, client, row, queued, folders: OutputFolders) -> str:
    landed = take_in_what_landed(db, client, row, folders)
    if not landed and row["prompt_id"] in queued:
        return "running"
    if landed or take_in_what_its_folder_holds(db, row, folders):
        finish_what_landed(db, row["prompt_id"], folders)
        return "finalized"
    db.delete_generation(row["prompt_id"])
    return "cleared"


def _safe_history(client, prompt_id: str) -> dict:
    try:
        return client.fetch_history(prompt_id)
    except Exception as e:
        logger.warning("Could not fetch history for %s: %s", prompt_id, e)
        return {}
