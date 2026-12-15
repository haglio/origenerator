from __future__ import annotations

import json
import os

from PIL import Image

from origenerator import ai_video_records, config, gallery_contract
from origenerator.db import Database
from origenerator.generation_state import GenerationSource
from origenerator.outside_videos import Places
from tests.children import run_python
from tests.library_items import file_an_item


def _places(tmp_path) -> Places:
    return Places(library=tmp_path, frames_dir=tmp_path / "frames", thumb_dir=tmp_path / "thumbs")


def _filed(places: Places, name: str = "c1_topaz.mp4"):
    return file_an_item(places.library, "enhanced", name, category="external_site", subcategory="a-site")


def _outside(db, prompt_id: str, video) -> None:
    db.insert_rows([{"prompt_id": prompt_id, "source": GenerationSource.OUTSIDE,
                     "workflow_name": "outside:a-site", "workflow_version": "outside",
                     "status": "completed", "params_json": "{}", "workflow_json": "{}",
                     "output_files": json.dumps([{"filename": video.name,
                                                  "library_path": str(video)}])}])


def _json_file(tmp_path, name: str, value) -> str:
    path = tmp_path / name
    path.write_text(json.dumps(value), encoding="utf-8")
    return str(path)


class _Phone:
    def __init__(self):
        self.written = []

    def of(self, db):
        self.db = db
        return self

    def write(self):
        self.written.append(self.db.path)


