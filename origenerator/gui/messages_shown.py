from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class MessagesShown:
    count: int = 0


_COUNTING: ContextVar[MessagesShown | None] = ContextVar("messages_shown", default=None)


@contextmanager
def counting_messages_shown() -> Iterator[MessagesShown]:
    shown = MessagesShown()
    token = _COUNTING.set(shown)
    try:
        yield shown
    finally:
        _COUNTING.reset(token)


def a_message_was_shown() -> None:
    shown = _COUNTING.get()
    if shown is not None:
        shown.count += 1
