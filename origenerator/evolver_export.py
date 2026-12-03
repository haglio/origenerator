from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from app_support import library_layout
from app_support.mirrored_tree import PCLOUDS_MARK_ON_A_CONFLICTED_COPY

from origenerator import config


@dataclass(frozen=True)
class EvolverInbox:
    inbox_dir: Path

    def hand_over(self, video: Path, source: str, *, funscript: Path | None = None) -> Path:
        if not source:
            raise ValueError("that lane has no folder to send to")
        return export_video(video, Path(self.inbox_dir) / source, funscript=funscript)

    def holds(self, video: Path, source: str) -> bool:
        folder = Path(self.inbox_dir) / source
        return folder.is_dir() and any(_a_copy_of(Path(video), waiting.name)
                                       for waiting in folder.iterdir())


class InboxOfAReorganizedLibrary:
    def hand_over(self, video: Path, source: str, *, funscript: Path | None = None) -> Path:
        waiting = self._where_its_copy_waits(video)
        if waiting is None:
            raise ValueError(f"{Path(video).name} is not filed in the library")
        if not waiting.is_file():
            _copy_whole(((Path(video), waiting),))
        return waiting

    def holds(self, video: Path, source: str) -> bool:
        waiting = self._where_its_copy_waits(video)
        return waiting is not None and waiting.is_file()

    @staticmethod
    def _where_its_copy_waits(video: Path) -> Path | None:
        return library_layout.filed_again(Path(video), stage=library_layout.INBOX,
                                          geometry=library_layout.UNSPECIFIED_GEOMETRY)


def default_inbox() -> EvolverInbox | InboxOfAReorganizedLibrary:
    if config.OUTPUT_PLACES.reorganized_library is not None:
        return InboxOfAReorganizedLibrary()
    return EvolverInbox(config.EVOLVER_INBOX_DIR)


def export_video(src: Path, dest_dir: Path, *, funscript: Path | None = None) -> Path:
    final = _unique_path(Path(dest_dir) / Path(src).name)
    copies = [(Path(src), final)]
    if funscript is not None:
        copies.append((Path(funscript), final.with_suffix(FUNSCRIPT_SUFFIX)))
    _copy_whole(copies)
    return final


def _copy_whole(copies) -> None:
    for _, destination in copies:
        destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        for source, destination in copies:
            shutil.copy2(source, partial_name(destination))
    except BaseException:
        for _, destination in copies:
            partial_name(destination).unlink(missing_ok=True)
        raise
    for _, destination in copies:
        os.replace(partial_name(destination), destination)


PARTIAL_MARKER = ".partial."


def could_be_a_finished_video(name: str) -> bool:
    return PARTIAL_MARKER not in name and PCLOUDS_MARK_ON_A_CONFLICTED_COPY not in name.lower()


def partial_name(final: Path) -> Path:
    return final.with_name(f"{final.stem}{PARTIAL_MARKER}{final.suffix.lstrip('.')}")


FUNSCRIPT_SUFFIX = ".funscript"


def _unique_path(path: Path) -> Path:
    def taken(candidate: Path) -> bool:
        return candidate.exists() or candidate.with_suffix(FUNSCRIPT_SUFFIX).exists()

    n = 2
    candidate = path
    while taken(candidate):
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def _a_copy_of(video: Path, name: str) -> bool:
    return name == video.name or re.fullmatch(
        rf"{re.escape(video.stem)} \(\d+\){re.escape(video.suffix)}", name) is not None
