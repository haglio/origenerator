from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from origenerator.content import an_item, as_sentence
from origenerator.gallery import JobKind, job_kind_said, made_by_a_job
from origenerator.gallery.collection import ENHANCED_KEY, Glyph, collection
from origenerator.gui.generation_job import JobState
from origenerator.media import ItemType, icon_name
from origenerator.timing import (
    JOB_QUEUE_CLOCK,
    RunTiming,
    clock_duration,
    elapsed_since,
    queue_estimate_label,
)

FOLDER_CELLS = 4


@dataclass
class InFlightItem:
    key: str
    caption: str
    reading: RunReading
    reveal: Callable[[], None]
    item_type: str | None = None
    cancel: Callable[[], None] | None = None
    shield: Callable[[bool], None] | None = None
    shielded: bool = False
    populating: bool = False
    stop_populate: Callable[[], None] | None = None
    foreign_ahead: tuple[str | None, ...] | None = None
    starts_at: float | None = None
    job_kind: str = ""
    requested: bool = False
    batch_modified: bool = False
    source_image: str | None = None
    source_file: str | None = None
    action: str = ""
    source_video_thumbnail: str | None = None
    prompt_edited: bool = False
    folder_thumbnails: tuple = ()
    starting: bool = False
    move_up: Callable[[], None] | None = None
    move_down: Callable[[], None] | None = None
    favorite: bool = False
    enhanceable: bool = False
    going_to_trash: bool = False
    enhance_queued: bool = False

    @property
    def is_an_item(self) -> bool:
        return made_by_a_job(self.job_kind) is not None


def queue_lead_mark(item: InFlightItem) -> Glyph | None:
    if item.job_kind == JobKind.ENHANCE:
        return collection(ENHANCED_KEY).glyph
    made = made_by_a_job(item.job_kind)
    return None if made is None else Glyph(icon_name(made))


def queue_lead_text(item: InFlightItem) -> str:
    parts = [queue_estimate_label(item.reading.typical_seconds)]
    if item.job_kind and queue_lead_mark(item) is None:
        parts.append(job_kind_said(item.job_kind))
    if item.action:
        parts.append(item.action)
    if item.populating:
        parts.append("Populate")
    if item.requested:
        parts.append("Request")
    if item.batch_modified:
        parts.append("Modify batch")
    return " · ".join(parts)


def queue_lead_tooltip(item: InFlightItem) -> str:
    if item.starting:
        lines = ["Not sent to ComfyUI yet — this row stands in until it is"]
    elif item.reading.typical_seconds is None:
        lines = ["No timing data for this workflow yet"]
    else:
        lines = [(f"About {queue_estimate_label(item.reading.typical_seconds).lstrip('~')}"
                 " on this workflow's recent runs")]
    lines.extend(part for part in (_kind_tooltip(item.job_kind),) if part)
    if item.action:
        lines.append(f"The “{item.action}” action, picked in Combine")
    if item.populating:
        lines.append("Queued by its folder's Populate")
    if item.requested:
        lines.append("Queued by a request")
    if item.batch_modified:
        lines.append("Queued by its folder's Modify batch (all seeds)")
    return "\n".join(lines)


_KIND_TOOLTIPS = {
    JobKind.ENHANCE: "An enhancement of an image already made",
    JobKind.TRAINING: "A fix's LoRA being trained: nothing is sent to ComfyUI until it ends",
}


def _kind_tooltip(job_kind) -> str | None:
    made = made_by_a_job(job_kind)
    if made is None:
        return _KIND_TOOLTIPS.get(job_kind)
    an = as_sentence(an_item(made))
    return an if made is ItemType.IMAGE else f"{an} made from a start image"


TICK_MS = 1000

@dataclass
class RunReading:
    status: str
    frame: bytes | None = None
    progress: tuple[int, int] | None = None
    pass_progress: tuple[int, int] | None = None
    stage: str = ""
    started_at: float | None = None
    typical_seconds: float | None = None

    @property
    def rendering(self) -> bool:
        return self.status == JobState.RUNNING

    def caption(self, *, compact: bool = False) -> str:
        return RunTiming(elapsed_since(self.started_at), self.progress,
                         self.typical_seconds).status_label(step=self.stage,
                                                            compact=compact)

    def bars(self) -> tuple:
        return (self.progress, self.pass_progress) if self.rendering else (None, None)