def _run(tmp_path, capsys, *argv, logged_to=None, phone=None,
         scan_non_ai=lambda _db: None) -> dict:
    logged_to = [] if logged_to is None else logged_to
    assert ai_video_records.main(list(argv), db_path=tmp_path / "origenerator.db",
                                 places=lambda: _places(tmp_path),
                                 grab=lambda _path: Image.new("RGB", (64, 96)),
                                 log_to=lambda *where: logged_to.append(where),
                                 phone_records=(phone or _Phone()).of,
                                 scan_non_ai=scan_non_ai) == 0
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_every_verb_rewrites_the_phones_file_from_the_gallery_it_changed(tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video = _filed(_places(tmp_path))
    _outside(db, "o1", video)
    phone = _Phone()

    _run(tmp_path, capsys, "favorite", "--video", str(video), "--on", phone=phone)

    assert phone.written == [tmp_path / "origenerator.db"]


def _the_gallery(tmp_path) -> Database:
    return Database(tmp_path / "origenerator.db")


def test_a_site_record_lands_on_its_videos_row(tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video = _filed(_places(tmp_path))
    _outside(db, "o1", video)
    record = {"video": {"prompt": "a slow walk on the shore", "action": "Wave"},
              "web_url": "https://example.com/watch/1"}

    said = _run(tmp_path, capsys, "record", "--video", str(video),
                "--record", _json_file(tmp_path, "record.json", record))

    row = db.get_generation("o1")
    assert said == {"done": 1, "no_row": 0}
    assert (row["positive_prompt"], row["action"], row["web_url"]) == (
        "a slow walk on the shore", "Wave", "https://example.com/watch/1")


def test_a_site_record_of_a_video_with_no_row_brings_it_in(tmp_path, capsys):
    video = _filed(_places(tmp_path))

    said = _run(tmp_path, capsys, "record", "--video", str(video),
                "--record", _json_file(tmp_path, "record.json", {"video": {"prompt": "a run"}}))

    assert said == {"done": 1, "no_row": 0}
    assert [row["positive_prompt"] for row in _the_gallery(tmp_path).list_generations()
            if row["source"] == GenerationSource.OUTSIDE] == ["a run"]


def test_a_site_record_of_a_video_that_cannot_come_in_is_counted_as_having_no_row(
        tmp_path, capsys):
    elsewhere = tmp_path / "elsewhere" / "c1_topaz.mp4"

    said = _run(tmp_path, capsys, "record", "--video", str(elsewhere),
                "--record", _json_file(tmp_path, "record.json", {}))

    assert said == {"done": 0, "no_row": 1}


def test_watch_totals_land_on_each_videos_row_and_a_video_with_none_is_counted(tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video = _filed(_places(tmp_path))
    _outside(db, "o1", video)
    totals = {str(video): {"completions": 3, "skips": 1, "locks": 2},
              str(tmp_path / "gone.mp4"): {"completions": 1}}

    said = _run(tmp_path, capsys, "watched", "--totals", _json_file(tmp_path, "totals.json", totals))

    row = db.get_generation("o1")
    assert said == {"done": 1, "no_row": 1, "changed": 1}
    assert (row["watch_completions"], row["watch_skips"], row["watch_locks"]) == (3, 1, 2)


def test_two_copies_of_one_video_add_their_counts_on_its_row_once(tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video = _filed(_places(tmp_path))
    _outside(db, "o1", video)
    copy = tmp_path / "genau" / video.name
    copy.parent.mkdir(parents=True)
    copy.write_bytes(b"not really a video")
    totals = {str(video): {"completions": 5, "skips": 2, "locks": 0},
              str(copy): {"completions": 0, "skips": 0, "locks": 0}}

    said = _run(tmp_path, capsys, "watched", "--totals", _json_file(tmp_path, "totals.json", totals))
    said_again = _run(tmp_path, capsys, "watched", "--totals", _json_file(tmp_path, "totals.json", totals))

    row = db.get_generation("o1")
    assert (row["watch_completions"], row["watch_skips"]) == (5, 2)
    assert (said["changed"], said_again["changed"]) == (1, 0)


def test_watch_totals_for_many_videos_read_the_gallery_once(tmp_path, capsys, monkeypatch):
    _the_gallery(tmp_path)
    reads = []
    listed = Database.list_generations
    monkeypatch.setattr(Database, "list_generations",
                        lambda self: reads.append(1) or listed(self))
    totals = {str(tmp_path / f"v{n}.mp4"): {"completions": 1} for n in range(3)}

    _run(tmp_path, capsys, "watched", "--totals", _json_file(tmp_path, "totals.json", totals))

    assert len(reads) == 1


def test_the_phones_favorite_goes_on_and_comes_off(tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video = _filed(_places(tmp_path))
    _outside(db, "o1", video)

    on = _run(tmp_path, capsys, "favorite", "--video", str(video), "--on")
    favorite = db.get_generation("o1")["favorite"]
    off = _run(tmp_path, capsys, "favorite", "--video", str(video), "--off")

    assert (on, favorite, off, db.get_generation("o1")["favorite"]) == (
        {"done": 1, "no_row": 0}, 1, {"done": 1, "no_row": 0}, 0)


def test_an_upscales_provenance_lands_on_the_row_of_the_video_it_upscaled(tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video = _filed(_places(tmp_path))
    _outside(db, "o1", video)
    provenance = {"app": "an-upscaler", "model": "made-up"}

    said = _run(tmp_path, capsys, "upscaled", "--video", str(video),
                "--provenance", _json_file(tmp_path, "provenance.json", provenance))

    assert said == {"done": 1, "no_row": 0}
    assert json.loads(db.get_generation("o1")["upscale_provenance"]) == provenance


def test_a_favorite_keeps_the_page_it_was_made_on_and_loses_none_coming_off(tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video = _filed(_places(tmp_path))
    _outside(db, "o1", video)

    _run(tmp_path, capsys, "favorite", "--video", str(video), "--on", "--page", "https://example.com/watch/1")
    _run(tmp_path, capsys, "favorite", "--video", str(video), "--off")

    assert db.get_generation("o1")["web_url"] == "https://example.com/watch/1"


def test_a_favorite_of_a_non_ai_video_not_yet_in_the_gallery_brings_it_in_first(tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video, its_namesake = tmp_path / "video one.mp4", tmp_path / "elsewhere" / "video one.mp4"
    video.write_bytes(b"video")
    _outside(db, "n0", its_namesake)

    said = _run(tmp_path, capsys, "favorite", "--video", str(video), "--on",
                scan_non_ai=lambda gallery: _outside(gallery, "n1", video))

    assert (said, db.get_generation("n1")["favorite"], db.get_generation("n0")["favorite"]) == (
        {"done": 1, "no_row": 0}, 1, 0)


def test_a_favorite_for_a_video_with_no_row_is_counted_as_having_none(tmp_path, capsys):
    said = _run(tmp_path, capsys, "favorite", "--video", str(tmp_path / "gone.mp4"), "--on")

    assert said == {"done": 0, "no_row": 1}


def test_the_command_writes_its_log_where_the_app_writes_its_own(tmp_path, capsys):
    logged_to = []

    _run(tmp_path, capsys, "favorite", "--video", str(tmp_path / "gone.mp4"), "--off",
         logged_to=logged_to)

    assert logged_to == [("", config.STATE_DIR / "origenerator.log")]


def test_the_command_the_document_names_answers_in_its_last_line_when_evolver_runs_it(tmp_path):
    interpreter, *arguments = gallery_contract.declaration()["records_command"]

    answered = run_python([*arguments, "favorite", "--video", str(tmp_path / "gone.mp4"), "--on"],
                          env={**os.environ, "ORIGENERATOR_STATE_DIR": str(tmp_path)})

    assert interpreter == ".venv/Scripts/python.exe"
    assert answered.returncode == 0, answered.stderr
    assert json.loads(answered.stdout.strip().splitlines()[-1]) == {"done": 0, "no_row": 1}


def test_the_command_the_document_names_for_one_rewrite_of_the_phones_file_answers_evolver(
        tmp_path):
    interpreter, *arguments = gallery_contract.declaration()["phones_file_command"]

    answered = run_python(arguments, env={**os.environ, "ORIGENERATOR_STATE_DIR": str(tmp_path)})

    assert interpreter == ".venv/Scripts/python.exe"
    assert answered.returncode == 0, answered.stderr
    assert json.loads(answered.stdout.strip().splitlines()[-1]) == {"done": 0, "no_row": 0}


def test_where_the_library_has_no_folder_for_warm_gun_the_phones_file_is_written_nowhere(tmp_path):
    assert ai_video_records.this_librarys_phone_records(_the_gallery(tmp_path)).write() == 0


def test_a_flick_turned_over_in_genau_is_turned_over_on_its_row_and_back(tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video = _filed(_places(tmp_path))
    _outside(db, "o1", video)

    on = _run(tmp_path, capsys, "flipped", "--video", str(video), "--on")
    flipped = db.get_generation("o1")["genau_flipped"]
    off = _run(tmp_path, capsys, "flipped", "--video", str(video), "--off")

    assert (on, flipped, off, db.get_generation("o1")["genau_flipped"]) == (
        {"done": 1, "no_row": 0}, 1, {"done": 1, "no_row": 0}, 0)


def test_the_watch_totals_of_many_videos_are_written_in_one_go_and_only_when_they_moved(
        tmp_path, capsys, monkeypatch):
    db = _the_gallery(tmp_path)
    videos = [_filed(_places(tmp_path), f"c{n}_topaz.mp4") for n in range(4)]
    for n, video in enumerate(videos):
        _outside(db, f"o{n}", video)
    totals = {str(video): {"completions": 2, "skips": 1, "locks": 0} for video in videos}
    monkeypatch.setattr(Database, "set_watch_counts",
                        lambda *_a: (_ for _ in ()).throw(AssertionError("one video at a time")))

    said = _run(tmp_path, capsys, "watched", "--totals", _json_file(tmp_path, "w.json", totals))
    version = _the_gallery(tmp_path).library_version()
    said_again = _run(tmp_path, capsys, "watched", "--totals", _json_file(tmp_path, "w.json", totals))

    assert said == {"done": 4, "no_row": 0, "changed": 4}
    assert said_again == {"done": 4, "no_row": 0, "changed": 0}
    assert [row["watch_completions"] for row in _the_gallery(tmp_path).list_generations()] == [2] * 4
    assert _the_gallery(tmp_path).library_version() == version


def test_a_verb_told_to_leave_the_phones_file_leaves_it_for_one_rewrite_at_the_end(
        tmp_path, capsys):
    db = _the_gallery(tmp_path)
    video = _filed(_places(tmp_path))
    _outside(db, "o1", video)
    phone = _Phone()

    _run(tmp_path, capsys, "favorite", "--video", str(video), "--on",
         "--leave-the-phones-file", phone=phone)
    left = list(phone.written)
    _run(tmp_path, capsys, "phones_file", phone=phone)

    assert left == []
    assert phone.written == [tmp_path / "origenerator.db"]
