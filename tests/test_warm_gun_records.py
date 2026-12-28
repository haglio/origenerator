from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from app_support import haglio_settings
from app_support.recorded_geometry import geometry_recorded_in

from origenerator import config, content
from origenerator.db import Database
from origenerator.generation_state import GenerationSource
from origenerator.media import VideoHeader
from origenerator.video_names_and_groups import names_and_groups
from origenerator.warm_gun_records import (
    FILE_NAME,
    NAMES_AND_GROUPS_FILE,
    PhoneRecords,
    records_for_the_phone,
)
from tests.library_items import file_an_item
from tests.media_files import write_mp4


def _enhanced(library, name: str, **where) -> Path:
    return file_an_item(library, "enhanced", name, **where)


def _enhanced_flick(library, name: str, **where) -> Path:
    _one_flick, flicks = content.genau_flick_words()
    return _enhanced(library, name, item_type=flicks, **where)


def _outside(db, prompt_id: str, video, **fields) -> None:
    db.insert_rows([{"prompt_id": prompt_id, "source": GenerationSource.OUTSIDE,
                     "workflow_name": "outside:Example Site", "workflow_version": "outside",
                     "status": "completed", "workflow_json": "{}",
                     "params_json": json.dumps({"positive_prompt": "a slow walk", "seed": "7"}),
                     "output_files": json.dumps([{"filename": video.name,
                                                  "library_path": str(video)}]),
                     **fields}])


def _made_here(db, prompt_id: str, filename: str, **fields) -> None:
    db.insert_rows([{"prompt_id": prompt_id, "workflow_name": "wan22_i2v", "workflow_version": "1",
                     "status": "completed", "workflow_json": "{}", "params_json": "{}",
                     "output_files": json.dumps([{"filename": filename, "subfolder": "video"}]),
                     **fields}])


def _lasting(seconds: float):
    return lambda _video, row, _genau: {**row, "video_seconds": seconds}


def _sized(width: int, height: int, seconds: float = 5.0):
    return lambda _video: VideoHeader(width=width, height=height, fps=16.0, frames=16.0 * seconds)


def test_the_phone_gets_each_ai_videos_record_under_the_place_it_plays_from(tmp_path):
    db, library = Database(tmp_path / "gallery.db"), tmp_path / "library"
    video = _enhanced(library, "scene one.mp4")
    _outside(db, "o1", video, favorite=1, recipe_category="alpha", watch_completions=3,
             watch_skips=0, watch_locks=0)

    records = records_for_the_phone(db.list_generations(), library, measured=_lasting(5.0))

    [(place, record)] = records.items()
    assert place == "items/enhanced/videos/2D/portrait/AI/origenerator/sample/scene one.mp4"
    assert record["video"].items() >= {"prompt": "a slow walk", "seed": "7", "action": "alpha",
                                       "type": "excerpt"}.items()
    assert geometry_recorded_in(record) == "portrait"
    assert (record["favorite"], record["watch"]) == (
        True, {"completions": 3, "skips": 0, "locks": 0, "weight": 2.0})


def test_an_enhanced_version_of_a_video_made_here_carries_that_videos_record_and_genaus_are_flicks(tmp_path):
    db, library = Database(tmp_path / "gallery.db"), tmp_path / "library"
    _one_flick, flicks = content.genau_flick_words()
    _made_here(db, "m1", "wan22_i2v_00001_.mp4")
    _enhanced(library, "wan22_i2v_00001__topaz.mp4")
    _enhanced_flick(library, "wan22_i2v_00001_-audio.mp4")

    records = records_for_the_phone(db.list_generations(), library, measured=_lasting(60.0))

    assert {place: record["video"]["type"] for place, record in records.items()} == {
        "items/enhanced/videos/2D/portrait/AI/origenerator/sample/wan22_i2v_00001__topaz.mp4": "full_length",
        f"items/enhanced/{flicks}/2D/portrait/AI/origenerator/sample/wan22_i2v_00001_-audio.mp4": "genau_flick"}
    assert {record["favorite"] for record in records.values()} == {False}


