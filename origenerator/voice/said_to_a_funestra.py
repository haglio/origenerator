from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import NamedTuple

from funestra.said_to_a_funestra import SAID_TO_A_FUNESTRA, aimed_at
from voice_core.spelling import run_together

from origenerator.gallery.orientations import ORIENTATIONS


class ToTheSlideshow(NamedTuple):
    verb: str
    orientation: str | None = None


def _meanings() -> Mapping[str, ToTheSlideshow]:
    meant: dict[str, ToTheSlideshow] = {}
    for phrase, verb in SAID_TO_A_FUNESTRA.items():
        meant[phrase] = ToTheSlideshow(verb)
        for orientation in ORIENTATIONS:
            meant.update(dict.fromkeys(aimed_at(orientation, phrase), ToTheSlideshow(verb, orientation)))
    return MappingProxyType(meant)


_MEANT = _meanings()
_MEANT_RUN_TOGETHER = MappingProxyType({run_together(phrase): meant
                                        for phrase, meant in _MEANT.items()})


def match_said_to_the_slideshow(text: str) -> ToTheSlideshow | None:
    return _MEANT_RUN_TOGETHER.get(run_together(text))


def phrases_said_to_the_slideshow() -> frozenset[str]:
    return frozenset(_MEANT)
