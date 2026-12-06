from __future__ import annotations

import json
import os
from pathlib import Path

from app_support import haglio_settings

from origenerator import gallery, library_views
from origenerator.db import Database, NewGeneration
from origenerator.gallery.collection import ALL_ITEMS_KEY, FAVORITES_KEY, TRASH_KEY
from origenerator.gallery.custom import custom_collection_key
from origenerator.gallery.tree import ALL_KEY
from origenerator.item_orientation import filter_rows, orientation_key
from origenerator.library_views import LibrarySnapshot, LibraryViews
from origenerator.workflows import WORKFLOW_REGISTRY
from tests.children import run_python
from tests.real_db import kept_file, on_disk


def _image(db, prompt_id, seed):
    params = dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(), seed=seed)
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="sdxl_t2i",
                         workflow_version=WORKFLOW_REGISTRY["sdxl_t2i"].version,
                         params_json=json.dumps(params), workflow_json="{}"))
    db.update_generation(prompt_id, status="completed",
                         output_files=json.dumps([{"filename": f"{prompt_id}.png",
                                                   "subfolder": "image"}]))


def test_the_same_library_is_one_reading(tmp_path):
    db = Database(tmp_path / "test.db")
    _image(db, "pic-1", 1)
    views = LibraryViews(db)

    assert views.now() is views.now()


def test_a_change_to_the_library_is_read_at_once(tmp_path):
    db = Database(tmp_path / "test.db")
    _image(db, "pic-1", 1)
    views = LibraryViews(db)
    views.now()

    _image(Database(tmp_path / "test.db"), "pic-2", 2)

    assert [row["prompt_id"] for row in views.now().image_rows] == ["pic-2", "pic-1"]


def test_a_change_another_program_makes_to_the_library_is_read_at_once(tmp_path):
    db = Database(tmp_path / "test.db")
    _image(db, "pic-1", 1)
    views = LibraryViews(db)
    assert not views.now().image_rows[0]["favorite"]

    favorite_it = ("import sys; from origenerator.db import Database;"
               " Database(sys.argv[1]).set_generation_favorite('pic-1', True)")
    run_python(["-c", favorite_it, str(db.path)], check=True)

    assert views.now().image_rows[0]["favorite"]


def test_a_reading_holds_what_the_trash_holds(tmp_path):
    db = Database(tmp_path / "test.db")
    _image(db, "pic-1", 1)
    db.record_trashed("pic-1", db.get_generation("pic-1"), {"moves": [], "subdir": None})
    db.delete_generation("pic-1")

    assert [row["prompt_id"] for row in LibraryViews(db).now().held_rows] == ["pic-1"]


def test_a_settings_folder_is_looked_up_once_for_each_reading(tmp_path, monkeypatch):
    db = Database(tmp_path / "test.db")
    _image(db, "pic-1", 1)
    lookups = []
    lookup = gallery.rows_in_settings
    monkeypatch.setattr(gallery, "rows_in_settings",
                        lambda *args: lookups.append(args) or lookup(*args))
    library = LibraryViews(db).now()
    folder = ("sdxl_t2i", gallery.settings_signature(
        "sdxl_t2i", library.rows[0]["params_json"], library.image_config_index,
        workflow_version=library.rows[0]["workflow_version"]))

    assert [row["prompt_id"] for row in library.in_settings(folder)] == ["pic-1"]
    library.in_settings(folder)
    assert len(lookups) == 1


def _listed(prompt_id, *, orientation="landscape", source="generated", favorite=False, seed=1):
    return {"prompt_id": prompt_id, "shape": orientation, "source": source, "favorite": favorite,
            "workflow_name": "sdxl_t2i", "status": "completed",
            "params_json": json.dumps({"positive_prompt": "scene one", "seed": seed}),
            "output_files": json.dumps([{"filename": f"{prompt_id}.png"}])}


def test_a_reading_finds_each_row_by_its_id():
    rows = [_listed("pic-1"), _listed("pic-2")]

    library = LibrarySnapshot(rows)

    assert library.rows_by_id["pic-2"] is rows[1]
    assert library.rows_by_id.get("nobody") is None


