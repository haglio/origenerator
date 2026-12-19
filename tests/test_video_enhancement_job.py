from __future__ import annotations

from pathlib import Path

from origenerator.gui.generation_job import JobState
from origenerator.gui.job_spec import JobSpec
from origenerator.gui.video_enhancement_job import VideoEnhancementJob
from origenerator.video_enhancement import Enhanced
from origenerator.workflows.topaz_enhancement import TOPAZ_ENHANCEMENT

_PARAMS = {"video_file": {"filename": "v.mp4", "subfolder": "items/originals/videos"},
           "made_by_workflow": "wan22_i2v", "flick": False}


class _Later:
    def __init__(self):
        self.waiting: list = []

    def __call__(self, work, done, **_how):
        self.waiting.append((work, done))

    def finish(self):
        work, done = self.waiting.pop(0)
        done(work())


class _Encodes:
    def __init__(self, enhanced: Enhanced):
        self.enhanced = enhanced
        self.asked: list = []

    def __call__(self, params, stopped):
        self.asked.append((params, stopped))
        return lambda: self.enhanced


def _heard(signal) -> list:
    heard: list = []
    signal.connect(lambda *said: heard.append(said))
    return heard


def _inline(work, done, **_how):
    done(work())


_MADE = Enhanced(Path("C:/library/items/enhanced/v_topaz.mp4"))


def _job(enhanced=_MADE, later=None):
    later, encodes = later or _Later(), _Encodes(enhanced)
    job = VideoEnhancementJob(None, JobSpec(TOPAZ_ENHANCEMENT, _PARAMS),
                              run=later, enhancing=encodes)
    return job, later, encodes


def test_a_started_enhancement_runs_at_once_and_tells_the_queue_it_holds_the_line():
    job, later, encodes = _job()
    answered, sent, started = [], [], []
    job.sent.connect(lambda: sent.append(True))
    job.started.connect(lambda: started.append(True))

    job.start(lambda post, posted: None, answered.append)

    assert answered == [None]
    assert (sent, started) == ([True], [True])
    assert job.state == JobState.RUNNING
    assert len(later.waiting) == 1, "the encode waits on no window: it runs off the window's thread"
    assert encodes.asked[0][0] == _PARAMS


def test_a_made_copy_finishes_the_job_with_the_copy_as_its_file(qtbot):
    job, later, _encodes = _job()
    job.start(lambda post, posted: None)

    finished = _heard(job.finished)
    later.finish()

    (files, thumb, _seconds), = finished
    assert files == [{"filename": "v_topaz.mp4",
                      "library_path": str(Path("C:/library/items/enhanced/v_topaz.mp4"))}]
    assert thumb is None
    assert job.state == JobState.FINISHED


def test_an_encode_that_could_not_be_made_fails_the_job_with_its_reason(qtbot):
    job, later, _encodes = _job(Enhanced(why_not="Topaz Video is signed out."))
    job.start(lambda post, posted: None)

    failed = _heard(job.failed)
    later.finish()

    assert failed == [("Topaz Video is signed out.",)]
    assert job.state == JobState.FAILED


def test_a_canceled_enhancement_stops_its_encode_and_says_nothing_when_it_ends(qtbot):
    job, later, encodes = _job()
    job.start(lambda post, posted: None)

    job.cancel()

    (_params, stopped), = encodes.asked
    assert stopped.is_set()
    finished, failed = _heard(job.finished), _heard(job.failed)
    later.finish()
    assert (finished, failed) == ([], [])


def test_a_set_aside_enhancement_stops_and_starts_over_when_its_turn_comes_again(qtbot):
    job, later, encodes = _job()
    job.start(lambda post, posted: None)

    assert job.defer()
    first_stop = encodes.asked[0][1]
    job.start(lambda post, posted: None)

    assert first_stop.is_set()
    assert not encodes.asked[1][1].is_set()
    finished = _heard(job.finished)
    later.finish()
    later.finish()
    assert len(finished) == 1, "only the encode that is running now can finish the job"


def test_an_enhancement_is_never_left_running_when_the_app_closes(qtbot):
    job, _run, encodes = _job(later=_inline)
    job.start(lambda post, posted: None)

    job.settle()

    assert encodes.asked[0][1].is_set()
    assert not job.outlives_the_app
