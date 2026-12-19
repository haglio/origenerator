from __future__ import annotations

import math
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app_support import library_layout, video_probe
from app_support.file_channel import retried_while_held
from app_support.video_probe import NoAnswer, Prober

from origenerator.content import load_content
from origenerator.workflows.derived_size import scale_to_total_pixels
from origenerator.workflows.minimax_h3_i2v import (
    FRAMES_PER_STEP,
    H3_FPS,
    LONGEST_IT_WAS_TRAINED_ON,
    SIZE_STEPS,
    frames_on_the_models_steps,
)

FPS = int(H3_FPS)
FADE_S = 0.15
SHORTEST_S = 3.0
LONGEST_S = 15.0
_THE_ACCEPTED_TRIALS_MEGAPIXELS = 600_000 / (1024 * 1024)
_PROBER = video_probe.BEHIND_HIM.saying_no_answer()
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

Run = Callable[[list[str]], str]


class DidNotRun(RuntimeError):
    pass


def _run(args: list[str]) -> str:
    try:
        ran = subprocess.run(args, capture_output=True, text=True, creationflags=_NO_WINDOW,
                             check=False)
    except OSError as error:
        raise DidNotRun(f"{args[0]}: {type(error).__name__}") from error
    if ran.returncode != 0:
        raise DidNotRun(f"{args[0]} ended with {ran.returncode}")
    return ran.stdout


@dataclass(frozen=True)
class Wording:
    description: str
    soundscape: str


@dataclass(frozen=True)
class Look:
    seconds: float
    width: int
    height: int
    has_audio: bool

    @property
    def of_a_length_audio_is_made_for(self) -> bool:
        return SHORTEST_S <= self.seconds <= LONGEST_S


@dataclass(frozen=True)
class Shown:
    path: Path
    frames: int
    width: int
    height: int


def the_wording() -> Wording:
    return Wording(**load_content()["audio_description"])


def frames_for(seconds: float) -> int:
    frames = frames_on_the_models_steps(min(math.ceil(seconds * FPS), LONGEST_IT_WAS_TRAINED_ON))
    one_step_past_the_end = frames + FRAMES_PER_STEP
    return one_step_past_the_end if one_step_past_the_end <= LONGEST_IT_WAS_TRAINED_ON else frames


def size_for(width: int, height: int) -> tuple[int, int]:
    return scale_to_total_pixels(width, height, megapixels=_THE_ACCEPTED_TRIALS_MEGAPIXELS,
                                 steps=SIZE_STEPS)


def described(prompt: str, wording: Wording) -> str:
    return (f"integrated_multimodal_description: {prompt.strip()} {wording.description}\n\n"
            f"overall_soundscape: {wording.soundscape}\n\n"
            "non_diegetic_music: N/A")


def look_at(video: Path, *, prober: Prober = _PROBER) -> Look:
    size, seconds = prober.geometry(video), prober.duration_seconds(video)
    if size is None or seconds is None:
        raise NoAnswer(str(video))
    audio = prober.ffprobe(["-select_streams", "a", "-show_entries", "stream=codec_type", str(video)])
    return Look(seconds=seconds, width=size.width, height=size.height, has_audio=bool(audio))


def frames_to_show(video: Path, look: Look, written: Path, *, run: Run = _run) -> Shown:
    frames, (width, height) = frames_for(look.seconds), size_for(look.width, look.height)
    written.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-an", "-map_metadata", "-1",
         "-vf", f"fps={FPS},scale={width}:{height},tpad=stop_mode=clone:stop_duration=2",
         "-frames:v", str(frames), "-c:v", "mpeg4", "-q:v", "2", "-pix_fmt", "yuv420p", "-f", "mp4",
         str(written)])
    return Shown(written, frames=frames, width=width, height=height)


def put_on(video: Path, audio: Path, *, seconds: float, work: Path, run: Run = _run,
           replace: Callable[[Path, Path], None] = os.replace) -> None:
    work.mkdir(parents=True, exist_ok=True)
    written = work / f"{video.stem}.partial.audio"
    made_at = video.stat().st_mtime_ns
    try:
        run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", str(audio),
             "-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "0", "-movflags", "use_metadata_tags",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
             "-af", f"afade=t=out:st={max(0.0, seconds - FADE_S):.3f}:d={FADE_S}",
             "-shortest", "-f", "mp4", str(written)])
        os.utime(written, ns=(made_at, made_at))
        retried_while_held(lambda: replace(written, video))
    finally:
        written.unlink(missing_ok=True)


def keep_the_audio_of(video: Path, kept: Path, *, run: Run = _run) -> None:
    _written_whole(kept, kept.with_name(f"{kept.name}.partial"), lambda written: run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(video), "-vn", "-map", "0:a:0",
         "-c:a", "copy", "-f", "matroska", str(written)]))


def save_the_sound_it_lacks(flick: Path, *, run: Run = _run, prober: Prober = _PROBER) -> None:
    sound = library_layout.sound_of(flick)
    if sound is None or sound.is_file() or not look_at(flick, prober=prober).has_audio:
        return
    _written_whole(sound, sound.with_name(f"{sound.stem}.partial.mp3"), lambda written: run(
        ["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(flick), "-vn", "-map", "0:a:0",
         "-map_metadata", "-1", "-c:a", "libmp3lame", "-q:a", "2", "-f", "mp3", str(written)]))


def _written_whole(kept: Path, written: Path, write: Callable[[Path], object]) -> None:
    kept.parent.mkdir(parents=True, exist_ok=True)
    try:
        write(written)
        os.replace(written, kept)
    finally:
        written.unlink(missing_ok=True)
