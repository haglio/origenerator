from __future__ import annotations

import json
import logging
import math
import time
import weakref
from collections.abc import Callable
from itertools import pairwise
from types import SimpleNamespace
from typing import NamedTuple

from app_support.comfy_file_refs import frame_name
from app_support.gallery_rows import source_of
from PySide6.QtCore import QObject, QTimer, Signal

from origenerator import comfyui_api, comfyui_launcher, gallery, queue_line, starting_frames
from origenerator.completion import mark_generation_completed
from origenerator.config import (
    COMFYUI_DIR,
    COMFYUI_HOST,
    COMFYUI_PORT,
    OUTPUT_PLACES,
    REQUEST_MODEL_STAYS_LOADED_S,
)
from origenerator.gallery.output import frame_names_of
from origenerator.generation_config import filled_params, prepared_params
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.gui.errand import Errand
from origenerator.gui.generation_job import (
    GenerationJob,
    JobPlan,
    JobSpec,
    JobState,
    wait_for_the_stops_on_their_way,
)
from origenerator.gui.job_records import (
    insert_generation_row,
    record_canceled_run,
    record_failed_run,
)
from origenerator.gui.off_thread import run_off_thread
from origenerator.gui.video_enhancement_job import VideoEnhancementJob
from origenerator.media import MediaType
from origenerator.run_toast import RunOutcome
from origenerator.setting_advice import files_not_installed, made_with_files_not_installed
from origenerator.timing import JOB_QUEUE_CLOCK, elapsed_since
from origenerator.workflows import WORKFLOW_REGISTRY, this_copy_has_the_form_of
from origenerator.workflows.topaz_enhancement import TOPAZ_ENHANCEMENT

logger = logging.getLogger(__name__)

_PROGRESS_PERSIST_INTERVAL_S = 1.0
_JOB_RUNNING = {TOPAZ_ENHANCEMENT: VideoEnhancementJob}
_ENDED_WITH_THE_APP = frozenset(workflow.name for workflow, job in _JOB_RUNNING.items()
                                if not job.outlives_the_app)

COMFYUI_DID_NOT_START = "Origenerator couldn't start ComfyUI."


def bring_up_the_comfyui_here() -> bool:
    return comfyui_launcher.bring_up(logger, COMFYUI_HOST, COMFYUI_PORT, COMFYUI_DIR)


BRING_UP_COMFYUI = bring_up_the_comfyui_here


def _outcome_of(db, job, *, ok: bool, seconds: float | None = None) -> RunOutcome:
    return RunOutcome(
        kind=gallery.job_kind_label(job.workflow.name),
        display_name=job.workflow.display_name,
        seconds=elapsed_since(job.started_at) if seconds is None else seconds,
        ok=ok,
        source=job.source,
        generation=_the_item_it_is_about(db, job),
    )


def _the_item_it_is_about(db, job) -> str:
    row = db.get_generation(job.prompt_id) or {}
    return row.get("enhance_of") or job.prompt_id


def _inline(work, done) -> None:
    done(work())


def hand_over_off_the_window_thread(work, done, *, owner) -> None:
    run_off_thread(work, done, owner=owner, waits_long=True)


def save_off_the_window_thread(work, done, *, owner) -> None:
    run_off_thread(work, done, owner=owner)


def _images_named_in(rows: list[dict]) -> Callable[[str | None], dict | None]:
    return gallery.images_named_among(
        [row for row in rows if gallery.media_type_of_row(row) == MediaType.IMAGE])


def _the_users_own(source: str) -> bool:
    return source == GenerationSource.GENERATED


def _named(line: list, prompt_id: str | None):
    return next((job for job in line if job.prompt_id == prompt_id), None)


def _parse_progress_state(raw):
    if not raw:
        return None
    try:
        state = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    return state if isinstance(state, dict) else None


def _holding_neither(queue: JobQueue, key: str, job: GenerationJob, handler):
    """A job's Qt signal holds what it calls where Python's cycle collector cannot see it, so a call holding the job or its queue keeps both alive for good."""
    queue_ref, job_ref = weakref.ref(queue), weakref.ref(job)

    def relay(*args):
        held_queue, held_job = queue_ref(), job_ref()
        if held_queue is not None and held_job is not None:
            handler(held_queue, key, held_job, *args)

    return relay


class CanMove(NamedTuple):
    up: set[str]
    down: set[str]


def _stepped_past(line: list, at: int, *, up: bool) -> int | None:
    if up:
        return next((ahead for ahead in range(at - 1, -1, -1)
                     if not queue_line.waits_for(line[at], line[ahead])), None)
    return next((behind for behind in range(at + 1, len(line))
                 if not queue_line.waits_for(line[behind], line[at])), None)