def first_movable(items) -> int:
    return next((index for index, item in enumerate(items) if movable(item)), len(items))


def movable(item) -> bool:
    return item.move_up is not None or item.move_down is not None


def jobs_to_shield(items) -> list:
    return [item for item in items if item.shield is not None and not item.shielded]


def jobs_to_cancel(items) -> list:
    return [item for item in items if item.cancel is not None]


def jobs_below(items, key: str) -> list:
    keys = [item.key for item in items]
    return jobs_to_cancel(items[keys.index(key) + 1:]) if key in keys else []


def shield_every_job(items) -> None:
    for item in jobs_to_shield(items):
        item.shielded = True
        item.shield(True)


ALREADY_MAKING_ONE_TIP = "This folder is already making one"
SHIELD_TIP = ("Shield this generation: images you ask for while it is being made "
              "wait for it instead of stopping it")
MOVE_UP_TIP = "Move this job up the Job Queue"
MOVE_DOWN_TIP = "Move this job down the Job Queue"
SHIELD_ALL_TEXT = "All"
SHIELD_ALL_TIP = "Shield every job in the Job Queue"
CANCEL_ALL_TEXT = "Cancel all"
CANCEL_ALL_TIP = "Cancel every job in the Job Queue"


def cancel_all_question(total: int) -> str:
    return ("Cancel the job in the Job Queue?" if total == 1
            else f"Cancel all {total} jobs in the Job Queue?")


CANCEL_ALL_BELOW_TEXT = "Cancel all below"


def cancel_below_question(total: int) -> str:
    return ("Cancel the job below this one in the Job Queue?" if total == 1
            else f"Cancel the {total} jobs below this one in the Job Queue?")


CANCEL_TEXT = "Cancel"


def cancel_tooltip(populating: bool) -> str:
    return ("Throw away this seed and start the next" if populating
            else "Cancel this generation")


EMPTY_QUEUE_TEXT = "(queued jobs show up here)"
START_NOW_TEXT = "Start now"
START_NOW_TOOLTIP = "Start the video now instead of a minute after your last image"
CLEAR_TEXT = "Clear"


def clear_queue_tooltip(foreign: int) -> str:
    return (f"Drop the {foreign} job{'' if foreign == 1 else 's'} another app has"
            " queued on ComfyUI")


def stop_populate_text() -> str:
    return "Cancel and stop populating"


def stop_populate_tooltip() -> str:
    return "Throw this run away and switch Populate off"


def leading_job(items: list[InFlightItem]) -> InFlightItem | None:
    if items and not items[0].foreign_ahead:
        return items[0]
    return None


def queue_wait_text(foreign_ahead: tuple[str | None, ...] | None,
                    starts_at: float | None = None, *, now=JOB_QUEUE_CLOCK) -> str | None:
    if foreign_ahead:
        return f"Waiting on {_jobs_from_another_app(foreign_ahead)}"
    if (left := seconds_until_start(starts_at, now=now)) is not None:
        return f"Starts in {clock_duration(math.ceil(left))}"
    return None


def seconds_until_start(starts_at: float | None, *, now=JOB_QUEUE_CLOCK) -> float | None:
    if starts_at is None or (left := starts_at - now()) <= 0:
        return None
    return left


def starting_row_text(starting: bool) -> str | None:
    return "Starting…" if starting else None


def foreign_queue_text(names: tuple[str | None, ...]) -> str | None:
    if not names:
        return None
    return (f"{_jobs_from_another_app(names)} "
            f"{'is' if len(names) == 1 else 'are'} queued on ComfyUI")


def _jobs_from_another_app(names: tuple[str | None, ...]) -> str:
    return f"{len(names)} job{'' if len(names) == 1 else 's'} from another app"


class WaitNote(NamedTuple):
    text: str
    foreign: tuple[str | None, ...] = ()


def around_the_foreign_jobs(text: str, foreign: tuple[str | None, ...]) -> tuple[str, str, str]:
    return text.partition(_jobs_from_another_app(foreign)) if foreign else (text, "", "")


NO_JOB_NAME = "(no name)"


def foreign_jobs_tooltip(names: tuple[str | None, ...] | None) -> str:
    return "\n".join(name or NO_JOB_NAME for name in names or ())