def test_a_video_with_no_enhanced_copy_is_on_the_phone_as_it_was_made_until_it_has_one(tmp_path):
    db, library = Database(tmp_path / "gallery.db"), tmp_path / "library"
    _made_here(db, "m1", "wan22_i2v_00001_.mp4")
    file_an_item(library, "originals", "wan22_i2v_00001_.mp4")
    before = records_for_the_phone(db.list_generations(), library, measured=_lasting(5.0))
    _enhanced(library, "wan22_i2v_00001__topaz.mp4")

    after = records_for_the_phone(db.list_generations(), library, measured=_lasting(5.0))

    kept_at = "videos/2D/portrait/AI/origenerator/sample/wan22_i2v_00001_"
    assert (list(before), list(after)) == ([f"items/originals/{kept_at}.mp4"], [f"items/enhanced/{kept_at}_topaz.mp4"])


def test_a_non_ai_video_a_vr_one_a_file_being_written_and_one_with_no_row_are_left_off(tmp_path):
    db, library = Database(tmp_path / "gallery.db"), tmp_path / "library"
    _made_here(db, "m1", "wan22_i2v_00001_.mp4")
    file_an_item(library, "originals", "wan22_i2v_00001_.mp4", presentation="VR")
    _enhanced(library, "wan22_i2v_00001_.mp4", intelligence="non_AI")
    _enhanced_flick(library, "wan22_i2v_00001_.mp4", intelligence="non_AI")
    _enhanced(library, "wan22_i2v_00001_.partial.mp4")
    _enhanced(library, "no row of its own.mp4")
    _enhanced(library, "notes.txt")

    assert records_for_the_phone(db.list_generations(), library, measured=_lasting(5.0)) == {}


class _Later:
    def __init__(self):
        self.waiting = []

    def __call__(self, seconds, work):
        entry = [seconds, work]
        self.waiting.append(entry)
        return lambda: self.waiting.remove(entry)

    def run(self):
        waiting, self.waiting = self.waiting, []
        for _seconds, work in waiting:
            work()


def _phone(tmp_path, db, later=None, measure=None) -> PhoneRecords:
    return PhoneRecords(db, write_into=tmp_path / "warm_gun",
                        library=tmp_path / "library", later=later or _Later(),
                        measure=measure or _sized(832, 480))


def _written(tmp_path, name: str = FILE_NAME) -> dict:
    return json.loads((tmp_path / "warm_gun" / name).read_text(encoding="utf-8"))


def test_the_file_is_written_at_once_when_the_app_starts_watching(tmp_path):
    db, later = Database(tmp_path / "gallery.db"), _Later()
    _outside(db, "o1", _enhanced(tmp_path / "library", "scene one.mp4"))

    _phone(tmp_path, db, later).watch()

    assert [seconds for seconds, _work in later.waiting] == [0]
    later.run()
    assert list(_written(tmp_path)) == ["items/enhanced/videos/2D/portrait/AI/origenerator/sample/scene one.mp4"]


def test_a_change_to_the_gallery_writes_the_file_again_once_changes_have_settled(tmp_path):
    db, later = Database(tmp_path / "gallery.db"), _Later()
    _phone(tmp_path, db, later).watch()
    later.run()

    _outside(db, "o1", _enhanced(tmp_path / "library", "scene one.mp4"))
    db.set_generation_favorite("o1", True)

    assert [seconds for seconds, _work in later.waiting] == [PhoneRecords.QUIET_SECONDS]
    later.run()
    assert [record["favorite"] for record in _written(tmp_path).values()] == [True]