def test_the_map_of_a_orientation_holds_what_is_on_the_map_in_that_orientation():
    rows = [_listed("tall", orientation="portrait"), _listed("wide", orientation="landscape"),
            _listed("left-out", orientation="portrait", source="left_out")]
    library = LibrarySnapshot(rows)

    assert [row["prompt_id"] for row in library.on_the_map("portrait")] == ["tall"]
    assert library.on_the_map("portrait") is library.on_the_map("portrait")


def test_a_reading_knows_which_items_are_favorites():
    library = LibrarySnapshot([_listed("pic-1", favorite=True), _listed("pic-2")])

    assert [library.is_favorite(name) for name in ("pic-1", "pic-2", "not-listed")] == [
        True, False, False]


def test_a_readings_tree_of_a_orientation_is_the_gallery_tree_of_that_orientations_rows():
    rows = [_listed("tall", orientation="portrait"), _listed("wide"), _listed("tall-too", orientation="portrait")]
    meta = {"image": {"custom_name": "Stills", "favorite": True}}

    library = LibrarySnapshot(rows, folder_meta=meta, name_of=lambda prompt_id: prompt_id)

    assert library.image_index == gallery.start_frame_index(rows)
    assert library.tree("portrait") == gallery.build_gallery_tree(
        filter_rows(rows, "portrait"), meta, image_index=library.image_index,
        name_of=lambda prompt_id: prompt_id)
    assert library.tree("portrait") is library.tree("portrait")
    assert [row["prompt_id"] for row in gallery.rows_under(library.tree("landscape")[0])] == ["wide"]


def test_a_reading_of_a_library_that_has_not_moved_keeps_the_trees_of_the_reading_before_it():
    rows = [_listed("tall", orientation="portrait"), _listed("wide")]
    before = LibrarySnapshot(rows)
    before.tree("portrait")

    after = LibrarySnapshot([dict(row) for row in rows], previous=before)

    assert after.tree("portrait") is before.tree("portrait")
    assert after.image_index is before.image_index
    assert after.tree("landscape") == before.tree("landscape")


def test_a_reading_keeps_each_row_the_reading_before_it_read_unchanged():
    before = LibrarySnapshot([_listed("pic-1"), _listed("pic-2")])

    after = LibrarySnapshot([_listed("pic-1"), _listed("pic-2", favorite=True)], previous=before)

    assert after.rows[0] is before.rows[0]
    assert after.rows[1] is not before.rows[1]
    assert after.rows_by_id["pic-2"]["favorite"]


def _in_workflow(prompt_id, workflow_name, **changes):
    return {**_listed(prompt_id), "workflow_name": workflow_name, **changes}


def _workflows_in(library, orientation="landscape"):
    (images,) = library.tree(orientation)
    return {workflow.workflow_name: workflow for workflow in gallery.child_groups(images)}


def test_a_change_inside_one_workflow_leaves_the_other_workflows_folders_as_they_were():
    rows = [_in_workflow("sdxl-1", "sdxl_t2i"), _in_workflow("flux-1", "flux_t2i_upscaled")]
    before = LibrarySnapshot(rows)
    _workflows_in(before)

    after = LibrarySnapshot([_in_workflow("sdxl-1", "sdxl_t2i", seed=7), dict(rows[1])],
                            previous=before)

    assert _workflows_in(after)["flux_t2i_upscaled"] is _workflows_in(before)["flux_t2i_upscaled"]
    assert _workflows_in(after)["sdxl_t2i"] is not _workflows_in(before)["sdxl_t2i"]
    assert after.tree("landscape") == gallery.build_gallery_tree(
        after.rows, image_index=after.image_index)


def test_a_folder_renamed_draws_every_workflows_folders_again():
    rows = [_in_workflow("sdxl-1", "sdxl_t2i"), _in_workflow("flux-1", "flux_t2i_upscaled")]
    before = LibrarySnapshot(rows)
    _workflows_in(before)

    after = LibrarySnapshot([dict(row) for row in rows], previous=before,
                            folder_meta={"image": {"custom_name": "Stills"}})

    assert _workflows_in(after)["flux_t2i_upscaled"] is not _workflows_in(before)["flux_t2i_upscaled"]
    assert after.tree("landscape")[0].label == "Stills"


