from __future__ import annotations

import os
import shutil
from pathlib import Path

from app_support import library_layout
from app_support.video_names import PARTIAL_MARK as PARTIAL_MARKER


class EvolverInbox:
    def hand_over(self, video: Path) -> Path:
        waiting = library_layout.sent_copy_of(Path(video))
        if waiting is None:
            raise ValueError(f"{Path(video).name} is not filed in the library")
        if not waiting.is_file():
            _copy_whole(Path(video), waiting)
        return waiting


def _copy_whole(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy2(source, partial_name(destination))
    except BaseException:
        partial_name(destination).unlink(missing_ok=True)
        raise
    os.replace(partial_name(destination), destination)


def partial_name(final: Path) -> Path:
    return final.with_name(f"{final.stem}{PARTIAL_MARKER}{final.suffix.lstrip('.')}")
