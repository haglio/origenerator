from __future__ import annotations

import json
from pathlib import Path

from origenerator.config import project_dir
from origenerator.evolver_export import PARTIAL_MARKER

CONTRACT = "evolver_contract.json"


def evolver_checkout() -> Path:
    return project_dir("evolver")


def _published(checkout: Path) -> dict | None:
    document = checkout / CONTRACT
    if not document.is_file():
        return None
    return json.loads(document.read_text(encoding="utf-8"))


def published_command(checkout: Path, name: str) -> tuple[str, ...] | None:
    try:
        command = tuple(str(part) for part in (_published(checkout) or {})[name])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return command or None


def disagreements(checkout: Path) -> tuple[str, ...]:
    try:
        published = _published(checkout)
    except (OSError, ValueError) as unreadable:
        return (f"{checkout / CONTRACT} could not be read: {unreadable}",)
    if published is None:
        return ()
    marker = published.get("partial_marker")
    if marker in (None, PARTIAL_MARKER):
        return ()
    return (f"the mark a half-written copy wears: this app has {PARTIAL_MARKER}, Evolver has {marker}",)
