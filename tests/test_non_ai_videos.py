from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

from app_support.gallery_rows import made_here
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from shared_ui.spacing import MARGIN_STANDARD

from origenerator import display_names
from origenerator.comfyui_client import ComfyUIClient
from origenerator.db import Database
from origenerator.gallery import (
    SettingsGroup,
    build_gallery_tree,
    child_groups,
    resolve_preview,
)
from origenerator.gallery.non_ai import alternate_versions, recorded_title
from origenerator.gallery.tree import ALL_KEY, folder_chain
from origenerator.generation_state import GenerationSource
from origenerator.gui.generate_tab import GenerateTab
from origenerator.item_actions import ItemActions, actions_of
from origenerator.item_names import ItemNames
from origenerator.media import MediaType
from origenerator.non_ai_videos import (
    NonAiPlaces,
    row_bringing_in,
    scan,
    vr_folders_in,
)
from origenerator.thumbnail import animated_thumbnail_path
from origenerator.workflows import workflow_named
from origenerator.workflows.non_ai import non_ai_folder, non_ai_workflow
from tests.comfyui_folders import SUITE_FOLDERS
from tests.library_items import item_place
from tests.media_files import write_mp4
from tests.places_support import places_in


def test_a_non_ai_folder_is_a_workflow_named_for_it_that_nothing_generates():
    workflow = workflow_named(non_ai_workflow("Sample Folder"))

    assert (workflow.display_name, workflow.generates_here, workflow.selectable,
            [pd.label for pd in workflow.param_definitions()]) == (
        "Sample Folder", False, False, ["Folder"])
    assert non_ai_folder(workflow.name) == "Sample Folder"
    assert non_ai_folder("wan22_i2v") is None


def test_a_non_ai_folder_shows_its_first_folder_capitalized_and_other_as_other_or_unknown():
    assert [workflow_named(non_ai_workflow(folder)).display_name
            for folder in ("sample full", "other clips", "other", "otherwise full")] == [
        "Sample full", "(other/unknown) clips", "(other/unknown)", "Otherwise full"]


def test_the_overlay_can_give_a_non_ai_folder_another_name_to_show(monkeypatch):
    monkeypatch.setattr(display_names, "load_content", lambda: {"display_names": {
        non_ai_workflow("sample full"): "Sample films"}})

    assert [workflow_named(non_ai_workflow(folder)).display_name
            for folder in ("sample full", "sample clips")] == ["Sample films", "Sample clips"]


def _library(tmp_path) -> NonAiPlaces:
    return NonAiPlaces(tmp_path / "library", tmp_path / "thumbs", tmp_path / "sessions")


def _place(places: NonAiPlaces, sorted_under: str, name: str, *, stage: str = "originals", **where) -> Path:
    category, subcategory = sorted_under.split("/")
    return item_place(places.library, stage, name, intelligence="non_AI", category=category,
                      subcategory=subcategory, **where)


def _keep(places: NonAiPlaces, sorted_under: str, name: str, **where) -> Path:
    return write_mp4(_place(places, sorted_under, name, **where))


def _record_path(places: NonAiPlaces, video: Path) -> Path:
    return places.records / video.relative_to(places.library / "items").with_suffix(".json")


def _record(places: NonAiPlaces, video: Path, record: dict) -> None:
    filed = _record_path(places, video)
    filed.parent.mkdir(parents=True, exist_ok=True)
    filed.write_text(json.dumps(record), encoding="utf-8")


def _videos(db) -> list[dict]:
    return [row for row in db.list_generations() if row["source"] == GenerationSource.NON_AI]


