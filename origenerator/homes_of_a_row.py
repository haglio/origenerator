from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

from app_support import library_layout

from origenerator.completion import home_of_what_it_makes
from origenerator.gallery.enhance import original_files_of
from origenerator.gallery.output import (
    key_of_its_own_place,
    output_file_path,
    parse_file_list,
    place_of_its_own,
)
from origenerator.output_places import OutputFolders, OutputPlaces
from origenerator.record_fold import file_key
from origenerator.reorganized_homes import orientation_of_a_saved_file
from origenerator.workflows import workflow_named


def homes_of_a_rows_files(row: dict, places: OutputPlaces, reorganized: OutputFolders, *,
                          held_at: Callable[[Path], Path]) -> Iterator[tuple[dict, Path, Path | None]]:
    kept_here = [record for record in parse_file_list(row["output_files"]) if not place_of_its_own(record)]
    if not kept_here:
        return
    home_of = _home_of_what_it_made(
        row, reorganized, orientation_of=lambda saved: row.get("shape") or orientation_of_a_saved_file(held_at(saved)))
    before_it_was_enhanced = {file_key(record) for record in original_files_of(row)}
    for record in kept_here:
        kept_in, name = file_key(record)
        saved = output_file_path(record, places)
        home = home_of and reorganized.places.folder(home_of(kept_in, saved)) / name
        is_an_enhanced_version = bool(before_it_was_enhanced) and file_key(record) not in before_it_was_enhanced
        yield record, saved, library_layout.filed_again(home, stage=library_layout.ENHANCED) if home and is_an_enhanced_version else home


def _home_of_what_it_made(row: dict, reorganized: OutputFolders, *,
                          orientation_of: Callable[[Path], str | None]) -> Callable[[str, Path], str] | None:
    workflow = workflow_named(row["workflow_name"])
    return workflow and home_of_what_it_makes(workflow, reorganized, {}, orientation_of=orientation_of)


def follows(record: dict, home_of: dict[Path, Path], places: OutputPlaces, reorganized: OutputPlaces) -> bool:
    home = home_of.get(output_file_path(record, places))
    if home is None:
        return False
    names_its_own_place = key_of_its_own_place(record)
    if names_its_own_place:
        record[names_its_own_place] = str(home)
    else:
        record["subfolder"] = reorganized.subfolder_of(home.parent)
    return True
