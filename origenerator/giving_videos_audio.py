from __future__ import annotations

import contextlib
import filecmp
import logging
import os
import shutil
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app_support.comfy_file_refs import TEMP_TAG
from app_support.file_channel import retried_while_held
from app_support.video_probe import NoAnswer

from origenerator import audio_for_videos, comfyui_api, gallery, video_audio
from origenerator.library_filing import copies_in_use_by_the_name_each_was_made_under
from origenerator.library_views import LibrarySnapshot
from origenerator.media import MediaType, media_type_from_filename
from origenerator.output_places import OutputPlaces
from origenerator.video_audio import DidNotRun
from origenerator.workflows.audio_for_video import AUDIO_FOR_VIDEO

logger = logging.getLogger(__name__)

GIVEN = "given audio"
GIVEN_AGAIN = "given new audio, the old audio kept"
KEEPS_ITS_OWN = "already has audio and no folder was named to keep it in"
NOT_FOUND = "file not found"
WRONG_LENGTH = "shorter or longer than audio is made for"
COULD_NOT = "could not be given audio"
CLEARED = "cleared from the Job Queue, so it is still owed audio"
_FRAMES_SHOWN = "origenerator/audio"
_UNREADABLE = (DidNotRun, NoAnswer)
_INTERRUPTED = "execution_interrupted"


class CouldNotMake(RuntimeError):
    pass


class Cleared(RuntimeError):
    pass


class _NoLongerKnown(Exception):
    pass


@dataclass(frozen=True)
class Places:
    output: OutputPlaces
    temp: Path
    work: Path
    old_audio: Path | None = None

    def frames_shown(self, prompt_id: str) -> Path:
        return self.temp / _FRAMES_SHOWN / f"{prompt_id}.mp4"

    def old_audio_of(self, video: Path, prompt_id: str) -> Path:
        return self.old_audio / f"{video.stem} {prompt_id}.mka"


@dataclass(frozen=True)
class Tools:
    look: Callable = video_audio.look_at
    show: Callable = video_audio.frames_to_show
    put_on: Callable = video_audio.put_on
    keep_audio: Callable = video_audio.keep_the_audio_of


def asked_for(row: dict, shown: video_audio.Shown, places: Places,
              wording: video_audio.Wording) -> dict:
    return {**AUDIO_FOR_VIDEO.default_params(),
            "positive_prompt": video_audio.described(row.get("positive_prompt"), wording),
            "frames_shown": f"{shown.path.relative_to(places.temp).as_posix()} {TEMP_TAG}",
            "frame_count": shown.frames, "width": shown.width, "height": shown.height}


def give_audio(db, places: Places, make: Callable[[dict], Path], *, wording=None,
               tools: Tools | None = None, at_most: int | None = None,
               say: Callable[[str], None] = print,
               is_enhanced: Callable[[dict], bool] | None = None) -> Counter:
    wording, tools = wording or video_audio.the_wording(), tools or Tools()
    done: Counter = Counter()
    met: set[str] = set()
    while owed := _owed_and_not_yet_met(db, met, is_enhanced):
        copies = copies_in_use_by_the_name_each_was_made_under(places.output)
        in_all = len(met) + len(owed)
        for row in owed:
            if at_most is not None and done[GIVEN] + done[GIVEN_AGAIN] >= at_most:
                return done
            met.add(row["prompt_id"])
            came_to = _give_one(db, row, places, make, wording, tools, copies)
            done[came_to] += 1
            say(f"{sum(done.values())} of {in_all}: {came_to}")
    return done


def _owed_and_not_yet_met(db, met: set[str], is_enhanced) -> list[dict]:
    rows = db.list_generations()
    return [row for row in audio_for_videos.owed(rows, is_enhanced or LibrarySnapshot(rows).is_enhanced)
            if row["prompt_id"] not in met]


