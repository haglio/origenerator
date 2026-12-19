from __future__ import annotations

import threading
import time
from pathlib import Path

from origenerator.gui.errand import Errand
from origenerator.gui.generation_job import GenerationJob, JobState
from origenerator.gui.job_spec import NO_FOLDERS, JobFolders, JobSpec
from origenerator.timing import elapsed_since
from origenerator.video_enhancement import enhancing_on_this_machine


class VideoEnhancementJob(GenerationJob):
    outlives_the_app = False

    def __init__(self, client, spec: JobSpec, folders: JobFolders = NO_FOLDERS, *,
                 run=None, clock=time.time, enhancing=None):
        super().__init__(client, spec, folders, run=run, clock=clock)
        self._enhancing = enhancing or (lambda params, stopped: enhancing_on_this_machine(
            params, client, stopped))
        self._stopped = threading.Event()
        self._encoding: Errand | None = None

    def _payload_for(self, params: dict) -> dict:
        return {}

    def start(self, send=None, answered=lambda _answer: None):
        if self._state != JobState.IDLE:
            answered(None)
            return
        stopped = self._stopped = threading.Event()
        self._state, self._started_at = JobState.RUNNING, self._clock()
        self.sent.emit()
        self.started.emit()
        self._encoding = Errand(self._enhancing(self.params, stopped),
                                lambda done: self._enhanced(done, stopped)).send(
            owner=self, run=self._run, waits_long=True)
        answered(None)

    def _enhanced(self, done: Errand, stopped: threading.Event) -> None:
        if stopped.is_set() or self._state != JobState.RUNNING:
            return
        enhanced = done.value
        if done.error is not None or enhanced.copy is None:
            self._state = JobState.FAILED
            self.failed.emit(str(done.error) if done.error is not None else enhanced.why_not)
            return
        self._state = JobState.FINISHED
        copy: Path = enhanced.copy
        self.finished.emit([{"filename": copy.name, "library_path": str(copy)}], None,
                           elapsed_since(self._started_at))

    def _stop_on_server(self):
        self._stopped.set()

    def reconcile_with(self, history) -> None:
        pass

    def take_executing(self, executing: bool) -> None:
        pass

    def settle(self) -> None:
        self._stopped.set()
        if self._encoding is not None:
            self._encoding.wait()
