from __future__ import annotations

import io
import json

import pytest

from origenerator.action_vocabulary import actions_heard_as
from origenerator.voice import hosted
from origenerator.voice.app_commands import AppCommand, match_app_command, spoken_phrases
from origenerator.voice.commands import hosted_phrases
from origenerator.voice.dictation import LEAD_WORDS, request_bias
from origenerator.voice.written import as_the_app_writes_it


def _told() -> dict:
    out = io.StringIO()
    hosted.main(out)
    return json.loads(out.getvalue())


def test_a_hosting_session_is_told_the_phrases_the_openers_the_hint_the_lock_and_the_actions():
    assert _told() == {
        "phrases": sorted(hosted_phrases()),
        "openers": list(LEAD_WORDS),
        "speech_hint": request_bias(),
        "lock_phrases": sorted(phrase for phrase in spoken_phrases()
                               if match_app_command(phrase) is AppCommand.LOCK),
        "labels_heard_as": {name: list(forms) for name, forms in actions_heard_as().items()},
        "written_as": {phrase: as_the_app_writes_it(phrase) for phrase in sorted(hosted_phrases())
                       if as_the_app_writes_it(phrase) != phrase},
    }


def test_a_hosting_session_is_told_how_this_app_writes_an_action_heard_by_another_spelling(
        monkeypatch):
    monkeypatch.setattr("origenerator.action_vocabulary.load_content", lambda: {"video_actions": {
        "buttons": {"Alpha": ["alpha"]}, "heard_as": {"Alpha": ["al fa"]}}})

    assert _told()["written_as"]["animate as al fa"] == "animate as Alpha"


def test_the_words_for_the_lock_a_hosting_session_is_told_of_are_lock_and_lock_video():
    assert {"lock", "lock video"} <= set(_told()["lock_phrases"])


def test_a_hosting_session_hears_the_word_that_opens_a_request():
    assert "request" in hosted_phrases()


@pytest.mark.parametrize("phrase", [
    "favorites", "all", "fix hands", "enhance", "undo", "lock",
    "enhanced", "enhanced only", "enhanced off", "favorites off",
    "clear filter", "populate on",
])
def test_a_hosting_session_hears_what_this_app_answers_while_hosted(phrase):
    assert phrase in hosted_phrases()


@pytest.mark.parametrize("phrase", [
    "osr two speed up", "robot hand max speed", "amp fifty", "max center", "next shape", "human inspired",
    "audio on", "osr two control on", "mic off",
    "pause", "omni pause", "play", "resume", "park", "un park", "h i on",
    "stop", "relief omni pause",
    "help", "close help", "hot keys", "voice commands", "quit",
])
def test_a_hosting_session_does_not_hear_what_it_answers_itself(phrase):
    assert phrase not in hosted_phrases()


def test_a_hosting_session_is_told_every_action_a_video_can_have_and_how_each_is_heard():
    assert _told()["labels_heard_as"] == {
        "alpha": ["alpha"], "beta": ["beta", "bait a"], "gamma": ["gamma"],
        "first box": ["first box"], "second box": ["second box"], "third box": ["third box", "bird box"]}


@pytest.mark.parametrize("phrase", [
    "experiments", "experiment", "show experiments", "experiments collection",
    "play slideshow", "start slideshow", "pause slideshow", "stop slideshow", "stop slide show",
    "switch",
])
def test_a_hosting_session_does_not_hear_what_only_a_standalone_app_answers(phrase):
    assert phrase not in hosted_phrases()
