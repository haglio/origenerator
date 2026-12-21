from __future__ import annotations

import json
import os

from origenerator.db_seed_uses import NewSeedUse
from origenerator.files_no_item_names import clear_files_no_item_names
from origenerator.starting_frames import FrameFolders
from tests.real_db import database_in

NOW = 1_800_000_000.0
LONG_AGO = NOW - 24 * 60 * 60
SAVED_BEFORE = NOW - 5 * 60


def _folders(tmp_path) -> FrameFolders:
    return FrameFolders(tmp_path / "starting frames", tmp_path / "thumbnails")


def _file(folder, name, *, written_at=LONG_AGO):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"made up")
    os.utime(path, (written_at, written_at))
    return path


def _item(prompt_id, *, thumbnail=None, files=()):
    return {"prompt_id": prompt_id, "status": "completed",
            "thumbnail_path": None if thumbnail is None else str(thumbnail),
            "output_files": json.dumps([{"filename": file.name, "path": str(file)} for file in files])}


def test_the_thumbnails_of_an_item_no_record_names_are_cleared_and_an_items_own_stay(tmp_path):
    folders = _folders(tmp_path)
    kept = _file(folders.thumb_dir, "kept.jpg")
    kept_moving = _file(folders.thumb_dir, "kept_anim.webp")
    gone = _file(folders.thumb_dir, "gone.jpg")
    gone_moving = _file(folders.thumb_dir, "gone_anim.webp")
    db = database_in(tmp_path, [_item("kept", thumbnail=kept)])

    assert clear_files_no_item_names(db, folders, saved_before=SAVED_BEFORE) == 2

    assert (kept.exists(), kept_moving.exists(), gone.exists(), gone_moving.exists()) == (
        True, True, False, False)


def test_an_item_in_the_trash_keeps_its_thumbnail_so_restore_brings_it_back_whole(tmp_path):
    folders = _folders(tmp_path)
    thumbnail = _file(folders.thumb_dir, "trashed.jpg")
    db = database_in(tmp_path)
    db.record_trashed("trashed", _item("trashed", thumbnail=thumbnail), {})

    assert clear_files_no_item_names(db, folders, saved_before=SAVED_BEFORE) == 0
    assert thumbnail.exists()


def test_a_thumbnail_a_remembered_seed_shows_stays_after_its_item_is_gone(tmp_path):
    folders = _folders(tmp_path)
    thumbnail = _file(folders.thumb_dir, "seeded.jpg")
    db = database_in(tmp_path)
    db.record_seed_use(NewSeedUse(kind="image", seed_key="made up", seed=7, media_type="image",
                                  thumbnail_path=str(thumbnail)))

    assert clear_files_no_item_names(db, folders, saved_before=SAVED_BEFORE) == 0
    assert thumbnail.exists()


def test_a_starting_frame_goes_with_its_image_and_stays_while_the_image_is_there(tmp_path):
    folders = _folders(tmp_path)
    kept = _file(folders.frames_dir, "video one.jpg")
    gone = _file(folders.frames_dir, "video two.jpg")
    db = database_in(tmp_path, [_item("a frame of video one", files=[kept])])

    assert clear_files_no_item_names(db, folders, saved_before=SAVED_BEFORE) == 1
    assert (kept.exists(), gone.exists()) == (True, False)


def test_a_thumbnail_written_in_the_last_minutes_waits_for_the_item_still_being_written_down(tmp_path):
    folders = _folders(tmp_path)
    landing = _file(folders.thumb_dir, "landing.jpg", written_at=NOW - 60)

    assert clear_files_no_item_names(database_in(tmp_path), folders, saved_before=SAVED_BEFORE) == 0
    assert landing.exists()
