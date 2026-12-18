from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal


class _UnderWay(QObject):
    started = Signal(object, object)
    ended = Signal()


under_way = _UnderWay()


@dataclass(frozen=True)
class Carried:
    mime: object
    source: object
    action: object
    ended: Callable[[], None]


_carriers: list[Callable[[Carried], None]] = []


@contextmanager
def carried_by(take_up: Callable[[Carried], None]) -> Iterator[None]:
    _carriers.append(take_up)
    try:
        yield
    finally:
        _carriers.remove(take_up)


def carry(drag, mime, source, action, *, afterwards: Callable[[], None] | None = None) -> None:
    under_way.started.emit(mime, source)

    def ended() -> None:
        under_way.ended.emit()
        if afterwards is not None:
            afterwards()

    if _carriers:
        _carriers[-1](Carried(mime, source, action, ended))
        return
    try:
        drag.exec(action)
    finally:
        ended()
