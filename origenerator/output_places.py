from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from app_support import library_layout

from origenerator.one_look import entries_in

WORKING_FOLDER = "origenerator"
ADD_ON_SCRATCH = frozenset({"VRGDG_TEMP"})


class OutputFolders(NamedTuple):
    places: OutputPlaces
    thumb_dir: Path


@dataclass(frozen=True)
class OutputPlaces:
    comfyui: Path
    library: Path
    trash: Path | None = None
    numbers_given: Path | None = None

    @property
    def items(self) -> Path:
        return self.library / library_layout.ITEMS

    @property
    def videos_to_browse(self) -> Path:
        return self.items / library_layout.ORIGINALS / library_layout.VIDEOS

    def folder(self, subfolder: str) -> Path:
        parts = PurePosixPath(subfolder.replace("\\", "/")).parts
        home = self.library if parts[:1] == (library_layout.ITEMS,) else self.comfyui
        return home.joinpath(*parts)

    def file(self, named: str) -> Path:
        *folders, name = PurePosixPath(named.replace("\\", "/")).parts
        return self.folder("/".join(folders)) / name

    def subfolder_of(self, folder: Path) -> str | None:
        return _subfolder_of(self, Path(folder))

    def files(self) -> Iterator[tuple[Path, str]]:
        for folder, names in self._folders_of_what_was_made_here():
            subfolder = self.subfolder_of(folder)
            yield from ((folder / name, subfolder) for name in names)
        yield from ((path, "") for path in files_in(self.comfyui))

    def subfolders_by_filename(self) -> dict[str, set[str]]:
        index: dict[str, set[str]] = defaultdict(set)
        for path, subfolder in self.files():
            index[path.name].add(subfolder)
        return index

    def _folders_of_what_was_made_here(self) -> Iterator[tuple[Path, list[str]]]:
        for home in folders_in(self.comfyui):
            if home != self.working and home.name not in ADD_ON_SCRATCH:
                yield from files_under(home)
        for home in (self.items / library_layout.ORIGINALS,
                     self.items / library_layout.ENHANCED / library_layout.IMAGES):
            for folder, names in files_under(home):
                filed = names and library_layout.place_filed_at(folder / names[0])
                if filed and filed.made_by_a_model and filed.category == library_layout.ORIGENERATOR:
                    yield folder, names

    @property
    def working(self) -> Path:
        return self.comfyui / WORKING_FOLDER

    def run(self, prompt_id: str) -> Path:
        return self.working / prompt_id


@lru_cache(maxsize=1024)
def _subfolder_of(places: OutputPlaces, folder: Path) -> str | None:
    filed = _parts_within(folder, places.items)
    if filed is not None:
        return "/".join((library_layout.ITEMS, *filed))
    inside = _parts_within(folder, places.comfyui)
    return None if inside is None else "/".join(inside)


def _parts_within(folder: Path, home: Path) -> tuple[str, ...] | None:
    try:
        return Path(folder).relative_to(home).parts
    except ValueError:
        return None


def folders_in(folder: Path) -> list[Path]:
    return sorted(Path(entry.path) for entry in entries_in(folder).values()
                  if entry.is_dir() and not entry.is_junction())


def files_in(folder: Path) -> list[Path]:
    try:
        return sorted(child for child in folder.iterdir() if child.is_file())
    except OSError:
        return []


def files_under(top: Path) -> Iterator[tuple[Path, list[str]]]:
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames[:] = sorted(name for name in dirnames
                             if not os.path.isjunction(os.path.join(dirpath, name)))
        yield Path(dirpath), sorted(filenames)
