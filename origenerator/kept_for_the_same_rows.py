from __future__ import annotations

from collections.abc import Callable


class KeptForTheSameRows[R, T]:
    def __init__(self, *, lists_kept: int = 1) -> None:
        self._kept: list[tuple[R, T]] = []
        self._lists_kept = lists_kept

    def of(self, rows: R, work_out: Callable[[R], T]) -> T:
        for kept_rows, answer in self._kept:
            if kept_rows is rows:
                self.keep(rows, answer)
                return answer
        answer = work_out(rows)
        self.keep(rows, answer)
        return answer

    def keep(self, rows: R, answer: T) -> None:
        self._kept = [(rows, answer), *(pair for pair in self._kept if pair[0] is not rows)]
        del self._kept[self._lists_kept:]
