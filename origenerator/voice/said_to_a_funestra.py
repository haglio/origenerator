from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import NamedTuple

from funestra.said_to_a_funestra import SAID_TO_A_FUNESTRA, aimed_at

from origenerator.gallery.shapes import SHAPES
from origenerator.voice.text import words


class ToTheSlideshow(NamedTuple):
    verb: str
    shape: str | None = None


def _run_together(text: str) -> str:
    return "".join(words(text))


def _meanings() -> Mapping[str, ToTheSlideshow]:
    meant: dict[str, ToTheSlideshow] = {}
    for phrase, verb in SAID_TO_A_FUNESTRA.items():
        meant[phrase] = ToTheSlideshow(verb)
        for shape in SHAPES:
            meant.update(dict.fromkeys(aimed_at(shape, phrase), ToTheSlideshow(verb, shape)))
    return MappingProxyType(meant)


_MEANT = _meanings()
_MEANT_RUN_TOGETHER = MappingProxyType({_run_together(phrase): meant
                                        for phrase, meant in _MEANT.items()})


def match_said_to_the_slideshow(text: str) -> ToTheSlideshow | None:
    return _MEANT_RUN_TOGETHER.get(_run_together(text))


def phrases_said_to_the_slideshow() -> frozenset[str]:
    return frozenset(_MEANT)
