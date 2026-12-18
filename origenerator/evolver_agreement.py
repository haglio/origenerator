from __future__ import annotations

import json
from pathlib import Path

from origenerator.config import project_dir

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

