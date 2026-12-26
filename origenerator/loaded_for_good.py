from __future__ import annotations

import gc
from collections.abc import Callable, Iterator
from contextlib import contextmanager


@contextmanager
def left_alone_while_it_runs() -> Iterator[Callable[[], None]]:
    try:
        yield _leave_alone_what_is_loaded
    finally:
        gc.unfreeze()


def _leave_alone_what_is_loaded() -> None:
    gc.freeze()
    gc.collect()
