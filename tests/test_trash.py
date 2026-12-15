from __future__ import annotations

import json
from pathlib import Path

import pytest
from app_support.testing import give_the_trash_a_place_in_pcloud, no_wait_for_a_held_file

import origenerator.trash as trash_mod
from origenerator.trash import Trash, TrashedBatch


def _file(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_a_test_cannot_send_a_file_from_outside_the_run_to_the_trash(tmp_path):
    with pytest.raises(pytest.fail.Exception, match="outside this run's own folders"):
        Trash(tmp_path / "trash").store(["C:/a made-up library/a.png"])


def test_store_moves_files_off_their_original_paths(tmp_path):
    src = _file(tmp_path / "out" / "a.png")
    trash = Trash(tmp_path / "trash")

    batch = trash.store([src])

    assert not src.exists()
    assert len(batch.moves) == 1
    original, trashed = batch.moves[0]
    assert original == src
    assert trashed.exists()
    assert trashed.read_bytes() == b"x"


def test_restore_puts_files_back_where_they_were(tmp_path):
    src = _file(tmp_path / "out" / "a.png", b"hello")
    trash = Trash(tmp_path / "trash")
    batch = trash.store([src])

    batch.restore()

    assert src.exists()
    assert src.read_bytes() == b"hello"


def test_a_file_whose_name_a_newer_file_took_comes_back_under_the_next_number(tmp_path):
    deleted = _file(tmp_path / "images" / "alpha_t2i_00005_.png", b"deleted")
    batch = Trash(tmp_path / "trash").store([deleted])
    _file(deleted, b"newer")

    renamed = batch.restore()

    assert deleted.read_bytes() == b"newer"
    assert (tmp_path / "images" / "alpha_t2i_00006_.png").read_bytes() == b"deleted"
    assert renamed == {"alpha_t2i_00005_.png": "alpha_t2i_00006_.png"}


def test_a_file_with_no_number_never_comes_back_over_a_newer_file_of_its_name(tmp_path):
    deleted = _file(tmp_path / "images" / "made elsewhere.png", b"deleted")
    batch = Trash(tmp_path / "trash").store([deleted])
    _file(deleted, b"newer")

    with pytest.raises(FileExistsError):
        batch.restore()

    assert deleted.read_bytes() == b"newer"
    assert batch.trashed_files()[0].read_bytes() == b"deleted"


def test_a_videos_files_come_back_together_under_one_new_number(tmp_path):
    videos = tmp_path / "videos"
    video = _file(videos / "beta_i2v_00005.mp4", b"video")
    batch = Trash(tmp_path / "trash").store([video, _file(videos / "beta_i2v_00005.png")])
    _file(video, b"newer")

    renamed = batch.restore()

    assert renamed == {"beta_i2v_00005.mp4": "beta_i2v_00006.mp4",
                       "beta_i2v_00005.png": "beta_i2v_00006.png"}


def test_a_new_number_passes_over_the_names_other_deleted_files_hold(tmp_path):
    images = tmp_path / "images"
    trash = Trash(tmp_path / "trash")
    deleted = _file(images / "alpha_t2i_00005_.png", b"deleted")
    batch = trash.store([deleted])
    _file(deleted, b"newer")
    trash.store([_file(images / "alpha_t2i_00006_.png", b"also deleted")])

    assert batch.restore() == {"alpha_t2i_00005_.png": "alpha_t2i_00007_.png"}


def test_restore_recreates_a_missing_parent_directory(tmp_path):
    src = _file(tmp_path / "out" / "sub" / "a.png")
    trash = Trash(tmp_path / "trash")
    batch = trash.store([src])
    (tmp_path / "out" / "sub").rmdir()

    batch.restore()

    assert src.exists()


def test_purge_permanently_removes_trashed_files(tmp_path):
    src = _file(tmp_path / "out" / "a.png")
    trash = Trash(tmp_path / "trash")
    batch = trash.store([src])
    _, trashed = batch.moves[0]

    batch.purge()

    assert not trashed.exists()
    assert not src.exists()


def test_store_keeps_same_named_files_from_different_folders_apart(tmp_path):
    a = _file(tmp_path / "one" / "clip.png", b"a")
    b = _file(tmp_path / "two" / "clip.png", b"b")
    trash = Trash(tmp_path / "trash")

    batch = trash.store([a, b])
    batch.restore()

    assert a.read_bytes() == b"a"
    assert b.read_bytes() == b"b"


def test_store_with_no_files_is_a_harmless_noop(tmp_path):
    trash = Trash(tmp_path / "trash")
    batch = trash.store([])
    assert batch.moves == []
    batch.restore()
    batch.purge()


def test_store_retries_a_briefly_locked_file(tmp_path, monkeypatch):
    src = _file(tmp_path / "out" / "clip.mp4")
    trash = Trash(tmp_path / "trash")
    real_move = trash_mod.shutil.move
    attempts = {"n": 0}

    def flaky_move(s, d):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise PermissionError("file is open in another process")
        return real_move(s, d)

    monkeypatch.setattr(trash_mod.shutil, "move", flaky_move)

    with no_wait_for_a_held_file():
        batch = trash.store([src])

    assert attempts["n"] == 2, (
        "a Funestra takes a moment to let go of a file it was playing, and deleting from a "
        "slideshow counts on this second try to cover that moment")
    assert not src.exists()
    assert batch.moves[0][1].exists()


def test_ending_one_item_leaves_another_holding_a_file_of_the_same_name(tmp_path):
    trash = Trash(tmp_path / "trash")
    one = trash.store([_file(tmp_path / "out" / "image" / "same.png")])
    other = trash.store([_file(tmp_path / "out" / "video" / "same.png")])

    one.purge()

    assert not one.subdir.exists()
    assert all(held.exists() for _was, held in other.moves), (
        "each item has a folder of its own, so items never tread on one another")


def test_purge_orphans_clears_only_the_batches_nothing_names(tmp_path):
    trash = Trash(tmp_path / "trash")
    held = trash.store([_file(tmp_path / "out" / "held.png")])
    orphan = trash.store([_file(tmp_path / "out" / "orphan.png")])

    assert trash.purge_orphans([held.subdir]) == 1, (
        "nothing can reach it: an experiment's batch off the undo stack, a batch older than "
        "the Trash, or a folder a crash left between the move and the record")

    assert held.subdir.exists()
    assert not orphan.subdir.exists()


def test_purge_orphans_on_an_untouched_trash_is_a_harmless_noop(tmp_path):
    assert Trash(tmp_path / "never-used").purge_orphans([]) == 0


def test_a_batch_survives_the_session_that_made_it(tmp_path):
    src = _file(tmp_path / "out" / "a.png", b"hello")
    trash = Trash(tmp_path / "trash")
    record = trash.store([src]).record()

    TrashedBatch.from_record(json.loads(json.dumps(record))).restore()

    assert src.read_bytes() == b"hello"


def test_a_re_made_batch_can_purge_what_it_holds(tmp_path):
    src = _file(tmp_path / "out" / "a.png")
    trash = Trash(tmp_path / "trash")
    batch = trash.store([src])

    TrashedBatch.from_record(batch.record()).purge()

    assert not batch.subdir.exists()
    assert not src.exists()


def test_an_empty_batch_re_makes_into_one_that_moves_nothing(tmp_path):
    batch = TrashedBatch.from_record({"moves": [], "subdir": None})
    batch.restore()
    batch.purge()
    assert batch.moves == []


def _asked_of_each(monkeypatch, name: str, under: Path) -> list[str]:
    asked = []
    real = getattr(Path, name)

    def asking(path, *args, **kwargs):
        if under in path.parents:
            asked.append(path.name)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, name, asking)
    return asked


