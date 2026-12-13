from __future__ import annotations

import shutil
import sqlite3
import time
from pathlib import Path

SECONDS_BETWEEN_COPIES = 60 * 60


def copy_the_records(db_path: Path, overlay_path: Path, into: Path) -> list[Path]:
    into.mkdir(parents=True, exist_ok=True)
    copied = []
    db_copy = into / db_path.name
    if _stale(db_copy, db_path, db_path.with_name(f"{db_path.name}-wal")):
        copy_a_database_in_use(db_path, db_copy)
        copied.append(db_copy)
    overlay_copy = into / overlay_path.name
    if overlay_path.exists() and _stale(overlay_copy, overlay_path):
        shutil.copy2(overlay_path, overlay_copy)
        copied.append(overlay_copy)
    return copied


def _stale(copy: Path, *sources: Path) -> bool:
    if not copy.exists():
        return True
    copied_at = copy.stat().st_mtime
    return (copied_at < time.time() - SECONDS_BETWEEN_COPIES
            and copied_at < max(source.stat().st_mtime for source in sources if source.exists()))


def copy_a_database_in_use(db_path: Path, to: Path) -> None:
    source = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        destination = sqlite3.connect(to)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()
