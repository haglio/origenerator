from __future__ import annotations

import json

from PIL import Image

from origenerator import gallery, starting_frames
from origenerator.generation_state import GenerationSource
from origenerator.output_places import OutputPlaces
from origenerator.starting_frames import FrameFolders
from tests.real_db import database_in


def _video(tmp_path, prompt_id, workflow_name):
    file = tmp_path / "videos" / f"{prompt_id}.mp4"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"not really a video")
    return {"prompt_id": prompt_id, "workflow_name": workflow_name, "status": "completed",
            "output_files": json.dumps([{"filename": file.name, "library_path": str(file)}])}


def _give(db, tmp_path):
    return starting_frames.give_starting_frames(
        db, OutputPlaces.in_one_folder(tmp_path), FrameFolders(tmp_path / "frames", tmp_path / "thumbs"),
        grab=lambda _path: Image.new("RGB", (64, 96)))


def _frames(db):
    return [row for row in db.list_generations()
            if row["source"] == GenerationSource.STARTING_FRAME]


def test_only_a_video_made_from_words_alone_is_given_a_starting_frame(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path, "from-words", "wan22_t2v"),
                                _video(tmp_path, "from-an-image", "wan22_i2v")])

    _give(db, tmp_path)

    [frame] = _frames(db)
    assert json.loads(frame["output_files"])[0]["filename"] == "from-words.jpg"


def test_giving_starting_frames_again_gives_none_twice(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path, "from-words", "wan22_t2v")])
    _give(db, tmp_path)

    assert _give(db, tmp_path) == 0
    assert len(_frames(db)) == 1


def test_a_starting_frame_is_never_made_again_as_an_image_of_its_own(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path, "from-words", "wan22_t2v")])
    _give(db, tmp_path)
    rows = db.list_generations()

    video = db.get_generation("from-words")

    assert gallery.source_image_id_in(video, gallery.start_frame_index(rows)) is not None
    assert gallery.rebuildable_source_image_id_in(video, gallery.start_frame_index(rows)) is None
