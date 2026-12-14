from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from types import MappingProxyType
from typing import NamedTuple

from funestra import said_to_either_app as either
from funestra.said_to_a_funestra import (
    SAID_TO_A_FUNESTRA,
    SAID_TO_EVERY_FUNESTRA,
    SAID_TO_EVERY_SATELLITE,
    aimed_at,
)
from funestra.said_to_either_app import SAID_TO_EITHER_APP, said_to_genau
from voice_core.spelling import run_together

from origenerator.content import genau_flick_word
from origenerator.gallery.geometries import GEOMETRIES


class ToTheSlideshow(NamedTuple):
    verb: str
    geometry: str | None = None


def _genaus_words() -> dict[str, str]:
    modes = {said: verb for said, verb in SAID_TO_EITHER_APP.items()
             if verb in (either.GENAU, either.KINO)}
    return {**modes, **said_to_genau(genau_flick_word())}


@cache
def _aimed() -> Mapping[str, ToTheSlideshow]:
    aimed: dict[str, ToTheSlideshow] = {}
    for phrase, verb in SAID_TO_A_FUNESTRA.items():
        for geometry in GEOMETRIES:
            aimed.update(dict.fromkeys(aimed_at(geometry, phrase), ToTheSlideshow(verb, geometry)))
    aimed.update({phrase: ToTheSlideshow(verb) for every in (SAID_TO_EVERY_SATELLITE, SAID_TO_EVERY_FUNESTRA)
                  for phrase, verb in every.items()})
    return MappingProxyType(aimed)


@cache
def _meant() -> Mapping[str, ToTheSlideshow]:
    meant = {phrase: ToTheSlideshow(verb) for phrase, verb in SAID_TO_A_FUNESTRA.items()}
    meant.update(_aimed())
    meant.update({phrase: ToTheSlideshow(verb) for phrase, verb in _genaus_words().items()})
    return MappingProxyType(meant)


def _run_together(meant: Mapping[str, ToTheSlideshow]) -> Mapping[str, ToTheSlideshow]:
    return MappingProxyType({run_together(phrase): meaning for phrase, meaning in meant.items()})


@cache
def _meant_run_together() -> Mapping[str, ToTheSlideshow]:
    return _run_together(_meant())


@cache
def _aimed_run_together() -> Mapping[str, ToTheSlideshow]:
    return _run_together(_aimed())


def match_said_to_the_slideshow(text: str) -> ToTheSlideshow | None:
    return _meant_run_together().get(run_together(text))


def match_aimed_at_the_slideshow(text: str) -> ToTheSlideshow | None:
    return _aimed_run_together().get(run_together(text))


def phrases_said_to_the_slideshow() -> frozenset[str]:
    return frozenset(_meant())
