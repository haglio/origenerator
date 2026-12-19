from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from app_support import library_trash, testing

from origenerator import content
from origenerator.db import Database, NewGeneration
from origenerator.gallery_edits import GalleryEdits, GalleryEnvironment
from origenerator.trash import Trash, TrashedBatch
from tests.library_items import file_an_item, item_place, library_places

MADE = "wan22_i2v_00007_.mp4"
ENHANCED = "wan22_i2v_00007__topaz.mp4"
A_SITES = {"category": "external_site", "subcategory": "example_site"}


@dataclass
class Library:
    root: Path
    ended: list = field(default_factory=list)
    brought_in: list = field(default_factory=list)
    gives_entries: bool = True

    def __post_init__(self):
        self.db, self.places = Database(self.root / "test.db"), library_places(self.root)
        self.items, (_one_flick, self.flicks) = self.root / "library", content.genau_flick_words()
        self.edits = GalleryEdits(
            self.db, self.places, Trash.of(self.places),
            environment=GalleryEnvironment(bring_in=self._bring_in, delete_for_good=self.ended.append))

    def _bring_in(self, video: Path) -> bool:
        self.brought_in.append(video)
        if self.gives_entries:
            self.entry_for("brought", video)
        return self.gives_entries

    def entry_for(self, prompt_id: str, video: Path) -> None:
        self.db.insert_generation(NewGeneration(
            prompt_id=prompt_id, workflow_name="outside_video", workflow_version="outside",
            params_json="{}", workflow_json="{}"))
        self.db.update_generation(prompt_id, status="completed", output_files=json.dumps(
            [{"filename": video.name, "library_path": str(video)}]))

    def made_here(self, prompt_id: str = "v1") -> Path:
        made = file_an_item(self.items, "originals", MADE, holding=b"made here")
        self.db.insert_generation(NewGeneration(
            prompt_id=prompt_id, workflow_name="wan22_i2v", workflow_version="v001",
            params_json="{}", workflow_json="{}"))
        self.db.update_generation(prompt_id, status="completed", output_files=json.dumps(
            [{"filename": MADE, "subfolder": made.parent.relative_to(self.items).as_posix()}]))
        return made

    def a_sites_video(self, name: str) -> Path:
        return file_an_item(self.items, "enhanced", name, holding=b"site video", **A_SITES)

    def a_flick(self, name: str) -> Path:
        return file_an_item(self.items, "enhanced", name, item_type=self.flicks, holding=b"a flick")

    def trashed_ids(self) -> list[str]:
        return [record["prompt_id"] for record in self.db.list_trashed()]


class TestAVideoTheGalleryHasNoEntryFor:
    def test_it_is_given_an_entry_and_sent_to_trash_with_it(self, tmp_path):
        library = Library(tmp_path)
        stranger = library.a_sites_video("video two_topaz.mp4")

        library.edits.trash_file(stranger)

        assert library.brought_in == [stranger]
        assert library.trashed_ids() == ["brought"]
        assert item_place(library.items, "trash", stranger.name, **A_SITES).read_bytes() == b"site video"

    def test_restore_brings_it_back_with_its_entry(self, tmp_path):
        library = Library(tmp_path)
        stranger = library.a_sites_video("video two_topaz.mp4")
        library.edits.trash_file(stranger)

        library.edits.restore_deleted(["brought"])

        assert stranger.read_bytes() == b"site video"
        assert library.db.get_generation("brought") is not None

    def test_one_that_cannot_be_given_an_entry_stays_where_it_is(self, tmp_path):
        library = Library(tmp_path, gives_entries=False)
        stranger = library.a_sites_video("video two_topaz.mp4")

        library.edits.trash_file(stranger)

        assert stranger.read_bytes() == b"site video"
        assert library.trashed_ids() == []


class TestAFlick:
    def test_one_genau_already_moved_to_the_trash_sends_its_entry_there_and_restore_puts_it_back(self, tmp_path):
        library = Library(tmp_path)
        library.made_here()
        played = library.a_flick(ENHANCED)
        waits = library_trash.to_the_trash(played)

        library.edits.trash_file(played, already_at=waits)
        in_the_trash = (library.trashed_ids(), waits.read_bytes())
        library.edits.restore_deleted(["v1"])

        assert in_the_trash == (["v1"], b"a flick")
        assert (played.read_bytes(), waits.exists()) == (b"a flick", False)

    def test_sending_the_entry_it_was_made_from_to_trash_takes_it_there_and_undo_puts_it_back(self, tmp_path):
        library = Library(tmp_path)
        library.made_here()
        flick = library.a_flick(ENHANCED)
        library.db.set_enhanced_copy("v1", str(flick), None)

        library.edits.delete_rows([library.db.get_generation("v1")])
        waited = item_place(library.items, "trash", ENHANCED, item_type=library.flicks).read_bytes()
        left = flick.exists()
        library.edits.undo()

        assert (left, waited, flick.read_bytes()) == (False, b"a flick", b"a flick")

    def test_a_flick_of_another_entry_stays_where_it_is(self, tmp_path):
        library = Library(tmp_path)
        library.made_here()
        other = library.a_flick("wan22_i2v_00008__topaz.mp4")

        library.edits.delete_rows([library.db.get_generation("v1")])

        assert other.read_bytes() == b"a flick"