def test_a_scan_brings_each_non_ai_video_in_once_from_where_it_is_kept(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    kept = _keep(places, "full/sample", "video one.mp4")
    _keep(places, "full/sample", "video two.partial.mp4")
    _keep(places, "full/sample", "video one [conflicted 2].mp4")

    assert (scan(db, places), scan(db, places)) == (1, 0)
    [row] = _videos(db)
    assert json.loads(row["output_files"]) == [{"filename": "video one.mp4",
                                                "library_path": str(kept)}]
    assert workflow_named(row["workflow_name"]).display_name == "Sample full"
    assert resolve_preview(row, places_in(tmp_path / "out")) == (
        kept, MediaType.VIDEO)
    assert Path(row["thumbnail_path"]).exists()
    assert animated_thumbnail_path(places.thumb_dir, row["prompt_id"]).exists()


def test_a_scan_leaves_out_a_video_of_a_kind_the_gallery_cannot_play(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    _keep(places, "full/sample", "video one.mp4").rename(
        _place(places, "full/sample", "video one.mkv"))

    assert scan(db, places) == 0


def test_a_video_enhanced_after_it_was_brought_in_keeps_its_item_which_then_names_the_enhanced_version(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    _keep(places, "full/sample", "video one.mp4")
    scan(db, places)
    [before] = _videos(db)
    db.set_generation_favorite(before["prompt_id"], True)
    enhanced = _keep(places, "full/sample", "video one_topaz.mp4", stage="enhanced")

    assert scan(db, places) == 0, "the enhanced version is the same video, never one more item"
    [row] = _videos(db)
    assert (row["prompt_id"], json.loads(row["output_files"])) == (
        before["prompt_id"], [{"filename": enhanced.name, "library_path": str(enhanced)}])


def test_a_video_already_enhanced_when_it_is_brought_in_is_one_item_naming_the_enhanced_version(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    _keep(places, "clips/sample", "video one.mp4")
    enhanced = _keep(places, "clips/sample", "video one_topaz.mp4", stage="enhanced")

    assert scan(db, places) == 1
    [row] = _videos(db)
    assert json.loads(row["output_files"])[0]["library_path"] == str(enhanced)


def test_a_video_enhanced_under_a_name_evolver_gave_it_for_its_models_keeps_its_item(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    _keep(places, "full/sample", "video one.mp4")
    _keep(places, "full/sample", "video two.mp4")
    scan(db, places)
    enhanced = _keep(places, "full/sample", "video one_apo8_iris2.mp4", stage="enhanced")

    assert scan(db, places) == 0
    assert sorted(json.loads(row["output_files"])[0]["filename"] for row in _videos(db)) == [
        enhanced.name, "video two.mp4"]


def test_an_enhanced_version_already_its_own_item_is_folded_into_the_item_of_its_original(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    _keep(places, "full/sample", "video one.mp4")
    scan(db, places)
    [before] = _videos(db)
    enhanced = _keep(places, "full/sample", "video one_apo8_iris2.mp4", stage="enhanced")
    db.insert_rows([row_bringing_in(enhanced, "full/enhanced sample", places.thumb_dir)])
    [brought_in_alone] = [row for row in _videos(db) if row["prompt_id"] != before["prompt_id"]]
    db.set_actions(brought_in_alone["prompt_id"], MediaType.VIDEO, ItemActions(("alpha",)))

    scan(db, places)

    [row] = _videos(db)
    assert (row["prompt_id"], json.loads(row["output_files"])[0]["library_path"], actions_of(row, MediaType.VIDEO),
            json.loads(row["params_json"])["folder"]) == (
        before["prompt_id"], str(enhanced), ItemActions(("alpha",)), "full/enhanced sample")


def test_a_video_evolver_redid_under_a_name_of_its_own_keeps_its_item_and_its_place(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    kept = _keep(places, "full/sample", "video one.mp4")
    scan(db, places)
    [before] = _videos(db)
    redone = _keep(places, "processed/sample", "video one_apo8_iris2.mp4")
    kept.unlink()

    scan(db, places)

    [row] = _videos(db)
    assert (row["prompt_id"], row["completed_at"], json.loads(row["output_files"])) == (
        before["prompt_id"], before["completed_at"],
        [{"filename": redone.name, "library_path": str(redone)}])


def test_a_flick_named_for_the_video_it_was_cut_from_never_takes_over_that_videos_item(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    _keep(places, "genaumacher/sample", "video one_topaz.mp4", stage="enhanced",
          item_type="flicks", shape="landscape")
    scan(db, places)
    before = {row["prompt_id"]: row["output_files"] for row in _videos(db)}
    video.unlink()

    scan(db, places)

    assert {row["prompt_id"]: row["output_files"] for row in _videos(db)} == before


def _move_with_its_record(places: NonAiPlaces, video: Path, sorted_under: str) -> Path:
    moved = _move(video, _place(places, sorted_under, video.name))
    _move(_record_path(places, video), _record_path(places, moved))
    return moved


def _move(file: Path, to: Path) -> Path:
    to.parent.mkdir(parents=True, exist_ok=True)
    return file.replace(to)


def test_a_video_moved_to_another_folder_keeps_its_item_which_then_names_it_there(
        db, tmp_path):
    places = _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    _record(places, video, {"id": "video-one-id"})
    scan(db, places)
    [before] = _videos(db)
    moved = _move_with_its_record(places, video, "clips/sample")

    assert scan(db, places) == 0, "the moved video is the same video, never one more item"
    [row] = _videos(db)
    assert (row["prompt_id"], json.loads(row["output_files"])) == (
        before["prompt_id"], [{"filename": moved.name, "library_path": str(moved)}])


def test_a_video_scanned_before_its_record_followed_it_is_folded_into_its_item(db, tmp_path):
    places = _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    _record(places, video, {"id": "video-one-id"})
    scan(db, places)
    [before] = _videos(db)
    moved = _move(video, _place(places, "clips/sample", "video one.mp4"))
    scan(db, places)
    _move(_record_path(places, video), _record_path(places, moved))

    scan(db, places)

    [row] = _videos(db)
    assert (row["prompt_id"], json.loads(row["output_files"])) == (
        before["prompt_id"], [{"filename": moved.name, "library_path": str(moved)}])


def test_actions_set_on_the_new_item_of_a_moved_video_stay_on_its_item(db, tmp_path):
    places = _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    _record(places, video, {"id": "video-one-id"})
    scan(db, places)
    moved = _move(video, _place(places, "clips/sample", "video one renamed.mp4"))
    scan(db, places)
    [new] = [row for row in _videos(db) if "clips" in row["output_files"]]
    db.set_actions(new["prompt_id"], MediaType.VIDEO, ItemActions(("alpha",)))
    _move(_record_path(places, video), _record_path(places, moved))

    scan(db, places)

    [row] = _videos(db)
    assert (actions_of(row, MediaType.VIDEO), json.loads(row["combined_labels"])) == (
        ItemActions(("alpha",)), ["alpha"])


def test_a_moved_video_shows_under_the_folder_it_was_moved_to(db, tmp_path):
    places = _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    _record(places, video, {"id": "video-one-id"})
    scan(db, places)
    _move_with_its_record(places, video, "clips/sample")

    scan(db, places)

    [row] = _videos(db)
    assert (workflow_named(row["workflow_name"]).display_name,
            json.loads(row["params_json"])["folder"]) == ("Sample clips", "sample/clips")


def test_a_moved_full_video_stays_a_favorite_and_keeps_the_clips_cut_from_it(db, tmp_path):
    places = _library(tmp_path)
    full = _keep(places, "full/sample", "video one.mp4")
    clip = _keep(places, "clips/sample", "first.mp4")
    _record(places, full, {"id": "video-one-id", "favorite": True})
    _record(places, clip, {"clip": {"full_video_id": "video-one-id"}})
    scan(db, places)
    _move_with_its_record(places, full, "full/kept")

    scan(db, places)

    rows = {json.loads(row["output_files"])[0]["filename"]: row for row in _videos(db)}
    assert (rows["video one.mp4"]["favorite"], rows["first.mp4"]["trimmed_from"]) == (
        1, rows["video one.mp4"]["prompt_id"])


def _named(db) -> dict[str, str]:
    names = ItemNames(db)
    names.take(db.list_generations(), [], {})
    return {json.loads(row["output_files"])[0]["filename"]: names.of(row["prompt_id"]) for row in _videos(db)}


def test_a_clip_is_named_for_who_is_in_it_and_where_it_was_cut_from(db, tmp_path):
    places = _library(tmp_path)
    _record(places, _keep(places, "clips/sample", "first.mp4"),
            {"clip": {"performer": "Jane Doe", "source": "Alpha Study"}})

    scan(db, places)

    assert _named(db) == {"first.mp4": "Jane Doe - Alpha Study"}


def test_the_overlay_can_end_the_name_of_every_clip_from_one_source_with_a_word_of_its_own(
        db, tmp_path, monkeypatch):
    monkeypatch.setattr(display_names, "load_content", lambda: {"clip_name_endings": {
        non_ai_workflow("sample clips"): "kept part"}})
    places = _library(tmp_path)
    _record(places, _keep(places, "full/sample", "video one.mp4"), {"id": "the-full-videos-id"})
    _record(places, _keep(places, "clips/sample", "first.mp4"),
            {"clip": {"performer": "Jane Doe", "source": "Alpha Study", "full_video_id": "the-full-videos-id"}})
    _record(places, _keep(places, "clips/other", "second.mp4"),
            {"clip": {"performer": "Mary Roe", "source": "Beta Study"}})

    scan(db, places)

    assert _named(db) == {"video one.mp4": "Jane Doe - Alpha Study", "first.mp4": "Jane Doe - Alpha Study (kept part)",
                          "second.mp4": "Mary Roe - Beta Study"}


def test_every_version_of_a_full_video_takes_the_name_of_a_clip_cut_from_one_of_them(db, tmp_path):
    places = _library(tmp_path)
    _record(places, _keep(places, "full/sample", "video one.mp4"), {"id": "the-full-videos-id"})
    _keep(places, "full/sample", "video one 2.mp4")
    _record(places, _keep(places, "full/sample", "video two.mp4"), {"title": "A name another app gave it"})
    _record(places, _keep(places, "clips/sample", "first.mp4"),
            {"clip": {"performer": "Jane Doe", "source": "Alpha Study", "full_video_id": "the-full-videos-id"}})

    scan(db, places)

    assert _named(db) == {"video one.mp4": "Jane Doe - Alpha Study", "video one 2.mp4": "Jane Doe - Alpha Study",
                          "first.mp4": "Jane Doe - Alpha Study", "video two.mp4": "video two"}


def test_a_scan_names_a_held_video_once_a_clip_is_cut_from_it(db, tmp_path):
    places = _library(tmp_path)
    _record(places, _keep(places, "full/sample", "video one.mp4"), {"id": "the-full-videos-id"})
    scan(db, places)
    _record(places, _keep(places, "clips/sample", "first.mp4"),
            {"clip": {"performer": "Jane Doe", "source": "Alpha Study", "full_video_id": "the-full-videos-id"}})

    scan(db, places)

    [full] = [row for row in _videos(db) if json.loads(row["output_files"])[0]["filename"] == "video one.mp4"]
    assert recorded_title(full) == "Jane Doe - Alpha Study"
    assert json.loads(full["params_json"])["folder"] == "sample/full"


def test_a_non_ai_videos_favorite_is_taken_from_its_record_once_and_then_kept_here(db, tmp_path):
    places = _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    _record(places, video, {"favorite": True})
    scan(db, places)
    favorite_when_brought_in = _videos(db)[0]["favorite"]

    _record(places, video, {})
    scan(db, places)

    assert (favorite_when_brought_in, _videos(db)[0]["favorite"]) == (1, 1)


def test_a_favorite_taken_off_here_stays_off_whatever_the_record_says(db, tmp_path):
    places = _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    _record(places, video, {"favorite": True})
    scan(db, places)
    [prompt_id] = [row["prompt_id"] for row in _videos(db)]

    db.set_generation_favorite(prompt_id, False)
    scan(db, places)

    assert _videos(db)[0]["favorite"] == 0


def test_a_favorite_made_here_before_its_record_was_ever_read_is_kept(db, tmp_path):
    places = _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    scan(db, places)
    prompt_id = _videos(db)[0]["prompt_id"]
    db.set_generation_favorite(prompt_id, True)
    db.set_params_json(prompt_id, json.dumps(
        {key: value for key, value in json.loads(_videos(db)[0]["params_json"]).items()
         if key != "favorite_taken_up"}))
    _record(places, video, {"tags": []})

    scan(db, places)

    assert _videos(db)[0]["favorite"] == 1


def test_a_favorite_still_written_to_the_record_after_the_first_scan_is_taken_too(db, tmp_path):
    places = _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    scan(db, places)
    _record(places, video, {"favorite": True})

    scan(db, places)

    assert _videos(db)[0]["favorite"] == 1


def test_a_clip_is_linked_to_the_full_video_its_record_says_it_was_cut_from(db, tmp_path):
    places = _library(tmp_path)
    full = _keep(places, "full/sample", "video one.mp4")
    clip = _keep(places, "clips/video one", "first.mp4")
    _record(places, full, {"id": "the-full-videos-id"})
    _record(places, clip, {"clip": {"full_video_id": "the-full-videos-id"}})

    scan(db, places)

    rows = {json.loads(row["output_files"])[0]["filename"]: row for row in _videos(db)}
    assert (rows["first.mp4"]["trimmed_from"], rows["video one.mp4"]["trimmed_from"]) == (
        rows["video one.mp4"]["prompt_id"], None)


def test_a_link_the_gallery_has_outlives_what_the_videos_record_says_later(db, tmp_path):
    places = _library(tmp_path)
    full = _keep(places, "full/sample", "video one.mp4")
    other = _keep(places, "full/sample", "video two.mp4")
    clip = _keep(places, "clips/video one", "first.mp4")
    _record(places, full, {"id": "the-full-videos-id"})
    _record(places, other, {"id": "another-full-videos-id"})
    _record(places, clip, {"clip": {"full_video_id": "the-full-videos-id", "scene_offset": 12.5}})
    scan(db, places)
    _record(places, clip, {"clip": {"full_video_id": "another-full-videos-id", "scene_offset": 3.0}})

    scan(db, places)

    rows = {json.loads(row["output_files"])[0]["filename"]: row for row in _videos(db)}
    assert (rows["first.mp4"]["trimmed_from"],
            json.loads(rows["first.mp4"]["params_json"]).get("seconds_into_full_video")) == (
        rows["video one.mp4"]["prompt_id"], 12.5)


def test_a_clip_linked_before_the_gallery_kept_where_cuts_start_is_given_its_start(db, tmp_path):
    places = _library(tmp_path)
    full = _keep(places, "full/sample", "video one.mp4")
    clip = _keep(places, "clips/video one", "first.mp4")
    _record(places, full, {"id": "the-full-videos-id"})
    _record(places, clip, {"clip": {"full_video_id": "the-full-videos-id"}})
    scan(db, places)
    _record(places, clip, {"clip": {"full_video_id": "the-full-videos-id", "scene_offset": 12.5}})

    scan(db, places)

    rows = {json.loads(row["output_files"])[0]["filename"]: row for row in _videos(db)}
    assert json.loads(rows["first.mp4"]["params_json"]).get("seconds_into_full_video") == 12.5


def _alternates_in_full(db) -> dict[str, list[str]]:
    rows = _videos(db)
    full = {json.loads(row["output_files"])[0]["filename"]: row for row in rows
            if "full" in Path(json.loads(row["output_files"])[0]["library_path"]).parts}
    return {name: sorted(json.loads(other["output_files"])[0]["filename"]
                         for other in alternate_versions(row, rows))
            for name, row in full.items()}


def test_a_scan_groups_a_folders_numbered_versions_of_one_name_as_alternate_versions(db, tmp_path):
    places = _library(tmp_path)
    for name in ("video one.mp4", "video one 2.mp4", "video two.mp4"):
        _keep(places, "full/sample", name)
    _keep(places, "clips/sample", "video one.mp4")

    scan(db, places)

    assert _alternates_in_full(db) == {
        "video one.mp4": ["video one 2.mp4"],
        "video one 2.mp4": ["video one.mp4"],
        "video two.mp4": []}


def test_the_group_an_item_already_has_outlives_what_its_name_would_say(db, tmp_path):
    places = _library(tmp_path)
    for name in ("video one.mp4", "beta cut.mp4"):
        _keep(places, "full/sample", name)
    scan(db, places)
    [beta] = [row for row in _videos(db) if json.loads(row["output_files"])[0]["filename"] == "beta cut.mp4"]
    db.set_params_json(beta["prompt_id"], json.dumps({**json.loads(beta["params_json"]),
                                                      "version_group": "video one"}))
    _keep(places, "full/sample", "beta cut 2.mp4")

    scan(db, places)

    assert _alternates_in_full(db) == {
        "video one.mp4": ["beta cut 2.mp4", "beta cut.mp4"],
        "beta cut.mp4": ["beta cut 2.mp4", "video one.mp4"],
        "beta cut 2.mp4": ["beta cut.mp4", "video one.mp4"]}


def test_a_scan_takes_no_version_group_from_the_videos_records(db, tmp_path):
    places = _library(tmp_path)
    for name in ("video one.mp4", "video two.mp4"):
        _record(places, _keep(places, "full/sample", name), {"version": {"group": "video one"}})

    scan(db, places)

    assert _alternates_in_full(db) == {"video one.mp4": [], "video two.mp4": []}


def _leaves(db) -> list[list[str]]:
    rows = db.list_generations()

    def walk(group):
        if not child_groups(group):
            return [sorted(json.loads(row["output_files"])[0]["filename"] for row in group.rows)]
        return [leaf for child in child_groups(group) for leaf in walk(child)]

    return sorted(leaf for media in build_gallery_tree(rows) for leaf in walk(media))


def test_the_videos_of_one_folder_on_disk_share_a_folder_in_the_toc(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    for sorted_under, name in (("clips/video one", "first.mp4"), ("clips/video one", "second.mp4"),
                               ("clips/video two", "first.mp4"), ("full/sample", "video one.mp4")):
        _keep(places, sorted_under, name)

    scan(db, places)

    assert _leaves(db) == [["first.mp4"], ["first.mp4", "second.mp4"], ["video one.mp4"]]
    assert all(not made_here(row) for row in _videos(db))


def test_each_video_and_flick_is_under_folders_named_for_what_it_is_sorted_under(db, tmp_path):
    places = _library(tmp_path)
    _keep(places, "full/set one", "first.mp4")
    _keep(places, "clips/sample", "first.mp4")
    _keep(places, "full/sample", "video two.mp4", presentation="VR", shape="equirect_180_sbs")
    _keep(places, "genaumacher/sample", "cut one.mp4", item_type="flicks")
    write_mp4(item_place(places.library, "originals", "video three.mp4"))

    assert (scan(db, places), scan(db, places)) == (4, 0)

    assert {media.label: {folder.label: sorted(leaf.label for leaf in child_groups(folder))
                          for folder in child_groups(media)}
            for media in build_gallery_tree(db.list_generations())} == {
        "Videos": {"Set one full": ["Full"], "Sample clips": ["Clips"], "VR full": ["Sample"]},
        "Flicks": {"Genaumacher": ["Sample"]}}


def test_a_non_ai_folder_holds_its_leaf_folders_with_no_model_or_lora_between(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    _keep(places, "full/sample", "video one.mp4")
    scan(db, places)
    [row] = _videos(db)

    [videos] = build_gallery_tree(db.list_generations())
    [folder] = child_groups(videos)
    [leaf] = child_groups(folder)

    assert (folder.label, type(leaf)) == ("Sample full", SettingsGroup)
    assert folder_chain(row) == (ALL_KEY, videos.key, folder.key, leaf.key)


def test_a_non_ai_videos_tab_says_it_has_no_settings_and_cannot_generate(qtbot, tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    _keep(places, "full/sample", "video one.mp4")
    scan(db, places)
    tab = GenerateTab(ComfyUIClient(folders=SUITE_FOLDERS), db)
    qtbot.addWidget(tab)
    tab._viewport.show_media = MagicMock()

    tab.show_saved_generation(_videos(db)[0], [])

    assert (tab._form_host.isHidden(), tab._no_settings_note.isHidden(),
            tab._no_settings_note.text()) == (
        True, False, "This video wasn't generated, so it has no generation settings.")
    assert not tab._generate_pair.isEnabled()
    assert tab._generate_btn.toolTip() == (
        "A Non-AI video wasn't generated, so it can't be made again")


def test_the_line_saying_there_are_no_settings_sits_in_the_middle_of_the_empty_top_section(
        qtbot, tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    _keep(places, "full/sample", "video one.mp4")
    scan(db, places)
    tab = GenerateTab(ComfyUIClient(folders=SUITE_FOLDERS), db)
    qtbot.addWidget(tab)
    tab._viewport.show_media = MagicMock()
    tab.resize(700, 1000)
    tab.show()

    tab.show_saved_generation(_videos(db)[0], [])
    QApplication.processEvents()

    section, note = tab._settings_scroll.viewport(), tab._no_settings_note
    middle = note.mapTo(section, note.rect().center()) - section.rect().center()
    assert note.alignment() == Qt.AlignmentFlag.AlignCenter
    assert section.height() > 4 * note.fontMetrics().height()
    assert max(abs(middle.x()), abs(middle.y())) <= MARGIN_STANDARD


def test_genaumachers_cuts_are_one_folder_holding_a_folder_for_each_subcategory_and_one_for_vr(db, tmp_path):
    places = _library(tmp_path)
    vr = {"presentation": "VR", "shape": "equirect_180_sbs"}
    _keep(places, "genaumacher/sample", "cut one.mp4", item_type="flicks")
    _keep(places, "genaumacher/other", "cut two.mp4", item_type="flicks", shape="landscape")
    _keep(places, "genaumacher/other", "cut three.mp4", item_type="flicks", **vr)
    _keep(places, "genaumacher/sample", "cut four.mp4", item_type="flicks", **vr)

    scan(db, places)

    [flicks] = build_gallery_tree(db.list_generations())
    assert {folder.label: sorted((leaf.label, len(leaf.rows)) for leaf in child_groups(folder))
            for folder in child_groups(flicks)} == {"Genaumacher": [("(other/unknown)", 1), ("Sample", 1), ("VR", 2)]}


def test_an_item_already_inside_the_folder_its_videos_place_names_keeps_the_folder_it_is_in_there(db, tmp_path):
    places = _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    _record(places, video, {"id": "video-one-id"})
    scan(db, places)
    [item] = _videos(db)
    db.set_params_json(item["prompt_id"], json.dumps({"folder": "sample/full/set one"}))
    moved = _move(video, _place(places, "full/sample", "video one renamed.mp4"))
    scan(db, places)
    _move(_record_path(places, video), _record_path(places, moved))

    scan(db, places)

    [row] = _videos(db)
    assert (row["prompt_id"], json.loads(row["params_json"])["folder"]) == (item["prompt_id"], "sample/full/set one")


def test_the_vr_folders_brought_up_are_where_the_vr_videos_and_the_flicks_are_kept_as_they_were_made(tmp_path):
    assert vr_folders_in(tmp_path) == [tmp_path / "items" / "originals" / "videos" / "vr",
                                       tmp_path / "items" / "originals" / "flicks" / "vr"]


def test_a_flick_shows_the_video_genaumacher_cut_it_from_as_its_full_video_after_that_video_moved(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    _keep(places, "genaumacher/sample", "video one_topaz.mp4", stage="enhanced", item_type="flicks")
    places.cut_sessions.mkdir(parents=True)
    (places.cut_sessions / "video one.json").write_text(
        json.dumps({"video_path": str(tmp_path / "where it was" / video.name)}), encoding="utf-8")

    scan(db, places)

    rows = {row["workflow_name"]: row for row in _videos(db)}
    [flick] = [row for name, row in rows.items() if "genaumacher" in name]
    [full] = [row for name, row in rows.items() if "genaumacher" not in name]
    assert flick["trimmed_from"] == full["prompt_id"]
    assert full["trimmed_from"] is None


def test_a_flick_whose_genaumacher_record_names_the_flicks_own_id_still_shows_the_video_it_was_cut_from(tmp_path):
    db, places = Database(tmp_path / "test.db"), _library(tmp_path)
    video = _keep(places, "full/sample", "video one.mp4")
    flick = _keep(places, "genaumacher/sample", "video one_topaz.mp4", stage="enhanced", item_type="flicks")
    _record(places, flick, {"id": "shared-id"})
    places.cut_sessions.mkdir(parents=True)
    (places.cut_sessions / "video one.json").write_text(json.dumps(
        {"video_id": "shared-id", "video_path": str(tmp_path / "where it was" / video.name)}), encoding="utf-8")

    scan(db, places)

    rows = {row["workflow_name"]: row for row in _videos(db)}
    [flick_row] = [row for name, row in rows.items() if "genaumacher" in name]
    [full] = [row for name, row in rows.items() if "genaumacher" not in name]
    assert flick_row["trimmed_from"] == full["prompt_id"]
