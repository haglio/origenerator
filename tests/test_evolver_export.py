from __future__ import annotations

from pathlib import Path

import pytest

from origenerator import evolver_export
from origenerator.evolver_export import EvolverInbox

FILED = "videos/2D/{}/AI/origenerator/example_workflow"


def _an_original(library: Path, name: str = "made_00001.mp4") -> Path:
    video = library / "items/originals" / FILED.format("portrait") / name
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    return video


def test_a_sent_video_is_copied_to_its_own_place_among_the_inbox_with_no_orientation_named(tmp_path):
    video = _an_original(tmp_path)

    landed = EvolverInbox().hand_over(video)

    assert landed == tmp_path / "items/inbox" / FILED.format("unspecified_geometry") / "made_00001.mp4"
    assert landed.read_bytes() == b"video"
    assert video.is_file()


def test_a_sent_video_wears_a_half_written_copys_name_until_it_is_whole(tmp_path, monkeypatch):
    video, seen = _an_original(tmp_path), []
    real_copy = evolver_export.shutil.copy2

    def spy_copy(source, dest):
        seen.append((Path(dest).name, sorted(Path(dest).parent.iterdir())))
        return real_copy(source, dest)

    monkeypatch.setattr(evolver_export.shutil, "copy2", spy_copy)

    landed = EvolverInbox().hand_over(video)

    assert seen == [("made_00001.partial.mp4", [])]
    assert list(landed.parent.iterdir()) == [landed]


def test_a_copy_that_fails_leaves_nothing_of_the_send_in_the_inbox(tmp_path, monkeypatch):
    video = _an_original(tmp_path)

    def half_a_copy(_source, dest):
        Path(dest).write_bytes(b"vi")
        raise OSError("the disk is full")

    monkeypatch.setattr(evolver_export.shutil, "copy2", half_a_copy)

    with pytest.raises(OSError, match="the disk is full"):
        EvolverInbox().hand_over(video)

    assert [left for left in (tmp_path / "items/inbox").rglob("*") if left.is_file()] == []


def test_a_second_send_of_a_video_still_waiting_leaves_the_one_copy(tmp_path):
    video = _an_original(tmp_path)

    first = EvolverInbox().hand_over(video)
    second = EvolverInbox().hand_over(video)

    assert first == second
    assert [waiting.name for waiting in first.parent.iterdir()] == ["made_00001.mp4"]


def test_a_video_filed_nowhere_in_the_library_is_refused(tmp_path):
    loose = tmp_path / "made_00001.mp4"
    loose.write_bytes(b"video")

    with pytest.raises(ValueError, match="not filed in the library"):
        EvolverInbox().hand_over(loose)
