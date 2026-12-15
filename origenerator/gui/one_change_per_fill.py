from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager


def _at_once(notify: Callable[[], object]) -> None:
    notify()


class OneChangePerFill:
    def __init__(self, notify: Callable[[], object]) -> None:
        self._notify = notify
        self._filling = 0
        self._held = False

    def changed(self, *_said) -> None:
        if self._filling:
            self._held = True
            return
        self._notify()

    @contextmanager
    def filling(self, *, then: Callable[[Callable[[], object]], object] = _at_once
                ) -> Iterator[None]:
        self._filling += 1
        try:
            yield
        finally:
            self._filling -= 1
        if not self._filling and self._held:
            self._held = False
            then(self._notify)