class JobQueue(QObject):
    changed = Signal()
    preview = Signal(str, str, bytes)
    finished = Signal(str, str, str)
    failed = Signal(str, str)
    run_ended = Signal(object)
    reordered = Signal()

    def __init__(self, db, client, parent=None, *, clock=JOB_QUEUE_CLOCK, bring_up_comfyui=None,
                 give_starting_frame: Callable[[str], None] | None = None):
        super().__init__(parent)
        self._db = db
        self._give_starting_frame = give_starting_frame or self._give_starting_frame_aside
        self._client = client
        self._clock = clock
        self._bring_up_comfyui = bring_up_comfyui or BRING_UP_COMFYUI
        self._awaiting_comfyui = False
        self._image_asked_at: float | None = None
        self._videos_wait = QTimer(self)
        self._videos_wait.setSingleShot(True)
        self._videos_wait.timeout.connect(self._pump)
        self._jobs: dict[str, list[GenerationJob]] = {}
        self._finishing: weakref.WeakKeyDictionary[GenerationJob, object] = weakref.WeakKeyDictionary()
        self._progress_persist_at: dict[str, float] = {}
        self._progress_being_saved: set[str] = set()
        self._on_server: list[GenerationJob] = []
        self._waiting: list[GenerationJob] = []
        self._in_flight: GenerationJob | None = None
        self._sending: list[Errand] = []
        self._takes_over_on_landing: GenerationJob | None = None
        self._first: frozenset[str] = frozenset()
        self._training = None
        self.model_hold = queue_line.ModelHold(self._after_the_model_lets_go)
        self._model_stays = QTimer(self)
        self._model_stays.setSingleShot(True)
        self._model_stays.setInterval(REQUEST_MODEL_STAYS_LOADED_S * 1000)
        self._model_stays.timeout.connect(self._send_the_model_away)
        self._enhance = None
        self._closed = False
        self._still_to_take_up: Callable[[], None] | None = None

    def close(self) -> None:
        self._closed = True
        leave = self.model_hold.send_away()
        if leave is not None:
            leave()

    def watch_training(self, training) -> None:
        self._training = training
        training.ended.connect(self._let_go_of_training)

    def _let_go_of_training(self, outcome) -> None:
        self._training = None
        self._pump()
        if outcome is not None:
            self.run_ended.emit(outcome)

    @property
    def training(self):
        return self._training

    def making_something(self) -> bool:
        return bool(self._on_server) or self._in_flight is not None

    @property
    def jobs(self) -> dict:
        place = self._places_in_line()
        return {key: self._leading(jobs, place) for key, jobs in self._jobs.items() if jobs}

    @property
    def all_jobs(self) -> list:
        return [job for jobs in self._jobs.values() for job in jobs]

    @property
    def jobs_by_folder(self) -> dict:
        return {key: list(jobs) for key, jobs in self._jobs.items()}

    def job_for(self, key: str):
        jobs = self._jobs.get(key)
        return self._leading(jobs, self._places_in_line()) if jobs else None

    def _places_in_line(self) -> dict[str, int]:
        return {pid: index for index, pid in enumerate(self.queue_order)}

    def _leading(self, jobs: list, place: dict[str, int]) -> GenerationJob:
        return min(jobs, key=lambda job: (-1 if job is self._in_flight
                                          else place.get(job.prompt_id, len(place))))

    def newest_job_for(self, key: str):
        jobs = self._jobs.get(key)
        return jobs[-1] if jobs else None

    def job_for_prompt(self, prompt_id: str | None):
        return next((j for j in self.all_jobs if j.prompt_id == prompt_id), None)

    def job_for_origin(self, origin: str | None):
        if origin is None:
            return None
        return next((j for j in self.all_jobs if j.origin == origin), None)

    def has(self, key: str) -> bool:
        return bool(self._jobs.get(key))

    def _launchable(self, key: str, source: str = GenerationSource.GENERATED) -> bool:
        return source != GenerationSource.EXPERIMENT or not self._jobs.get(key)

    def start_prepared(self, key: str, workflow, params: dict, *,
                       source: str = GenerationSource.GENERATED,
                       takes_turns: bool = False) -> str | None:
        (prompt_id,) = self.start_batch(key, workflow, [params], source=source,
                                        takes_turns=takes_turns)
        return prompt_id

    def start_batch(self, key: str, workflow, batch: list[dict], *,
                    source: str = GenerationSource.GENERATED,
                    takes_turns: bool = False) -> list[str | None]:
        if self._client is None or not self._launchable(key, source):
            return [None] * len(batch)
        jobs = [self._new_job(key, JobPlan(workflow, params, source=source,
                                           takes_turns=takes_turns), self._on_finished)
                for params in batch]
        lined_up = [job for job in jobs if job is not None]
        if lined_up:
            self._enqueue(lined_up[0])
            for ahead, job in pairwise(lined_up):
                self._waiting.insert(self._waiting.index(ahead) + 1, job)
            self._admit(lined_up[-1])
        return [job.prompt_id if job is not None and self._key_of(job) == key else None
                for job in jobs]

    def start_reroll(self, key: str, group, image_rows: list[dict], *, takes_turns: bool = False):
        if not isinstance(group, gallery.SettingsGroup) or not group.rows:
            return
        self.reroll_every_seed(key, group.rows[0], image_rows, takes_turns=takes_turns)

    def reroll_every_seed(self, key: str, row: dict, image_rows: list[dict], *,
                          takes_turns: bool = False):
        self._reroll_variation(key, row, image_rows, new_image=True, new_video=True,
                               takes_turns=takes_turns)

    def reroll_video_seed(self, key: str, row: dict):
        self._reroll_variation(key, row, (), new_image=False, new_video=True)

    def reroll_image_seed(self, key: str, row: dict, image_rows: list[dict]):
        self._reroll_variation(key, row, image_rows, new_image=True, new_video=False)

    def regenerate(self, key: str, row: dict) -> str | None:
        return self._launch(
            key, JobPlan(workflow := WORKFLOW_REGISTRY[row["workflow_name"]], filled_params(row, workflow)),
            self._on_finished)

    def _reroll_variation(self, key, row, image_rows, *, new_image, new_video,
                          takes_turns: bool = False):
        if self._client is None or not self._launchable(key):
            return
        if not gallery.rerollable(row):
            return
        workflow = WORKFLOW_REGISTRY[row["workflow_name"]]
        video_params = prepared_params(row, workflow) if new_video else filled_params(row, workflow)
        source = self._reroll_source_image(row, image_rows) if new_image else None
        video_plan = JobPlan(workflow, video_params, takes_turns=takes_turns)
        if source is None:
            if not new_video:
                return
            plan, also_needs, on_finished = video_plan, (), self._on_finished
        else:
            source_row, image_workflow = source
            plan = JobPlan(image_workflow, prepared_params(source_row, image_workflow),
                           run_media_type=workflow.output_type, takes_turns=takes_turns)
            also_needs = (video_plan,)

            def on_finished(k, job, files, thumb, dur):
                self._on_image_finished(k, job, (files, thumb, dur), workflow, video_params)
        if self._needs_files_not_installed(key, (plan, *also_needs)):
            return
        self._launch(key, plan, on_finished)

    def _reroll_source_image(self, row: dict, image_rows: list[dict]):
        picked = gallery.rebuildable_source_image(row, image_rows)
        source = self._db.get_generation(picked["prompt_id"]) if picked is not None else None
        return (source, WORKFLOW_REGISTRY[source["workflow_name"]]) if source is not None else None

    def _launch(self, key, plan: JobPlan, on_finished):
        job = self._new_job(key, plan, on_finished)
        if job is not None:
            self._enqueue(job)
            self._admit(job)
        return job and job.prompt_id

    def _needs_files_not_installed(self, key, plans: tuple[JobPlan, ...]) -> bool:
        missing = list(dict.fromkeys(
            name for needed in plans
            for name in files_not_installed(needed.params, needed.workflow)))
        if missing:
            logger.info("Did not start %s: it needs %s, no longer installed", key, ", ".join(missing))
            if _the_users_own(plans[0].source):
                self.failed.emit(key, made_with_files_not_installed(missing))
        return bool(missing)

    def _new_job(self, key, plan: JobPlan, on_finished):
        if self._needs_files_not_installed(key, (plan,)):
            return None
        try:
            job = _JOB_RUNNING.get(plan.workflow, GenerationJob)(
                self._client, JobSpec(plan.workflow, plan.params, plan.source))
        except Exception as e:
            logger.warning("Could not build a re-roll for %s: %s", key, e)
            if _the_users_own(plan.source):
                self.failed.emit(key, f"Origenerator could not put the run together: {e!r}")
            return None
        job.origin = plan.origin or job.prompt_id
        job.run_media_type = plan.run_media_type or job.media_type
        job.shielded = plan.shielded
        job.takes_turns = plan.takes_turns
        self._register(key, job, on_finished)
        start_image = self._enhanced_start_image_of(job)
        if start_image:
            job.start_from(start_image)
        insert_generation_row(self._db, job)
        return job

    def enhance_images_with(self, enhance) -> None:
        self._enhance = enhance

    def _enhanced_start_image_of(self, job: GenerationJob,
                                 image_named: Callable[[str | None], dict | None] | None = None,
                                 ) -> str | None:
        if self._enhance is None or not queue_line.is_video(job) or not job.start_image:
            return None
        start_image = job.params.get("input_image")
        image = (image_named or self._images_with_the_file(start_image))(start_image)
        if image is None:
            return None
        if gallery.is_enhanced_row(image):
            return gallery.enhanced_version_of(start_image, image)
        if not queue_line.waits_for_any(job, self.all_jobs):
            self._enhance(image)
        return None

    def _images_with_the_file(self, reference: str | None) -> Callable[[str | None], dict | None]:
        name = frame_name(reference)
        return _images_named_in(self._db.generations_where(
            lambda row: name in frame_names_of(row.get("output_files"))))

    def _admit(self, newcomer: GenerationJob):
        if _the_users_own(newcomer.source):
            self._preempt_experiments()
        if queue_line.takes_the_front(newcomer):
            self._image_asked_at = self._clock()
            self._set_aside_for(newcomer)
        self._pump()
        self.changed.emit()

    def _enqueue(self, job: GenerationJob):
        self._waiting.insert(queue_line.insertion_index(self._waiting, job), job)
        queue_line.put_first(self._waiting, self._first)

    def _after_the_model_lets_go(self) -> None:
        if self.model_hold.stays:
            self._model_stays.start()
        self._pump()

    def _send_the_model_away(self) -> bool:
        leave = self.model_hold.send_away()
        if leave is None:
            return False
        self._model_stays.stop()
        run_off_thread(leave, lambda _left: self.model_hold.let_go(), owner=self, waits_long=True)
        return True

    def _pump(self):
        while not self._closed and self._waiting and self._free_for_the_next_job():
            if self._send_the_model_away():
                return
            if (wait := self._wait_at_the_front()) > 0:
                self._videos_wait.start(math.ceil(wait * 1000))
                return
            self._hand_over(self._waiting.pop(0))

    def start_now(self) -> None:
        self._image_asked_at = None
        self._videos_wait.stop()
        self._pump()

    def starts_at(self, prompt_id: str) -> float | None:
        if (not self._waiting or self._waiting[0].prompt_id != prompt_id
                or not self._free_for_the_next_job()):
            return None
        wait = self._wait_at_the_front()
        return self._clock() + wait if wait > 0 else None

    def _free_for_the_next_job(self) -> bool:
        return not (self._on_server or self._in_flight is not None
                    or self.model_hold
                    or self._awaiting_comfyui)

    def _wait_at_the_front(self) -> float:
        return queue_line.wait_before_starting(
            self._waiting[0],
            None if self._image_asked_at is None else self._clock() - self._image_asked_at)

    def _hand_over(self, job: GenerationJob) -> None:
        self._in_flight = job
        job.start(self._send, lambda error: self._comfyui_answered(job, error))

    def _send(self, post, posted) -> None:
        self._sending = [errand for errand in self._sending if not errand.told]
        self._sending.append(Errand(post, lambda sent: posted(sent.error)).send(
            owner=self, run=hand_over_off_the_window_thread))

    def _comfyui_answered(self, job: GenerationJob, error: Exception | None) -> None:
        if self._took_the_answer(job, error):
            newcomer, self._takes_over_on_landing = self._takes_over_on_landing, None
            if newcomer is not None and self._key_of(newcomer) is not None:
                self._set_aside_for(newcomer)
        self._pump()
        if not self._closed:
            self.changed.emit()

    def _hand_over_here(self, job: GenerationJob) -> bool:
        self._in_flight = job
        try:
            job.start()
        except Exception as e:
            return self._took_the_answer(job, e)
        return self._took_the_answer(job, None)

    def _took_the_answer(self, job: GenerationJob, error: Exception | None) -> bool:
        self._in_flight = None
        key = self._key_of(job)
        if error is not None:
            if key is None:
                pass
            elif comfyui_api.unreachable(error) and self._closed:
                self._waiting.insert(0, job)
            elif comfyui_api.unreachable(error) and self._bring_up_comfyui is not None:
                self._hold_for_comfyui(job)
            elif self._closed and _the_users_own(job.source):
                logger.warning("Left %s for the next launch to send: ComfyUI refused it as "
                               "the app closed: %s", key, error)
                self._drop(key, job)
            else:
                logger.info("ComfyUI refused the job for %s: %s", key, error)
                self._refuse(key, job, str(error))
            return False
        if job.state == JobState.FINISHED:
            return False
        if key is None:
            job.cancel()
            return False
        self._on_server.append(job)
        return True

    def _hold_for_comfyui(self, job: GenerationJob) -> None:
        self._waiting.insert(0, job)
        if self._awaiting_comfyui:
            return
        self._awaiting_comfyui = True
        logger.info("ComfyUI did not answer the submit of %s; holding the line until it does",
                    job.prompt_id)
        run_off_thread(self._bring_up_comfyui, self._bring_up_ended, owner=self,
                       waits_long=True)

    def _bring_up_ended(self, came_up) -> None:
        self._awaiting_comfyui = False
        if came_up:
            self._pump()
            return
        logger.warning("ComfyUI could not be brought up; the %d job(s) waiting for it fail",
                       len(self._waiting))
        for job in list(self._waiting):
            self._refuse(self._key_of(job), job, COMFYUI_DID_NOT_START)
        self.changed.emit()

    def _comfyui_unreachable(self, key: str, job: GenerationJob, message: str) -> None:
        if self._bring_up_comfyui is None:
            self._on_failed(key, job, message)
            return
        self._on_server.remove(job)
        self._db.update_generation(job.prompt_id, status=GenerationStatus.PENDING,
                                   progress_json=None)
        self._hold_for_comfyui(job)
        self.changed.emit()

    def _refuse(self, key: str, job: GenerationJob, reason: str) -> None:
        self._db.update_generation(job.prompt_id, status=GenerationStatus.ERROR,
                                   error_message=reason)
        self._drop(key, job)
        if _the_users_own(job.source):
            self.failed.emit(key, reason)

    def flush_to_server(self) -> int:
        self.close()
        if self._still_to_take_up is not None:
            self._still_to_take_up()
        for sending in list(self._sending):
            sending.settle()
        self._settle_the_filings()
        wait_for_the_stops_on_their_way()
        handed = self._hand_comfyui_the_line()
        self._settle_the_filings()
        wait_for_the_stops_on_their_way()
        return handed

    def _settle_the_filings(self) -> None:
        for job in self.all_jobs:
            job.settle()

    def _hand_comfyui_the_line(self) -> int:
        handed = 0
        for job in list(self._waiting):
            if not job.outlives_the_app or queue_line.waits_for_any(job, self.all_jobs):
                continue
            if job.speaks_first and self.making_something():
                logger.info("Kept %s back for whoever comes next: its voice would share the "
                            "graphics card with what ComfyUI is making", job.prompt_id)
                continue
            self._waiting.remove(job)
            if self._hand_over_here(job):
                handed += 1
            elif self._waiting and self._waiting[0] is job:
                logger.info("Left %d queued job(s) for the next launch: ComfyUI did not answer",
                            len(self._waiting))
                break
        if handed:
            logger.info("Handed ComfyUI %d queued job(s) as the app closed", handed)
        return handed

    def _key_of(self, job: GenerationJob) -> str | None:
        return next((key for key, jobs in self._jobs.items() if job in jobs), None)

    def _drop(self, key: str, job: GenerationJob):
        if job in self._waiting:
            self._waiting.remove(job)
        if job in self._on_server:
            self._on_server.remove(job)
        jobs = self._jobs.get(key)
        if not jobs or job not in jobs:
            return
        jobs.remove(job)
        if not jobs:
            del self._jobs[key]

    def _set_aside_for(self, newcomer: GenerationJob):
        if self._in_flight is not None:
            self._takes_over_on_landing = newcomer
        for job in reversed(list(self._on_server)):
            if (job is newcomer or job.prompt_id in self._first or job.shielded
                    or not job.defer()):
                continue
            self._back_in_the_line(job, queue_line.rejoin_index(self._waiting, job, newcomer))
            logger.info("Set aside %s for the user's image work; it starts over after",
                        job.prompt_id)
        queue_line.put_first(self._waiting, self._first)

    def _back_in_the_line(self, job: GenerationJob, at: int) -> None:
        self._on_server.remove(job)
        self._waiting.insert(at, job)
        self._db.update_generation(job.prompt_id, status=GenerationStatus.PENDING,
                                   progress_json=None)

    def _preempt_experiments(self):
        for jobs in list(self._jobs.values()):
            for job in list(jobs):
                if job.source == GenerationSource.EXPERIMENT and not job.shielded:
                    logger.info(
                        "Preempting background experiment %s for user work", job.prompt_id
                    )
                    self.cancel_job(job.prompt_id)

    def _register(self, key, job, on_finished):
        self._jobs.setdefault(key, []).append(job)
        self._finishing[job] = on_finished
        for signal, handler in (
            (job.finished, JobQueue._job_finished), (job.sent, JobQueue._job_sent),
            (job.failed, JobQueue._on_failed), (job.unreachable, JobQueue._comfyui_unreachable),
            (job.preview, JobQueue._job_preview), (job.progress, JobQueue._job_progress),
        ):
            signal.connect(_holding_neither(self, key, job, handler))

    def _job_finished(self, key, job, files, thumb_path, duration):
        self._finishing[job](key, job, files, thumb_path, duration)

    def _job_sent(self, _key, job):
        self._db.update_generation(job.prompt_id, status=GenerationStatus.RUNNING)

    def _job_preview(self, key, job, data):
        self.preview.emit(key, job.prompt_id, data)

    def _job_progress(self, _key, job, *_progress):
        self._persist_progress(job)

    def _persist_progress(self, job: GenerationJob):
        now = time.monotonic()
        if (now - self._progress_persist_at.get(job.prompt_id, 0.0) < _PROGRESS_PERSIST_INTERVAL_S
                or job.prompt_id in self._progress_being_saved):
            return
        self._progress_persist_at[job.prompt_id] = now
        self._progress_being_saved.add(job.prompt_id)
        db, prompt_id, progress = self._db, job.prompt_id, json.dumps(job.progress_state())
        Errand(lambda: db.save_running_progress(prompt_id, progress),
               lambda saved: self._progress_saved(prompt_id, saved)).send(
            owner=self, run=save_off_the_window_thread)

    def _progress_saved(self, prompt_id: str, saved: Errand) -> None:
        self._progress_being_saved.discard(prompt_id)
        if saved.error is not None:
            logger.debug("Could not persist progress for %s: %s", prompt_id, saved.error)

    def reconnect_running(self, *, folder_key_of: Callable[[dict], str],
                          run: Callable[[Callable, Callable], object] = _inline,
                          then: Callable[[], object] = lambda: None):
        if self._client is None:
            then()
            return

        def read() -> tuple[set[str] | None, list[dict]]:
            return self._what_comfyui_is_making(), self._without_what_ended_with_the_app()

        def take_up(read_then: tuple[set[str] | None, list[dict]] | None) -> bool:
            if self._still_to_take_up is None:
                return False
            self._still_to_take_up = None
            self._take_up_what_was_running(*(read_then or (None, [])), folder_key_of)
            return True

        self._still_to_take_up = lambda: take_up(read())
        run(read, lambda read_then: take_up(read_then) and then())

    def _take_up_what_was_running(self, making: set[str] | None, rows: list[dict],
                                  folder_key_of: Callable[[dict], str]) -> None:
        readopted = []
        for row in reversed(rows):
            if not this_copy_has_the_form_of(row):
                continue
            if row.get("status") == GenerationStatus.RUNNING:
                job = self._reconnect(row, folder_key_of)
                if (job is not None and making is not None and job.prompt_id not in making
                        and not job.shielded and job.defer()):
                    self._back_in_the_line(job, queue_line.insertion_index(self._waiting, job))
                    logger.info("Took %s back from ComfyUI's queue into the line", job.prompt_id)
            elif row.get("status") == GenerationStatus.PENDING:
                readopted.append(self._readopt(row, folder_key_of))
        image_named = _images_named_in(rows)
        for job in filter(None, readopted):
            if start_image := self._enhanced_start_image_of(job, image_named):
                self._start_from(job, start_image)
        self._pump()
        self.changed.emit()

    def _without_what_ended_with_the_app(self) -> list[dict]:
        rows = self._db.list_generations()
        ended = [row["prompt_id"] for row in rows if row.get("workflow_name") in _ENDED_WITH_THE_APP
                 and gallery.is_in_progress(row)]
        for prompt_id in ended:
            self._db.delete_generation(prompt_id)
        return [row for row in rows if row["prompt_id"] not in ended]

    def _what_comfyui_is_making(self) -> set[str] | None:
        try:
            return set(self._client.executing_prompts())
        except Exception as e:
            if self._client.listening():
                logger.warning("Left ComfyUI's queue as it was: could not read what it is making: %s",
                               e)
            else:
                logger.info("ComfyUI is not running yet, so it holds no job to take back")
            return None

    def _reconnect(self, row: dict, folder_key_of: Callable[[dict], str]):
        if self.job_for_prompt(row["prompt_id"]) is not None:
            return None
        key = folder_key_of(row)
        workflow = WORKFLOW_REGISTRY.get(row.get("workflow_name") or "")
        if workflow is None:
            return None
        params = gallery.parse_params(row.get("params_json"))
        try:
            job = GenerationJob.reconnect(
                self._client,
                JobSpec(workflow, params, prompt_id=row["prompt_id"], source=source_of(row)),
                progress_state=_parse_progress_state(row.get("progress_json")),
            )
        except Exception as e:
            logger.warning("Could not reconnect re-roll for %s: %s", key, e)
            return None
        self._take_back(key, job, row)
        self._on_server.append(job)
        return job

    def _readopt(self, row: dict, folder_key_of: Callable[[dict], str]):
        if self.job_for_prompt(row["prompt_id"]) is not None:
            return None
        key = folder_key_of(row)
        workflow = WORKFLOW_REGISTRY.get(row.get("workflow_name") or "")
        try:
            if workflow is None:
                raise ValueError(f"{row.get('workflow_name')!r} is no ComfyUI workflow")
            job = GenerationJob(self._client, JobSpec(
                workflow, gallery.parse_params(row.get("params_json")),
                prompt_id=row["prompt_id"], source=source_of(row)))
        except Exception as e:
            logger.warning("Dropping a queued generation we can no longer build: %s", e)
            self._db.delete_generation(row["prompt_id"])
            return None
        self._take_back(key, job, row)
        self._enqueue(job)
        return job

    def _take_back(self, key: str, job: GenerationJob, row: dict):
        job.origin = job.prompt_id
        job.shielded = bool(row.get("shielded"))
        self._register(key, job, self._on_finished)

    @property
    def queue_order(self) -> list[str]:
        return [job.prompt_id for job in self._line()]

    def _line(self) -> list[GenerationJob]:
        making_first = sorted(self._on_server, key=lambda job: job.state != JobState.RUNNING)
        return making_first + self._waiting

    def joins_before(self, media_type: str) -> str | None:
        newcomer = SimpleNamespace(media_type=media_type, prompt_id=None)
        line = list(self._waiting)
        line.insert(queue_line.insertion_index(line, newcomer), newcomer)
        queue_line.put_first(line, self._first)
        behind = line[line.index(newcomer) + 1:]
        return behind[0].prompt_id if behind else None

    def move(self, prompt_id: str, before: str | None) -> None:
        line = self._line()
        job = _named(line, prompt_id)
        if job is not None:
            self._take_up(self._moved(line, job, _named(line, before)))

    def move_up(self, prompt_id: str) -> None:
        self._step(prompt_id, up=True)

    def move_down(self, prompt_id: str) -> None:
        self._step(prompt_id, up=False)

    def can_move(self) -> CanMove:
        line = self._line()
        return CanMove(up={job.prompt_id for at, job in enumerate(line)
                           if self._can_step(line, at, up=True)},
                       down={job.prompt_id for at, job in enumerate(line)
                             if self._can_step(line, at, up=False)})

    def _can_step(self, line: list[GenerationJob], at: int, *, up: bool) -> bool:
        past = _stepped_past(line, at, up=up)
        if past is None or self._holds_its_place(line[at]):
            return False
        return (not self._holds_its_place(line[past])
                or self._stepped(line, at, past, up=up) is not None)

    def _step(self, prompt_id: str, *, up: bool) -> None:
        line = self._line()
        job = _named(line, prompt_id)
        if job is None:
            return
        at = line.index(job)
        past = _stepped_past(line, at, up=up)
        if past is not None:
            self._take_up(self._stepped(line, at, past, up=up))

    def _stepped(self, line: list[GenerationJob], at: int, past: int, *,
                 up: bool) -> list[GenerationJob] | None:
        before = past if up else past + 1
        return self._moved(line, line[at], line[before] if before < len(line) else None)

    def _moved(self, line: list[GenerationJob], job: GenerationJob,
               before: GenerationJob | None) -> list[GenerationJob] | None:
        if self._holds_its_place(job):
            return None
        order = sorted(queue_line.moved(line, job, before),
                       key=lambda other: not self._holds_its_place(other))
        return None if order == line else order

    def _holds_its_place(self, job: GenerationJob) -> bool:
        return job.prompt_id in self._first or (job in self._on_server and job.shielded)

    def _take_up(self, order: list[GenerationJob] | None) -> None:
        if order is None:
            return
        first_waiting = next((at for at, job in enumerate(order) if job not in self._on_server),
                             len(order))
        set_aside = False
        for job in order[first_waiting:]:
            if job in self._on_server and job.defer():
                self._back_in_the_line(job, 0)
                set_aside = True
                logger.info("Set aside %s for a job moved ahead of it; it starts over after",
                            job.prompt_id)
        place = {job.prompt_id: at for at, job in enumerate(order)}
        self._waiting.sort(key=lambda job: place[job.prompt_id])
        if set_aside:
            self.start_now()
        else:
            self._pump()
        self.reordered.emit()

    def shield(self, prompt_id: str, shielded: bool) -> None:
        job = self.job_for_prompt(prompt_id)
        if job is None:
            return
        job.shielded = shielded
        self._db.set_shielded(prompt_id, shielded)
        if not shielded and job in self._on_server and self._waiting:
            front = self._waiting[0]
            if queue_line.takes_the_front(front) or front.prompt_id in self._first:
                self._set_aside_for(front)
                self._pump()

    def put_first(self, prompt_ids):
        self._first = frozenset(prompt_ids)
        queue_line.put_first(self._waiting, self._first)
        if self._waiting and self._waiting[0].prompt_id in self._first:
            self._set_aside_for(self._waiting[0])
        self._pump()

    def cancel_job(self, prompt_id: str):
        job = self.job_for_prompt(prompt_id)
        if job is None:
            return
        for stopped in [job, *self._videos_waiting_for(job)]:
            self._drop(self._key_of(stopped), stopped)
            stopped.cancel()
            record_canceled_run(self._db, stopped)
            self._db.delete_generation(stopped.prompt_id)
        self._pump()

    def _on_image_finished(self, key, image_job, landed, video_workflow, video_params):
        self._drop(key, image_job)
        mark_generation_completed(self._db, image_job.prompt_id, *landed)
        input_ref = gallery.output_file_reference(landed[0])
        if input_ref is not None:
            video_params = {**video_params, "input_image": input_ref}
        self._launch(
            key,
            JobPlan(video_workflow, video_params, origin=image_job.origin,
                    shielded=image_job.shielded, takes_turns=image_job.takes_turns),
            self._on_finished)
        self._pump()

    def _on_finished(self, key, job, files, thumb_path, duration):
        self._drop(key, job)
        waited_on = self._start_waiting_videos_from(job, files)
        if not waited_on:
            self._pump()
        mark_generation_completed(self._db, job.prompt_id, files, thumb_path, duration)
        self._give_starting_frame(job.prompt_id)
        outcome = _outcome_of(self._db, job, ok=True, seconds=duration)
        self.finished.emit(key, job.prompt_id, job.origin)
        self.run_ended.emit(outcome)
        if waited_on:
            self._pump()

    def _give_starting_frame_aside(self, prompt_id: str) -> None:
        db = self._db
        run_off_thread(lambda: starting_frames.give_starting_frame(
            db, prompt_id, OUTPUT_PLACES, starting_frames.kept_here()),
                       lambda _given: None, owner=self)

    def _start_waiting_videos_from(self, enhance, files) -> bool:
        enhanced = gallery.output_file_reference(files)
        if enhanced is None or not enhance.enhances:
            return False
        waiting = self._videos_waiting_for(enhance)
        for job in waiting:
            self._start_from(job, enhanced)
        return bool(waiting)

    def _start_from(self, job: GenerationJob, start_image: str):
        job.start_from(start_image)
        self._db.set_params_and_workflow(job.prompt_id, params_json=json.dumps(job.params),
                                         workflow_json=json.dumps(job.payload))

    def _on_failed(self, key, job, message):
        ended = [(key, job, message)] + [
            (self._key_of(video), video, f"Its start image could not be enhanced: {message}")
            for video in self._videos_waiting_for(job)]
        for ended_key, ended_job, _message in ended:
            self._drop(ended_key, ended_job)
        self._pump()
        for ended_key, ended_job, why in ended:
            record_failed_run(self._db, ended_job)
            self._db.update_generation(ended_job.prompt_id, status=GenerationStatus.ERROR,
                                       error_message=why)
            logger.warning("Re-roll failed for %s: %s", ended_key, why)
            self.failed.emit(ended_key, why)
            self.run_ended.emit(_outcome_of(self._db, ended_job, ok=False))

    def _videos_waiting_for(self, enhancement) -> list[GenerationJob]:
        return [job for job in self._waiting if queue_line.waits_for(job, enhancement)]
