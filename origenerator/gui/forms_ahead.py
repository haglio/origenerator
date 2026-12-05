from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Iterator
from typing import Protocol

from PySide6.QtCore import QObject

from origenerator.gui.turn_shares import TurnShares


class FormInSteps(Protocol):
    def build_a_step(self) -> bool: ...
    def finish_building(self) -> None: ...
    def deleteLater(self) -> None: ...


class FormsAhead(QObject):
    def __init__(self, parent: QObject, start_form: Callable[[str, object], FormInSteps],
                 definitions_of: Callable[[str], object], every_key: Callable[[], Iterable[str]],
                 is_shown: Callable[[], bool], *, clock: Callable[[], float] = time.perf_counter):
        super().__init__(parent)
        self._start_form = start_form
        self._definitions_of = definitions_of
        self._every_key = every_key
        self._made: dict[str, tuple[object, FormInSteps]] = {}
        self._being_built: str | None = None
        self._on_show: str | None = None
        self.shares = TurnShares(self, self._build_a_step, may_go_on=is_shown, clock=clock)

    def take(self, key: str) -> FormInSteps | None:
        self._on_show = key
        self.shares.start()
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

    def building(self, key: str) -> Iterator[None]:
        if key not in self._made:
            definitions = self._definitions_of(key)
            self._made[key] = (definitions, self._start_form(key, definitions))
        made = self._made[key][1]
        while made.build_a_step():
            yield
        if self._being_built == key:
            self._being_built = None

    def came_into_sight(self) -> None:
        self.shares.start()
    def _build_a_step(self) -> bool:
        if self._being_built is None and not self._start_the_next():
            return False
        if not self._made[self._being_built][1].build_a_step():
            self._being_built = None
        return True

    def _start_the_next(self) -> bool:
        owed = [key for key in self._every_key() if key not in self._made and key != self._on_show]
        if not owed:
            return False
        definitions = self._definitions_of(owed[0])
        self._made[owed[0]] = (definitions, self._start_form(owed[0], definitions))
        self._being_built = owed[0]
        return True
