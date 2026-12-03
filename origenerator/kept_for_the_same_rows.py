from __future__ import annotations

from collections.abc import Callable


class KeptForTheSameRows[T]:
    def __init__(self) -> None:
        self._kept: tuple[list[dict], T] | None = None

    def of(self, rows: list[dict], work_out: Callable[[list[dict]], T]) -> T:
        if self._kept is None or self._kept[0] is not rows:
            self._kept = (rows, work_out(rows))
        return self._kept[1]

    def keep(self, rows: list[dict], answer: T) -> None:
        self._kept = (rows, answer)
