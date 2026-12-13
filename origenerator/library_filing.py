from __future__ import annotations

import contextlib
import os
import threading
from collections import defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path, PurePosixPath

from app_support import library_layout
from app_support.video_names import stem_as_made

from origenerator.file_numbers import NUMBERED, next_number, numbered
from origenerator.media import MediaType, media_type_from_filename
from origenerator.numbers_given import NumbersGiven
from origenerator.output_places import OutputPlaces
from origenerator.trash import Trash
from origenerator.workflows.base import silent_copies_of
from origenerator.workflows.video_writer import VIDEO_WRITER

filing_one_at_a_time = threading.Lock()


def saving_into_its_run_folder(payload: dict, places: OutputPlaces, prompt_id: str) -> dict:
    run = _run_subfolder(places, prompt_id)
    return {node_id: _saving_under(node, run) for node_id, node in payload.items()}


def _saving_under(node: dict, run: str) -> dict:
    prefix = node.get("inputs", {}).get("filename_prefix")
    if not isinstance(prefix, str):
        return node
    return {**node, "inputs": {**node["inputs"], "filename_prefix": f"{run}/{prefix}"}}


def run_that_saved(graph: dict, places: OutputPlaces) -> str | None:
    runs = places.working.relative_to(places.comfyui).parts
    for node in graph.values():
        prefix = node.get("inputs", {}).get("filename_prefix")
        parts = PurePosixPath(prefix).parts if isinstance(prefix, str) else ()
        if parts[:len(runs)] == runs and len(parts) > len(runs):
            return parts[len(runs)]
    return None


def saved_in_its_run_folder(payload: dict, places: OutputPlaces, prompt_id: str) -> dict:
    run = _run_subfolder(places, prompt_id)
    return {"outputs": {node_id: {"images": saved} for node_id, node in payload.items()
                        if (saved := _saved_by(node, run, places))}}


def _saved_by(node: dict, run: str, places: OutputPlaces) -> list[dict]:
    prefix = node.get("inputs", {}).get("filename_prefix")
    if not isinstance(prefix, str) or not prefix.startswith(f"{run}/"):
        return []
    subfolder, stem = prefix.rsplit("/", 1)
    folder = places.comfyui / subfolder
    names = sorted(name for name in (os.listdir(folder) if folder.is_dir() else [])
                   if (match := NUMBERED.match(name)) and match["stem"] == stem)
    if node.get("class_type") == VIDEO_WRITER:
        names = _videos_comfyui_reports(names)
    return [{"filename": name, "subfolder": subfolder, "type": "output"} for name in names]


def _videos_comfyui_reports(names: list[str]) -> list[str]:
    videos = [{"filename": name} for name in names
              if media_type_from_filename(name) == MediaType.VIDEO]
    silent = {copy["filename"] for copy in silent_copies_of(videos)}
    return [video["filename"] for video in videos if video["filename"] not in silent]


HomeOf = Callable[[str, Path], str]


def file_into_library(files: list[dict], places: OutputPlaces, prompt_id: str, *,
                      home_of: HomeOf) -> list[dict]:
    with filing_one_at_a_time:
        return _file_the_run_into_the_library(files, places, prompt_id, home_of)


def _file_the_run_into_the_library(files: list[dict], places: OutputPlaces,
                                   prompt_id: str, home_of: HomeOf) -> list[dict]:
    run = _run_subfolder(places, prompt_id)
    held = _numbers_given(places)
    homes = _Homes()
    filed: dict[tuple[str, str], tuple[str, str]] = {}
    for record in files:
        subfolder, name = _key(record)
        if (subfolder, name) in filed or not subfolder.startswith(f"{run}/"):
            continue
        home = home_of(subfolder.removeprefix(f"{run}/"), places.comfyui / subfolder / name)
        moved = _file_into_its_home(places.comfyui / subfolder, name, places.folder(home), held,
                                    homes)
        filed.update({(subfolder, was): (home, now) for was, now in moved.items()})
    _remove_what_is_left_empty(places.run(prompt_id))
    return [_as_filed(record, filed) for record in files]


def _numbers_given(places: OutputPlaces) -> NumbersGiven:
    return NumbersGiven(places.numbers_given,
                        lambda: _held_in_trash(places) | _names_worn_in_the_library(places))


def _held_in_trash(places: OutputPlaces) -> set[str]:
    return Trash.of(places).held_names() if places.trash is not None else set()


def _names_worn_in_the_library(places: OutputPlaces) -> set[str]:
    in_pcloud = library_layout.everywhere_filed(places.items / library_layout.TRASH)[1:]
    return {made_as for items in (places.items, *in_pcloud) for made_as, _path in made_as_among(items)}


def made_as_among(items: Path) -> Iterator[tuple[str, Path]]:
    for path in items.rglob("*"):
        yield stem_as_made(path) + path.suffix, path


def copies_in_use_by_the_name_each_was_made_under(places: OutputPlaces) -> dict[str, list[Path]]:
    copies = defaultdict(list)
    for made_as, copy in made_as_among(places.items):
        filed = library_layout.place_filed_at(copy)
        if filed is not None and filed.stage != library_layout.TRASH and copy.is_file():
            copies[made_as].append(copy)
    return {made_as: sorted(worn) for made_as, worn in copies.items()}


def _remove_what_is_left_empty(folder: Path) -> None:
    for dirpath, _dirnames, _filenames in os.walk(folder, topdown=False):
        with contextlib.suppress(OSError):
            os.rmdir(dirpath)


def _run_subfolder(places: OutputPlaces, prompt_id: str) -> str:
    return places.run(prompt_id).relative_to(places.comfyui).as_posix()


class _Homes:
    def __init__(self) -> None:
        self._names: dict[Path, set[str]] = {}

    def names_in(self, home: Path) -> set[str]:
        if home not in self._names:
            self._names[home] = set(os.listdir(home))
        return self._names[home]


def _file_into_its_home(waiting: Path, name: str, home: Path,
                        held: NumbersGiven, homes: _Homes) -> dict[str, str]:
    home.mkdir(parents=True, exist_ok=True)
    filed_as = _names_in_its_home(waiting, name, home, held, homes)
    for was, now in filed_as.items():
        os.rename(waiting / was, home / now)
        homes.names_in(home).add(now)
    held.gave(filed_as.values())
    return filed_as


def _names_in_its_home(waiting: Path, name: str, home: Path,
                       held: NumbersGiven, homes: _Homes) -> dict[str, str]:
    match = NUMBERED.match(name)
    if match is None:
        return {} if os.path.lexists(home / name) else {name: name}
    number = max(next_number(match["stem"], (), homes.names_in(home)),
                 held.highest(match["stem"]) + 1)
    return {sibling: numbered(sibling, match["stem"], number)
            for sibling in os.listdir(waiting)
            if (other := NUMBERED.match(sibling))
            and (other["stem"], other["counter"]) == (match["stem"], match["counter"])}


def _key(record: dict) -> tuple[str, str]:
    return (record.get("subfolder") or "").replace("\\", "/"), record.get("filename") or ""


def _as_filed(record: dict, filed: dict[tuple[str, str], tuple[str, str]]) -> dict:
    home_and_name = filed.get(_key(record))
    if home_and_name is None:
        return record
    home, name = home_and_name
    return {**record, "subfolder": home, "filename": name}