def _models_in(library, orientation):
    (images,) = library.tree(orientation)
    (workflow,) = gallery.child_groups(images)
    return {model.label: model.key for model in gallery.child_groups(workflow)}


def _made_with(prompt_id, checkpoint, *, orientation="landscape", favorite=False, source="generated",
               completed_at="2026-11-01 10:00:00"):
    row = _listed(prompt_id, orientation=orientation, favorite=favorite, source=source)
    row["params_json"] = json.dumps({"positive_prompt": "scene one", "seed": 1,
                                     "checkpoint": checkpoint})
    row["completed_at"] = completed_at
    return row


def test_a_folders_latest_is_what_that_folder_holds_of_the_orientation_newest_first():
    rows = [_made_with("a1", "alpha.safetensors", completed_at="2026-11-01 09:00:00"),
            _made_with("a2", "alpha.safetensors", completed_at="2026-11-01 11:00:00"),
            _made_with("b1", "beta.safetensors"),
            _made_with("tall", "alpha.safetensors", orientation="portrait"),
            _made_with("trial", "alpha.safetensors", source="experiment")]
    library = LibrarySnapshot(rows)

    latest_in_alpha = library.in_collection(ALL_ITEMS_KEY, "landscape",
                                            _models_in(library, "landscape")["alpha"])

    assert [row["prompt_id"] for row in latest_in_alpha] == ["a2", "a1"]
    assert [row["prompt_id"] for row in library.in_collection(ALL_ITEMS_KEY, "portrait", ALL_KEY)] == ["tall"]


def test_what_a_collection_holds_in_a_folder_is_gathered_once():
    rows = [_made_with("a1", "alpha.safetensors", completed_at="2026-11-01 09:00:00")]
    library = LibrarySnapshot(rows)
    alpha = _models_in(library, "landscape")["alpha"]

    listed = [library.in_collection(ALL_ITEMS_KEY, "landscape", alpha) for _ in range(2)]

    assert listed[0] is listed[1], (
        "the list of every item was gathered again at each question of the buttons over it")


def test_favorites_are_the_items_that_are_favorites_themselves_whatever_their_folder_is():
    rows = [_made_with("a1", "alpha.safetensors", favorite=True),
            _made_with("a2", "alpha.safetensors"),
            _made_with("b1", "beta.safetensors")]
    library = LibrarySnapshot(rows)
    alpha = _models_in(library, "landscape")["alpha"]
    library = LibrarySnapshot(rows, folder_meta={alpha: {"custom_name": None, "favorite": True}})

    favorites = library.in_collection(FAVORITES_KEY, "landscape", ALL_KEY)

    assert [row["prompt_id"] for row in favorites] == ["a1"]


def test_a_leaf_folder_holds_its_items_of_every_orientation_shown():
    rows = [_made_with("wide", "alpha.safetensors"),
            _made_with("tall", "alpha.safetensors", orientation="portrait"),
            _made_with("other", "beta.safetensors")]
    library = LibrarySnapshot(rows)
    alpha_leaf = gallery.settings_folder_key(rows[0])

    held = library.leaf_folders(("landscape", "portrait"), {alpha_leaf})[alpha_leaf]

    assert sorted(row["prompt_id"] for row in held) == ["tall", "wide"]


def test_only_the_leaf_folders_asked_for_are_gathered():
    rows = [_made_with("wide", "alpha.safetensors"), _made_with("other", "beta.safetensors")]
    library = LibrarySnapshot(rows)
    alpha_leaf = gallery.settings_folder_key(rows[0])

    assert list(library.leaf_folders(("landscape", "portrait"), {alpha_leaf})) == [alpha_leaf]