def test_tending_many_batches_compares_their_names_without_resolving_each(tmp_path, monkeypatch):
    trash = Trash(tmp_path / "trash")
    held = [trash.store([_file(tmp_path / "out" / f"held {n}.png")]) for n in range(4)]
    trash.store([_file(tmp_path / "out" / "orphan.png")])
    resolved = _asked_of_each(monkeypatch, "resolve", tmp_path / "trash")
    asked_dir = _asked_of_each(monkeypatch, "is_dir", tmp_path / "trash")

    assert trash.purge_orphans([batch.subdir for batch in held]) == 1
    assert (resolved, asked_dir) == ([], [])


def test_the_names_the_trash_holds_are_read_from_its_listing(tmp_path, monkeypatch):
    trash = Trash(tmp_path / "trash")
    for n in range(4):
        trash.store([_file(tmp_path / "out" / f"alpha_0000{n}_.png")])
    asked_dir = _asked_of_each(monkeypatch, "is_dir", tmp_path / "trash")

    assert trash.held_names() == {f"alpha_0000{n}_.png" for n in range(4)}
    assert asked_dir == []


FILED = "videos/2D/portrait/AI/origenerator/example_workflow"


def _filed_in(library, tree_and_stage, name, data=b"x"):
    return _file(library / tree_and_stage / FILED / name, data)


