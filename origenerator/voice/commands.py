from __future__ import annotations

from typing import NamedTuple

from funestra.said_to_a_funestra import EVERY_SATELLITE

from origenerator.gallery.collection import spoken_collections
from origenerator.gallery.geometries import GEOMETRIES
from origenerator.gallery.voice_commands import command_phrases, match_command
from origenerator.voice.app_commands import match_app_command, phrases_answered_when_hosted
from origenerator.voice.app_commands import spoken_phrases as app_command_phrases
from origenerator.voice.dictation import LEAD_WORDS
from origenerator.voice.said_to_a_funestra import (
    ToTheSlideshow,
    match_aimed_at_the_slideshow,
    match_said_to_the_slideshow,
    phrases_said_to_the_slideshow,
)
from origenerator.voice.slideshow_commands import (
    SlideshowCommand,
    match_slideshow_command,
    slideshow_command_phrases,
)
from origenerator.voice.text import words


def _heard_by_a_surface() -> tuple:
    return tuple(spoken for spoken in spoken_collections() if spoken.voice.heard_by_a_surface)


def _collection_words() -> dict[str, str]:
    return {spoken.label.lower(): spoken.key for spoken in _heard_by_a_surface()}

_MAX_COLLECTION_WORDS = 3


class SurfaceCommand(NamedTuple):
    command: object
    geometry: str | None = None


class CollectionCommand(NamedTuple):
    collection_key: str
    geometry: str | None = None


class SlideshowControl(NamedTuple):
    command: SlideshowCommand
    geometry: str | None = None


def match_voice_command(
        text: str) -> CollectionCommand | SlideshowControl | SurfaceCommand | ToTheSlideshow | None:
    geometry, spoken = split_geometry(text)
    rest = spoken.split()
    if not rest and geometry is None:
        return None

    collection = _collection_named(rest)
    if collection is not None:
        return CollectionCommand(collection, geometry)

    control = match_slideshow_command(spoken)
    if control is not None:
        return SlideshowControl(control, geometry)

    answered_by_the_app = app_command_with_geometry(text) is not None
    aimed = None if answered_by_the_app else match_aimed_at_the_slideshow(text)
    if aimed is not None:
        return aimed

    surface = match_command(spoken)
    if surface is not None:
        return SurfaceCommand(surface, geometry)
    return None if answered_by_the_app else match_said_to_the_slideshow(text)


def split_geometry(text: str) -> tuple[str | None, str]:
    heard = words(text, keep_apostrophes=True)
    if heard and heard[0] in GEOMETRIES:
        return heard[0], " ".join(heard[1:])
    if heard and heard[0] == EVERY_SATELLITE:
        return None, " ".join(heard[1:])
    return None, " ".join(heard)


def app_command_with_geometry(text: str):
    words = (text or "").split()
    geometry = words[0].lower().strip(".,!?") if words else ""
    if geometry in GEOMETRIES:
        rest = " ".join(words[1:])
    elif geometry == EVERY_SATELLITE:
        geometry, rest = None, " ".join(words[1:])
    else:
        geometry, rest = None, (text or "")
    matched = match_app_command(rest)
    if matched is None:
        return None
    return SurfaceCommand(matched, geometry) if geometry else matched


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
