from __future__ import annotations

import pytest
from funestra import said_to_either_app as either
from funestra.said_to_a_funestra import SAID_TO_A_FUNESTRA

from origenerator.content import genau_flick_word
from origenerator.gallery.collection import ALL_ITEMS_KEY
from origenerator.voice.app_commands import AppCommand, GoToCollection, match_app_command
from origenerator.voice.commands import (
    app_command_with_geometry,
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
               if app_command_with_geometry(phrase) is None and match_voice_command(phrase) is None]

    assert unknown == []


def test_the_words_said_to_the_slideshow_are_listened_for_in_standalone_only():
    assert "half speed" in spoken_phrases()
    assert "half speed" not in hosted_phrases()


@pytest.mark.parametrize("said", ["trash", "portrait trash", "next"])
def test_a_phrase_the_app_already_answers_has_no_second_meaning_on_the_slideshow(said):
    assert app_command_with_geometry(said) is not None
    assert match_voice_command(said) is None


@pytest.mark.parametrize(("said", "verb"), [
    ("genau", either.GENAU), ("go now mode", either.GENAU), ("kino", either.KINO),
    ("previous {}", either.PREVIOUS_FLICK), ("next {}", either.NEXT_FLICK),
    ("lock {}", either.LOCK_FLICK), ("unlock {}", either.UNLOCK_FLICK),
    ("save {}", either.SAVE_FLICK), ("{} seconds twelve", either.flick_seconds_verb(12)),
])
def test_genaus_words_in_fun_time_are_said_to_the_slideshow_in_standalone(said, verb):
    assert match_voice_command(said.format(genau_flick_word())) == ToTheSlideshow(verb)


@pytest.mark.parametrize(("said", "meant"), [
    ("satellites reset", ToTheSlideshow("reset")),
    ("shuffle satellites", ToTheSlideshow("shuffle")),
    ("all reset", ToTheSlideshow("reset")),
    ("reset all", ToTheSlideshow("reset")),
    ("all favorites", ToTheSlideshow("favorites_on")),
    ("enhanced off all", ToTheSlideshow("enhanced_off")),
    ("enhanced all", ToTheSlideshow("enhanced_on")),
    ("enhanced satellites", ToTheSlideshow("enhanced_on")),
])
def test_satellites_or_all_aim_a_command_at_the_slideshow_as_fun_time_aims_it_at_every_one(said, meant):
    assert match_voice_command(said) == meant


def test_satellites_before_an_app_command_aims_it_at_the_slideshow():
    assert app_command_with_orientation("satellites lock") is AppCommand.LOCK
    assert app_command_with_orientation("satellites hold") is AppCommand.LOCK


def test_all_alone_still_opens_the_all_collection():
    assert match_app_command("all") == GoToCollection(ALL_ITEMS_KEY)


@pytest.mark.parametrize("said", ["hold", "release", "enhanced only", "enhancements"])
def test_the_lock_and_enhanced_spellings_are_the_ones_fun_time_hears(said):
    assert said in SAID_TO_A_FUNESTRA
