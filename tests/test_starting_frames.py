from __future__ import annotations

import json

from PIL import Image

from origenerator import gallery, starting_frames
from origenerator.generation_state import GenerationSource, in_sight
from origenerator.starting_frames import FrameFolders
from tests.places_support import places_in
from tests.real_db import database_in


def _video(tmp_path, prompt_id, workflow_name):
    file = tmp_path / "videos" / f"{prompt_id}.mp4"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"not really a video")
    return {"prompt_id": prompt_id, "workflow_name": workflow_name, "status": "completed",
            "output_files": json.dumps([{"filename": file.name, "library_path": str(file)}])}


def _give(db, tmp_path):
    return starting_frames.give_starting_frames(
        db, places_in(tmp_path), FrameFolders(tmp_path / "frames", tmp_path / "thumbs"),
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


def _frame_at(index):
    return Image.new("RGB", (64, 96), (index, 0, 0)) if index < 120 else None


def _keep(db, tmp_path, video_id, index):
    return starting_frames.keep_a_frame(
        db, video_id, index, _frame_at, FrameFolders(tmp_path / "frames", tmp_path / "thumbs"))


def test_a_picked_frame_of_any_video_is_kept_as_an_image_out_of_sight(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path, "video-one", "wan22_i2v")])

    frame = _keep(db, tmp_path, "video-one", 78)

    [kept] = _frames(db)
    assert kept["prompt_id"] == frame["prompt_id"]
    assert not in_sight(kept)
    assert starting_frames.frame_taken_from(kept) == ("video-one", 78)


def test_picking_the_same_frame_again_gives_back_the_frame_already_kept(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path, "video-one", "wan22_i2v")])
    first = _keep(db, tmp_path, "video-one", 78)

    assert _keep(db, tmp_path, "video-one", 78)["prompt_id"] == first["prompt_id"]
    assert len(_frames(db)) == 1


def test_a_frame_past_the_videos_end_is_not_kept(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path, "video-one", "wan22_i2v")])

    assert _keep(db, tmp_path, "video-one", 500) is None
    assert _frames(db) == []


def test_a_starting_frame_is_taken_from_its_video_at_no_frame_picked(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path, "from-words", "wan22_t2v")])
    _give(db, tmp_path)

    [frame] = _frames(db)

    assert starting_frames.frame_taken_from(frame) == ("from-words", None)


def test_the_workflow_that_made_a_picked_frame_is_its_videos(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path, "video-one", "wan22_i2v")])
    frame = _keep(db, tmp_path, "video-one", 3)

    made = starting_frames.workflows_that_made(
        [frame], lambda ids: {i: db.get_generation(i) for i in ids})

    assert made == ["wan22_i2v"]


def test_a_starting_frame_brought_in_with_a_sites_video_is_taken_from_that_video():
    frame = {"source": GenerationSource.STARTING_FRAME, "workflow_name": "outside image:site",
             "output_files": json.dumps([{"filename": "site-video.jpg"}])}

    assert starting_frames.frame_taken_from(frame) == ("site-video", None)


def test_a_video_no_model_made_is_given_a_starting_frame_so_combine_takes_it(tmp_path):
    video = {**_video(tmp_path, "sample-cut", "non-ai:sample studio"), "source": GenerationSource.NON_AI}
    db = database_in(tmp_path, [video])

    _give(db, tmp_path)

    rows = db.list_generations()
    assert gallery.image_lent_by("sample-cut", db.get_generation, gallery.start_frame_index(rows)) is not None