def test_the_trash_of_a_folder_holds_what_was_deleted_from_it():
    kept = _made_with("a1", "alpha.safetensors")
    held = [_made_with("d1", "alpha.safetensors"), _made_with("d2", "beta.safetensors")]
    library = LibrarySnapshot([kept], held)

    in_alpha = library.in_collection(TRASH_KEY, "landscape", _models_in(library, "landscape")["alpha"])

    assert [row["prompt_id"] for row in in_alpha] == ["d1"]
    assert library.held_rows is held


def test_a_collection_key_with_its_orientation_names_what_a_reading_lists_there():
    rows = [_made_with("a1", "alpha.safetensors"), _made_with("tall", "alpha.safetensors", orientation="portrait")]
    library = LibrarySnapshot(rows)

    assert [row["prompt_id"] for row in library.rows_at(orientation_key(ALL_ITEMS_KEY, "portrait"))] == ["tall"]
    assert library.rows_at("not/a/collection") == []


def test_a_reading_deals_its_rows_to_a_orientation_once_however_often_it_is_asked(monkeypatch):
    dealt = []
    filter_rows = library_views.filter_rows
    monkeypatch.setattr(library_views, "filter_rows",
                        lambda rows, orientation, *orientation_of: dealt.append(orientation)
                        or filter_rows(rows, orientation, *orientation_of))
    library = LibrarySnapshot([_made_with("a1", "alpha.safetensors"), _made_with("b1", "beta.safetensors")])

    library.on_orientation("landscape")
    library.in_collection(FAVORITES_KEY, "landscape", ALL_KEY)
    library.in_collection(ALL_ITEMS_KEY, "landscape", ALL_KEY)
    once = len(dealt)
    library.on_orientation("landscape")
    library.in_collection(FAVORITES_KEY, "landscape", ALL_KEY)
    library.in_collection(ALL_ITEMS_KEY, "landscape", ALL_KEY)

    assert library.on_orientation("landscape") == filter_rows(library.rows, "landscape")
    assert len(dealt) == once


def test_a_favorite_given_after_the_reading_was_taken_still_counts_since_the_gallery_favorites_rows_in_place():
    row = _listed("pic-1")
    library = LibrarySnapshot([row])
    assert library.is_favorite("pic-1") is False

    row["favorite"] = 1

    assert library.is_favorite("pic-1") is True


def test_a_folder_key_with_its_orientation_names_what_a_reading_holds_under_that_folder():
    rows = [_made_with("a1", "alpha.safetensors"), _made_with("a2", "alpha.safetensors"),
            _made_with("b1", "beta.safetensors")]
    library = LibrarySnapshot(rows)
    alpha = _models_in(library, "landscape")["alpha"]

    assert [row["prompt_id"] for row in library.rows_at(orientation_key(alpha, "landscape"))] == ["a1", "a2"]
    assert [row["prompt_id"] for row in library.rows_at(orientation_key(ALL_KEY, "landscape"))] == ["a1", "a2", "b1"]
    assert library.rows_at(orientation_key("nobody/knows", "landscape")) == []
    assert library.ids_at(orientation_key(alpha, "landscape")) == frozenset({"a1", "a2"})
    assert library.ids_at(orientation_key(alpha, "landscape")) is library.ids_at(orientation_key(alpha, "landscape"))


def test_a_custom_collection_of_a_orientation_gathers_the_folders_and_items_its_record_names():
    rows = [_made_with("a1", "alpha.safetensors"), _made_with("b1", "beta.safetensors"),
            _made_with("tall", "alpha.safetensors", orientation="portrait")]
    alpha = _models_in(LibrarySnapshot(rows), "landscape")["alpha"]
    records = [{"id": 3, "name": "Picks", "side": "landscape", "folders": [alpha], "items": ["b1"]}]

    library = LibrarySnapshot(rows, custom_collections=records)

    (picks,) = library.custom_collections("landscape")
    assert (picks.key, picks.label) == (custom_collection_key(3), "Picks")
    assert sorted(row["prompt_id"] for row in library.rows_at(orientation_key(picks.key, "landscape"))) == ["a1", "b1"]
    assert library.custom_collections("portrait") == []


