from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from app_support import library_layout, mirrored_tree

from origenerator.one_look import entries_in

IMAGES = "image"
SCRIPTS = "funscript"
AUDIO = "audio"
WORKING_FOLDER = "origenerator"
ITEMS_OF_THE_REORGANIZED_LIBRARY = mirrored_tree.REORGANIZED_LIBRARY_DIR_NAME


class OutputFolders(NamedTuple):
    places: OutputPlaces
    thumb_dir: Path


@dataclass(frozen=True)
class OutputPlaces:
    comfyui: Path
    images: Path
    videos: Path
    scripts: Path
    audio: Path
    trash: Path | None = None
    down_the_lanes: tuple[Path, ...] = ()
    library: Path | None = None
    numbers_given: Path | None = None
    reorganized_library: Path | None = None

    @classmethod
    def in_one_folder(cls, folder: Path, *, trash: Path | None = None,
                      down_the_lanes: tuple[Path, ...] = (),
                      library: Path | None = None) -> OutputPlaces:
        folder = Path(folder)
        return cls(comfyui=folder, images=folder / IMAGES, videos=folder,
                   scripts=folder / SCRIPTS, audio=folder / AUDIO, trash=trash,
                   down_the_lanes=down_the_lanes, library=library)

    @classmethod
    def from_settings(cls, settings: dict, *, comfyui_dir: Path,
                      trash: Path | None = None,
                      down_the_lanes: tuple[Path, ...] = (),
                      library: Path | None = None,
                      reorganized_library: Path | None = None) -> OutputPlaces:
        comfyui = Path(settings.get("comfyui_output_dir") or Path(comfyui_dir) / "output")
        images, videos = (settings.get("origenerator_images_dir"),
                            settings.get("origenerator_videos_dir"))
        if not (images and videos):
            return replace(cls.in_one_folder(comfyui, trash=trash, down_the_lanes=down_the_lanes,
                                             library=library), reorganized_library=reorganized_library)
        videos = Path(videos)
        return cls(comfyui=comfyui, images=Path(images), videos=videos,
                   scripts=Path(settings.get("origenerator_scripts_dir") or videos / SCRIPTS),
                   audio=Path(settings.get("origenerator_audio_dir") or videos / AUDIO),
                   trash=trash, down_the_lanes=down_the_lanes, library=library,
                   reorganized_library=reorganized_library)

    @property
    def videos_to_browse(self) -> Path | None:
        if self.reorganized_library is None:
            return self.library
        return self.reorganized_library / library_layout.ITEMS / library_layout.ORIGINALS / library_layout.VIDEOS

    def folder(self, subfolder: str) -> Path:
        parts = PurePosixPath(subfolder.replace("\\", "/")).parts
        if not parts:
            return self.comfyui
        kind, rest = parts[0], parts[1:]
        if kind == ITEMS_OF_THE_REORGANIZED_LIBRARY and self.reorganized_library is not None:
            return self.reorganized_library.joinpath(*parts)
        named = self._named()
        home = named[kind] if kind in named else self.videos / kind
        return home.joinpath(*rest)

    def file(self, named: str) -> Path:
        *folders, name = PurePosixPath(named.replace("\\", "/")).parts
        return self.folder("/".join(folders)) / name

    def subfolder_of(self, folder: Path) -> str | None:
        return _subfolder_of(self, Path(folder))

    def video_folders(self) -> list[Path]:
        named = self._named().values()
        return [child for child in folders_in(self.videos)
                if child not in named and child != self.working]

    def files(self) -> Iterator[tuple[Path, str]]:
        for folder, names in self._folders_of_what_was_made_here():
            subfolder = self.subfolder_of(folder)
            yield from ((folder / name, subfolder) for name in names)
        yield from ((path, "") for path in _files_in(self.comfyui))

    def subfolders_by_filename(self) -> dict[str, set[str]]:
        index: dict[str, set[str]] = defaultdict(set)
        for path, subfolder in self.files():
            index[path.name].add(subfolder)
        return index

    def _folders_of_what_was_made_here(self) -> Iterator[tuple[Path, list[str]]]:
        for home in [*self._named().values(), *self.video_folders()]:
            yield from files_under(home)
        yield from self._made_here_in_a_reorganized_library()

    def _made_here_in_a_reorganized_library(self) -> Iterator[tuple[Path, list[str]]]:
        if self.reorganized_library is None:
            return
        items = self.reorganized_library / ITEMS_OF_THE_REORGANIZED_LIBRARY
        for home in (items / library_layout.ORIGINALS,
                     items / library_layout.ENHANCED / library_layout.IMAGES):
            for folder, names in files_under(home):
                filed = names and library_layout.place_filed_at(folder / names[0])
                if filed and filed.made_by_a_model and filed.category == library_layout.ORIGENERATOR:
                    yield folder, names

    @property
    def working(self) -> Path:
        return self.comfyui / WORKING_FOLDER

    def run(self, prompt_id: str) -> Path:
        return self.working / prompt_id

    def keeps_outputs_in_comfyuis_folder(self) -> bool:
        return any(_parts_within(home, self.comfyui) is not None
                   for home in (self.videos, *self._named().values()))

    def _named(self) -> dict[str, Path]:
        return {IMAGES: self.images, SCRIPTS: self.scripts, AUDIO: self.audio}


@lru_cache(maxsize=1024)
def _subfolder_of(places: OutputPlaces, folder: Path) -> str | None:
    if places.reorganized_library is not None:
        filed = _parts_within(folder, places.reorganized_library / ITEMS_OF_THE_REORGANIZED_LIBRARY)
        if filed is not None:
            return "/".join((ITEMS_OF_THE_REORGANIZED_LIBRARY, *filed))
    for kind, home in places._named().items():
        inside = _parts_within(folder, home)
        if inside is not None:
            return "/".join((kind, *inside))
    inside = _parts_within(folder, places.videos)
    if inside:
        return "/".join(inside)
    return "" if _parts_within(folder, places.comfyui) == () else None


def _parts_within(folder: Path, home: Path) -> tuple[str, ...] | None:
    try:
        return Path(folder).relative_to(home).parts
    except ValueError:
        return None


def folders_in(folder: Path) -> list[Path]:
    return sorted(Path(entry.path) for entry in entries_in(folder).values()
                  if entry.is_dir() and not entry.is_junction())


def _files_in(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(child for child in folder.iterdir() if child.is_file())


def files_under(top: Path) -> Iterator[tuple[Path, list[str]]]:
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames[:] = sorted(name for name in dirnames
                             if not os.path.isjunction(os.path.join(dirpath, name)))
        yield Path(dirpath), sorted(filenames)
