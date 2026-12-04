from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from typing import Protocol

from PySide6.QtCore import QObject, QTimer

from origenerator.one_look import one_look


class FormInSteps(Protocol):
    def build_a_step(self) -> bool: ...
    def finish_building(self) -> None: ...
    def deleteLater(self) -> None: ...


class FormsAhead(QObject):
    SHARE_OF_A_TURN_S = 0.008

    def __init__(self, parent: QObject, start_form: Callable[[str, object], FormInSteps],
                 definitions_of: Callable[[str], object], every_key: Callable[[], Iterable[str]],
                 is_shown: Callable[[], bool], *, clock: Callable[[], float] = time.perf_counter):
        super().__init__(parent)
        self._start_form = start_form
        self._definitions_of = definitions_of
        self._every_key = every_key
        self._is_shown = is_shown
        self._clock = clock
        self._made: dict[str, tuple[object, FormInSteps]] = {}
        self._being_built: str | None = None
        self._on_show: str | None = None
        self._next_turn = QTimer(self)
        self._next_turn.setSingleShot(True)
        self._next_turn.setInterval(0)
        self._next_turn.timeout.connect(self.make_some)

    def take(self, key: str) -> FormInSteps | None:
        self._on_show = key
        self._next_turn.start()
        made_from, made = self._made.pop(key, (None, None))
        if made is None:
            return None
        if self._being_built == key:
            self._being_built = None
            made.finish_building()
        if made_from != self._definitions_of(key):
            made.deleteLater()
            return None
        return made

    def came_into_sight(self) -> None:
        self._next_turn.start()

    def make_some(self) -> None:
        if not self._is_shown():
            return
        with one_look():
            until = self._clock() + self.SHARE_OF_A_TURN_S
            while self._clock() < until:
                if self._being_built is None and not self._start_the_next():
                    return
                if not self._made[self._being_built][1].build_a_step():
                    self._being_built = None
        self._next_turn.start()

    def _start_the_next(self) -> bool:
        owed = [key for key in self._every_key() if key not in self._made and key != self._on_show]
        if not owed:
            return False
        self._being_built = owed[0]
        definitions = self._definitions_of(owed[0])
        self._made[owed[0]] = (definitions, self._start_form(owed[0], definitions))
        return True
