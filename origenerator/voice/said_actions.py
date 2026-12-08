from __future__ import annotations

from typing import NamedTuple

from origenerator.action_vocabulary import actions_heard_as
from origenerator.voice.text import words


class NarrowToAction(NamedTuple):
    action: str


def _said(text: str) -> str:
    return " ".join(words(text))


def match_an_action(text: str) -> NarrowToAction | None:
    said = _said(text)
    return next((NarrowToAction(action) for action, names in actions_heard_as().items()
                 if said in map(_said, names)), None)


def action_phrases() -> frozenset[str]:
    return frozenset(name for names in actions_heard_as().values() for name in names)
