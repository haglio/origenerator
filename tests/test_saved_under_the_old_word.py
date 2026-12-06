from __future__ import annotations

from origenerator import action_drawings, places_backfill
from origenerator.config import LIBRARY_STATE_DIR, STATE_DIR
from origenerator.saved_under_the_old_word import OLD_AND_NEW, move_to_their_new_names


def test_a_folder_saved_under_the_old_word_is_moved_whole_to_its_new_name(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    (old / "state-one.png").write_bytes(b"drawn")

    move_to_their_new_names(((old, new),))

    assert (not old.exists(), (new / "state-one.png").read_bytes()) == (True, b"drawn")


def test_a_folder_whose_new_name_is_already_there_adds_only_what_the_new_one_lacks(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "state-one.png").write_bytes(b"older")
    (old / "state-two.png").write_bytes(b"only here")
    (new / "state-one.png").write_bytes(b"newer")

    move_to_their_new_names(((old, new),))

    assert ({path.name: path.read_bytes() for path in new.iterdir()}, old.exists()) == (
        {"state-one.png": b"newer", "state-two.png": b"only here"}, False)


def test_a_file_saved_under_the_old_word_is_moved_and_a_newer_one_is_kept(tmp_path):
    moved, kept = tmp_path / "moved.json", tmp_path / "kept.json"
    (tmp_path / "old moved.json").write_text("[1]", encoding="utf-8")
    (tmp_path / "old kept.json").write_text("[2]", encoding="utf-8")
    kept.write_text("[3]", encoding="utf-8")

    move_to_their_new_names(((tmp_path / "old moved.json", moved), (tmp_path / "old kept.json", kept)))

    assert (moved.read_text(encoding="utf-8"), kept.read_text(encoding="utf-8"),
            sorted(path.name for path in tmp_path.iterdir())) == (
        "[1]", "[3]", ["kept.json", "moved.json"])


def test_nothing_saved_under_the_old_word_moves_nothing(tmp_path):
    move_to_their_new_names(((tmp_path / "old", tmp_path / "new"),))

    assert list(tmp_path.iterdir()) == []


def test_the_drawings_and_the_record_of_images_being_looked_over_are_what_moves():
    assert {new: old.parent for old, new in OLD_AND_NEW} == {
        action_drawings.DRAWINGS_DIR: LIBRARY_STATE_DIR,
        action_drawings.OWN_DRAWINGS_DIR: STATE_DIR,
        places_backfill.RECORD: LIBRARY_STATE_DIR}
