from __future__ import annotations

from collections.abc import Callable


class KeptForTheSameRows[R, T]:
    def __init__(self) -> None:
        self._kept: tuple[R, T] | None = None

    def of(self, rows: R, work_out: Callable[[R], T]) -> T:
        if self._kept is None or self._kept[0] is not rows:
            self._kept = (rows, work_out(rows))
        return self._kept[1]

    def keep(self, rows: R, answer: T) -> None:
        self._kept = (rows, answer)
