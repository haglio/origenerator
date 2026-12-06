from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

from app_support import library_layout

from origenerator import reorganized_homes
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
                          held_at: Callable[[Path], Path] = lambda saved: saved,
                          stage_of_an_unknown_workflows: str | None = None) -> Iterator[tuple[dict, Path, Path | None]]:
    kept_here = [record for record in parse_file_list(row["output_files"]) if not place_of_its_own(record)]
    if not kept_here:
        return
    home_of = _home_of_what_it_made(
        row, reorganized, orientation_of=lambda saved: row.get("shape") or orientation_of_a_saved_file(held_at(saved)),
        stage_of_an_unknown_workflows=stage_of_an_unknown_workflows)
    before_it_was_enhanced = {file_key(record) for record in original_files_of(row)}
    for record in kept_here:
        kept_in, name = file_key(record)
        saved = output_file_path(record, places)
        home = home_of and reorganized.places.folder(home_of(kept_in, saved)) / name
        is_an_enhanced_version = bool(before_it_was_enhanced) and file_key(record) not in before_it_was_enhanced
        yield record, saved, among_the_enhanced(home) if home and is_an_enhanced_version else home


def _home_of_what_it_made(row: dict, reorganized: OutputFolders, *, orientation_of: Callable[[Path], str | None],
                          stage_of_an_unknown_workflows: str | None) -> Callable[[str, Path], str] | None:
    workflow = workflow_named(row["workflow_name"])
    if workflow is not None:
        return home_of_what_it_makes(workflow, reorganized, {}, orientation_of=orientation_of)
    if stage_of_an_unknown_workflows is None or reorganized.places.reorganized_library is None:
        return None
    return reorganized_homes.home_of_what_a_workflow_makes(
        workflow_name=row["workflow_name"], shown_as=row["workflow_name"],
        videos_are_kept_among=library_layout.VIDEOS,
        folders=reorganized_homes.WorkflowFolders.kept_beside(reorganized.thumb_dir).read_only(), orientation_of=orientation_of,
        stage=stage_of_an_unknown_workflows)


def among_the_enhanced(home: Path) -> Path:
    if library_layout.place_filed_at(home).stage == library_layout.TRASH:
        return home
    return library_layout.filed_again(home, stage=library_layout.ENHANCED)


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
