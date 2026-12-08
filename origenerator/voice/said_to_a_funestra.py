from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from types import MappingProxyType
from typing import NamedTuple

from funestra import said_to_either_app as either
from funestra.said_to_a_funestra import SAID_TO_A_FUNESTRA, aimed_at
from funestra.said_to_either_app import SAID_TO_EITHER_APP, said_to_genau
from voice_core.spelling import run_together

from origenerator.content import genau_flick_word
from origenerator.gallery.orientations import ORIENTATIONS


class ToTheSlideshow(NamedTuple):
    verb: str
    orientation: str | None = None


def _genaus_words() -> dict[str, str]:
    modes = {said: verb for said, verb in SAID_TO_EITHER_APP.items()
             if verb in (either.GENAU, either.KINO)}
    return {**modes, **said_to_genau(genau_flick_word())}


@cache
def _meant() -> Mapping[str, ToTheSlideshow]:
    meant: dict[str, ToTheSlideshow] = {}
    for phrase, verb in SAID_TO_A_FUNESTRA.items():
        meant[phrase] = ToTheSlideshow(verb)
        for orientation in ORIENTATIONS:
            meant.update(dict.fromkeys(aimed_at(orientation, phrase), ToTheSlideshow(verb, orientation)))
    meant.update({phrase: ToTheSlideshow(verb) for phrase, verb in _genaus_words().items()})
    return MappingProxyType(meant)


@cache
def _meant_run_together() -> Mapping[str, ToTheSlideshow]:
    return MappingProxyType({run_together(phrase): meant for phrase, meant in _meant().items()})


def match_said_to_the_slideshow(text: str) -> ToTheSlideshow | None:
    return _meant_run_together().get(run_together(text))


def phrases_said_to_the_slideshow() -> frozenset[str]:
    return frozenset(_meant())