def _no_upscales(monkeypatch):
    monkeypatch.setattr(library_views.EvolverUpscales, "scan",
                        lambda *args: library_views.EvolverUpscales({}))


def test_a_reading_resolves_each_slides_file_once_however_many_sets_ask_for_it(monkeypatch):
    _no_upscales(monkeypatch)
    rows = [on_disk(_listed("pic-1")), on_disk(_listed("pic-2"))]
    library = LibrarySnapshot(rows)

    first = library.slides_of(rows)
    kept_file("pic-2.png").unlink()
    again = library.slides_of([rows[1]])

    assert first == [(kept_file("pic-1.png"), "image", "pic-1", None),
                     (kept_file("pic-2.png"), "image", "pic-2", None)]
    assert again == [first[1]], "looked up again, the file taken away since would leave no slide"


def test_a_row_whose_files_changed_is_resolved_again_within_the_same_reading(monkeypatch):
    _no_upscales(monkeypatch)
    row = on_disk(_listed("pic-1"))
    library = LibrarySnapshot([row])
    library.slides_of([row])

    changed = on_disk({**row, "output_files": json.dumps([{"filename": "pic-1_v2.png"}])})

    assert library.slides_of([changed]) == [(kept_file("pic-1_v2.png"), "image", "pic-1", None)]


def _a_video(prompt_id):
    return on_disk({**_listed(prompt_id),
                    "output_files": json.dumps([{"filename": f"{prompt_id}.mp4"}])})


def test_a_reading_scans_evolvers_upscales_once(monkeypatch):
    scanned = []
    monkeypatch.setattr(library_views.EvolverUpscales, "scan",
                        lambda *args: scanned.append(args) or library_views.EvolverUpscales({}))
    library = LibrarySnapshot([_a_video("pic-1"), _a_video("pic-2")])

    library.slides_of(library.rows)
    library.versions_of(library.rows)
    library.slides_of(library.rows)

    assert len(scanned) == 1, (
        "listed afresh at every look, Evolver's folder of upscales was read three to eight "
        "times over before a double-clicked slideshow could open")


def _another_sites_upscale(evolvers, monkeypatch, *, with_its_original: bool = True):
    kino = evolvers.parent / "kino"
    settings = evolvers.parent / "settings.json"
    settings.write_text(json.dumps({"kino_dir": str(kino)}), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(settings))
    upscale = kino / "2D" / "AI" / "landscape" / "example_site" / "scene one_topaz.mp4"
    original = evolvers / "1_sorted" / "example_site" / "landscape" / "scene one.mp4"
    for video in (upscale, *((original,) if with_its_original else ())):
        video.parent.mkdir(parents=True)
        video.write_bytes(b"video")
    row = {"prompt_id": "o1", "workflow_name": "outside video: example_site",
           "source": "outside", "params": "{}", "thumbnail_path": None,
           "output_files": json.dumps([{"filename": upscale.name, "path": str(upscale)}])}
    return row, upscale, original


def test_another_sites_upscale_steps_to_the_video_it_was_made_from(tmp_path, monkeypatch):
    row, upscale, original = _another_sites_upscale(tmp_path / "AI", monkeypatch)

    assert LibrarySnapshot([row], evolvers_folder=tmp_path / "AI").versions_of([row]) == {
        str(upscale): [(upscale, "video", "Evolved", ()), (original, "video", "Original", ())]}


def _filed_in_a_reorganized_library(library, stage: str, name: str) -> tuple[dict, Path]:
    video = library / "items" / stage / "videos/2D/landscape/AI/external_site/example_site" / name
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    return {"prompt_id": "o1", "workflow_name": "outside video: example_site",
            "source": "outside", "params": "{}", "thumbnail_path": None,
            "output_files": json.dumps([{"filename": video.name, "path": str(video)}])}, video


