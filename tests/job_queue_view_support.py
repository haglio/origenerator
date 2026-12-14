from __future__ import annotations


def status_text(running) -> str:
    return running._said or (running._progress.caption() if running._item is not None else "")
