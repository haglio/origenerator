from __future__ import annotations

import shutil
from collections.abc import Iterable
from pathlib import Path

from origenerator.action_drawings import DRAWINGS_DIR, OWN_DRAWINGS_DIR
from origenerator.config import LIBRARY_STATE_DIR, STATE_DIR
from origenerator.places_backfill import RECORD

_OLD_DRAWINGS = "picture_states"

OLD_AND_NEW = ((LIBRARY_STATE_DIR / _OLD_DRAWINGS, DRAWINGS_DIR),
               (STATE_DIR / _OLD_DRAWINGS, OWN_DRAWINGS_DIR),
               (LIBRARY_STATE_DIR / "pictures_being_looked_over.json", RECORD))


def move_to_their_new_names(old_and_new: Iterable[tuple[Path, Path]] = OLD_AND_NEW) -> None:
    for old, new in old_and_new:
        if old.is_dir():
            _move_folder(old, new)
        elif old.is_file():
            _move_file(old, new)


def _move_folder(old: Path, new: Path) -> None:
    if not new.exists():
        old.rename(new)
        return
    for child in old.iterdir():
        if not (new / child.name).exists():
            shutil.move(child, new / child.name)
    shutil.rmtree(old)


def _move_file(old: Path, new: Path) -> None:
    if new.exists():
        old.unlink()
    else:
        old.rename(new)
