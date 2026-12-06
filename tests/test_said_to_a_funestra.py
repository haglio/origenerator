from __future__ import annotations

import pytest
from funestra.said_to_a_funestra import SAID_TO_A_FUNESTRA

from origenerator.voice.commands import (
    app_command_with_orientation,
    hosted_phrases,
    match_voice_command,
    spoken_phrases,
)
from origenerator.voice.said_to_a_funestra import ToTheSlideshow, match_said_to_the_slideshow


@pytest.mark.parametrize(("said", "meant"), [
    ("half speed", ToTheSlideshow("speed_50")),
    ("Portrait loop seed.", ToTheSlideshow("seed_loop", "portrait")),
    ("louder landscape", ToTheSlideshow("volume_up", "landscape")),
    ("minimize portrait HUD", ToTheSlideshow("hud_minimize", "portrait")),
    ("move HUD bottom left", ToTheSlideshow("hud_lower_left")),
])
def test_a_command_fun_time_takes_for_a_satellite_is_said_to_the_slideshow(said, meant):
    assert match_said_to_the_slideshow(said) == meant


@pytest.mark.parametrize(("said", "verb"), [("unmute", "unmute"), ("jump to funscript", "funscript_jump")])
def test_words_whisper_writes_as_one_mean_what_fun_time_hears_as_two(said, verb):
    assert match_said_to_the_slideshow(said) == ToTheSlideshow(verb)


def test_every_satellite_command_of_fun_times_is_one_standalone_knows():
    unknown = [phrase for phrase in SAID_TO_A_FUNESTRA
               if app_command_with_orientation(phrase) is None and match_voice_command(phrase) is None]

    assert unknown == []


def test_the_words_said_to_the_slideshow_are_listened_for_in_standalone_only():
    assert "half speed" in spoken_phrases()
    assert "half speed" not in hosted_phrases()



@pytest.mark.parametrize("said", ["trash", "portrait trash", "next"])
def test_a_phrase_the_app_already_answers_has_no_second_meaning_on_the_slideshow(said):
    assert app_command_with_orientation(said) is not None
    assert match_voice_command(said) is None
