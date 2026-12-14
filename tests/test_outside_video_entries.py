from __future__ import annotations

import json
import os
from pathlib import Path

from origenerator import config, gallery_contract, outside_video_entries
from origenerator.db import Database
from origenerator.generation_state import GenerationSource
from origenerator.non_ai_videos import NonAiPlaces
from origenerator.outside_videos import Places
from tests.children import run_python
from tests.library_items import item_place
from tests.media_files import write_mp4


def _places(tmp_path) -> Places:
    return Places(library=tmp_path, frames_dir=tmp_path / "frames", thumb_dir=tmp_path / "thumbs")


def _a_sites_video(places: Places) -> Path:
    return write_mp4(item_place(places.library, "enhanced", "scene one_topaz.mp4",
                                category="external_site", subcategory="a-site"))


def _the_command(tmp_path, places: Places | None, logged_to: list | None = None, *,
                 non_ai: NonAiPlaces | None = None) -> int:
    logged_to = [] if logged_to is None else logged_to
    return outside_video_entries.main(tmp_path / "origenerator.db", places=lambda: places,
                                      non_ai=lambda: non_ai,
                                      log_to=lambda *where: logged_to.append(where))


def _outside_videos(tmp_path) -> list[dict]:
    return [row for row in Database(tmp_path / "origenerator.db").list_generations()
            if row["source"] == GenerationSource.OUTSIDE and "library_path" in row["output_files"]]


def test_the_command_evolver_runs_writes_an_entry_for_a_video_evolver_filed_and_says_how_many(
        tmp_path, capsys):
    places = _places(tmp_path)
    filed = _a_sites_video(places)

    assert _the_command(tmp_path, places) == 0

    assert json.loads(capsys.readouterr().out) == {"brought_in": 1}
    [video] = _outside_videos(tmp_path)
    assert json.loads(video["output_files"])[0]["library_path"] == str(filed)


def test_the_command_evolver_runs_brings_in_the_non_ai_videos_too(tmp_path, capsys):
    non_ai = NonAiPlaces(tmp_path, tmp_path / "thumbs", tmp_path / "sessions")
    write_mp4(item_place(tmp_path, "originals", "video one.mp4", intelligence="non_AI", category="full"))

    assert _the_command(tmp_path, None, non_ai=non_ai) == 0

    assert json.loads(capsys.readouterr().out) == {"brought_in": 1}
    assert [row["source"] for row in Database(tmp_path / "origenerator.db").list_generations()
            ] == [GenerationSource.NON_AI]


def test_the_command_run_again_writes_nothing_twice(tmp_path, capsys):
    places = _places(tmp_path)
    _a_sites_video(places)
    _the_command(tmp_path, places)
    capsys.readouterr()

    assert _the_command(tmp_path, places) == 0

    assert json.loads(capsys.readouterr().out) == {"brought_in": 0}
    assert len(_outside_videos(tmp_path)) == 1


def test_with_no_evolver_beside_this_app_the_command_writes_nothing(tmp_path, capsys):
    assert _the_command(tmp_path, None) == 0

    assert json.loads(capsys.readouterr().out) == {"brought_in": 0}
    assert Database(tmp_path / "origenerator.db").list_generations() == []


def test_the_command_writes_its_log_where_the_app_writes_its_own(tmp_path):
    logged_to = []

    _the_command(tmp_path, None, logged_to)

    assert logged_to == [("", config.STATE_DIR / "origenerator.log")]


def test_the_command_the_document_names_answers_in_its_last_line_when_evolver_runs_it(tmp_path):
    interpreter, *arguments = gallery_contract.declaration()["outside_video_entries_command"]

    answered = run_python(arguments, env={**os.environ, "ORIGENERATOR_STATE_DIR": str(tmp_path)})

    assert interpreter == ".venv/Scripts/python.exe"
    assert answered.returncode == 0, answered.stderr
    assert json.loads(answered.stdout.strip().splitlines()[-1]) == {"brought_in": 0}
    assert (tmp_path / "origenerator.log").is_file()


def test_the_command_evolver_runs_marks_the_upscales_filed_for_our_own_videos(
        tmp_path, monkeypatch):
    marked = []
    monkeypatch.setattr(outside_video_entries, "mark_own_upscales",
                        lambda db: marked.append(db.path))

    _the_command(tmp_path, None)

    assert marked == [tmp_path / "origenerator.db"]