def test_in_a_reorganized_library_an_enhanced_video_steps_to_its_original_and_an_original_to_nothing(tmp_path):
    original_row, original = _filed_in_a_reorganized_library(tmp_path, "originals", "scene one.mp4")
    row, enhanced = _filed_in_a_reorganized_library(tmp_path, "enhanced", "scene one_topaz.mp4")

    assert LibrarySnapshot([row], evolvers_folder=tmp_path / "AI").versions_of([row]) == {
        str(enhanced): [(enhanced, "video", "Evolved", ()), (original, "video", "Original", ())]}
    assert LibrarySnapshot([original_row], evolvers_folder=tmp_path / "AI").versions_of([original_row]) == {}


def test_another_sites_upscale_whose_original_is_gone_has_no_other_version(tmp_path, monkeypatch):
    row, _upscale, _original = _another_sites_upscale(tmp_path / "AI", monkeypatch, with_its_original=False)

    assert LibrarySnapshot([row], evolvers_folder=tmp_path / "AI").versions_of([row]) == {}


def test_a_reading_after_another_works_out_only_the_changed_rows_orientation(monkeypatch):
    asked = []
    real = library_views.row_orientation
    monkeypatch.setattr(library_views, "row_orientation", lambda row: asked.append(row["prompt_id"])
                        or real(row))
    before = LibrarySnapshot([_listed("tall", orientation="portrait"), _listed("wide")])
    before.tree("portrait")
    asked.clear()

    after = LibrarySnapshot([_listed("tall", orientation="landscape"), _listed("wide")], previous=before)

    assert [row["prompt_id"] for row in gallery.rows_under(after.tree("landscape")[0])] == [
        "tall", "wide"]
    assert after.on_orientation("portrait") == []
    assert asked == ["tall"]


def test_a_reading_after_another_judges_only_the_changed_rows_enhanced(monkeypatch):
    asked = []
    real = gallery.enhanced_generations
    monkeypatch.setattr(
        gallery, "enhanced_generations",
        lambda rows, is_enhanced: asked.extend(row["prompt_id"] for row in rows)
        or real(rows, is_enhanced))
    before = LibrarySnapshot([_listed("pic-1"), _listed("pic-2")])
    assert before.enhanced_rows == []
    asked.clear()

    after = LibrarySnapshot([_listed("pic-1"), _listed("pic-2", favorite=True)], previous=before)

    assert after.enhanced_rows == []
    assert asked == ["pic-2"]


def test_a_reading_after_another_indexes_only_the_changed_rows_start_frames(monkeypatch):
    asked = []
    real = gallery.start_frame_index
    monkeypatch.setattr(gallery, "start_frame_index",
                        lambda rows: asked.extend(row["prompt_id"] for row in rows) or real(rows))
    rows = [_listed("pic-1"), _listed("pic-2")]
    before = LibrarySnapshot(rows)
    assert before.image_index == real(rows)
    asked.clear()
    changed = [_listed("pic-1"), _listed("pic-2", seed=9)]

    after = LibrarySnapshot(changed, previous=before)

    assert after.image_index == real(changed)
    assert asked == ["pic-2"]


def _video_upscaled_by_evolver(tmp_path, monkeypatch, prompt_id: str) -> dict:
    video = tmp_path / "videos" / f"{prompt_id}.mp4"
    upscale = tmp_path / "kino" / "landscape" / "origenerator" / f"{prompt_id}_topaz.mp4"
    for made in (video, upscale):
        made.parent.mkdir(parents=True, exist_ok=True)
        made.write_bytes(b"video")
    os.utime(video, (1_000, 1_000))
    monkeypatch.setattr(library_views.EvolverUpscales, "scan",
                        lambda *args: library_views.EvolverUpscales({prompt_id: upscale}))
    return {**_listed(prompt_id), "workflow_name": "wan22_i2v",
            "output_files": json.dumps([{"filename": video.name, "path": str(video)}])}


def test_a_video_that_plays_as_its_evolver_upscale_counts_as_enhanced(tmp_path, monkeypatch):
    upscaled = _video_upscaled_by_evolver(tmp_path, monkeypatch, "vid-1")
    plain_file = tmp_path / "videos" / "vid-2.mp4"
    plain_file.write_bytes(b"video")
    plain = {**_listed("vid-2"), "workflow_name": "wan22_i2v",
             "output_files": json.dumps([{"filename": plain_file.name, "path": str(plain_file)}])}
    library = LibrarySnapshot([upscaled, plain])

    assert [library.is_enhanced_id(name) for name in ("vid-1", "vid-2")] == [True, False]


