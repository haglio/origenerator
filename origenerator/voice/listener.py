from __future__ import annotations

import logging
from typing import NamedTuple

from funestra.missed_words import TOO_QUIET, Miss
from PySide6.QtCore import QObject, Signal

from origenerator.voice.dictation import SpokenRequest
from origenerator.voice.hearing import Hearing

logger = logging.getLogger(__name__)


class Phrases(NamedTuple):
    heard: object = ()
    never_repaired: object = ()
    said_in: object = None


class CommandAndRequestListener(QObject):
    error = Signal(str)
    heard = Signal(str)
    missed = Signal(str)
    not_caught = Signal()
    unsure = Signal(object)
    request = Signal(object)

    def __init__(self, *, hearing=None, command_matcher=None, bare_matcher=None,
                 dictation=None, phrases: Phrases | None = None):
        super().__init__()
        phrases = phrases or Phrases()
        self._hearing = hearing if hearing is not None else Hearing(
            phrases.heard, never_repaired=phrases.never_repaired, said_in=phrases.said_in)
        self._matcher = command_matcher
        self._bare_matcher = bare_matcher
        self._execute_command = None
        self._dictation = dictation
        self._doubt: tuple[Miss, float] | None = None
        self._not_sure_of: tuple[str, float] | None = None
        self._hearing.said.connect(self._on_said)
        self._hearing.missed_it.connect(self._on_missed_it)
        self._hearing.failed.connect(self._on_failed)

    def start_commands(self, execute) -> None:
        self._execute_command = execute
        self._hearing.start()

    def stop_commands(self) -> None:
        self._execute_command = None
        self._hearing.stop()
        self.drop_the_request()

    def close(self) -> None:
        self.stop_commands()
        self._hearing.close()

    def bare_command(self, text: str):
        return self._bare_matcher(text) if self._bare_matcher is not None else None

    def push_dictation(self, text: str, spoken_at: float | None = None):
        return (self._dictation.push(text, spoken_at=spoken_at)
                if self._dictation is not None else None)

    @property
    def taking_a_request(self) -> bool:
        return self._dictation is not None and self._dictation.listening

    def drop_the_request(self) -> None:
        if self._dictation is not None:
            self._dictation.reset()

    def _on_failed(self, reason: str) -> None:
        message = f"mic unavailable — {reason}"
        logger.warning("Voice: %s", message)
        self.error.emit(message)

    def _on_missed_it(self, miss: Miss, spoken_at: float) -> None:
        self._doubt = (miss, spoken_at)

    def accept(self) -> bool:
        not_sure_of, self._not_sure_of = self._not_sure_of, None
        if not_sure_of is None:
            return False
        self._answer(*not_sure_of)
        return True

    def _doubt_about(self, spoken_at: float) -> Miss | None:
        doubt, self._doubt = self._doubt, None
        if doubt is None or doubt[1] != spoken_at or self.taking_a_request:
            return None
        return doubt[0]

    def _on_said(self, text: str, spoken_at: float) -> None:
        if self._execute_command is None:
            return
        doubt = self._doubt_about(spoken_at)
        if doubt is not None and doubt.line is TOO_QUIET:
            self._say_it_is_unsure(doubt, spoken_at)
            return
        self._answer(text, spoken_at, doubt)

    def _say_it_is_unsure(self, doubt: Miss, spoken_at: float) -> None:
        logger.info("Voice: %s", doubt.logged)
        if doubt.doubted:
            self._not_sure_of = (doubt.doubted, spoken_at)
        self.unsure.emit(doubt)

    def _answer(self, text: str, spoken_at: float, doubt: Miss | None = None) -> None:
        self.heard.emit(text)
        meaning = self._meaning(text, spoken_at) if any(char.isalpha() for char in text) else None
        length = len(text.split())
        if meaning is None and doubt is not None:
            self._say_it_is_unsure(doubt, spoken_at)
        elif not any(char.isalpha() for char in text):
            logger.info("Voice: a sound with no words in it")
            self.not_caught.emit()
        elif isinstance(meaning, SpokenRequest):
            logger.info("Voice: request %s", meaning.state.value)
            self.request.emit(meaning)
        elif meaning is not None:
            logger.info("Voice: a %d-word utterance matched %r", length, meaning)
            self._execute_command(meaning, spoken_at)
        else:
            logger.info("Voice: a %d-word utterance matched no command", length)
            self.missed.emit(text)

    def _meaning(self, text: str, spoken_at: float):
        spoken = self.push_dictation(text, spoken_at)
        if spoken is not None:
            return spoken
        bare = self.bare_command(text)
        if bare is not None:
            return bare
        return self._matcher(text) if self._matcher is not None else None
