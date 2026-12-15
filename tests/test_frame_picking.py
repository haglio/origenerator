from __future__ import annotations

import json
from typing import ClassVar

from PIL import Image
from PySide6.QtWidgets import QDialog

from origenerator.gallery.frames_taken import frame_taken_from
from origenerator.gui import frame_picking
from origenerator.starting_frames import FrameFolders
from tests.places_support import places_in
from tests.real_db import database_in


class _Frames:
    count, fps = 50, 25.0

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        pass

    def frame_at(self, index):
        return Image.new("RGB", (40, 24), (index, 0, 0))


class _Window:
    opened: ClassVar[list] = []
    answer: ClassVar[QDialog.DialogCode] = QDialog.DialogCode.Rejected

    def __init__(self, frames, name, *, at, parent=None):
        _Window.opened.append((name, at, frames.path.name))
        self.index = 17

    def exec(self):
        return _Window.answer


def _video(tmp_path):
    file = tmp_path / "videos" / "video-one.mp4"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"not really a video")
    return {"prompt_id": "video-one", "workflow_name": "wan22_i2v", "status": "completed",
            "output_files": json.dumps([{"filename": file.name, "library_path": str(file)}])}


def _pick(tmp_path, db, answer, at=0):
    _Window.opened, _Window.answer = [], answer
    return frame_picking.pick_a_frame(
        None, db, "video-one", "5E1F02A9 004", at=at, places=places_in(tmp_path),
        folders=FrameFolders(tmp_path / "frames", tmp_path / "thumbs"),
        frames=_Frames, opens=_Window)


def test_the_frame_picked_is_kept_and_given_back(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path)])

    frame = _pick(tmp_path, db, QDialog.DialogCode.Accepted, at=4)

    assert _Window.opened == [("5E1F02A9 004", 4, "video-one.mp4")]
    assert frame_taken_from(frame) == ("video-one", 17)
    assert db.get_generation(frame["prompt_id"]) is not None


def test_canceling_keeps_no_frame(tmp_path):
    db = database_in(tmp_path, [_video(tmp_path)])

    assert _pick(tmp_path, db, QDialog.DialogCode.Rejected) is None
    assert len(db.list_generations()) == 1


def test_a_frame_named_after_no_video_has_no_video_behind_it():
    image = {"prompt_id": "image-one", "source": "starting_frame",
             "output_files": json.dumps([{"filename": "image-one.jpg"}])}

    assert frame_picking.video_behind(image, {"image-one": image}.get) is None


def test_a_frame_named_after_its_video_has_that_video_behind_it():
    video = {"prompt_id": "video-one", "output_files": json.dumps([{"filename": "v.mp4"}])}
    frame = {"prompt_id": "frame-one", "source": "starting_frame",
             "output_files": json.dumps([{"filename": "video-one frame 3.jpg"}])}

    assert frame_picking.video_behind(frame, {"video-one": video}.get) == "video-one"
