from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from app_support import library_layout

from origenerator.output_places import OutputPlaces


def item_place(library: Path, stage: str, name: str, *, item_type: str = library_layout.VIDEOS,
               presentation: str = library_layout.FLAT, shape: str = "portrait",
               intelligence: str = library_layout.AI, category: str = library_layout.ORIGENERATOR,
               subcategory: str = "sample") -> Path:
    return (library / library_layout.ITEMS / stage / item_type / presentation / shape
            / intelligence / category / subcategory / name)


def file_an_item(library: Path, stage: str, name: str, *, holding: bytes = b"not really a video", **where) -> Path:
    item = item_place(library, stage, name, **where)
    item.parent.mkdir(parents=True, exist_ok=True)
    item.write_bytes(holding)
    return item


def library_places(folder: Path) -> OutputPlaces:
    return replace(OutputPlaces.in_one_folder(folder / "output", trash=folder / "trash"),
                   reorganized_library=folder / "library")
