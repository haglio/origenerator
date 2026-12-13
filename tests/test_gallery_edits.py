from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from app_support.testing import (
    give_the_trash_a_place_in_pcloud,
    link_the_vr_videos_to_pcloud,
    no_wait_for_a_held_file,
)
from PIL import Image

import origenerator.trash as trash_mod
from origenerator.db import Database, NewGeneration
from origenerator.gallery import enhancement_versions, is_enhanced_row
from origenerator.gallery_edits import (
    GalleryEdits,
    GalleryEnvironment,
    where_other_versions_are_kept,
)
from origenerator.output_places import OutputPlaces
from origenerator.trash import Genau, KeptBesideItsTrash, Kino, TheLibrarysStages, Trash
from origenerator.trash_collection import trash_items
from origenerator.workflows.non_ai import non_ai_workflow


def _completed_row(db, output_dir, pid, file, *, thumb_dir=None):
    subfolder, _, filename = file.rpartition("/")
    db.insert_generation(NewGeneration(
        prompt_id=pid, workflow_name="sdxl_t2i", workflow_version="v002",
        params_json="{}", workflow_json="{}",
    ))
    file_path = output_dir / subfolder / filename
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(b"data")

    thumb_path = None
    if thumb_dir is not None:
        thumb_dir.mkdir(parents=True, exist_ok=True)
        thumb_path = thumb_dir / f"{pid}.jpg"
        thumb_path.write_bytes(b"thumb")

    db.update_generation(
        pid, status="completed",
        output_files=json.dumps([{"filename": filename, "subfolder": subfolder}]),
        thumbnail_path=str(thumb_path) if thumb_path else None,
    )
    return db.get_generation(pid)


def _actions(tmp_path, limit=50, release_files=None, cancel_enhancements=None, thumb_dir=None):
    db = Database(tmp_path / "test.db")
    output_dir = tmp_path / "output"
    trash = Trash(tmp_path / "trash")
    environment = GalleryEnvironment(release_files=release_files,
                                     cancel_enhancements=cancel_enhancements,
                                     thumb_dir=thumb_dir)
    return GalleryEdits(db, OutputPlaces.in_one_folder(output_dir), trash, limit=limit,
                          environment=environment), db, output_dir


