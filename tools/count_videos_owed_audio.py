from __future__ import annotations

import argparse
import gc
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from origenerator import audio_for_videos
from origenerator.config import DB_PATH
from origenerator.db import Database
from origenerator.records_copy import copy_a_database_in_use
from origenerator.video_audio import LONGEST_S, SHORTEST_S


def _read(copy: Path) -> list[dict]:
    return Database(copy).list_generations()


def main(argv=None, *, db_path: Path = DB_PATH) -> int:
    argparse.ArgumentParser(
        description="Count the videos still owed audio, which production Origenerator makes "
                    "by itself while its Job Queue has nothing of yours").parse_args(argv)
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / db_path.name
        copy_a_database_in_use(db_path, copy)
        rows = _read(copy)
        gc.collect()
    owed = audio_for_videos.owed(rows)
    settled = Counter(row.get(audio_for_videos.COLUMN) for row in rows)
    print(f"{len(owed)} video(s) are owed audio, "
          f"{sum(1 for row in owed if audio_for_videos.made_here_and_sent_to_kino(row))} "
          "of them made here and sent to Kino")
    print(f"{settled[audio_for_videos.MADE]} video(s) have audio this app made, "
          f"{settled[audio_for_videos.ITS_OWN]} had audio of their own and "
          f"{settled[audio_for_videos.FAILED]} could not be given any")
    print(f"{len(audio_for_videos.left_out_for_their_length(rows))} video(s) are shorter than "
          f"{SHORTEST_S:g} s or longer than {LONGEST_S:g} s and are given none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
