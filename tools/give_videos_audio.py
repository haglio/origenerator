from __future__ import annotations

import argparse
import gc
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from origenerator import audio_for_videos, config, giving_videos_audio
from origenerator.comfyui_api import ComfyUIApi
from origenerator.comfyui_inputs import ComfyFolders
from origenerator.db import Database
from origenerator.giving_videos_audio import AskedOfComfyUI, Places
from origenerator.records_copy import copy_a_database_in_use
from origenerator.training_rounds import Machine, wait_for_idle
from origenerator.video_audio import LONGEST_S, SHORTEST_S

Give = Callable[[Database, Path | None, int | None], Counter]


def places_on_this_computer(old_audio: Path | None) -> Places:
    return Places(output=config.OUTPUT_PLACES, temp=config.COMFYUI_TEMP_DIR,
                  work=config.STATE_DIR / "audio", old_audio=old_audio)


class _GoesOnWhileFunTimeIsOpen(Machine):
    def session_is_live(self) -> bool:
        return False


def machine_on_this_computer(comfyui: str) -> Machine:
    return _GoesOnWhileFunTimeIsOpen(comfyui, "audio for videos")


def asked_of_comfyui(places: Places) -> AskedOfComfyUI:
    api = ComfyUIApi(config.COMFYUI_HOST, config.COMFYUI_PORT, folders=ComfyFolders(
        config.COMFYUI_INPUT_DIR, places.output, places.temp))
    machine = machine_on_this_computer(api.base_url)
    job = {"status": str(places.work / "status.json")}
    places.work.mkdir(parents=True, exist_ok=True)
    return AskedOfComfyUI(api, machine, places.output.run,
                          wait_until_free=lambda: wait_for_idle(job, machine))


def _give_on_this_computer(db: Database, old_audio: Path | None, at_most: int | None) -> Counter:
    places = places_on_this_computer(old_audio)
    return giving_videos_audio.give_audio(db, places, asked_of_comfyui(places), at_most=at_most)


def _read(copy: Path) -> list[dict]:
    return Database(copy).list_generations()


def _count(db_path: Path) -> None:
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
    print(f"{settled[audio_for_videos.MADE]} video(s) have been given audio and "
          f"{settled[audio_for_videos.FAILED]} could not be given any")
    print(f"{len(audio_for_videos.left_out_for_their_length(rows))} video(s) are shorter than "
          f"{SHORTEST_S:g} s or longer than {LONGEST_S:g} s and are given none")
    print(f"{len(audio_for_videos.left_out_for_having_no_prompt(rows))} video(s) have no prompt "
          "and are given none")


def main(argv=None, *, db_path: Path = config.DB_PATH, give: Give | None = _give_on_this_computer) -> int:
    parser = argparse.ArgumentParser(
        description="Give audio to the videos a model made before audio was part of making one, "
                    "those sent to Kino first. Without --apply it only counts them.")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--archive", type=Path,
                        help="the folder a video's old audio is kept in before it gets new audio; "
                             "without it a video that has audio keeps it")
    parser.add_argument("--at-most", type=int, help="stop after this many videos")
    args = parser.parse_args(argv)
    if not args.apply:
        _count(db_path)
        return 0
    for came_to, videos in give(Database(db_path), args.archive, args.at_most).items():
        print(f"{videos}: {came_to}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
