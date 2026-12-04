from __future__ import annotations

import json
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from pathlib import Path

from app_support import flick_folder, library_layout
from app_support.comfy_file_refs import OUTPUT_TAG, split_annotation
from app_support.file_channel import write_whole

from origenerator import config
from origenerator.completion import home_of_what_it_makes
from origenerator.db import Database
from origenerator.funscript import funscript_path_for
from origenerator.gallery.enhance import original_files_of
from origenerator.gallery.output import (
    key_of_its_own_place,
    output_file_path,
    output_file_reference,
    parse_file_list,
    place_of_its_own,
)
from origenerator.library_filing import made_as_down
from origenerator.media import MediaType, media_type_from_filename
from origenerator.output_places import OutputFolders, OutputPlaces
from origenerator.record_fold import file_key
from origenerator.relocate import followed_in_every_file_list
from origenerator.reorganized_homes import shape_of_a_saved_file
from origenerator.workflows import workflow_named


def moves_of_what_was_made_here(rows: Iterable[dict], places: OutputPlaces, library: Path, *,
                                thumb_dir: Path) -> list[tuple[Path, Path | None]]:
    reorganized = OutputFolders(replace(places, reorganized_library=library), thumb_dir)
    copies = _evolvers_copies_by_the_name_each_was_made_under(places.down_the_lanes)
    return [move for row in rows for move in _moves_of_a_rows_files(row, places, reorganized, copies)]


_CopiesDownTheLanes = dict[str, list[tuple[Path, Path]]]


def _evolvers_copies_by_the_name_each_was_made_under(lanes: Iterable[Path]) -> _CopiesDownTheLanes:
    copies = defaultdict(list)
    for lane in lanes:
        for made_as, copy in made_as_down(lane):
            if copy.is_file():
                copies[made_as].append((copy, Path(lane)))
    return {made_as: sorted(worn) for made_as, worn in copies.items()}


def _home_of_evolvers_copy(copy: Path, lane: Path, made_as: str, home: Path | None) -> Path | None:
    if not home:
        return None
    if copy.is_relative_to(flick_folder.trash_folder_in(lane)):
        return library_layout.filed_again(home, stage=library_layout.TRASH).with_name(copy.name)
    if copy.name == made_as:
        return home
    return library_layout.filed_again(home, stage=library_layout.ENHANCED).with_name(copy.name)


def _moves_of_a_rows_files(row: dict, places: OutputPlaces, reorganized: OutputFolders,
                           copies: _CopiesDownTheLanes) -> Iterator[tuple[Path, Path | None]]:
    kept_here = [record for record in parse_file_list(row["output_files"]) if not place_of_its_own(record)]
    if not kept_here:
        return
    workflow = workflow_named(row["workflow_name"])
    home_of = workflow and home_of_what_it_makes(
        workflow, reorganized, {}, shape_of=lambda saved: row["shape"] or shape_of_a_saved_file(saved))
    before_it_was_enhanced = {file_key(record) for record in original_files_of(row)}
    for record in kept_here:
        kept_in, name = file_key(record)
        saved = output_file_path(record, places)
        home = home_of and reorganized.places.folder(home_of(kept_in, saved)) / name
        is_an_enhanced_version = bool(before_it_was_enhanced) and file_key(record) not in before_it_was_enhanced
        yield saved, library_layout.filed_again(home, stage=library_layout.ENHANCED) if (
            home and is_an_enhanced_version) else home
        funscript = funscript_path_for(saved, places=places)
        if home and media_type_from_filename(name) == MediaType.VIDEO and funscript.is_file():
            yield funscript, library_layout.funscript_of(home)
        for copy, lane in copies.get(name, ()):
            yield copy, _home_of_evolvers_copy(copy, lane, name, home)


