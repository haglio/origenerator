from __future__ import annotations

import logging
import threading
import time
import uuid
import weakref
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from app_support.comfy_file_refs import frame_name
from PySide6.QtCore import QObject, Signal

from origenerator import comfyui_api, speech
from origenerator.completion import animate_before_filing, extract_completion
from origenerator.gallery.enhance_settings import ENHANCE_WORKFLOW
from origenerator.generation_state import GenerationSource
from origenerator.gui.errand import Errand
from origenerator.gui.job_speaker import Speaker
from origenerator.gui.job_spec import NO_FOLDERS, JobFolders, JobSpec
from origenerator.gui.off_thread import run_off_thread
from origenerator.library_filing import saving_into_its_run_folder
from origenerator.media import MediaType
from origenerator.output_places import OutputFolders
from origenerator.progress import SAME_PASS_AS_BEFORE, ProgressTracker, stage_names


@dataclass(frozen=True)
class JobPlan:
    workflow: object
    params: dict
    source: str = GenerationSource.GENERATED
    origin: str | None = None
    run_media_type: str | None = None
    shielded: bool = False
    takes_turns: bool = False


class JobState(StrEnum):
    IDLE = "idle"
    SPEAKING = "speaking"
    QUEUED = "queued"
    RUNNING = "running"
    FINISHING = "finishing"
    FINISHED = "finished"
    FAILED = "failed"
    CANCELED = "canceled"


def display_status(status: str) -> JobState:
    if status == JobState.FINISHING:
        return JobState.RUNNING
    if status in (JobState.SPEAKING, JobState.RUNNING):
        return JobState(status)
    return JobState.QUEUED


logger = logging.getLogger(__name__)

# ComfyUI ends an interrupted prompt exactly as it ends a successful one, with no outputs in its history.
_NO_OUTPUT_MESSAGE = "The run ended without producing an output file (interrupted)"

_stops_on_their_way: weakref.WeakSet[Errand] = weakref.WeakSet()


def _nobody_waits(_answer) -> None:
    pass


def wait_for_the_stops_on_their_way() -> None:
    for stop in list(_stops_on_their_way):
        stop.wait()


