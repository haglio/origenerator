from __future__ import annotations

import threading
from dataclasses import replace
from fractions import Fraction

import pytest
from app_support import topaz
from app_support.topaz_encode import Encoded, Outcome

from origenerator import video_enhancement
from origenerator.video_enhancement import Enhancing

_VIDEO = "items/originals/videos/2D/portrait/AI/origenerator/Alpha_I2V/wan22_i2v_00007_.mp4"


class _Encodes:
    def __init__(self, outcome=Outcome.MADE, said=""):
        self.asked: list[tuple] = []
        self._ends = Encoded(outcome, said)

    def __call__(self, original, partial, out, settings, *, should_stop):
        self.asked.append((original, partial, out, settings))
        if self._ends.outcome is Outcome.MADE:
            out.write_bytes(b"better")
        return self._ends


def _enhancing(tmp_path, encode, **changes) -> Enhancing:
    video = tmp_path / _VIDEO
    video.parent.mkdir(parents=True)
    video.write_bytes(b"made")
    held = {"video": video, "workflow_name": "wan22_i2v", "unfinished": tmp_path / "unfinished",
            "stopped": threading.Event(), "encode": encode, "signed_out": lambda: False,
            "take_the_graphics_card": lambda stopped: None, "let_go_of_the_graphics_card": lambda: None,
            "frame_rate": lambda video: Fraction(16), "save_the_sound": lambda flick: None}
    return Enhancing(**{**held, **changes})


def test_a_video_is_enhanced_beside_its_original_among_the_enhanced_under_evolvers_name(tmp_path):
    encodes = _Encodes()

    enhanced = video_enhancement.enhance(_enhancing(tmp_path, encodes))

    (original, partial, out, settings), = encodes.asked
    assert out == tmp_path / ("items/enhanced/videos/2D/portrait/AI/origenerator/Alpha_I2V/"
                              "wan22_i2v_00007__topaz.mp4")
    assert enhanced.copy == out
    assert out.is_file()
    assert original.read_bytes() == b"made", "the original is never touched"
    assert partial.parent == tmp_path / "unfinished"
    assert settings == topaz.settings_for("portrait", topaz.ORIGENERATOR, video_fps=Fraction(16),
                                          generated_fps=Fraction(16))


_SITES_VIDEO = "items/originals/videos/2D/landscape/AI/external_site/example_site/scene one.mp4"


@pytest.mark.parametrize(("workflow_name", "settings"), [
    ("outside text-to-video: example_site", topaz.AI_UPSCALE_T2V),
    ("outside image-to-video: example_site", topaz.AI_UPSCALE),
    ("outside: example_site", topaz.AI_UPSCALE),
], ids=["from words alone", "from an image", "of a site that names no kind"])
def test_a_sites_video_is_enhanced_with_the_settings_evolver_gave_a_sites_video(tmp_path, workflow_name, settings):
    encodes = _Encodes()
    enhancing = _enhancing(tmp_path, encodes, workflow_name=workflow_name)
    site_video = tmp_path / _SITES_VIDEO
    site_video.parent.mkdir(parents=True)
    site_video.write_bytes(b"made")

    video_enhancement.enhance(replace(enhancing, video=site_video))

    (_original, _partial, out, used), = encodes.asked
    assert used == settings
    assert out.name == "scene one_topaz.mp4"


def test_an_encode_that_fails_says_what_topaz_said_and_leaves_no_copy(tmp_path):
    encodes = _Encodes(Outcome.FAILED, "Error while filtering\nConversion failed!")

    enhanced = video_enhancement.enhance(_enhancing(tmp_path, encodes))

    assert enhanced.copy is None
    assert enhanced.why_not == ("Topaz could not enhance it. What it said last:\n"
                                "Error while filtering\nConversion failed!")


def test_topaz_signed_out_is_said_plainly_and_nothing_is_encoded(tmp_path):
    encodes = _Encodes()

    enhanced = video_enhancement.enhance(_enhancing(tmp_path, encodes, signed_out=lambda: True))

    assert encodes.asked == []
    assert enhanced.why_not == video_enhancement.SIGNED_OUT


def test_the_encode_waits_for_the_graphics_card_and_gives_it_back_however_it_ends(tmp_path):
    happened = []
    encodes = _Encodes(Outcome.FAILED, "no")

    def encode(*args, **kwargs):
        happened.append("encode")
        return encodes(*args, **kwargs)

    video_enhancement.enhance(_enhancing(
        tmp_path, encode, take_the_graphics_card=lambda stopped: happened.append("take"),
        let_go_of_the_graphics_card=lambda: happened.append("let go")))

    assert happened == ["take", "encode", "let go"]


def test_a_graphics_card_that_stays_busy_is_said_and_nothing_is_encoded(tmp_path):
    encodes = _Encodes()

    enhanced = video_enhancement.enhance(_enhancing(
        tmp_path, encodes, take_the_graphics_card=lambda stopped: "ComfyUI is still making something"))

    assert encodes.asked == []
    assert enhanced.why_not == ("The graphics card stayed busy, so it was not enhanced: "
                                "ComfyUI is still making something")


def test_a_stopped_encode_is_neither_made_nor_failed(tmp_path):
    enhanced = video_enhancement.enhance(_enhancing(tmp_path, _Encodes(Outcome.STOPPED)))

    assert (enhanced.stopped, enhanced.copy, enhanced.why_not) == (True, None, "")


def test_a_flick_enhanced_gets_its_sound_saved_from_its_enhanced_copy(tmp_path):
    saved = []

    enhanced = video_enhancement.enhance(_enhancing(
        tmp_path, _Encodes(), flick=True, save_the_sound=saved.append))

    assert saved == [enhanced.copy]


def test_a_video_enhanced_saves_no_sound_of_its_own(tmp_path):
    saved = []

    video_enhancement.enhance(_enhancing(tmp_path, _Encodes(), save_the_sound=saved.append))

    assert saved == []