def kept_for_the_mover(moves: Iterable[tuple[Path, Path | None]], plan_file: Path) -> dict[str, int]:
    planned = {"moves": [], "with no home": []}
    for saved, home in moves:
        if home is None:
            planned["with no home"].append(str(saved))
        else:
            planned["moves"].append([str(saved), str(home)])
    plan_file.parent.mkdir(parents=True, exist_ok=True)
    write_whole(plan_file, json.dumps(planned))
    return {"to move": len(planned["moves"]), "with no home": len(planned["with no home"])}


THE_FILES_HAVE_MOVED = "--the-files-have-moved"


def records_that_follow(db: Database, planned: dict, places: OutputPlaces, reorganized: OutputPlaces) -> int:
    home_of = {Path(saved): Path(home) for saved, home, *_how_the_mover_tells_it in planned["moves"]}
    following = followed_in_every_file_list(
        db, lambda files: sum(_follows(record, home_of, places, reorganized) for record in files))
    for row in db.list_generations():
        enhanced_by_evolver = home_of.get(Path(row.get("evolver_upscale") or ""))
        if enhanced_by_evolver:
            db.set_evolver_upscale(row["prompt_id"], str(enhanced_by_evolver), row.get("evolver_upscaled_at"))
            following += 1
        started_with = {column: json.loads(row[column]) for column in _WHAT_A_RUN_WAS_STARTED_WITH}
        now = {column: _with_every_file_named_at_its_home(
            stored, lambda named: _named_at_its_home(named, home_of, places, reorganized))
            for column, stored in started_with.items()}
        if now != started_with:
            db.set_params_and_workflow(row["prompt_id"], **{
                column: row[column] if now[column] == started_with[column] else json.dumps(now[column])
                for column in _WHAT_A_RUN_WAS_STARTED_WITH})
            following += 1
    return following


_WHAT_A_RUN_WAS_STARTED_WITH = ("params_json", "workflow_json")


def _with_every_file_named_at_its_home(stored, named_at_its_home: Callable[[str], str | None]):
    if isinstance(stored, dict):
        return {key: _with_every_file_named_at_its_home(held, named_at_its_home) for key, held in stored.items()}
    if isinstance(stored, list):
        return [_with_every_file_named_at_its_home(held, named_at_its_home) for held in stored]
    if isinstance(stored, str):
        return named_at_its_home(stored) or stored
    return stored


def _named_at_its_home(named: str, home_of: dict[Path, Path], places: OutputPlaces,
                       reorganized: OutputPlaces) -> str | None:
    file, tag = split_annotation(named)
    if tag != OUTPUT_TAG:
        home = home_of.get(Path(named))
        return home and str(home)
    home = home_of.get(places.file(file))
    return home and output_file_reference(
        [{"filename": home.name, "subfolder": reorganized.subfolder_of(home.parent)}])


def _follows(record: dict, home_of: dict[Path, Path], places: OutputPlaces, reorganized: OutputPlaces) -> bool:
    home = home_of.get(output_file_path(record, places))
    if home is None:
        return False
    names_its_own_place = key_of_its_own_place(record)
    if names_its_own_place:
        record[names_its_own_place] = str(home)
    else:
        record["subfolder"] = reorganized.subfolder_of(home.parent)
    return True


def main(argv: list[str] | None = None, *, db_path: Path | None = None, places: OutputPlaces | None = None,
         library: Path | None = None, thumb_dir: Path | None = None) -> int:
    *asked, plan_file = sys.argv[1:] if argv is None else argv
    db, places, library = Database(db_path or config.DB_PATH), places or config.OUTPUT_PLACES, library or config.LIBRARY_ROOT
    if asked == [THE_FILES_HAVE_MOVED]:
        told = {"records that follow": records_that_follow(
            db, json.loads(Path(plan_file).read_text(encoding="utf-8")), places,
            replace(places, reorganized_library=library))}
    else:
        moves = moves_of_what_was_made_here(db.list_generations(), places, library,
                                            thumb_dir=thumb_dir or config.THUMB_DIR)
        told = kept_for_the_mover(moves, Path(plan_file))
    print(json.dumps(told))
    return 0


if __name__ == "__main__":
    sys.exit(main())
