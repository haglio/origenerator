from __future__ import annotations

from origenerator.voice import said_actions
from origenerator.voice.said_actions import NarrowToAction, action_phrases, match_an_action


def _heard_as(monkeypatch, heard_as):
    monkeypatch.setattr(said_actions, "actions_heard_as", lambda: heard_as)


def test_an_action_is_heard_by_any_of_its_names(monkeypatch):
    _heard_as(monkeypatch, {"alpha": ("alpha", "the first one"), "beta": ("beta",)})

    assert [match_an_action(said) for said in ("Alpha", "the first one!", "beta")] == [
        NarrowToAction("alpha"), NarrowToAction("alpha"), NarrowToAction("beta")]


def test_words_naming_no_action_are_not_one(monkeypatch):
    _heard_as(monkeypatch, {"alpha": ("alpha",)})

    assert match_an_action("gamma") is None


def test_every_name_of_every_action_is_listened_for(monkeypatch):
    _heard_as(monkeypatch, {"alpha": ("alpha", "the first one"), "beta": ("beta",)})

    assert action_phrases() == {"alpha", "the first one", "beta"}
