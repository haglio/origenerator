from __future__ import annotations

import logging
import os
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app_support.comfy_file_refs import TEMP_TAG
from app_support.gallery_rows import made_here, source_of

from origenerator import config, gallery, video_audio
from origenerator.branch_session import is_branch_session
from origenerator.gallery_contract import LANES
from origenerator.generation_state import GenerationSource, GenerationStatus, in_sight
from origenerator.library_filing import copies_in_use_of
from origenerator.media import ItemType, MediaType, media_type_from_filename
from origenerator.output_places import OutputPlaces
from origenerator.video_audio import LONGEST_S, SHORTEST_S, DidNotRun
from origenerator.workflows.audio_for_video import AUDIO_FOR_VIDEO

logger = logging.getLogger(__name__)

COLUMN = "audio"
MADE = "made"
ITS_OWN = "its own"
FAILED_ONCE = "failed once"
FAILED = "failed"
_STILL_OWED = (None, FAILED_ONCE)
_SENT_TO_KINO = LANES["evolver"]["sent"]
_FRAMES_SHOWN = "origenerator/audio"
_UNREADABLE = (DidNotRun, KeyError, ValueError)


def _awaits_audio(row: dict) -> bool:
    return (row.get("status") == GenerationStatus.COMPLETED
            and row.get(COLUMN) in _STILL_OWED
            and in_sight(row) and source_of(row) != GenerationSource.NON_AI
            and gallery.item_type_of(row) is ItemType.VIDEO)


def _of_a_length_audio_is_made_for(row: dict) -> bool:
    seconds = row.get("video_seconds")
    return seconds is None or SHORTEST_S <= seconds <= LONGEST_S


def is_owed(row: dict) -> bool:
    return _awaits_audio(row) and _of_a_length_audio_is_made_for(row)


def left_out_for_their_length(rows: list[dict]) -> list[dict]:
    return [row for row in rows
            if _awaits_audio(row) and not _of_a_length_audio_is_made_for(row)]


def made_here_and_sent_to_kino(row: dict) -> bool:
    return made_here(row) and bool(row.get(_SENT_TO_KINO))


def _turn(row: dict) -> tuple[bool, bool, bool]:
    return (row.get(COLUMN) == FAILED_ONCE,
            not made_here_and_sent_to_kino(row),
            not row.get("favorite"))


def owed(rows: list[dict]) -> list[dict]:
    return sorted((row for row in rows if is_owed(row)), key=_turn)


def _after_a_failure(row: dict) -> str:
    return FAILED if row.get(COLUMN) == FAILED_ONCE else FAILED_ONCE


@dataclass(frozen=True)
class Asked:
    video: str
    params: dict


@dataclass(frozen=True)
class Places:
    output: OutputPlaces
    temp: Path
    work: Path

    def frames_shown(self, video: str) -> Path:
        return self.temp / _FRAMES_SHOWN / f"{video}.mp4"

    def audio_made_by(self, run: str) -> Path | None:
        folder = self.output.run(run)
        return next(iter(sorted(folder.glob("audio*"))), None) if folder.is_dir() else None

    def forget(self, run: str, video: str | None) -> None:
        shutil.rmtree(self.output.run(run), ignore_errors=True)
        if video:
            self.frames_shown(video).unlink(missing_ok=True)


def the_places() -> Places:
    return Places(config.OUTPUT_PLACES, config.COMFYUI_TEMP_DIR, config.STATE_DIR / "audio")


def next_to_make(db, places: Places, *, wording=None, look=None, show=None) -> Asked | None:
    look, show = look or video_audio.look_at, show or video_audio.frames_to_show
    for row in owed(db.list_generations()):
        video = gallery.video_file_of(row, places.output)
        if video is None or not video.is_file():
            continue
        prompt_id = row["prompt_id"]
        try:
            seen = look(video)
            if seen.has_audio:
                db.fill_in(COLUMN, {prompt_id: ITS_OWN})
                continue
            if not seen.of_a_length_audio_is_made_for:
                db.fill_in("video_seconds", {prompt_id: seen.seconds})
                continue
            shown = show(video, seen, places.frames_shown(prompt_id))
        except _UNREADABLE as error:
            logger.warning("No audio could be asked for %s: %s", prompt_id, error)
            db.fill_in(COLUMN, {prompt_id: _after_a_failure(row)})
            continue
        return Asked(prompt_id, {
            **AUDIO_FOR_VIDEO.default_params(),
            "positive_prompt": video_audio.described(row.get("positive_prompt"),
                                                     wording or video_audio.the_wording()),
            "frames_shown": f"{shown.path.relative_to(places.temp).as_posix()} {TEMP_TAG}",
            "frame_count": shown.frames, "width": shown.width, "height": shown.height})
    return None


def start(jobs, db, asked: Asked) -> str | None:
    run = jobs.start_prepared(f"audio/{asked.video}", AUDIO_FOR_VIDEO, asked.params,
                              source=GenerationSource.AUDIO)
    if run is not None:
        db.set_backfill_of(run, asked.video)
    return run


def runs(db) -> list[dict]:
    return [row for row in db.list_generations() if source_of(row) == GenerationSource.AUDIO]


def settle(db, client, places: Places, *, live=frozenset(), look=None, put_on=None) -> int:
    look, put_on = look or video_audio.look_at, put_on or video_audio.put_on
    ended = [run for run in runs(db) if run["prompt_id"] not in live]
    if not ended:
        return 0
    still_with_comfyui = client.fetch_queue()
    return sum(_settled(db, client, run, places, look, put_on) for run in ended
               if run["prompt_id"] not in still_with_comfyui)