def test_an_item_filed_in_the_library_goes_to_the_library_s_trash_with_its_record(tmp_path):
    video = _filed_in(tmp_path, "items/originals", "made_00001_.mp4")
    record = _filed_in(tmp_path, "metadata/originals", "made_00001_.json", b"{}")
    thumbnail = _file(tmp_path / "thumbs" / "made.jpg")

    batch = Trash(tmp_path / "app_trash").store([video, thumbnail])

    assert batch.holding(video) == tmp_path / "items/trash" / FILED / "made_00001_.mp4"
    assert batch.holding(video).is_file()
    assert (tmp_path / "metadata/trash" / FILED / "made_00001_.json").is_file()
    assert not video.exists()
    assert not record.exists()
    assert batch.holding(thumbnail).parent == batch.subdir, (
        "what is filed nowhere in the library, as a thumbnail is, waits in the app's own folder as before")


def test_restoring_it_puts_the_item_and_its_record_back_where_they_were(tmp_path):
    video = _filed_in(tmp_path, "items/originals", "made_00001_.mp4")
    record = _filed_in(tmp_path, "metadata/originals", "made_00001_.json", b'{"kept": 1}')
    batch = Trash(tmp_path / "app_trash").store([video])

    TrashedBatch.from_record(batch.record()).restore()

    assert video.is_file()
    assert json.loads(record.read_text(encoding="utf-8")) == {"kept": 1}
    assert not list((tmp_path / "items/trash").rglob("*.mp4"))


def test_purging_it_deletes_the_item_and_its_record_from_the_library_s_trash(tmp_path):
    video = _filed_in(tmp_path, "items/originals", "made_00001_.mp4")
    _filed_in(tmp_path, "metadata/originals", "made_00001_.json", b"{}")
    batch = Trash(tmp_path / "app_trash").store([video])

    TrashedBatch.from_record(batch.record()).purge()

    assert [left for tree in ("items", "metadata") for left in (tmp_path / tree).rglob("*") if left.is_file()] == []


def test_an_item_the_library_move_filed_in_the_trash_is_deleted_where_it_lies(tmp_path):
    video = _filed_in(tmp_path, "items/trash", "video one.mp4")

    batch = Trash(tmp_path / "app_trash").store([video])

    assert batch.holding(video) == video
    assert video.is_file()


def test_restoring_an_item_deleted_where_it_lies_leaves_it_there(tmp_path):
    video = _filed_in(tmp_path, "items/trash", "video one.mp4")
    batch = Trash(tmp_path / "app_trash").store([video])

    TrashedBatch.from_record(batch.record()).restore()

    assert video.is_file()
    assert not list((tmp_path / "items/originals").rglob("*.mp4"))


def test_purging_an_item_deleted_where_it_lies_deletes_it(tmp_path):
    video = _filed_in(tmp_path, "items/trash", "video one.mp4")
    batch = Trash(tmp_path / "app_trash").store([video])

    TrashedBatch.from_record(batch.record()).purge()

    assert not video.exists()


def test_a_number_held_in_the_library_s_trash_is_not_given_out_again(tmp_path):
    video = _filed_in(tmp_path, "items/originals", "made_00001_.mp4")
    trash = Trash(tmp_path / "app_trash", library=tmp_path)

    trash.store([video])

    assert "made_00001_.mp4" in trash.held_names()


def test_a_number_held_in_the_trash_in_pcloud_is_not_given_out_again_either(tmp_path, monkeypatch):
    in_pcloud = give_the_trash_a_place_in_pcloud(tmp_path, monkeypatch)
    _filed_in(in_pcloud, "items/trash", "made_00001_.mp4")

    assert Trash(tmp_path / "app_trash", library=tmp_path).held_names() == {"made_00001_.mp4"}


def _with_all_that_is_kept_for_it(tmp_path):
    video = _filed_in(tmp_path, "items/originals", "made_00001_.mp4")
    _filed_in(tmp_path, "metadata/originals", "made_00001_.json", b"{}")
    _filed_in(tmp_path, "funscripts/non_trash", "made_00001_.funscript")
    _filed_in(tmp_path, "audio/non_trash", "made_00001_.mp3")
    return Trash(tmp_path / "app_trash").store([video])


def _left_in(library):
    return [left.name for tree in ("items", "metadata", "funscripts", "audio")
            for left in (library / tree).rglob("*") if left.is_file()]


def test_purging_a_video_leaves_neither_its_funscript_nor_its_sound_behind(tmp_path):
    _with_all_that_is_kept_for_it(tmp_path).purge()

    assert _left_in(tmp_path) == []


def test_emptying_a_video_leaves_nothing_that_was_kept_for_it_behind(tmp_path):
    _with_all_that_is_kept_for_it(tmp_path).empty(keeping=None)

    assert _left_in(tmp_path) == []
