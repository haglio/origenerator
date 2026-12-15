from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Callable
from pathlib import Path

from app_support.gallery_rows import VideoRows
from app_support.json_store import read_json
from app_support.kino_folder import is_ai_video
from app_support.logging_utils import configure_logging, install_exception_logging
from app_support.watch_weights import add_counts
from funestra.first_frames import first_frame_of

from origenerator import config, non_ai_videos
from origenerator.db import Database
from origenerator.db_generations import watch_columns_of
from origenerator.outside_videos import Places, places_here, take_record
from origenerator.warm_gun_records import PhoneRecords

logger = logging.getLogger(__name__)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="origenerator.ai_video_records")
    verbs = parser.add_subparsers(dest="verb", required=True)
    record = verbs.add_parser("record")
    record.add_argument("--video", type=Path, required=True)
    record.add_argument("--record", type=Path, required=True)
    watched = verbs.add_parser("watched")
    watched.add_argument("--totals", type=Path, required=True)
    favorite = verbs.add_parser("favorite")
    favorite.add_argument("--video", type=Path, required=True)
    favorite.add_argument("--page", default="")
    on_or_off = favorite.add_mutually_exclusive_group(required=True)
    on_or_off.add_argument("--on", dest="favorite", action="store_true")
    on_or_off.add_argument("--off", dest="favorite", action="store_false")
    flipped = verbs.add_parser("flipped")
    flipped.add_argument("--video", type=Path, required=True)
    turned = flipped.add_mutually_exclusive_group(required=True)
    turned.add_argument("--on", dest="flipped", action="store_true")
    turned.add_argument("--off", dest="flipped", action="store_false")
    upscaled = verbs.add_parser("upscaled")
    upscaled.add_argument("--video", type=Path, required=True)
    upscaled.add_argument("--provenance", type=Path, required=True)
    verbs.add_parser("phones_file").set_defaults(leave_the_phones_file=False)
    for verb in (record, watched, favorite, flipped, upscaled):
        verb.add_argument("--leave-the-phones-file", action="store_true")
    return parser


def this_librarys_phone_records(db) -> PhoneRecords:
    return PhoneRecords.of_this_library(db, preview=False)


def scan_the_non_ai_videos(db) -> int:
    return non_ai_videos.scan_in_turn(db, non_ai_videos.places_here())


def main(argv: list[str] | None = None, *, db_path: Path | None = None,
         places: Callable[[], Places | None] = places_here, grab=first_frame_of,
         log_to: Callable[[str, Path], object] = configure_logging,
         phone_records: Callable[[Database], object] = this_librarys_phone_records,
         scan_non_ai: Callable[[Database], object] = scan_the_non_ai_videos) -> int:
    args = _parser().parse_args(argv)
    log_to("", config.STATE_DIR / "origenerator.log")
    install_exception_logging(logger)
    db = Database(config.DB_PATH if db_path is None else db_path)
    if args.verb == "phones_file":
        found = []
    elif args.verb == "record":
        found = [take_record(db, args.video, read_json(args.record), places=places(), grab=grab)]
    elif args.verb == "watched":
        rows = db.list_generations()
        found, changed = _watch_totals_written(db, rows, VideoRows(rows), read_json(args.totals))
    else:
        if args.verb == "favorite" and _is_new_here(db, args.video):
            scan_non_ai(db)
        found = _written_on_their_rows(db, args)
    if not args.leave_the_phones_file:
        phone_records(db).write()
    said = {"done": sum(found), "no_row": len(found) - sum(found)}
    print(json.dumps(said if args.verb != "watched" else {**said, "changed": changed}))
    return 0


def _is_new_here(db, video: Path) -> bool:
    return not is_ai_video(video) and video.is_file() and str(video) not in db.library_paths()


def _written_on_their_rows(db, args) -> list[bool]:
    row_of = VideoRows(db.list_generations())

    def on_its_row(video: Path, write: str, *values, **fields) -> bool:
        prompt_id = row_of(video)
        if prompt_id is not None:
            getattr(db, write)(prompt_id, *values, **fields)
        return prompt_id is not None

    if args.verb == "favorite":
        if args.page:
            on_its_row(args.video, "set_library_record", web_url=args.page)
        return [on_its_row(args.video, "set_generation_favorite", args.favorite)]
    if args.verb == "flipped":
        return [on_its_row(args.video, "set_library_record", genau_flipped=int(args.flipped))]
    return [on_its_row(args.video, "set_library_record",
                       upscale_provenance=json.dumps(read_json(args.provenance)))]


def _watch_totals_written(db, rows, row_of, totals: dict) -> tuple[list[bool], int]:
    by_id = {row["prompt_id"]: row for row in rows}
    found, on_its_row = [], {}
    for video, counts in totals.items():
        prompt_id = row_of(Path(video))
        found.append(prompt_id is not None)
        if prompt_id is not None:
            on_its_row[prompt_id] = add_counts(on_its_row.get(prompt_id), counts)
    moved = {prompt_id: counts for prompt_id, counts in on_its_row.items()
             if any(by_id.get(prompt_id, {}).get(column) != value
                    for column, value in watch_columns_of(counts).items())}
    db.set_many_watch_counts(moved)
    return found, len(moved)


if __name__ == "__main__":
    raise SystemExit(main())