def test_delete_removes_the_row_and_its_file(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")
    file_path = output_dir / "a.png"

    actions.delete_rows([row])

    assert db.get_generation("p1") is None
    assert not file_path.exists()
    assert actions.can_undo()


def test_undo_restores_the_row_and_its_file(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")
    file_path = output_dir / "a.png"
    actions.delete_rows([row])

    actions.undo()

    restored = db.get_generation("p1")
    assert restored == row
    assert file_path.exists()
    assert file_path.read_bytes() == b"data"
    assert not actions.can_undo()


def test_a_delete_whose_files_will_not_move_keeps_its_item(tmp_path, monkeypatch):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")

    def held_open(*_args, **_kwargs):
        raise PermissionError("in use")

    monkeypatch.setattr("origenerator.trash._move", held_open)

    with pytest.raises(PermissionError):
        actions.delete_rows([row])

    assert db.get_generation("p1") == row
    assert db.list_trashed() == []


def test_a_delete_stopped_by_a_held_file_puts_back_every_file_it_moved(tmp_path, monkeypatch):
    actions, db, output_dir = _actions(tmp_path)
    first = _completed_row(db, output_dir, "p1", "a.png")
    held = _completed_row(db, output_dir, "p2", "b.png")
    real_move = trash_mod.shutil.move

    def copied_then_refused(src, dest):
        if Path(src).name != "b.png":
            return real_move(src, dest)
        trash_mod.shutil.copy2(src, dest)
        raise PermissionError("in use")

    monkeypatch.setattr(trash_mod.shutil, "move", copied_then_refused)

    with no_wait_for_a_held_file(), pytest.raises(PermissionError):
        actions.delete_rows([first, held])

    assert (output_dir / "a.png").read_bytes() == b"data", (
        "the items stay in the gallery when a delete stops, so their files stay where they "
        "name them")
    assert [path for path in (tmp_path / "trash").rglob("*") if path.is_file()] == []


def test_a_version_whose_file_will_not_move_stays_listed(tmp_path, monkeypatch):
    actions, db, output_dir = _actions(tmp_path)
    row = _enhanced_row(db, output_dir)

    def held_open(*_args, **_kwargs):
        raise PermissionError("in use")

    monkeypatch.setattr("origenerator.trash._move", held_open)

    with pytest.raises(PermissionError):
        actions.delete_versions(row, ["enhanced.png"])

    assert db.get_generation("p1")["output_files"] == row["output_files"]


def test_undoing_a_delete_after_a_newer_image_took_its_name_lists_its_new_name(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    actions.delete_rows([_completed_row(db, output_dir, "p1", "alpha_t2i_00005_.png")])
    (output_dir / "alpha_t2i_00005_.png").write_bytes(b"newer")

    actions.undo()

    assert json.loads(db.get_generation("p1")["output_files"]) == [
        {"filename": "alpha_t2i_00006_.png", "subfolder": ""}]
    assert (output_dir / "alpha_t2i_00005_.png").read_bytes() == b"newer"


def test_undoing_a_delete_says_which_generation_came_back(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")
    actions.delete_rows([row])
    assert actions.undo() == "p1"


def test_undoing_a_folder_made_by_hand_moves_the_selection_nowhere(tmp_path):
    actions, _db, _out = _actions(tmp_path)
    actions.custom_collections.create("Keepers", [])
    assert actions.undo() is None


def test_undo_with_an_empty_stack_does_nothing(tmp_path):
    actions, _db, _out = _actions(tmp_path)
    assert actions.undo() is None


def test_delete_also_takes_the_video_metadata_sidecar(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "v1", "video/clip.mp4")
    sidecar = output_dir / "video" / "clip.png"
    sidecar.write_bytes(b"png")

    actions.delete_rows([row])
    assert not (output_dir / "video" / "clip.mp4").exists()
    assert not sidecar.exists(), \
        "left behind, the sidecar would come back at the next import as an image of its own"

    actions.undo()
    assert (output_dir / "video" / "clip.mp4").exists()
    assert sidecar.exists()


def test_delete_trashes_the_thumbnail_and_undo_brings_it_back(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    thumb_dir = tmp_path / "thumbs"
    row = _completed_row(db, output_dir, "p1", "a.png", thumb_dir=thumb_dir)
    thumb = thumb_dir / "p1.jpg"

    actions.delete_rows([row])
    assert not thumb.exists()

    actions.undo()
    assert thumb.exists()
    assert thumb.read_bytes() == b"thumb"


def test_delete_of_a_pending_row_without_files_is_still_undoable(tmp_path):
    actions, db, _ = _actions(tmp_path)
    db.insert_generation(NewGeneration(
        prompt_id="pend", workflow_name="sdxl_t2i", workflow_version="v002",
        params_json="{}", workflow_json="{}",
    ))
    row = db.get_generation("pend")

    actions.delete_rows([row])
    assert db.get_generation("pend") is None

    actions.undo()
    assert db.get_generation("pend") == row


def test_deleting_many_rows_undoes_as_one_step(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    rows = [
        _completed_row(db, output_dir, "p1", "a.png"),
        _completed_row(db, output_dir, "p2", "b.png"),
    ]
    actions.delete_rows(rows)
    assert db.get_generation("p1") is None
    assert db.get_generation("p2") is None

    actions.undo()
    assert db.get_generation("p1") is not None
    assert db.get_generation("p2") is not None
    assert not actions.can_undo()


def test_undo_label_describes_the_most_recent_action(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    assert actions.undo_label() is None

    actions.custom_collections.create("Keepers", [])
    assert "create folder" in actions.undo_label().lower()

    rows = [_completed_row(db, output_dir, "p1", "a.png"),
            _completed_row(db, output_dir, "p2", "b.png")]
    actions.delete_rows(rows)
    assert "2" in actions.undo_label()


def test_redo_re_applies_an_undone_delete(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")
    file_path = output_dir / "a.png"
    actions.delete_rows([row])
    actions.undo()
    assert actions.can_redo()
    assert not actions.can_undo()

    actions.redo()

    assert db.get_generation("p1") is None
    assert not file_path.exists()
    assert actions.can_undo()
    assert not actions.can_redo()


def test_a_delete_can_be_undone_and_redone_over_and_over(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")
    file_path = output_dir / "a.png"
    actions.delete_rows([row])

    for _ in range(3):
        actions.undo()
        assert db.get_generation("p1") == row
        assert file_path.exists()
        actions.redo()
        assert db.get_generation("p1") is None
        assert not file_path.exists()


def test_redo_walks_back_up_several_undos_in_order(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    first = _completed_row(db, output_dir, "p1", "a.png")
    second = _completed_row(db, output_dir, "p2", "b.png")
    actions.delete_rows([first])
    actions.delete_rows([second])
    actions.undo()
    actions.undo()

    actions.redo()
    assert db.get_generation("p1") is None
    assert db.get_generation("p2") is not None
    actions.redo()
    assert db.get_generation("p2") is None


def test_a_new_action_forks_history_and_drops_the_redo(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")
    actions.delete_rows([row])
    actions.undo()
    assert actions.can_redo()

    actions.custom_collections.create("Keepers", [])

    assert not actions.can_redo()


def test_redo_label_names_the_step_it_would_re_apply(tmp_path):
    actions, _db, _output_dir = _actions(tmp_path)
    assert actions.redo_label() is None
    assert not actions.can_redo()
    actions.custom_collections.create("Keepers", [])
    actions.undo()
    assert "create folder" in actions.redo_label().lower()


def test_redo_with_nothing_undone_is_a_noop(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")
    actions.delete_rows([row])
    actions.redo()
    assert db.get_generation("p1") is None
    assert actions.can_undo()


def test_eviction_past_the_limit_leaves_the_oldest_in_the_trash(tmp_path):
    actions, db, output_dir = _actions(tmp_path, limit=1)
    first = _completed_row(db, output_dir, "p1", "a.png")
    second = _completed_row(db, output_dir, "p2", "b.png")

    actions.delete_rows([first])
    actions.delete_rows([second])

    assert actions.undo_label() is not None
    actions.undo()
    assert db.get_generation("p2") is not None
    assert db.get_generation("p1") is None
    assert not actions.can_undo()
    assert [r["prompt_id"] for r in db.list_trashed()] == ["p1"]
    actions.restore_deleted(["p1"])
    assert db.get_generation("p1") == first
    assert (output_dir / "a.png").read_bytes() == b"data"


def test_a_delete_is_held_in_the_trash_with_the_row_it_dropped(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png", thumb_dir=tmp_path / "thumbs")

    actions.delete_rows([row])

    (held,) = db.list_trashed()
    assert held["prompt_id"] == "p1"
    assert held["row"] == row, (
        "the whole row travels to the Trash, since the item's own row is gone the moment it is "
        "deleted, rather than staying behind a flag")
    assert held["deleted_at"]
    moved = dict(held["batch"]["moves"])
    assert set(moved) == {str(output_dir / "a.png"), str(tmp_path / "thumbs" / "p1.jpg")}
    assert all(Path(dest).exists() for dest in moved.values())


def test_undoing_a_delete_takes_it_back_out_of_the_trash(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")
    actions.delete_rows([row])

    actions.undo()

    assert db.list_trashed() == []


def test_each_deleted_item_is_held_on_its_own(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    rows = [_completed_row(db, output_dir, "p1", "a.png"),
            _completed_row(db, output_dir, "p2", "b.png")]
    actions.delete_rows(rows)

    actions.restore_deleted(["p2"])

    assert db.get_generation("p2") is not None
    assert (output_dir / "b.png").exists()
    assert db.get_generation("p1") is None
    assert [r["prompt_id"] for r in db.list_trashed()] == ["p1"]


def test_restoring_returns_the_row_and_the_files_and_clears_the_record(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    thumb_dir = tmp_path / "thumbs"
    row = _completed_row(db, output_dir, "p1", "a.png", thumb_dir=thumb_dir)
    actions.delete_rows([row])

    assert actions.restore_deleted(["p1"]) == "p1"

    assert db.get_generation("p1") == row
    assert (output_dir / "a.png").read_bytes() == b"data"
    assert (thumb_dir / "p1.jpg").read_bytes() == b"thumb"
    assert db.list_trashed() == []


def test_purging_ends_the_files_and_the_record_for_good(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "a.png")
    actions.delete_rows([row])
    (held,) = db.list_trashed()
    trashed = Path(held["batch"]["moves"][0][1])
    assert trashed.exists()

    actions.purge_deleted(["p1"])

    assert not trashed.exists()
    assert not (output_dir / "a.png").exists()
    assert db.list_trashed() == []
    assert db.get_generation("p1") is None


def test_restoring_from_the_trash_is_not_an_undo_step(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    first = _completed_row(db, output_dir, "p1", "a.png")
    second = _completed_row(db, output_dir, "p2", "b.png")
    actions.delete_rows([first])
    actions.delete_rows([second])

    actions.restore_deleted(["p1"])

    assert actions.undo_label() == "Delete 1 image", \
        "undoing a restore would only delete the item again, which the user can do directly"


def test_two_rows_claiming_one_file_move_it_once_and_both_come_back(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    first = _completed_row(db, output_dir, "p1", "shared.png")
    second = _completed_row(db, output_dir, "p2", "shared.png")

    actions.delete_rows([first, second])
    actions.undo()

    assert (output_dir / "shared.png").read_bytes() == b"data"
    assert db.get_generation("p1") == first
    assert db.get_generation("p2") == second


def test_restoring_or_purging_an_item_the_trash_no_longer_holds_is_a_noop(tmp_path):
    actions, _db, _ = _actions(tmp_path)
    assert actions.restore_deleted(["never-deleted"]) is None
    actions.purge_deleted(["never-deleted"])


def test_reject_experiment_trashes_files_but_keeps_the_learning_row(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "e1", "exp.png",
                         thumb_dir=tmp_path / "thumbs")
    file_path = output_dir / "exp.png"
    thumb_path = tmp_path / "thumbs" / "e1.jpg"

    actions.reject_experiment(row)

    kept = db.get_generation("e1")
    assert kept is not None
    assert kept["experiment_verdict"] == "down"
    assert kept["output_files"] is None
    assert kept["thumbnail_path"] is None
    assert not file_path.exists()
    assert not thumb_path.exists()
    assert actions.can_undo()
    assert actions.undo_label() == "Reject experiment"


def test_delete_has_the_app_let_go_of_the_files_before_moving_them(tmp_path):
    seen = []
    actions, db, output_dir = _actions(
        tmp_path,
        release_files=lambda paths, **_: seen.append([(p, p.exists()) for p in paths]),
    )
    row = _completed_row(db, output_dir, "v1", "video/clip.mp4",
                         thumb_dir=tmp_path / "thumbs")

    actions.delete_rows([row])

    assert seen == [[(output_dir / "video" / "clip.mp4", True),
                     (tmp_path / "thumbs" / "v1.jpg", True)]]


def test_delete_stops_an_enhancement_being_made_of_what_it_takes(tmp_path):
    seen = []
    actions, db, output_dir = _actions(
        tmp_path,
        cancel_enhancements=lambda rows: seen.append(
            [(r["prompt_id"], (output_dir / "a.png").exists()) for r in rows]),
    )
    row = _completed_row(db, output_dir, "p1", "a.png")

    actions.delete_rows([row])

    assert seen == [[("p1", True)]], (
        "an enhancement can be stopped only while its input is still where ComfyUI reads it; "
        "left running it holds the queue for minutes and lands as an image with no original")


def test_rejecting_an_experiment_stops_its_enhancement_too(tmp_path):
    seen = []
    actions, db, output_dir = _actions(tmp_path, cancel_enhancements=seen.extend)
    row = _completed_row(db, output_dir, "e1", "exp.png")

    actions.reject_experiment(row)

    assert [r["prompt_id"] for r in seen] == ["e1"], \
        "an enhancement that landed would bring the rejected image back, enhanced"


def test_deleting_a_version_leaves_a_running_enhancement_alone(tmp_path):
    seen = []
    actions, db, output_dir = _actions(tmp_path, cancel_enhancements=seen.extend)

    actions.delete_versions(_enhanced_row(db, output_dir), ["enhanced.png"])

    assert seen == []


def test_deleting_a_version_lets_go_of_it_as_a_file_of_an_item_that_stays(tmp_path):
    seen = []
    actions, db, output_dir = _actions(
        tmp_path, release_files=lambda paths, **told: seen.append((list(paths), told)))

    actions.delete_versions(_enhanced_row(db, output_dir), ["enhanced.png"])

    assert seen == [([output_dir / "image" / "enhanced.png"], {"the_item_stays": True})]


def test_rejecting_an_experiment_releases_its_files_too(tmp_path):
    seen = []
    actions, db, output_dir = _actions(tmp_path, release_files=lambda paths, **_: seen.extend(paths))
    row = _completed_row(db, output_dir, "e1", "video/exp.mp4")

    actions.reject_experiment(row)

    assert seen == [output_dir / "video" / "exp.mp4"], \
        "the Experiments collection is where a rejected item is most likely on screen"


def test_rejecting_an_experiment_files_nothing_in_the_trash(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "e1", "exp.png")

    actions.reject_experiment(row)

    assert db.list_trashed() == [], "the Trash holds deleted items, and a rejected one is kept"


def test_undoing_a_rejection_returns_the_experiment_to_review(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "e1", "exp.png",
                         thumb_dir=tmp_path / "thumbs")
    actions.reject_experiment(row)

    actions.undo()

    restored = db.get_generation("e1")
    assert restored["experiment_verdict"] is None
    assert restored["output_files"] == row["output_files"]
    assert restored["thumbnail_path"] == row["thumbnail_path"]
    assert (output_dir / "exp.png").exists()
    assert (tmp_path / "thumbs" / "e1.jpg").exists()


def test_undoing_a_rejection_moves_the_selection_nowhere(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    actions.reject_experiment(_completed_row(db, output_dir, "e1", "exp.png"))

    assert actions.undo() is None, "the experiment goes back to review, which is no folder"


def test_undoing_a_rejection_after_a_newer_image_took_its_name_lists_its_new_name(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    actions.reject_experiment(_completed_row(db, output_dir, "e1", "alpha_t2i_00005_.png"))
    (output_dir / "alpha_t2i_00005_.png").write_bytes(b"newer")

    actions.undo()

    assert json.loads(db.get_generation("e1")["output_files"]) == [
        {"filename": "alpha_t2i_00006_.png", "subfolder": ""}]


def _enhanced_row(db, output_dir, pid="p1"):
    _completed_row(db, output_dir, pid, "image/base.png")
    (output_dir / "image" / "enhanced.png").write_bytes(b"better")
    db.update_generation(
        pid,
        output_files=json.dumps([
            {"filename": "enhanced.png", "subfolder": "image"},
            {"filename": "base.png", "subfolder": "image"},
        ]),
        original_files=json.dumps([{"filename": "base.png", "subfolder": "image"}]),
        enhance_history=json.dumps([
            {"filename": "enhanced.png", "params": {"enhance_scale": 2.0}},
        ]),
    )
    return db.get_generation(pid)


def test_deleting_a_version_keeps_the_generation(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _enhanced_row(db, output_dir)

    assert actions.delete_versions(row, ["enhanced.png"]) is True

    updated = db.get_generation("p1")
    assert updated is not None
    assert not (output_dir / "image" / "enhanced.png").exists()
    assert (output_dir / "image" / "base.png").exists()
    assert json.loads(updated["output_files"]) == [
        {"filename": "base.png", "subfolder": "image"}
    ]


def test_deleting_the_last_enhancement_leaves_a_plain_image(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    actions.delete_versions(_enhanced_row(db, output_dir), ["enhanced.png"])

    updated = db.get_generation("p1")
    assert updated["original_files"] is None
    assert updated["enhance_history"] is None
    assert not is_enhanced_row(updated)
    assert enhancement_versions(updated) == []


def test_deleting_the_original_keeps_the_enhancement_readable(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    actions.delete_versions(_enhanced_row(db, output_dir), ["base.png"])

    updated = db.get_generation("p1")
    (level,) = enhancement_versions(updated)
    assert level.label == "Enhancement 1/1", \
        "deleting the original to save its space leaves what is still an enhancement"
    assert level.params == {"enhance_scale": 2.0}


def test_deleting_every_version_is_refused(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _enhanced_row(db, output_dir)

    assert actions.delete_versions(row, ["enhanced.png", "base.png"]) is False, \
        "an image with no file left is a deleted item, which is the gallery's own delete"

    assert db.get_generation("p1")["output_files"] == row["output_files"]
    assert (output_dir / "image" / "enhanced.png").exists()
    assert not actions.can_undo()


def test_deleting_a_name_the_row_does_not_hold_deletes_nothing(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _enhanced_row(db, output_dir)

    assert actions.delete_versions(row, ["never_held.png"]) is False

    assert not actions.can_undo()


def test_deleting_a_version_files_nothing_in_the_trash_collection(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _enhanced_row(db, output_dir)

    actions.delete_versions(row, ["enhanced.png"])

    assert db.list_trashed() == [], "the Trash holds deleted items, and this item stays"


def test_a_versions_files_are_ended_once_its_undo_entry_falls_off_the_stack(tmp_path):
    actions, db, output_dir = _actions(tmp_path, limit=1)
    first = _enhanced_row(db, output_dir, "p1")
    (output_dir / "image" / "enhanced2.png").write_bytes(b"better")
    _completed_row(db, output_dir, "p2", "image/base2.png")
    db.update_generation(
        "p2",
        output_files=json.dumps([{"filename": "enhanced2.png", "subfolder": "image"},
                                 {"filename": "base2.png", "subfolder": "image"}]),
        original_files=json.dumps([{"filename": "base2.png", "subfolder": "image"}]))
    second = db.get_generation("p2")

    def held():
        return [path for path in (tmp_path / "trash").rglob("*") if path.is_file()]

    actions.delete_versions(first, ["enhanced.png"])
    assert len(held()) == 1
    actions.delete_versions(second, ["enhanced2.png"])

    assert len(held()) == 1


def test_deleting_the_version_a_thumbnail_shows_redraws_it_from_the_one_now_leading(tmp_path):
    thumb_dir = tmp_path / "thumbs"
    actions, db, output_dir = _actions(tmp_path, thumb_dir=thumb_dir)
    _completed_row(db, output_dir, "p1", "image/base.png", thumb_dir=thumb_dir)
    Image.new("RGB", (8, 8), (200, 0, 0)).save(output_dir / "image" / "base.png")
    (output_dir / "image" / "enhanced.png").write_bytes(b"better")
    db.update_generation(
        "p1",
        output_files=json.dumps([{"filename": "enhanced.png", "subfolder": "image"},
                                 {"filename": "base.png", "subfolder": "image"}]),
        original_files=json.dumps([{"filename": "base.png", "subfolder": "image"}]))

    actions.delete_versions(db.get_generation("p1"), ["enhanced.png"])

    with Image.open(db.get_generation("p1")["thumbnail_path"]) as thumbnail:
        red, green, _blue = thumbnail.convert("RGB").getpixel((0, 0))
    assert red > 150 > green, "the thumbnail would go on showing the version just deleted"


def test_a_thumbnail_that_cannot_be_redrawn_stays_as_it_was(tmp_path):
    thumb_dir = tmp_path / "thumbs"
    actions, db, output_dir = _actions(tmp_path, thumb_dir=thumb_dir)
    _completed_row(db, output_dir, "p1", "image/base.png", thumb_dir=thumb_dir)
    (output_dir / "image" / "enhanced.png").write_bytes(b"not an image")
    db.update_generation(
        "p1",
        output_files=json.dumps([{"filename": "enhanced.png", "subfolder": "image"},
                                 {"filename": "base.png", "subfolder": "image"}]),
        original_files=json.dumps([{"filename": "base.png", "subfolder": "image"}]))
    before = db.get_generation("p1")["thumbnail_path"]

    assert actions.delete_versions(db.get_generation("p1"), ["enhanced.png"]) is True

    assert db.get_generation("p1")["thumbnail_path"] == before


def test_undoing_a_version_delete_puts_it_back(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _enhanced_row(db, output_dir)
    actions.delete_versions(row, ["enhanced.png"])

    actions.undo()

    restored = db.get_generation("p1")
    assert restored["output_files"] == row["output_files"]
    assert restored["original_files"] == row["original_files"]
    assert restored["enhance_history"] == row["enhance_history"]
    assert (output_dir / "image" / "enhanced.png").read_bytes() == b"better"


def test_undoing_a_version_delete_after_a_newer_image_took_its_name_lists_its_new_name(
        tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    _completed_row(db, output_dir, "p1", "image/alpha_t2i_00004_.png")
    (output_dir / "image" / "alpha_t2i_00005_.png").write_bytes(b"better")
    db.update_generation(
        "p1",
        output_files=json.dumps([{"filename": "alpha_t2i_00005_.png", "subfolder": "image"},
                                 {"filename": "alpha_t2i_00004_.png", "subfolder": "image"}]),
        original_files=json.dumps([{"filename": "alpha_t2i_00004_.png", "subfolder": "image"}]),
        enhance_history=json.dumps([{"filename": "alpha_t2i_00005_.png", "params": {}}]),
    )
    actions.delete_versions(db.get_generation("p1"), ["alpha_t2i_00005_.png"])
    (output_dir / "image" / "alpha_t2i_00005_.png").write_bytes(b"newer")

    actions.undo()

    restored = db.get_generation("p1")
    assert [f["filename"] for f in json.loads(restored["output_files"])] == [
        "alpha_t2i_00006_.png", "alpha_t2i_00004_.png"]
    assert json.loads(restored["enhance_history"])[0]["filename"] == "alpha_t2i_00006_.png"
    assert (output_dir / "image" / "alpha_t2i_00005_.png").read_bytes() == b"newer"


def test_a_version_delete_leaves_the_row_thumbnail_alone(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    row = _completed_row(db, output_dir, "p1", "image/base.png",
                         thumb_dir=tmp_path / "thumbs")
    (output_dir / "image" / "enhanced.png").write_bytes(b"better")
    db.update_generation(
        "p1",
        output_files=json.dumps([
            {"filename": "enhanced.png", "subfolder": "image"},
            {"filename": "base.png", "subfolder": "image"},
        ]),
        original_files=json.dumps([{"filename": "base.png", "subfolder": "image"}]),
    )

    actions.delete_versions(db.get_generation("p1"), ["enhanced.png"])

    assert (tmp_path / "thumbs" / "p1.jpg").exists()
    assert row["thumbnail_path"] == str(tmp_path / "thumbs" / "p1.jpg")


class TestTheFoldersItWasGiven:
    def test_the_output_places_are_the_ones_it_was_built_with(self, tmp_path):
        places = OutputPlaces.in_one_folder(tmp_path / "output")
        actions = GalleryEdits(Database(tmp_path / "test.db"), places, Trash(tmp_path / "trash"))

        assert actions.places == places

    def test_the_thumbnail_folder_comes_from_the_environment_it_was_given(self, tmp_path):
        actions = GalleryEdits(
            Database(tmp_path / "test.db"), OutputPlaces.in_one_folder(tmp_path / "output"),
            Trash(tmp_path / "trash"),
            environment=GalleryEnvironment(thumb_dir=tmp_path / "thumbs"))

        assert actions.thumb_dir == tmp_path / "thumbs"

    def test_no_thumbnail_folder_is_answered_rather_than_raised(self, tmp_path):
        actions = GalleryEdits(Database(tmp_path / "test.db"), OutputPlaces.in_one_folder(tmp_path / "output"), Trash(tmp_path / "trash"))

        assert actions.thumb_dir is None


def _site_video_actions(tmp_path):
    db = Database(tmp_path / "test.db")
    kino = Kino(library=tmp_path / "upscaled", trash=tmp_path / "kino trash", own_source="origenerator")
    kino_trash = kino.trash
    actions = GalleryEdits(db, OutputPlaces.in_one_folder(tmp_path / "output"),
                           Trash(tmp_path / "trash"), environment=GalleryEnvironment(kino=kino))
    video = kino.library / "landscape" / "sample site" / "video one.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"site video")
    db.insert_generation(NewGeneration(
        prompt_id="v1", workflow_name="outside_video", workflow_version="outside",
        params_json="{}", workflow_json="{}",
    ))
    db.update_generation("v1", status="completed", output_files=json.dumps(
        [{"filename": video.name, "library_path": str(video)}]))
    return actions, db, video, kino_trash


def test_sending_a_site_video_to_trash_takes_it_out_of_kino(tmp_path):
    actions, db, video, kino_trash = _site_video_actions(tmp_path)

    actions.delete_rows([db.get_generation("v1")])

    assert not video.exists()
    assert (kino_trash / "video one.mp4").read_bytes() == b"site video"


def test_a_non_ai_video_sent_to_trash_leaves_the_folder_kino_plays_it_from_until_it_is_put_back(
        tmp_path):
    db = Database(tmp_path / "test.db")
    kino = Kino(library=tmp_path / "upscaled", trash=tmp_path / "kino trash",
                own_source="origenerator", non_ai=tmp_path / "non_AI")
    actions = GalleryEdits(db, OutputPlaces.in_one_folder(tmp_path / "output"),
                           Trash(tmp_path / "trash"), environment=GalleryEnvironment(kino=kino))
    video = kino.non_ai / "sample" / "full" / "video one.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"non-ai video")
    db.insert_generation(NewGeneration(
        prompt_id="n1", workflow_name=non_ai_workflow("sample full"), workflow_version="non_ai",
        params_json="{}", workflow_json="{}"))
    db.update_generation("n1", status="completed", output_files=json.dumps(
        [{"filename": video.name, "library_path": str(video)}]))

    actions.delete_rows([db.get_generation("n1")])
    in_the_trash = (video.exists(), (kino.trash / "video one.mp4").read_bytes())
    actions.undo()

    assert (in_the_trash, video.read_bytes()) == ((False, b"non-ai video"), b"non-ai video")


def _non_ai_item(db, video) -> None:
    video.parent.mkdir(parents=True)
    video.write_bytes(b"non-ai video")
    db.insert_generation(NewGeneration(
        prompt_id="n1", workflow_name=non_ai_workflow("sample full"), workflow_version="non_ai",
        params_json="{}", workflow_json="{}"))
    db.update_generation("n1", status="completed", output_files=json.dumps(
        [{"filename": video.name, "library_path": str(video)}]))


def _deleted_then_put_back(actions, db, video, waits_at) -> tuple:
    actions.delete_rows([db.get_generation("n1")])
    in_the_trash = (video.exists(), waits_at.read_bytes())
    actions.undo()
    return in_the_trash, video.read_bytes(), waits_at.exists()


def test_a_flick_no_model_made_sent_to_trash_goes_to_genaus_trash_until_it_is_put_back(tmp_path):
    db = Database(tmp_path / "test.db")
    genau = Genau(tmp_path / "genau" / "flicks")
    actions = GalleryEdits(db, OutputPlaces.in_one_folder(tmp_path / "output"),
                           Trash(tmp_path / "trash"), environment=GalleryEnvironment(genau=genau))
    video = genau.flicks / "2D" / "non_AI" / "video one.mp4"
    _non_ai_item(db, video)

    assert _deleted_then_put_back(
        actions, db, video, tmp_path / "genau" / "trash" / "2D" / "non_AI" / "video one.mp4") == (
        (False, b"non-ai video"), b"non-ai video", False)


def test_a_vr_video_sent_to_trash_goes_to_the_trash_beside_its_folder_until_it_is_put_back(
        tmp_path):
    db = Database(tmp_path / "test.db")
    vr = KeptBesideItsTrash(tmp_path / "another drive" / "VR" / "finished")
    actions = GalleryEdits(db, OutputPlaces.in_one_folder(tmp_path / "output"),
                           Trash(tmp_path / "trash"), environment=GalleryEnvironment(vr=vr))
    video = vr.folder / "video one.mp4"
    _non_ai_item(db, video)

    assert _deleted_then_put_back(
        actions, db, video, tmp_path / "another drive" / "VR" / "trash" / "video one.mp4") == (
        (False, b"non-ai video"), b"non-ai video", False)


def test_undoing_a_site_videos_trash_puts_it_back_in_kino(tmp_path):
    actions, db, video, kino_trash = _site_video_actions(tmp_path)
    actions.delete_rows([db.get_generation("v1")])

    actions.undo()

    assert video.read_bytes() == b"site video"
    assert not (kino_trash / "video one.mp4").exists()


def test_restoring_a_site_video_from_trash_puts_it_back_in_kino(tmp_path):
    actions, db, video, _kino_trash = _site_video_actions(tmp_path)
    actions.delete_rows([db.get_generation("v1")])

    actions.restore_deleted(["v1"])

    assert video.read_bytes() == b"site video"


def test_a_site_video_kino_put_back_meanwhile_stays_where_kino_put_it(tmp_path):
    actions, db, video, kino_trash = _site_video_actions(tmp_path)
    actions.delete_rows([db.get_generation("v1")])
    (kino_trash / "video one.mp4").replace(video)

    actions.restore_deleted(["v1"])

    assert video.read_bytes() == b"site video"


def test_a_site_video_whose_name_kinos_trash_already_holds_leaves_kino_beside_the_one_there(tmp_path):
    actions, db, video, kino_trash = _site_video_actions(tmp_path)
    kino_trash.mkdir()
    (kino_trash / "video one.mp4").write_bytes(b"another video")

    actions.delete_rows([db.get_generation("v1")])

    assert not video.exists()
    assert (kino_trash / "video one.mp4").read_bytes() == b"another video"


def test_a_file_outside_kinos_library_stays_where_it_is(tmp_path):
    db = Database(tmp_path / "test.db")
    kino = Kino(library=tmp_path / "upscaled", trash=tmp_path / "kino trash", own_source="origenerator")
    actions = GalleryEdits(db, OutputPlaces.in_one_folder(tmp_path / "output"),
                           Trash(tmp_path / "trash"), environment=GalleryEnvironment(kino=kino))
    elsewhere = tmp_path / "elsewhere" / "video one.mp4"
    elsewhere.parent.mkdir(parents=True)
    elsewhere.write_bytes(b"site video")
    db.insert_generation(NewGeneration(
        prompt_id="v1", workflow_name="outside_video", workflow_version="outside",
        params_json="{}", workflow_json="{}",
    ))
    db.update_generation("v1", status="completed", output_files=json.dumps(
        [{"filename": elsewhere.name, "library_path": str(elsewhere)}]))

    actions.delete_rows([db.get_generation("v1")])

    assert elsewhere.read_bytes() == b"site video"


def test_a_site_video_kino_will_not_let_go_of_stays_in_kino_and_still_leaves_the_gallery(
        tmp_path, monkeypatch):
    actions, db, video, _kino_trash = _site_video_actions(tmp_path)

    def held_open(*_args, **_kwargs):
        raise PermissionError("in use")

    monkeypatch.setattr("origenerator.trash._move", held_open)

    actions.delete_rows([db.get_generation("v1")])

    assert video.read_bytes() == b"site video"
    assert db.get_generation("v1") is None


def _own_video_actions(tmp_path):
    db = Database(tmp_path / "test.db")
    kino = Kino(library=tmp_path / "upscaled", trash=tmp_path / "kino trash", own_source="origenerator")
    output_dir = tmp_path / "output"
    actions = GalleryEdits(db, OutputPlaces.in_one_folder(output_dir),
                           Trash(tmp_path / "trash"), environment=GalleryEnvironment(kino=kino))
    _completed_row(db, output_dir, "v1", "wan22_i2v_00007_.mp4")
    upscale = kino.library / "portrait" / "origenerator" / "wan22_i2v_00007__topaz.mp4"
    upscale.parent.mkdir(parents=True)
    upscale.write_bytes(b"upscale")
    return actions, db, upscale, kino.trash


def test_sending_a_video_this_app_made_to_trash_takes_its_upscale_out_of_kino(tmp_path):
    actions, db, upscale, kino_trash = _own_video_actions(tmp_path)

    actions.delete_rows([db.get_generation("v1")])

    assert not upscale.exists()
    assert (kino_trash / upscale.name).read_bytes() == b"upscale"


def test_restoring_a_video_this_app_made_puts_its_upscale_back_in_kino(tmp_path):
    actions, db, upscale, _kino_trash = _own_video_actions(tmp_path)
    actions.delete_rows([db.get_generation("v1")])

    actions.restore_deleted(["v1"])

    assert upscale.read_bytes() == b"upscale"


def test_a_kino_copy_sent_to_trash_sends_its_whole_gallery_entry_there(tmp_path):
    actions, db, video, kino_trash = _site_video_actions(tmp_path)

    actions.trash_file(video)

    assert db.get_generation("v1") is None
    assert [record["prompt_id"] for record in db.list_trashed()] == ["v1"]
    assert (kino_trash / video.name).read_bytes() == b"site video"


def test_an_upscale_sent_to_trash_sends_the_generation_it_copies_there(tmp_path):
    actions, db, upscale, kino_trash = _own_video_actions(tmp_path)

    actions.trash_file(upscale)

    assert db.get_generation("v1") is None
    assert (kino_trash / upscale.name).read_bytes() == b"upscale"


def test_a_file_outside_kino_the_gallery_has_no_entry_for_stays_where_it_is(tmp_path):
    actions, _db, _video, _kino_trash = _site_video_actions(tmp_path)
    elsewhere = tmp_path / "elsewhere" / "video two.mp4"
    elsewhere.parent.mkdir()
    elsewhere.write_bytes(b"another video")

    actions.trash_file(elsewhere)

    assert elsewhere.read_bytes() == b"another video"


def test_a_renamed_copy_of_an_upscale_sent_to_trash_leaves_kino_with_its_generation(tmp_path):
    actions, _db, upscale, kino_trash = _own_video_actions(tmp_path)
    copy = upscale.with_name("wan22_i2v_00007__topaz (1).mp4")
    upscale.rename(copy)

    actions.trash_file(copy)
    left = not copy.exists()
    actions.restore_deleted(["v1"])

    assert left
    assert copy.read_bytes() == b"upscale"
    assert not (kino_trash / copy.name).exists()


def test_deleting_many_items_and_undoing_it_each_tell_the_gallery_once(tmp_path):
    actions, db, output_dir = _actions(tmp_path)
    rows = [_completed_row(db, output_dir, f"p{n}", f"{n}.png") for n in range(3)]
    told = []
    db.when_changed(lambda: told.append(1))

    actions.delete_rows(rows)
    deleted = len(told)
    actions.undo()

    assert (deleted, len(told)) == (1, 2)
    assert [db.get_generation(f"p{n}") is not None for n in range(3)] == [True] * 3


_FILED = "videos/2D/portrait/AI/origenerator/example_workflow"


def _a_video_filed_in_a_reorganized_library(tmp_path):
    library = tmp_path / "library"
    db = Database(tmp_path / "test.db")
    places = replace(OutputPlaces.in_one_folder(tmp_path / "output", trash=tmp_path / "trash"), reorganized_library=library)
    actions = GalleryEdits(db, places, Trash.of(places), environment=GalleryEnvironment(
        library=TheLibrarysStages(library, own_source="origenerator")))
    _completed_row(db, library, "v1", f"items/originals/{_FILED}/wan22_i2v_00007_.mp4")
    others = [library / "items/enhanced" / _FILED / "wan22_i2v_00007__topaz.mp4",
              library / "items/inbox" / _FILED.replace("portrait", "unspecified_geometry") / "wan22_i2v_00007_.mp4"]
    for other in others:
        other.parent.mkdir(parents=True)
        other.write_bytes(other.parent.parts[-7].encode())
    return actions, db, library, others


def test_a_deleted_video_goes_to_the_library_s_trash_with_its_enhanced_version_and_the_app_holds_its_sent_copy(
        tmp_path):
    actions, db, library, others = _a_video_filed_in_a_reorganized_library(tmp_path)
    record_of_the_copy = library / "metadata/inbox" / others[1].relative_to(library / "items/inbox").with_suffix(".json")
    record_of_the_copy.parent.mkdir(parents=True)
    record_of_the_copy.write_text("{}", encoding="utf-8")

    actions.delete_rows([db.get_generation("v1")])

    assert sorted(left.name for left in (library / "items").rglob("*.mp4") if "trash" not in left.parts) == []
    assert sorted(held.relative_to(library / "items/trash") for held in (library / "items/trash").rglob("*.mp4")) == [
        Path(_FILED, "wan22_i2v_00007_.mp4"), Path(_FILED, "wan22_i2v_00007__topaz.mp4")]
    assert not any(other.exists() for other in (*others, record_of_the_copy))
    (trashed,) = trash_items(db.list_trashed())
    assert json.loads(trashed["output_files"])[0]["path"] == str(library / "items/trash" / _FILED / "wan22_i2v_00007_.mp4")


@pytest.mark.parametrize(("listed_as", "enhanced_as"), [
    ("wan22_i2v_00007_.mp4", "wan22_i2v_00007_-audio_topaz.mp4"),
    ("wan22_i2v_00007_-audio.mp4", "wan22_i2v_00007__topaz.mp4"),
])
def test_a_deleted_video_takes_an_enhanced_version_made_from_its_copy_with_or_without_sound(
        tmp_path, listed_as, enhanced_as):
    actions, db, library, (enhanced, sent) = _a_video_filed_in_a_reorganized_library(tmp_path)
    sent.unlink()
    enhanced.rename(enhanced.with_name(enhanced_as))
    _completed_row(db, library, "v2", f"items/originals/{_FILED}/{listed_as}")

    actions.delete_rows([db.get_generation("v2")])

    assert not enhanced.with_name(enhanced_as).exists()
    assert (library / "items/trash" / _FILED / enhanced_as).read_bytes() == b"enhanced"


def test_restoring_it_puts_every_version_back_in_the_stage_it_was_in(tmp_path):
    actions, db, library, others = _a_video_filed_in_a_reorganized_library(tmp_path)
    actions.delete_rows([db.get_generation("v1")])

    actions.restore_deleted(["v1"])

    assert [other.read_bytes() for other in others] == [b"enhanced", b"inbox"]
    assert (library / "items/originals" / _FILED / "wan22_i2v_00007_.mp4").is_file()


_VR = "videos/VR/equirect_180_sbs/non_AI/full/a_site"


def _a_vr_video_linked_to_pcloud(tmp_path, monkeypatch, *, delete_for_good=None):
    library = tmp_path / "library"
    in_pcloud = give_the_trash_a_place_in_pcloud(library, monkeypatch)
    link_the_vr_videos_to_pcloud(library)
    db = Database(tmp_path / "test.db")
    places = replace(OutputPlaces.in_one_folder(tmp_path / "output", trash=tmp_path / "trash"), reorganized_library=library)
    actions = GalleryEdits(db, places, Trash.of(places), environment=GalleryEnvironment(
        library=TheLibrarysStages(library, own_source="origenerator"), delete_for_good=delete_for_good))
    video = library / "items/originals" / _VR / "video one.mp4"
    _non_ai_item(db, video)
    return actions, db, video, in_pcloud / "items/trash" / _VR / "video one.mp4"


def test_a_vr_video_linked_to_pcloud_is_deleted_and_restored_like_any_other(tmp_path, monkeypatch):
    actions, db, video, trashed = _a_vr_video_linked_to_pcloud(tmp_path, monkeypatch)

    assert _deleted_then_put_back(actions, db, video, trashed) == ((False, b"non-ai video"), b"non-ai video", False)


def test_the_original_of_a_deleted_enhanced_video_made_elsewhere_goes_with_it_and_comes_back_with_it(tmp_path):
    site = "videos/2D/portrait/AI/external_site/a_site"
    library = tmp_path / "library"
    db = Database(tmp_path / "test.db")
    places = replace(OutputPlaces.in_one_folder(tmp_path / "output", trash=tmp_path / "trash"), reorganized_library=library)
    actions = GalleryEdits(db, places, Trash.of(places), environment=GalleryEnvironment(
        library=TheLibrarysStages(library, own_source="origenerator")))
    original = library / "items/originals" / site / "video one.mp4"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"as the site made it")
    enhanced = library / "items/enhanced" / site / "video one_topaz.mp4"
    _non_ai_item(db, enhanced)

    actions.delete_rows([db.get_generation("n1")])
    left = (original.exists(), enhanced.exists())
    actions.restore_deleted(["n1"])

    assert (left, original.read_bytes(), enhanced.read_bytes()) == (
        (False, False), b"as the site made it", b"non-ai video")


def test_a_vr_video_linked_to_pcloud_is_handed_to_evolver_to_delete_for_good_like_any_other(tmp_path, monkeypatch):
    handed = []
    actions, db, video, trashed = _a_vr_video_linked_to_pcloud(tmp_path, monkeypatch, delete_for_good=handed.extend)
    actions.delete_rows([db.get_generation("n1")])

    actions.purge_deleted(["n1"])

    assert (video.exists(), handed) == (False, [trashed])


def test_other_versions_are_kept_in_the_library_s_stages_once_it_is_reorganized_and_by_kino_and_genau_until_then(
        tmp_path):
    today = OutputPlaces.in_one_folder(tmp_path / "output")
    kino = Kino(library=tmp_path / "upscaled", trash=tmp_path / "kino trash", own_source="origenerator")
    asked = {"kino": kino, "genau": None, "vr": None}

    assert where_other_versions_are_kept(today, **asked) == asked
    assert where_other_versions_are_kept(replace(today, reorganized_library=tmp_path / "library"), **asked) == {
        "library": TheLibrarysStages(tmp_path / "library", own_source="origenerator")}


def test_restoring_on_a_reorganized_library_brings_an_item_trashed_before_it_to_the_home_a_new_one_would_get(
        tmp_path):
    db = Database(tmp_path / "test.db")
    db.insert_generation(NewGeneration(prompt_id="p1", workflow_name="sdxl_t2i", workflow_version="v1",
                                       params_json="{}", workflow_json="{}"))
    db.update_generation("p1", status="completed", shape="portrait", output_files=json.dumps(
        [{"filename": "one.png", "subfolder": "image", "type": "output"}]))
    before = OutputPlaces.in_one_folder(tmp_path / "output", trash=tmp_path / "trash")
    made = tmp_path / "output" / "image" / "one.png"
    made.parent.mkdir(parents=True)
    made.write_bytes(b"data")
    GalleryEdits(db, before, Trash.of(before)).delete_rows([db.get_generation("p1")])
    today = replace(before, reorganized_library=tmp_path / "library")
    actions = GalleryEdits(db, today, Trash.of(today), environment=GalleryEnvironment(thumb_dir=tmp_path / "thumbs"))

    actions.restore_deleted(["p1"])

    filed = "items/originals/images/2D/portrait/AI/origenerator/T2I_SDXL"
    assert (tmp_path / "library" / filed / "one.png").read_bytes() == b"data"
    assert json.loads(db.get_generation("p1")["output_files"])[0]["subfolder"] == filed