class GenerationJob(QObject):
    outlives_the_app = True
    started = Signal()
    sent = Signal()
    progress = Signal(int, int)
    preview = Signal(bytes)
    finished = Signal(list, object, object)
    failed = Signal(str)
    unreachable = Signal(str)

    def __init__(self, client, spec: JobSpec, folders: JobFolders = NO_FOLDERS, *,
                 speaker=None, run=None, clock=time.time):
        super().__init__()
        self._client = client
        self._clock = clock
        self._attached = False
        self._run = run or run_off_thread
        self.workflow = spec.workflow
        self.params = dict(spec.params)
        self._input_dir = folders.input_dir
        self._speaker = speaker or Speaker(client)
        self.source = spec.source
        self.prompt_id = spec.prompt_id or str(uuid.uuid4())
        self._places = folders.places
        self.payload = self._payload_for(self.params)
        self.origin = self.prompt_id
        self.run_media_type = self.media_type
        self.shielded = False
        self.takes_turns = False
        self._thumb_dir = folders.thumb_dir
        self._state = JobState.IDLE
        self._stages = stage_names(self.payload)
        self._filing: Errand | None = None
        self._stopping: Errand | None = None
        self._filing_canceled = threading.Event()
        self._forget_the_run()

    def _forget_the_run(self):
        self._progress_tracker = ProgressTracker.for_payload(self.payload)
        self._last_progress = (0, 0)
        self._last_pass_progress: tuple[int, int] | None = None
        self._last_stage = ""
        self._last_preview: bytes | None = None
        self._started_at: float | None = None
        self._foreign_ahead: tuple[str | None, ...] | None = None

    @property
    def state(self) -> JobState:
        return self._state

    @property
    def media_type(self) -> str:
        return self.workflow.output_type

    @property
    def start_image(self) -> str:
        return frame_name(self.params.get("input_image"))

    @property
    def speaks_first(self) -> bool:
        return bool(speech.missing_speech(self.params, self._input_dir))

    @property
    def enhances(self) -> str:
        return self.start_image if self.workflow.name == ENHANCE_WORKFLOW else ""

    @property
    def last_progress(self) -> tuple[int, int]:
        return self._last_progress

    @property
    def last_pass_progress(self) -> tuple[int, int] | None:
        return self._last_pass_progress

    @property
    def last_stage(self) -> str:
        return self._last_stage

    @property
    def last_preview(self) -> bytes | None:
        return self._last_preview

    @property
    def thumb_dir(self) -> Path:
        return self._thumb_dir

    @property
    def started_at(self) -> float | None:
        return self._started_at

    @property
    def foreign_ahead(self) -> tuple[str | None, ...] | None:
        return self._foreign_ahead

    def take_backlog(self, foreign_ahead: tuple[str | None, ...] | None) -> None:
        self._foreign_ahead = foreign_ahead if self._state == JobState.QUEUED else None

    def take_executing(self, executing: bool) -> None:
        if executing:
            self._mark_running()

    def progress_state(self) -> dict:
        return {
            "last_progress": list(self._last_progress),
            "tracker": self._progress_tracker.snapshot(),
            "started_at": self._started_at,
        }

    def _restore_progress(self, state: dict) -> None:
        tracker = state.get("tracker")
        if isinstance(tracker, dict):
            self._progress_tracker.restore(tracker)
            self._note_stage(tracker.get("node") or "")
            self._last_pass_progress = self._progress_tracker.current_pass()
        last = state.get("last_progress")
        match last:
            case [value, maximum]:
                self._last_progress = (int(value), int(maximum))
        started = state.get("started_at")
        if isinstance(started, (int, float)):
            self._started_at = float(started)

    @classmethod
    def reconnect(cls, client, spec: JobSpec, *, progress_state=None, **kwargs):
        job = cls(client, spec, **kwargs)
        if progress_state:
            job._restore_progress(progress_state)
        job._attach()
        job._state = JobState.QUEUED if job.started_at is None else JobState.RUNNING
        return job

    def start(self, send=None, answered=_nobody_waits):
        if self._state != JobState.IDLE:
            answered(None)
            return
        if not self.speaks_first:
            self._submit(send, answered)
        elif send is None:
            self._speaker.speak_here(self.params)
            self._submit(None)
        else:
            self._state = JobState.SPEAKING
            self._speaker.speak(self.params, lambda: self._spoken(send), self._unspoken)
            answered(None)

    def _submit(self, send, answered=_nobody_waits):
        self._attach()
        landed: list[dict] = []
        stopping = self._stopping

        def post():
            if stopping is not None:
                stopping.wait()
            history = self._stopped_run_landed()
            if history is not None:
                landed.append(history)
                return
            self._client.submit_job(self.payload, self.prompt_id)

        if send is not None:
            send(post, lambda error: self._posted(landed, error, answered))
            return
        try:
            post()
        except Exception:
            self._detach()
            raise
        self._posted(landed)

    def _posted(self, landed: list[dict], error: Exception | None = None,
                answered=_nobody_waits) -> None:
        if error is not None:
            self._detach()
        elif landed:
            self._finish(landed[0])
        else:
            self._state = JobState.QUEUED
            self.sent.emit()
        answered(error)

    def _stopped_run_landed(self) -> dict | None:
        try:
            history = self._client.fetch_history(self.prompt_id)
            if self.workflow.extract_output_info(history):
                return history
            if history:
                self._client.forget_history(self.prompt_id)
        except Exception as e:
            logger.warning("Could not ask after the stopped run of %s: %s", self.prompt_id, e)
        return None

    def _spoken(self, send):
        if self._state != JobState.SPEAKING:
            return
        self._state = JobState.IDLE
        self._submit(send, self._sent_after_speaking)

    def _sent_after_speaking(self, error: Exception | None) -> None:
        if error is None:
            return
        if comfyui_api.unreachable(error):
            self.unreachable.emit(str(error))
            return
        self._state = JobState.FAILED
        self.failed.emit(str(error))

    def _unspoken(self, message: str):
        if self._state != JobState.SPEAKING:
            return
        self._state = JobState.FAILED
        self.failed.emit(message)

    def cancel(self):
        self._say_the_run_ended("canceled")
        self._filing_canceled.set()
        self._detach()
        self._stop_on_server()
        self._state = JobState.CANCELED

    def defer(self) -> bool:
        if self._state not in (JobState.QUEUED, JobState.RUNNING):
            return False
        self._say_the_run_ended("put back to run later")
        self._detach()
        self._stop_on_server()
        self._state = JobState.IDLE
        self._forget_the_run()
        return True

    def start_from(self, image: str) -> None:
        self.params = {**self.params, "input_image": image}
        self.payload = self._payload_for(self.params)
        self._stages = stage_names(self.payload)
        self._forget_the_run()

    def _payload_for(self, params: dict) -> dict:
        return saving_into_its_run_folder(
            self.workflow.payload_for_comfyui(params), self._places, self.prompt_id)

    def _stop_on_server(self):
        """ComfyUI skips a named stop for a prompt it is not executing, so both calls are safe whatever state this job last heard."""
        if self._state not in (JobState.QUEUED, JobState.RUNNING):
            return
        client, prompt_id = self._client, self.prompt_id

        def stop():
            try:
                client.cancel_prompt(prompt_id)
                client.interrupt(prompt_id)
            except Exception as e:
                logger.warning("Failed to stop job %s: %s", prompt_id, e)

        self._stopping = Errand(stop, _nobody_waits).send(owner=self, run=self._run)
        _stops_on_their_way.add(self._stopping)

    def reconcile_with(self, history) -> None:
        if history is None or self._state not in (JobState.QUEUED, JobState.RUNNING):
            return
        if self.workflow.extract_output_info(history):
            self._complete(history)

    def _attach(self):
        self._attached = True
        self._client.progress.connect(self._on_progress)
        self._client.node_executing.connect(self._on_node_executing)
        self._client.preview_image.connect(self._on_preview)
        self._client.job_completed.connect(self._on_completed)
        self._client.job_error.connect(self._on_error)

    def _detach(self):
        if not self._attached:
            return
        self._attached = False
        for signal, handler in (
            (self._client.progress, self._on_progress),
            (self._client.node_executing, self._on_node_executing),
            (self._client.preview_image, self._on_preview),
            (self._client.job_completed, self._on_completed),
            (self._client.job_error, self._on_error),
        ):
            signal.disconnect(handler)

    def _is_mine(self, prompt_id: str) -> bool:
        return prompt_id == self.prompt_id

    def _mark_running(self):
        if self._started_at is None:
            self._started_at = self._clock()
            logger.info("Job running in ComfyUI: %s", self.prompt_id)
        if self._state == JobState.QUEUED:
            self._state = JobState.RUNNING
            self._foreign_ahead = None
            self.started.emit()

    def _on_progress(self, prompt_id: str, node_id: str, value: int, max_val: int):
        if not self._is_mine(prompt_id):
            return
        self._mark_running()
        self._note_stage(node_id)
        self._last_progress = self._progress_tracker.update(
            value, max_val, node=node_id or SAME_PASS_AS_BEFORE)
        self._last_pass_progress = self._progress_tracker.current_pass()
        self.progress.emit(*self._last_progress)

    def _on_node_executing(self, prompt_id: str, node_id: str):
        if not self._is_mine(prompt_id):
            return
        self._mark_running()
        self._note_stage(node_id)
        if node_id in self._stages:
            self._progress_tracker.begin_step(node_id)
            self._last_progress = self._progress_tracker.current()
            self._last_pass_progress = self._progress_tracker.current_pass()
            self.progress.emit(*self._last_progress)

    def _note_stage(self, node_id: str) -> None:
        stage = self._stages.get(node_id)
        if stage:
            self._last_stage = stage

    def _on_preview(self, prompt_id: str, data: bytes):
        if not self._is_mine(prompt_id):
            return
        self._mark_running()
        self._last_preview = data
        self.preview.emit(data)

    def _on_completed(self, prompt_id: str, history_data: dict):
        if not self._is_mine(prompt_id):
            return
        self._complete(history_data)

    def _complete(self, history_data: dict):
        if self._state not in (JobState.QUEUED, JobState.RUNNING):
            return
        self._say_the_run_ended("done")
        self._finish(history_data)

    def _finish(self, history_data: dict):
        self._detach()
        held_before, self._state = self._state, JobState.FINISHING
        canceled = self._filing_canceled = threading.Event()
        workflow, places, thumb_dir, prompt_id = (
            self.workflow, self._places, self._thumb_dir, self.prompt_id)
        video, params = self.media_type == MediaType.VIDEO, self.params

        def file_what_it_made():
            if video:
                animate_before_filing(workflow, history_data, places, thumb_dir, prompt_id)
            if canceled.is_set():
                return None
            return extract_completion(workflow, history_data, OutputFolders(places, thumb_dir),
                                      prompt_id, params=params)

        self._filing = Errand(file_what_it_made,
                              lambda filing: self._filed(filing, held_before)).send(
            owner=self, run=self._run)

    def _filed(self, filing: Errand, held_before: JobState) -> None:
        if self._state == JobState.CANCELED:
            return
        if filing.error is not None:
            logger.error("Filing what %s made failed", self.prompt_id, exc_info=filing.error)
            if self.media_type != MediaType.VIDEO:
                self._state = (JobState.QUEUED if held_before == JobState.IDLE
                               else held_before)
            return
        if filing.value is None:
            return
        files, thumb, duration = filing.value
        if not files:
            self._state = JobState.FAILED
            self.failed.emit(_NO_OUTPUT_MESSAGE)
            return
        self._state = JobState.FINISHED
        self.finished.emit(files, thumb, duration)

    def settle(self) -> None:
        if self._filing is not None:
            self._filing.settle()

    def _on_error(self, prompt_id: str, message: str):
        if not self._is_mine(prompt_id):
            return
        self._say_the_run_ended("failed")
        self._detach()
        self._state = JobState.FAILED
        self.failed.emit(message)

    def _say_the_run_ended(self, how: str) -> None:
        if self._state == JobState.RUNNING and self._started_at is not None:
            logger.info("Job ended in ComfyUI: %s, %s after %.1f s", self.prompt_id, how,
                        self._clock() - self._started_at)