def _give_one(db, row: dict, places: Places, make, wording, tools: Tools, copies: dict) -> str:
    prompt_id = row["prompt_id"]
    video = gallery.video_file_of(row, places.output)
    if video is None or not video.is_file():
        return NOT_FOUND
    frames = places.frames_shown(prompt_id)
    try:
        seen = tools.look(video)
        if seen.has_audio and places.old_audio is None:
            return KEEPS_ITS_OWN
        if not seen.of_a_length_audio_is_made_for:
            db.fill_in("video_seconds", {prompt_id: seen.seconds})
            return WRONG_LENGTH
        audio = _made_from_its_frames(
            lambda: make(asked_for(row, tools.show(video, seen, frames), places, wording)))
        try:
            if seen.has_audio and not (kept := places.old_audio_of(video, prompt_id)).exists():
                tools.keep_audio(video, kept)
            _put_on_every_copy(video, audio, seen, places, tools, copies.get(video.name, ()))
        finally:
            shutil.rmtree(audio.parent, ignore_errors=True)
    except (*_UNREADABLE, CouldNotMake) as error:
        logger.warning("No audio was given to %s: %s", prompt_id, type(error).__name__)
        db.fill_in(audio_for_videos.COLUMN, {prompt_id: audio_for_videos.after_a_failure(row)})
        return COULD_NOT
    except Cleared:
        return CLEARED
    finally:
        frames.unlink(missing_ok=True)
    db.fill_in(audio_for_videos.COLUMN, {prompt_id: audio_for_videos.MADE})
    return GIVEN_AGAIN if seen.has_audio else GIVEN


def _made_from_its_frames(shown_and_asked: Callable[[], Path]) -> Path:
    try:
        return shown_and_asked()
    except comfyui_api.Refused:
        try:
            return shown_and_asked()
        except comfyui_api.Refused as refused_again:
            raise CouldNotMake("ComfyUI refused the frames twice") from refused_again


def _put_on_every_copy(video: Path, audio: Path, seen, places: Places, tools: Tools,
                       copies) -> None:
    others = [copy for copy in copies if media_type_from_filename(copy.name) == MediaType.VIDEO
              and os.path.normcase(copy) != os.path.normcase(video)]
    the_same = [copy for copy in others if filecmp.cmp(copy, video, shallow=False)]
    tools.put_on(video, audio, seconds=seen.seconds, work=places.work)
    for copy in others:
        if copy in the_same:
            _written_over(copy, video, places.work)
        else:
            tools.put_on(copy, audio, seconds=tools.look(copy).seconds, work=places.work)


def _written_over(copy: Path, finished: Path, work: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    written = work / f"{copy.stem}.partial.audio"
    try:
        shutil.copy2(finished, written)
        retried_while_held(lambda: os.replace(written, copy))
    finally:
        written.unlink(missing_ok=True)


class AskedOfComfyUI:
    def __init__(self, api, machine, run_folder: Callable[[str], Path], *,
                 sleep: Callable[[float], None] = time.sleep, look_every_s: float = 5.0):
        self._api, self._machine, self._run_folder = api, machine, run_folder
        self._sleep, self._look_every_s = sleep, look_every_s

    def __call__(self, params: dict) -> Path:
        while True:
            try:
                return self._asked_once(params)
            except (OSError, _NoLongerKnown, comfyui_api.TooSlowToAnswer):
                self._sleep(self._look_every_s)

    def _asked_once(self, params: dict) -> Path:
        while not self._machine.claim_graphics_card():
            self._sleep(self._look_every_s)
        run = str(uuid.uuid4())
        try:
            self._api.submit_job(AUDIO_FOR_VIDEO.build_api_payload(
                {**params, "filename_prefix": f"origenerator/{run}/audio"}), run)
            self._wait_for_its_end(run)
            return self._made_by(run)
        finally:
            self._machine.release_graphics_card()
            with contextlib.suppress(OSError):
                self._api.forget_history(run)

    def _wait_for_its_end(self, run: str) -> None:
        while True:
            self._sleep(self._look_every_s)
            still_known = run in self._api.fetch_queue()
            status = self._api.fetch_history(run).get("status") or {}
            said = status.get("status_str")
            if said == "success":
                return
            if said == "error":
                shutil.rmtree(self._run_folder(run), ignore_errors=True)
                if _was_interrupted(status):
                    raise Cleared("the run was interrupted while ComfyUI made it")
                raise CouldNotMake("ComfyUI ended the run with an error")
            if not still_known:
                shutil.rmtree(self._run_folder(run), ignore_errors=True)
                raise _NoLongerKnown

    def _made_by(self, run: str) -> Path:
        made = sorted(self._run_folder(run).glob("audio*"))
        if not made:
            raise CouldNotMake("ComfyUI saved no audio")
        return made[0]


def _was_interrupted(status: dict) -> bool:
    return any(message and message[0] == _INTERRUPTED for message in status.get("messages") or ())
