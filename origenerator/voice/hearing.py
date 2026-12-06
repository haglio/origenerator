from __future__ import annotations

from collections.abc import Callable, Collection

from funestra.missed_words import NO_COMMAND, miss_in
from PySide6.QtCore import QObject, Signal
from voice_core.commands import CommandRules
from voice_core.listener import (
    CommandListener,
    Engines,
    ListenerEvents,
    ListenerSettings,
    engines_for,
    reason_for,
)
from voice_core.listening import Heard
from voice_core.listening_thread import ListeningThread

from origenerator import config
from origenerator.voice.dictation import request_bias

LOUD_ENOUGH_TO_ANSWER = 1000


class Hearing(QObject):
    said = Signal(str, float)
    missed_it = Signal(object, float)
    failed = Signal(str)

    def __init__(self, phrases: Collection[str], *, never_repaired: Collection[str] = (),
                 said_in: Callable[[str], str | None] | None = None,
                 engines: Engines | None = None, listens_alone: bool = False,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._rules = CommandRules(phrases=frozenset(phrases),
                                   never_repaired=frozenset(never_repaired).__contains__,
                                   said_in=said_in)
        self._engines = engines
        self._listens_alone = listens_alone
        self._thread = ListeningThread(
            self._listener, failed=lambda exc: self.failed.emit(reason_for(exc)))

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._thread.stop()

    def close(self) -> None:
        self._thread.close()

    def _listener(self) -> CommandListener:
        events = ListenerEvents(heard=self._on_heard, speech=self._on_speech)
        return CommandListener(
            self._rules,
            ListenerSettings(model_name=config.VOICE_MODEL_NAME,
                             device_name=config.VOICE_DEVICE_NAME, speech_hint=request_bias(),
                             listens_alone=self._listens_alone),
            events,
            self._engines or engines_for(self._rules, events))

    def _on_heard(self, heard: Heard) -> None:
        if heard.recognition.phrase:
            self.said.emit(heard.recognition.phrase, heard.spoken_at)
            return
        miss = miss_in(heard.recognition)
        if miss is not None and miss.line is not NO_COMMAND:
            self.missed_it.emit(miss, heard.spoken_at)

    def _on_speech(self, words: str, heard: Heard) -> None:
        if heard.peak >= LOUD_ENOUGH_TO_ANSWER or any(character.isalpha() for character in words):
            self.said.emit(words, heard.spoken_at)