class TestDeletePermanently:
    def test_it_hands_evolver_every_enhanced_copy_waiting_in_the_trash(self, tmp_path):
        library = Library(tmp_path)
        library.made_here()
        copy = file_an_item(library.items, "enhanced", ENHANCED)
        library.db.set_enhanced_copy("v1", str(copy), None)
        library.edits.delete_rows([library.db.get_generation("v1")])

        library.edits.purge_deleted(["v1"])

        assert library.ended == [[item_place(library.items, "trash", ENHANCED)]]
        assert library.trashed_ids() == []

    def test_several_items_go_to_evolver_in_one_go(self, tmp_path):
        library = Library(tmp_path)
        names = ("video one_topaz.mp4", "video two_topaz.mp4")
        for prompt_id, name in zip(("v1", "v2"), names, strict=True):
            library.entry_for(prompt_id, library.a_sites_video(name))
        library.edits.delete_rows([library.db.get_generation("v1"), library.db.get_generation("v2")])

        library.edits.purge_deleted(["v1", "v2"])

        assert library.ended == [[item_place(library.items, "trash", name, **A_SITES) for name in names]]

    def test_an_item_with_no_copy_out_of_play_asks_evolver_for_nothing(self, tmp_path):
        library = Library(tmp_path)
        library.made_here()
        library.edits.delete_rows([library.db.get_generation("v1")])

        library.edits.purge_deleted(["v1"])

        assert library.ended == []


class TestATrashThatCannotMoveTheVideo:
    def test_it_leaves_the_item_its_thumbnail_and_its_video_as_they_were_and_says_so(self, tmp_path):
        library = Library(tmp_path)
        video = library.a_sites_video("video one_topaz.mp4")
        library.entry_for("v1", video)
        thumbnail = tmp_path / "thumbnails" / "v1.jpg"
        thumbnail.parent.mkdir()
        thumbnail.write_bytes(b"a thumbnail")
        library.db.update_generation("v1", thumbnail_path=str(thumbnail))

        with video.open("rb"), testing.no_wait_for_a_held_file(), pytest.raises(PermissionError):
            library.edits.delete_rows([library.db.get_generation("v1")])

        assert library.db.get_generation("v1") is not None
        assert library.trashed_ids() == []
        assert (video.read_bytes(), thumbnail.read_bytes()) == (b"site video", b"a thumbnail")
        assert not library.edits.can_undo()

    def test_the_files_already_moved_come_back_when_its_enhanced_copy_cannot_follow(self, tmp_path):
        library = Library(tmp_path)
        made = library.made_here()
        enhanced = file_an_item(library.items, "enhanced", ENHANCED, holding=b"enhanced")
        library.db.set_enhanced_copy("v1", str(enhanced), None)

        with enhanced.open("rb"), testing.no_wait_for_a_held_file(), pytest.raises(PermissionError):
            library.edits.delete_rows([library.db.get_generation("v1")])

        assert (made.read_bytes(), enhanced.read_bytes()) == (b"made here", b"enhanced")
        assert library.db.get_generation("v1") is not None
        assert not list((library.items / "items" / "trash").rglob("*.mp4"))


def test_a_trash_record_names_every_copy_taken_out_of_play(tmp_path):
    played, held = tmp_path / "played" / "video.mp4", tmp_path / "trash" / "video.mp4"
    batch = TrashedBatch(moves=[], subdir=None, out_of_play=[(played, held)])

    assert TrashedBatch.from_record(batch.record()).out_of_play == [(played, held)]


class TestRestoringAVideoTheAppIsShowing:
    def test_restore_lets_go_of_the_trashed_files_before_moving_them_back(self, tmp_path):
        released = []
        library = Library(tmp_path)
        made = library.made_here()
        edits = GalleryEdits(
            library.db, library.places, Trash.of(library.places),
            environment=GalleryEnvironment(
                release_files=lambda paths, **_kw: released.append(
                    [path.exists() and path.is_relative_to(library.items / "items" / "trash") for path in paths])))
        edits.delete_rows([library.db.get_generation("v1")])
        released.clear()

        edits.restore_deleted(["v1"])

        assert released == [[True]]
        assert made.read_bytes() == b"made here"

    def test_restore_waits_out_a_file_held_for_a_moment(self, tmp_path):
        library = Library(tmp_path)
        made = library.made_here()
        library.edits.delete_rows([library.db.get_generation("v1")])
        [trashed] = (library.items / "items" / "trash").rglob(MADE)
        holder = trashed.open("rb")
        threading.Timer(0.3, holder.close).start()

        library.edits.restore_deleted(["v1"])

        assert made.read_bytes() == b"made here"
