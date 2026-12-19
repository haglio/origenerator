from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from app_support import library_layout, topaz, topaz_encode, video_probe
from app_support.topaz_encode import Outcome
from app_support.video_names import partial_path

from origenerator import config, graphics_card, video_audio
from origenerator.gallery.output import output_file_path
from origenerator.library_homes import enhanced_copy_of
from origenerator.workflows import workflow_named
from origenerator.workflows.frame_rate import NATIVE_FPS
from origenerator.workflows.outside import VideoKind, outside_parts

TOPAZ_FAILED = "Topaz could not enhance it. What it said last:"
GRAPHICS_CARD_STAYED_BUSY = "The graphics card stayed busy, so it was not enhanced: "
SIGNED_OUT = "Topaz Video is signed out. Open Topaz Video, sign in, then press the plus again."


_HOLDER = "Origenerator's video enhancement"


class _Stopped(Exception):
    pass


@dataclass(frozen=True)
class Enhancing:
    video: Path
    workflow_name: str
    unfinished: Path
    stopped: threading.Event
    encode: Callable
    signed_out: Callable[[], bool]
    take_the_graphics_card: Callable[[threading.Event], str | None]
    let_go_of_the_graphics_card: Callable[[], None]
    frame_rate: Callable[[Path], Fraction | None]
    save_the_sound: Callable[[Path], None]
    flick: bool = False


@dataclass(frozen=True)
class Enhanced:
    copy: Path | None = None
    settings: topaz.Settings | None = None
    why_not: str = ""
    stopped: bool = False


def settings_for(video: Path, workflow_name: str, video_fps: Fraction | None) -> topaz.Settings:
    filed = library_layout.place_filed_at(video)
    workflow = workflow_named(workflow_name)
    generated = Fraction(workflow.native_fps if workflow is not None else NATIVE_FPS)
    site = outside_parts(workflow_name)
    return topaz.settings_for(filed.geometry, filed.category,
                              made_from_words_alone=site is not None and site[2] == VideoKind.TEXT_TO_VIDEO,
                              video_fps=video_fps, generated_fps=generated.limit_denominator())


def enhance(enhancing: Enhancing) -> Enhanced:
    if enhancing.signed_out():
        return Enhanced(why_not=SIGNED_OUT)
    video, out = enhancing.video, enhanced_copy_of(enhancing.video)
    settings = settings_for(video, enhancing.workflow_name, enhancing.frame_rate(video))
    kept_by = enhancing.take_the_graphics_card(enhancing.stopped)
    if kept_by:
        return Enhanced(why_not=f"{GRAPHICS_CARD_STAYED_BUSY}{kept_by}")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        enhancing.unfinished.mkdir(parents=True, exist_ok=True)
        encoded = enhancing.encode(video, partial_path(enhancing.unfinished, video.stem), out,
                                   settings, should_stop=enhancing.stopped.is_set)
    finally:
        enhancing.let_go_of_the_graphics_card()
    if encoded.outcome is Outcome.STOPPED:
        return Enhanced(stopped=True)
    if encoded.outcome is not Outcome.MADE:
        return Enhanced(why_not=f"{TOPAZ_FAILED}\n{encoded.ffmpeg_said}")
    if enhancing.flick:
        enhancing.save_the_sound(out)
    return Enhanced(out, settings)


def enhancing_on_this_machine(params: dict, comfyui, stopped: threading.Event):
    enhancing = Enhancing(
        video=output_file_path(params["video_file"], config.OUTPUT_PLACES), workflow_name=params["made_by_workflow"],
        unfinished=config.STATE_DIR / "unfinished encodes", stopped=stopped,
        encode=topaz_encode.encode, signed_out=topaz.sign_in_expired,
        take_the_graphics_card=lambda stopping: _graphics_card_taken(comfyui, stopping),
        let_go_of_the_graphics_card=lambda: graphics_card.let_go_of_the_graphics_card(holder=_HOLDER),
        frame_rate=frame_rate_of, save_the_sound=video_audio.save_the_sound_it_lacks,
        flick=bool(params.get("flick")))
    return lambda: enhance(enhancing)


def _graphics_card_taken(comfyui, stopped: threading.Event) -> str | None:
    def sleep(seconds: float) -> None:
        if stopped.wait(seconds):
            raise _Stopped

    try:
        waited = graphics_card.wait_for_the_graphics_card(comfyui, _HOLDER, sleep=sleep)
    except _Stopped:
        return None
    return None if waited else waited.kept_by


def frame_rate_of(video: Path) -> Fraction | None:
    said = video_probe.stream_entries(video, "stream=r_frame_rate")
    try:
        rate = Fraction(said)
    except (ValueError, ZeroDivisionError):
        return None
    return rate or None
