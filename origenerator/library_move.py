from __future__ import annotations

import json
import sys
from collections.abc import Iterable, Iterator
from dataclasses import replace
from pathlib import Path

from app_support import library_layout
from app_support.file_channel import write_whole

from origenerator import config
from origenerator.completion import home_of_what_it_makes
from origenerator.db import Database
from origenerator.gallery.enhance import original_files_of
from origenerator.gallery.output import parse_file_list, place_of_its_own
from origenerator.output_places import OutputFolders, OutputPlaces
from origenerator.record_fold import file_key
from origenerator.reorganized_homes import shape_of_a_saved_file
from origenerator.workflows import workflow_named


def moves_of_what_was_made_here(rows: Iterable[dict], places: OutputPlaces, library: Path, *,
                                thumb_dir: Path) -> list[tuple[Path, Path | None]]:
    reorganized = OutputFolders(replace(places, reorganized_library=library), thumb_dir)
    return [move for row in rows for move in _moves_of_a_rows_files(row, places, reorganized)]


def _moves_of_a_rows_files(row: dict, places: OutputPlaces,
                           reorganized: OutputFolders) -> Iterator[tuple[Path, Path | None]]:
    kept_here = [record for record in parse_file_list(row["output_files"]) if not place_of_its_own(record)]
    if not kept_here:
        return
    workflow = workflow_named(row["workflow_name"])
    home_of = workflow and home_of_what_it_makes(
        workflow, reorganized, {}, shape_of=lambda saved: row["shape"] or shape_of_a_saved_file(saved))
    before_it_was_enhanced = {file_key(record) for record in original_files_of(row)}
    for record in kept_here:
        kept_in, name = file_key(record)
        saved = places.folder(kept_in) / name
        home = home_of and reorganized.places.folder(home_of(kept_in, saved)) / name
        is_an_enhanced_version = bool(before_it_was_enhanced) and file_key(record) not in before_it_was_enhanced
        yield saved, library_layout.filed_again(home, stage=library_layout.ENHANCED) if (
            home and is_an_enhanced_version) else home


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


def main(argv: list[str] | None = None, *, db_path: Path | None = None, places: OutputPlaces | None = None,
         library: Path | None = None, thumb_dir: Path | None = None) -> int:
    plan_file, = sys.argv[1:] if argv is None else argv
    rows = Database(db_path or config.DB_PATH).list_generations()
    moves = moves_of_what_was_made_here(rows, places or config.OUTPUT_PLACES, library or config.LIBRARY_ROOT,
                                        thumb_dir=thumb_dir or config.THUMB_DIR)
    print(json.dumps(kept_for_the_mover(moves, Path(plan_file))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