def _settled(db, client, run: dict, places: Places, look, put_on) -> int:
    run_id, video_id = run["prompt_id"], run.get("backfill_of")
    video_row = db.get_generation(video_id) if video_id else None
    video = gallery.video_file_of(video_row, places.output) if video_row is not None else None
    audio = places.audio_made_by(run_id)
    made = 0
    if video is not None and video.is_file():
        if audio is None:
            if _failed(run, client):
                db.fill_in(COLUMN, {video_id: _after_a_failure(video_row)})
        else:
            try:
                _put_on_every_copy(video_row, video, audio, places, look, put_on)
            except OSError as error:
                logger.info("The audio for %s waits for a file in use: %s", video_id, error)
                return 0
            except _UNREADABLE as error:
                logger.warning("The audio for %s could not be put on: %s", video_id, error)
                db.fill_in(COLUMN, {video_id: _after_a_failure(video_row)})
            else:
                db.fill_in(COLUMN, {video_id: MADE})
                made = 1
    db.delete_generation(run_id)
    places.forget(run_id, video_id)
    return made


def _failed(run: dict, client) -> bool:
    if run.get("status") == GenerationStatus.ERROR:
        return True
    try:
        said = client.fetch_history(run["prompt_id"])
    except Exception as error:
        logger.info("ComfyUI could not be asked how an audio run ended: %s", error)
        return False
    return (said.get("status") or {}).get("status_str") == "error"


def _put_on_every_copy(video_row: dict, video: Path, audio: Path, places: Places, look, put_on) -> None:
    copies = copies_in_use_of(video.name, places.output) if video_row.get(_SENT_TO_KINO) else []
    sent = [copy for copy in copies if media_type_from_filename(copy.name) == MediaType.VIDEO
            and os.path.normcase(copy) != os.path.normcase(video)]
    for target in [*sent, video]:
        seen = look(target)
        if not seen.has_audio:
            put_on(target, audio, seconds=seen.seconds, work=places.work)


def drop_what_the_app_left_running(db, client, places: Places) -> None:
    try:
        settle(db, client, places)
    except Exception as error:
        logger.warning("Audio runs were left as they were: %s", error)
        return
    for run in runs(db):
        try:
            client.cancel_prompt(run["prompt_id"])
            client.interrupt(run["prompt_id"])
        except Exception as error:
            logger.warning("Could not take the audio run %s back from ComfyUI: %s",
                           run["prompt_id"], error)
            continue
        db.delete_generation(run["prompt_id"])
        places.forget(run["prompt_id"], run.get("backfill_of"))


def _inline(work, done) -> None:
    done(work())


class _GiveWay:
    pass


_NOTHING_OWED_S = 600.0
QUIET_BEFORE_STARTING_S = 300.0
LOOK_EVERY_MS = 30_000


class AudioInTheQueue:
    def __init__(self, db, jobs, *, client, places: Places, run=_inline, clock=time.monotonic,
                 environ=os.environ):
        self._db, self._jobs, self._client, self._places = db, jobs, client, places
        self._run, self._clock = run, clock
        self._leaves_it_to_production = is_branch_session(environ)
        self._looking = False
        self._rests_until = 0.0
        self._quiet_since = clock()
        jobs.finished.connect(self._a_job_finished)

    def _a_job_finished(self, _key: str, prompt_id: str, _origin: str = "") -> None:
        run = self._db.get_generation(prompt_id)
        if run is not None and source_of(run) == GenerationSource.AUDIO:
            self.look()
        else:
            self._quiet_since = self._clock()

    def _own(self) -> list:
        return [job for job in self._jobs.all_jobs if job.source == GenerationSource.AUDIO]

    def look(self) -> None:
        if (self._client is None or self._leaves_it_to_production or self._looking
                or self._clock() < self._rests_until):
            return
        own = self._own()
        if len(self._jobs.all_jobs) > len(own) or self._jobs.training is not None:
            self._quiet_since = self._clock()
            return
        if not own and self._clock() - self._quiet_since < QUIET_BEFORE_STARTING_S:
            return
        self._looking = True
        live = frozenset(job.prompt_id for job in own)
        self._run(lambda: self._looked(live), self._take_up)

    def _looked(self, live: frozenset[str]):
        try:
            settle(self._db, self._client, self._places, live=live)
            with_comfyui = self._client.fetch_queue()
        except Exception as error:
            logger.info("Audio waits for ComfyUI to answer: %s", error)
            return None
        if live:
            return _GiveWay() if with_comfyui - live else None
        if with_comfyui:
            return None
        return next_to_make(self._db, self._places) or _NOTHING_OWED_S

    def _take_up(self, found) -> None:
        self._looking = False
        if isinstance(found, _GiveWay):
            for job in self._own():
                self._jobs.cancel_job(job.prompt_id)
        elif isinstance(found, Asked):
            if not self._jobs.all_jobs:
                start(self._jobs, self._db, found)
        elif found:
            self._rests_until = self._clock() + found


def make_one_while_closed(db, client, places: Places, hand_over: Callable) -> bool:
    try:
        settle(db, client, places)
        if runs(db) or client.fetch_queue():
            return False
    except Exception as error:
        logger.info("No audio was asked for, since ComfyUI did not answer: %s", error)
        return False
    asked = next_to_make(db, places)
    if asked is None:
        return False
    hand_over(db, client, lambda jobs: int(start(jobs, db, asked) is not None))
    return True