def test_a_video_with_an_upscale_is_enhanced_in_the_enhanced_folder_and_on_a_slideshow_alike(
        tmp_path, monkeypatch):
    upscaled = _video_upscaled_by_evolver(tmp_path, monkeypatch, "vid-1")
    library = LibrarySnapshot([upscaled])

    assert library.is_enhanced(upscaled) is True
    assert library.is_enhanced_id("vid-1") is True
    assert [row["prompt_id"] for row in library.enhanced_rows] == ["vid-1"]


def test_a_reading_after_evolver_upscaled_a_video_judges_that_video_again(
        tmp_path, monkeypatch):
    video = _video_upscaled_by_evolver(tmp_path, monkeypatch, "vid-1")
    upscaled = library_views.EvolverUpscales.scan()
    monkeypatch.setattr(library_views.EvolverUpscales, "scan",
                        lambda *args: library_views.EvolverUpscales({}))
    before = LibrarySnapshot([video])
    assert before.enhanced_rows == []

    monkeypatch.setattr(library_views.EvolverUpscales, "scan", lambda *args: upscaled)
    after = LibrarySnapshot([video], previous=before)

    assert [row["prompt_id"] for row in after.enhanced_rows] == ["vid-1"]


def test_an_image_origenerator_enhanced_counts_as_enhanced_and_one_it_did_not_does_not(
        monkeypatch):
    _no_upscales(monkeypatch)
    enhanced = on_disk({**_listed("pic-1"), "params_json": json.dumps({"enhance": True})})
    library = LibrarySnapshot([enhanced, on_disk(_listed("pic-2"))])

    assert [library.is_enhanced_id(name) for name in ("pic-1", "pic-2")] == [True, False]


def test_a_video_brought_in_as_another_sites_upscale_counts_as_enhanced(tmp_path, monkeypatch):
    row, _upscale, _original = _another_sites_upscale(tmp_path / "AI", monkeypatch)

    assert LibrarySnapshot([row]).is_enhanced_id("o1") is True


def test_a_video_with_no_file_yet_is_not_enhanced(tmp_path, monkeypatch):
    upscaled = _video_upscaled_by_evolver(tmp_path, monkeypatch, "vid-1")
    being_made = {**upscaled, "status": "running", "output_files": None}

    assert LibrarySnapshot([being_made]).is_enhanced_id("vid-1") is False


def test_the_videos_files_are_indexed_once_for_every_file_asked_after(monkeypatch):
    video = {"id": 2, "prompt_id": "vid-1", "workflow_name": "wan22_i2v", "status": "completed",
             "output_files": json.dumps([{"filename": "made_here_00001_.mp4"}])}
    image = {"id": 1, "prompt_id": "pic-1", "workflow_name": "sdxl_t2i", "status": "completed",
             "output_files": json.dumps([{"filename": "made_here_00001_.png"}])}
    library = LibrarySnapshot([video, image])
    indexed = []
    index_of = library_views.FilesMade.of
    monkeypatch.setattr(library_views.FilesMade, "of",
                        lambda rows: indexed.append(len(rows)) or index_of(rows))

    found = [library.videos_made.generation_of(f"C:/library/{name}")
             for name in ("made_here_00001_.mp4", "made_here_00001__topaz.mp4", "other.mp4")]

    assert (found, indexed) == (["vid-1", "vid-1", None], [1])


def test_the_versions_of_many_videos_read_where_kino_files_its_upscales_once(
        tmp_path, monkeypatch):
    rows = []
    for n in range(5):
        video = tmp_path / "videos" / f"video {n}.mp4"
        video.parent.mkdir(parents=True, exist_ok=True)
        video.write_bytes(b"video")
        rows.append({"prompt_id": f"v{n}", "workflow_name": "wan22_i2v", "params": "{}",
                     "thumbnail_path": None,
                     "output_files": json.dumps([{"filename": video.name, "path": str(video)}])})
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"kino_dir": str(tmp_path / "kino")}), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(settings))
    asked = []
    read_text = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda path, *a, **k: (
        asked.append(1) if path == settings else None) or read_text(path, *a, **k))

    assert LibrarySnapshot(rows, evolvers_folder=tmp_path / "AI").versions_of(rows) == {}
    assert len(asked) <= 1


