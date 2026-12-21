from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path


def unnamed_and_settled(entries: Iterable[Path], is_named: Callable[[Path], bool], *,
                        settled_before: float) -> list[Path]:
    return [entry for entry in entries
            if not is_named(entry) and entry.stat().st_mtime < settled_before]