def test_the_file_is_swapped_in_whole_and_nothing_is_left_beside_it(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _outside(db, "o1", _enhanced(tmp_path / "library", "scene one.mp4"))

    assert _phone(tmp_path, db).write() == 1

    assert sorted(path.name for path in (tmp_path / "warm_gun").iterdir()) == [
        FILE_NAME, NAMES_AND_GROUPS_FILE]


def test_the_videos_names_and_groups_are_written_beside_their_records(tmp_path):
    db, library = Database(tmp_path / "gallery.db"), tmp_path / "library"
    _outside(db, "o1", _enhanced(library, "scene one.mp4"))

    _phone(tmp_path, db).write()

    written = _written(tmp_path, NAMES_AND_GROUPS_FILE)
    assert written == names_and_groups(db, library)
    assert [set(entry) for entry in written.values()] == [{"name", "action_group", "seed_group"}]


def test_names_and_groups_that_have_not_changed_are_not_written_again_for_the_phone_to_fetch(tmp_path):
    db, library = Database(tmp_path / "gallery.db"), tmp_path / "library"
    _outside(db, "o1", _enhanced(library, "scene one.mp4"))
    phone, kept = _phone(tmp_path, db), tmp_path / "warm_gun" / NAMES_AND_GROUPS_FILE
    phone.write()
    os.utime(kept, ns=(0, 0))

    db.set_generation_favorite("o1", True)
    phone.write()
    unchanged_at = kept.stat().st_mtime_ns
    _outside(db, "o2", _enhanced(library, "scene two.mp4"))
    phone.write()

    assert (unchanged_at, len(_written(tmp_path, NAMES_AND_GROUPS_FILE))) == (0, 2)


def test_with_nowhere_to_write_watching_writes_nothing(tmp_path):
    db, later = Database(tmp_path / "gallery.db"), _Later()

    PhoneRecords(db, write_into=None, library=tmp_path / "library", later=later).watch()
    db.insert_rows([])

    assert later.waiting == []


def test_a_preview_never_writes_the_phones_file_into_the_library(tmp_path):
    later = _Later()

    PhoneRecords.of_this_library(Database(tmp_path / "gallery.db"), preview=True, later=later).watch()

    assert later.waiting == []


def test_a_videos_running_time_is_measured_once_ever_and_kept_on_its_row(tmp_path):
    db, later, measured = Database(tmp_path / "gallery.db"), _Later(), []
    _outside(db, "o1", _enhanced(tmp_path / "library", "scene one.mp4"))
    phone = _phone(tmp_path, db, later,
                   measure=lambda video: measured.append(video.name) or _sized(832, 480, 4.0)(video))
    phone.watch()

    later.run()
    phone.write()

    assert (measured, db.get_generation("o1")["video_seconds"], later.waiting) == (
        ["scene one.mp4"], 4.0, [])


def test_a_running_time_and_a_size_the_gallery_holds_are_never_measured_again(
        tmp_path):
    db, library = Database(tmp_path / "gallery.db"), tmp_path / "library"
    _outside(db, "o1", _enhanced(library, "scene one.mp4"), video_seconds=600.0)
    _made_here(db, "m1", "wan22_i2v_00001_.mp4", video_resolution="832x480",
               video_aspect_ratio="16:9")
    _enhanced_flick(library, "wan22_i2v_00001_-audio.mp4")

    def never(video):
        raise AssertionError(f"{video.name} has no need to be measured")

    _phone(tmp_path, db, measure=never).write()

    assert sorted(record["video"]["type"] for record in _written(tmp_path).values()) == [
        "full_length", "genau_flick"]


def test_a_video_whose_running_time_cannot_be_read_is_full_length(tmp_path):
    db, library = Database(tmp_path / "gallery.db"), tmp_path / "library"
    _outside(db, "o1", write_mp4(_enhanced(library, "scene one.mp4")))
    _outside(db, "o2", _enhanced(library, "scene two.mp4"))

    PhoneRecords(db, write_into=tmp_path / "warm_gun", library=library).write()

    assert {place.rsplit("/", 1)[-1]: record["video"]["type"]
            for place, record in _written(tmp_path).items()} == {
        "scene one.mp4": "excerpt", "scene two.mp4": "full_length"}


def _the_library_in(tmp_path, monkeypatch) -> Path:
    settings = haglio_settings.example_inside(tmp_path)
    written = tmp_path / "haglio_settings.json"
    written.write_text(json.dumps(settings), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(written))
    return Path(settings["library_root"])


def test_where_the_library_has_no_folder_for_warm_gun_there_is_nowhere_to_write(tmp_path, monkeypatch):
    _the_library_in(tmp_path, monkeypatch)
    later = _Later()

    PhoneRecords.of_this_library(Database(tmp_path / "gallery.db"), preview=False,
                                 later=later).watch()

    assert later.waiting == []


def test_the_phones_file_goes_among_warm_guns_own_data_and_never_among_the_items_records(tmp_path, monkeypatch):
    library = _the_library_in(tmp_path, monkeypatch)
    (library / "app_data" / "warm_gun").mkdir(parents=True)
    (library / "metadata").mkdir()

    PhoneRecords.of_this_library(Database(tmp_path / "gallery.db"), preview=False).write()

    assert sorted(path.relative_to(library).as_posix() for path in library.rglob("*.json")) == [
        "app_data/warm_gun/gallery_records.json", "app_data/warm_gun/video_names_and_groups.json"]


def test_with_nowhere_to_write_a_write_writes_nothing(tmp_path):
    db = Database(tmp_path / "gallery.db")

    assert PhoneRecords(db, write_into=None, library=tmp_path / "library").write() == 0


def test_left_to_itself_the_first_write_runs_on_a_thread_of_its_own(tmp_path):
    db, written_on = Database(tmp_path / "gallery.db"), []
    done = threading.Event()
    phone = PhoneRecords(db, write_into=tmp_path / "warm_gun",
                         library=tmp_path / "library")
    phone.write = lambda: (written_on.append(threading.current_thread()), done.set())

    phone.watch()

    assert done.wait(timeout=10)
    assert written_on != [threading.current_thread()]


def test_a_video_made_here_is_opened_once_for_its_size_and_its_running_time_together(tmp_path):
    db, library, opened = Database(tmp_path / "gallery.db"), tmp_path / "library", []
    _made_here(db, "m1", "wan22_i2v_00001_.mp4")
    _enhanced_flick(library, "wan22_i2v_00001_-audio.mp4")
    _enhanced(library, "wan22_i2v_00001__topaz.mp4")
    phone = _phone(tmp_path, db,
                   measure=lambda video: opened.append(video.name) or _sized(480, 832, 4.0)(video))

    phone.write()
    phone.write()

    row = db.get_generation("m1")
    assert (len(opened), row["video_resolution"], row["video_aspect_ratio"], row["video_seconds"]) == (
        1, "480x832", "9:16", 4.0)
    assert {(record["video"]["resolution"], record["video"]["aspect_ratio"])
            for record in _written(tmp_path).values()} == {("480x832", "9:16")}


def test_the_phones_records_list_the_videos_folders_rather_than_asking_after_each_video(
        tmp_path, monkeypatch):
    db, library = Database(tmp_path / "gallery.db"), tmp_path / "library"
    for n in range(4):
        _outside(db, f"o{n}", _enhanced(library, f"scene {n}.mp4"))
    asked = []
    real = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda path: (
        asked.append(path.name) if path.suffix == ".mp4" else None) or real(path))

    records = records_for_the_phone(db.list_generations(), library, measured=_lasting(5.0))

    assert len(records) == 4
    assert asked == []


def test_the_phones_file_lists_what_plays_from_the_library_the_settings_name(tmp_path, monkeypatch):
    listed = []
    monkeypatch.setattr(PhoneRecords, "__init__", lambda self, db, **where: listed.append(where["library"]) or None)

    PhoneRecords.of_this_library(Database(tmp_path / "gallery.db"), preview=False)

    assert listed == [config.LIBRARY_ROOT]
