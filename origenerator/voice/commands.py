from __future__ import annotations

from typing import NamedTuple

from origenerator.gallery.collection import spoken_collections
from origenerator.gallery.orientations import LANDSCAPE, PORTRAIT
from origenerator.gallery.voice_commands import command_phrases, match_command
from origenerator.voice.app_commands import match_app_command, phrases_answered_when_hosted
from origenerator.voice.app_commands import spoken_phrases as app_command_phrases
from origenerator.voice.dictation import LEAD_WORDS
from origenerator.voice.said_to_a_funestra import (
    ToTheSlideshow,
    match_said_to_the_slideshow,
    phrases_said_to_the_slideshow,
)
from origenerator.voice.slideshow_commands import (
    SlideshowCommand,
    match_slideshow_command,
    slideshow_command_phrases,
)
from origenerator.voice.text import words

ORIENTATIONS = (PORTRAIT, LANDSCAPE)

def _heard_by_a_surface() -> tuple:
    return tuple(spoken for spoken in spoken_collections() if spoken.voice.heard_by_a_surface)


def _collection_words() -> dict[str, str]:
    return {spoken.label.lower(): spoken.key for spoken in _heard_by_a_surface()}

_MAX_COLLECTION_WORDS = 3


class SurfaceCommand(NamedTuple):
    command: object
    orientation: str | None = None


class CollectionCommand(NamedTuple):
    collection_key: str
    orientation: str | None = None


class SlideshowControl(NamedTuple):
    command: SlideshowCommand
    orientation: str | None = None


def match_voice_command(
        text: str) -> CollectionCommand | SlideshowControl | SurfaceCommand | ToTheSlideshow | None:
    orientation, spoken = split_orientation(text)
    rest = spoken.split()
    if not rest and orientation is None:
        return None

    collection = _collection_named(rest)
    if collection is not None:
        return CollectionCommand(collection, orientation)

    control = match_slideshow_command(spoken)
    if control is not None:
        return SlideshowControl(control, orientation)

    surface = match_command(spoken)
    if surface is not None:
        return SurfaceCommand(surface, orientation)
    return None if app_command_with_orientation(text) is not None else match_said_to_the_slideshow(text)


def split_orientation(text: str) -> tuple[str | None, str]:
    heard = words(text, keep_apostrophes=True)
    if heard and heard[0] in ORIENTATIONS:
        return heard[0], " ".join(heard[1:])
    return None, " ".join(heard)


def app_command_with_orientation(text: str):
    words = (text or "").split()
    orientation = words[0].lower().strip(".,!?") if words else ""
    if orientation in ORIENTATIONS:
        rest = " ".join(words[1:])
    else:
        orientation, rest = None, (text or "")
    matched = match_app_command(rest)
    if matched is None:
        return None
    return SurfaceCommand(matched, orientation) if orientation else matched


def _collection_named(words: list[str]) -> str | None:
    if not words or len(words) > _MAX_COLLECTION_WORDS:
        return None
    return _collection_words().get(" ".join(words))


def spoken_phrases() -> frozenset[str]:
    return app_command_phrases() | _what_is_said_to_a_surface()


def hosted_phrases() -> frozenset[str]:
    return (phrases_answered_when_hosted() | command_phrases()
            | frozenset(spoken.label.lower() for spoken in _heard_by_a_surface()
                        if spoken.voice.answered_when_hosted) | {LEAD_WORDS[0]})


def _what_is_said_to_a_surface() -> frozenset[str]:
    return (command_phrases() | slideshow_command_phrases() | frozenset(_collection_words())
            | phrases_said_to_the_slideshow())
