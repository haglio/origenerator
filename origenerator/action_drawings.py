from __future__ import annotations

import re
from pathlib import Path

from origenerator.config import LIBRARY_STATE_DIR, STATE_DIR

DRAWINGS_DIR = LIBRARY_STATE_DIR / "action_drawings"
OWN_DRAWINGS_DIR = STATE_DIR / "action_drawings"


def _slug(state: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", state.lower()).strip("-")


def drawing_path(state: str) -> Path:
    return DRAWINGS_DIR / f"{_slug(state)}.png"


def drawing_for(state: str) -> Path | None:
    own = OWN_DRAWINGS_DIR / f"{_slug(state)}.png"
    if own.is_file():
        return own
    drawn = drawing_path(state)
    return drawn if drawn.is_file() else None