def _made_row(prompt_id, workflow_name, params, filename):
    return {"prompt_id": prompt_id, "workflow_name": workflow_name, "workflow_version": "v1",
            "status": "completed", "source": "generated", "created_at": "2026-01-01",
            "params_json": json.dumps(params),
            "output_files": json.dumps([{"filename": filename, "subfolder": ""}])}


def _folders_under(groups) -> dict:
    found = {}
    for group in groups:
        found[group.key] = group
        found.update(_folders_under(gallery.child_groups(group)))
    return found


def test_a_new_item_named_leaves_the_video_folders_it_did_not_touch_as_they_were():
    image = _made_row("i1", "sdxl_t2i", {"positive_prompt": "scene one", "seed": 1},
                      "sdxl_t2i_i1.png")
    video = _made_row("v1", "wan22_i2v", {"positive_prompt": "a slow turn", "seed": 1,
                                          "input_image": "sdxl_t2i_i1.png"}, "wan22_i2v_v1.mp4")
    names = {"i1": "image one"}
    version = [1]
    first = LibrarySnapshot([image, video], name_of=names.get, names_version=lambda: version[0])
    drawn = _folders_under(first.tree("landscape"))
    added = _made_row("i2", "sdxl_t2i", {"positive_prompt": "scene two", "seed": 2},
                      "sdxl_t2i_i2.png")
    names["i2"], version[0] = "image two", 2

    again = LibrarySnapshot([image, video, added], name_of=names.get,
                            names_version=lambda: version[0], previous=first)

    videos = {key: group for key, group in drawn.items() if key.startswith("video/")}
    redrawn = _folders_under(again.tree("landscape"))
    assert videos
    assert all(redrawn[key] is group for key, group in videos.items())


def test_a_new_name_for_a_start_image_draws_again_the_folders_that_show_it():
    image = _made_row("i1", "sdxl_t2i", {"positive_prompt": "scene one", "seed": 1},
                      "sdxl_t2i_i1.png")
    video = _made_row("v1", "wan22_i2v", {"positive_prompt": "a slow turn", "seed": 1,
                                          "input_image": "sdxl_t2i_i1.png"}, "wan22_i2v_v1.mp4")
    names = {"i1": "image one"}
    version = [1]
    first = LibrarySnapshot([image, video], name_of=names.get, names_version=lambda: version[0])
    drawn = _folders_under(first.tree("landscape"))
    names["i1"], version[0] = "image renamed", 2

    again = LibrarySnapshot([image, video], name_of=names.get,
                            names_version=lambda: version[0], previous=first)

    redrawn = _folders_under(again.tree("landscape"))
    showing = [key for key, group in redrawn.items() if group.label == "image renamed"]
    assert showing
    assert all(redrawn[key] is not drawn[key] for key in showing)


def test_the_one_item_for_each_stretch_is_found_from_settings_the_library_has_read_before(
        tmp_path, monkeypatch):
    db = Database(tmp_path / "test.db")
    _image(db, "pic-1", 1)
    _image(db, "pic-2", 2)
    before = LibrarySnapshot(db.list_generations())
    before.one_per_stretch(before.rows)
    _image(db, "pic-3", 3)
    library = LibrarySnapshot(db.list_generations(), previous=before)
    keyed = []
    settings_key = gallery.settings_folder_key
    monkeypatch.setattr(gallery, "settings_folder_key", lambda row, index: keyed.append(
        row["prompt_id"]) or settings_key(row, index))

    [stands_for_all] = library.one_per_stretch(library.rows)

    assert (stands_for_all["prompt_id"], keyed) == ("pic-3", ["pic-3"])
