from __future__ import annotations

import contextlib
import os
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path, PurePosixPath

from app_support import flick_folder, library_layout
from app_support.video_names import stem_as_made

from origenerator.file_numbers import NUMBERED, next_number, numbered
from origenerator.media import MediaType, media_type_from_filename
from origenerator.numbers_given import NumbersGiven
from origenerator.output_places import (
    ITEMS_OF_THE_REORGANIZED_LIBRARY,
    OutputPlaces,
    files_under,
    folders_in,
)
from origenerator.trash import Trash
from origenerator.workflows.base import silent_copies_of
from origenerator.workflows.video_writer import VIDEO_WRITER

ADD_ON_SCRATCH = frozenset({"VRGDG_TEMP"})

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
                      home_of: HomeOf | None = None) -> list[dict]:
    with filing_one_at_a_time:
        return _file_the_run_into_the_library(files, places, prompt_id, home_of)


def _file_the_run_into_the_library(files: list[dict], places: OutputPlaces,
                                   prompt_id: str, home_of: HomeOf | None) -> list[dict]:
    run = _run_subfolder(places, prompt_id)
    held = _numbers_given(places)
    homes = _Homes()
    filed: dict[tuple[str, str], tuple[str, str]] = {}
    for record in files:
        subfolder, name = _key(record)
        if (subfolder, name) in filed or not subfolder.startswith(f"{run}/"):
            continue
        kind = subfolder.removeprefix(f"{run}/")
        home = kind if home_of is None else home_of(kind, places.comfyui / subfolder / name)
        moved = _file_into_its_home(places.comfyui / subfolder, name, places.folder(home), held,
                                    homes)
        filed.update({(subfolder, was): (home, now) for was, now in moved.items()})
    _remove_what_is_left_empty(places.run(prompt_id))
    return [_as_filed(record, filed) for record in files]


def file_what_comfyui_left(places: OutputPlaces) -> int:
    if places.keeps_outputs_in_comfyuis_folder():
        return 0
    with filing_one_at_a_time:
        return _file_everything_comfyui_left(places)


def _file_everything_comfyui_left(places: OutputPlaces) -> int:
    held, homes = _numbers_given(places), _Homes()
    return sum(_file_everything_under(top, places, held, homes) for top in folders_in(places.comfyui)
               if top != places.working and top.name not in ADD_ON_SCRATCH)


def _numbers_given(places: OutputPlaces) -> NumbersGiven:
    return NumbersGiven(places.numbers_given,
                        lambda: _held_in_trash(places) | _names_down_the_lanes(places))


def _held_in_trash(places: OutputPlaces) -> set[str]:
    return Trash.of(places).held_names() if places.trash is not None else set()


def _names_down_the_lanes(places: OutputPlaces) -> set[str]:
    return {made_as for lane in where_a_filed_name_may_be_worn(places) for made_as, _path in made_as_down(lane)}


def made_as_down(lane: Path) -> Iterator[tuple[str, Path]]:
    for path in Path(lane).rglob("*"):
        yield stem_as_made(path) + path.suffix, path


CopiesDownTheLanes = dict[str, list[tuple[Path, Path]]]


def copies_by_the_name_each_was_made_under(lanes: Iterable[Path]) -> CopiesDownTheLanes:
    copies = defaultdict(list)
    for lane in lanes:
        for made_as, copy in made_as_down(lane):
            if copy.is_file():
                copies[made_as].append((copy, Path(lane)))
    return {made_as: sorted(worn) for made_as, worn in copies.items()}


def copies_in_use_by_the_name_each_was_made_under(places: OutputPlaces) -> dict[str, list[Path]]:
    worn = copies_by_the_name_each_was_made_under(where_a_filed_name_may_be_worn(places))
    return {made_as: [copy for copy, lane in copies if not _held_in_a_trash(copy, lane)]
            for made_as, copies in worn.items()}


def _held_in_a_trash(copy: Path, lane: Path) -> bool:
    filed = library_layout.place_filed_at(copy)
    if filed is not None:
        return filed.stage == library_layout.TRASH
    return copy.is_relative_to(flick_folder.trash_folder_in(lane))


def where_a_filed_name_may_be_worn(places: OutputPlaces) -> tuple[Path, ...]:
    if places.reorganized_library is not None:
        items = places.reorganized_library / ITEMS_OF_THE_REORGANIZED_LIBRARY
        return (items, *library_layout.everywhere_filed(items / library_layout.TRASH)[1:])
    return places.down_the_lanes


def _file_everything_under(top: Path, places: OutputPlaces, held: NumbersGiven,
                           homes: _Homes) -> int:
    filed = 0
    for folder, names in files_under(top):
        home = places.folder(folder.relative_to(places.comfyui).as_posix())
        for name in names:
            if (folder / name).is_file():
                filed += len(_file_into_its_home(folder, name, home, held, homes))
    _remove_what_is_left_empty(top)
    return filed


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
