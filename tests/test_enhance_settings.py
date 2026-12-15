from __future__ import annotations

import json

import pytest

from origenerator import gallery
from origenerator.db import Database, NewGeneration
from origenerator.gallery.enhance import (
    displayed_versions,
    enhance_params_for,
    enhancement_versions,
    fix_params_for,
    remove_versions,
    version_matching_params,
    version_matching_settings,
)
from origenerator.gallery.enhance_fold import fold_enhancement
from origenerator.gallery.enhance_settings import (
    MATCH_SOURCE_MODEL,
    EnhanceSettings,
    default_enhance_params,
    describe_enhance_params,
    enhance_settings_fields,
    fix_details,
    full_settings,
    version_settings,
)
from origenerator.workflows import detail_parts
from origenerator.workflows.detail_parts import DEFAULT_FIX_DENOISE
from tests.places_support import places_in


def _source_row(filename="sdxl_t2i_src.png", checkpoint="anemone_v3.safetensors"):
    return {
        "prompt_id": "src",
        "workflow_name": "sdxl_t2i",
        "params_json": json.dumps({
            "positive_prompt": "a lantern on a jetty",
            "negative_prompt": "blurry",
            "checkpoint": checkpoint,
        }),
        "output_files": json.dumps(
            [{"filename": filename, "subfolder": "image", "type": "output"}]
        ),
    }



def test_an_unconfigured_folder_reads_as_the_defaults_with_the_tick_off():
    settings = EnhanceSettings.parse(None)
    assert settings.auto is False
    assert settings.params == default_enhance_params()
    assert settings.params["checkpoint"] == MATCH_SOURCE_MODEL


@pytest.mark.parametrize("raw", ["", "not json", "[]", "null"])
def test_unreadable_stored_settings_fall_back_to_the_defaults(raw):
    assert EnhanceSettings.parse(raw) == EnhanceSettings.parse(None)


def test_settings_round_trip_through_json():
    settings = EnhanceSettings(auto=True, params={"enhance_scale": 3.0,
                                                  "enhance_steps": 30,
                                                  "enhance_denoise": 0.25})
    back = EnhanceSettings.parse(settings.to_json())
    assert back.auto is True
    assert back.params["enhance_scale"] == 3.0
    assert back.params["enhance_steps"] == 30
    assert back.params["enhance_denoise"] == 0.25
    assert back.params["upscale_model"] == default_enhance_params()["upscale_model"]


def test_stored_settings_cannot_smuggle_in_params_outside_the_panel():
    back = EnhanceSettings.parse(json.dumps(
        {"auto": True, "params": {"input_image": "elsewhere.png", "enhance_steps": 12}}
    ))
    assert "input_image" not in back.params
    assert back.params["enhance_steps"] == 12



def test_enhance_params_take_the_folders_settings_over_the_workflow_defaults():
    settings = EnhanceSettings(auto=False, params={
        "enhance_scale": 1.5, "enhance_steps": 35, "enhance_denoise": 0.4,
        "upscale_model": "some_other_upscaler.pt", "checkpoint": MATCH_SOURCE_MODEL,
    })
    params = enhance_params_for(_source_row(), settings)
    assert params["enhance_scale"] == 1.5
    assert params["enhance_steps"] == 35
    assert params["enhance_denoise"] == 0.4
    assert params["upscale_model"] == "some_other_upscaler.pt"
    assert params["input_image"] == "image/sdxl_t2i_src.png [output]"
    assert params["positive_prompt"] == "a lantern on a jetty"
    assert params["negative_prompt"] == "blurry"


def test_the_detail_pass_is_one_of_the_settings_the_panel_sets():
    settings = EnhanceSettings(params={"enhance_detail_fixes": {"teeth": 0.5}})
    params = enhance_params_for(_source_row(), settings)
    assert params["enhance_detail_fixes"] == {"teeth": 0.5}
    unset = enhance_params_for(_source_row(), EnhanceSettings())
    assert unset["enhance_detail_fixes"] == {}


def test_the_default_model_leaves_the_source_image_its_own_checkpoint():
    params = enhance_params_for(_source_row(), EnhanceSettings())
    assert params["checkpoint"] == "anemone_v3.safetensors", (
        "the model that made an image keeps its enhancement in the image's own style")


def test_pinning_a_model_in_the_folder_overrides_the_sources_own():
    settings = EnhanceSettings(params={"checkpoint": "driftwood_v1.safetensors"})
    params = enhance_params_for(_source_row(), settings)
    assert params["checkpoint"] == "driftwood_v1.safetensors"


def test_no_settings_at_all_still_yields_the_workflow_defaults():
    params = enhance_params_for(_source_row())
    defaults = gallery.default_enhance_params()
    assert params["enhance_scale"] == defaults["enhance_scale"]
    assert params["enhance_steps"] == defaults["enhance_steps"]



def _enhance_row(prompt_id, filename, **settings):
    params = {"input_image": "image/sdxl_t2i_src.png [output]", **settings}
    return {
        "prompt_id": prompt_id,
        "workflow_name": "image_enhance",
        "params_json": json.dumps(params),
        "output_files": json.dumps(
            [{"filename": filename, "subfolder": "image", "type": "output"}]
        ),
    }


def _seed_source(db, filename="sdxl_t2i_src.png"):
    db.insert_generation(NewGeneration(
        prompt_id="src", workflow_name="sdxl_t2i", workflow_version="v004",
        positive_prompt="a lantern on a jetty", seed=1,
        params_json=json.dumps({"positive_prompt": "a lantern on a jetty"}),
        workflow_json="{}",
    ))
    db.update_generation("src", status="completed", output_files=json.dumps(
        [{"filename": filename, "subfolder": "image", "type": "output"}]))


def _add_and_fold(db, prompt_id, filename, **settings):
    db.insert_generation(NewGeneration(
        prompt_id=prompt_id, workflow_name="image_enhance", workflow_version="v001",
        params_json=json.dumps({"input_image": "image/sdxl_t2i_src.png [output]", **settings}),
        workflow_json="{}",
    ))
    db.update_generation(prompt_id, status="completed", output_files=json.dumps(
        [{"filename": filename, "subfolder": "image", "type": "output"}]))
    return fold_enhancement(db, db.get_generation(prompt_id))


def test_an_unenhanced_image_has_no_versions():
    assert enhancement_versions(_source_row()) == []


def test_an_inline_enhanced_image_lists_the_one_enhancement_it_received():
    row = dict(_source_row(), params_json=json.dumps({
        "positive_prompt": "a lantern on a jetty",
        "enhance": True, "enhance_scale": 2.0, "enhance_steps": 20,
        "enhance_denoise": 0.15,
    }))
    (version,) = enhancement_versions(row)
    assert version.label == "Enhancement 1/1"
    assert version.settings == "2x · 20 steps · 0.15 redraw", (
        "named by the settings its tail ran at, it can still be dragged onto the pane and reused")
    assert version.file["filename"] == "sdxl_t2i_src.png"


def test_a_batch_the_tail_finished_lists_one_version_not_one_per_file():
    row = dict(
        _source_row(),
        params_json=json.dumps({"enhance": True, "enhance_scale": 2.0}),
        output_files=json.dumps([
            {"filename": "sdxl_t2i_a.png", "subfolder": "image", "type": "output"},
            {"filename": "sdxl_t2i_b.png", "subfolder": "image", "type": "output"},
        ]),
    )
    assert [lvl.label for lvl in enhancement_versions(row)] == ["Enhancement 1/1"]


def test_a_batch_of_several_files_is_not_mistaken_for_versions():
    batch = dict(_source_row(), output_files=json.dumps([
        {"filename": "sdxl_t2i_a.png", "subfolder": "image", "type": "output"},
        {"filename": "sdxl_t2i_b.png", "subfolder": "image", "type": "output"},
    ]))
    assert enhancement_versions(batch) == []


def test_each_fold_adds_a_version_naming_the_settings_that_made_it(tmp_path):
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    _add_and_fold(db, "e1", "image_enhance_00001_.png",
                  enhance_scale=2.0, enhance_steps=20, enhance_denoise=0.15)
    _add_and_fold(db, "e2", "image_enhance_00002_.png",
                  enhance_scale=3.0, enhance_steps=40, enhance_denoise=0.35)

    versions = enhancement_versions(db.get_generation("src"))
    assert [lvl.label for lvl in versions] == ["Enhancement 2/2", "Enhancement 1/2", "Original"]
    assert versions[0].file["filename"] == "image_enhance_00002_.png"
    assert versions[0].settings == "3x · 40 steps · 0.35 redraw"
    assert versions[1].settings == "2x · 20 steps · 0.15 redraw"
    assert versions[2].settings == ""
    assert versions[2].is_original
    places = places_in(tmp_path / "output")
    for version in versions:
        on_disk = gallery.output_file_path(version.file, places)
        on_disk.parent.mkdir(parents=True, exist_ok=True)
        on_disk.write_bytes(b"")
    opened, _kind = gallery.resolve_preview(db.get_generation("src"), places)
    assert opened.name == versions[0].file["filename"], (
        "the versions are listed most-enhanced first, which is also what the preview opens on")


def test_each_enhancement_is_counted_out_of_the_enhancements_and_the_original_is_not(tmp_path):
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    _add_and_fold(db, "e1", "image_enhance_00001_.png", enhance_scale=2.0)
    _add_and_fold(db, "e2", "image_enhance_00002_.png", enhance_scale=3.0)

    assert [lvl.label for lvl in enhancement_versions(db.get_generation("src"))] == [
        "Enhancement 2/2", "Enhancement 1/2", "Original"]


def test_a_version_folded_before_settings_were_recorded_still_lists(tmp_path):
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    _add_and_fold(db, "e1", "image_enhance_00001_.png", enhance_scale=2.0)
    db.update_generation("src", enhance_history=None)

    versions = enhancement_versions(db.get_generation("src"))
    assert [lvl.label for lvl in versions] == ["Enhancement 1/1", "Original"]
    assert versions[0].settings == ""


def test_enhance_history_survives_capture_and_restore(tmp_path):
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    _add_and_fold(db, "e1", "image_enhance_00001_.png", enhance_steps=25)
    row = db.get_generation("src")
    db.delete_generation("src")
    db.restore_generation(row)
    assert db.get_generation("src")["enhance_history"] == row["enhance_history"]


def test_a_version_recorded_before_a_setting_existed_still_reads_as_a_duplicate(tmp_path):
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    _add_and_fold(db, "e1", "image_enhance_00001_.png",
                  enhance_scale=2.0, enhance_steps=20, enhance_denoise=0.15,
                  checkpoint="anemone_v3.safetensors")
    row = db.get_generation("src")
    settings = EnhanceSettings(params={
        "enhance_scale": 2.0, "enhance_steps": 20, "enhance_denoise": 0.15,
        "checkpoint": "anemone_v3.safetensors",
    })
    assert version_matching_settings(row, settings) == 0
    assert version_matching_settings(
        row, EnhanceSettings(params=dict(settings.params,
                                         enhance_detail_fixes={"faces": 0.45}))
    ) is None


def test_describe_names_each_part_the_pass_redrew_at_its_own_denoise():
    assert describe_enhance_params({
        "enhance_scale": 2.0, "enhance_steps": 20, "enhance_denoise": 0.15,
        "enhance_detail_fixes": {"faces": 0.45, "hands": 0.6},
    }) == "2x · 20 steps · 0.15 redraw · faces 0.45 & hands 0.6"
    assert describe_enhance_params({
        "enhance_scale": 2.0, "enhance_detail_fixes": {"faces": 0}}) == "2x", (
        "a part left at zero is no choice either, so the caption leaves it out")


def test_describe_names_a_pinned_model_by_its_title_but_not_the_source_matching_default(
        titled_models):
    titled_models({"driftwood_v1": "Driftwood v1"})
    assert describe_enhance_params({
        "enhance_scale": 2.0, "enhance_steps": 20, "enhance_denoise": 0.15,
        "checkpoint": MATCH_SOURCE_MODEL,
    }) == "2x · 20 steps · 0.15 redraw", (
        "a default is no choice, and the caption is the one place two versions show how they differ")
    assert describe_enhance_params({
        "enhance_scale": 2.0, "checkpoint": "driftwood_v1.safetensors",
    }) == "2x · Driftwood v1"
    assert describe_enhance_params({}) == ""



def test_a_version_that_recorded_no_pass_over_parts_keeps_none():
    assert "enhance_detail_fixes" not in version_settings(
        {"enhance_scale": 2.0, "enhance_detail_fixes": {}}), (
        "an empty record would set a version whose settings are unknown "
        "apart from one that recorded nothing at all")


def test_an_unenhanced_image_still_lists_its_one_file_as_the_original():
    versions = displayed_versions(_source_row())
    assert len(versions) == 1, (
        "a list that appears only once an image has versions is a list nobody finds")
    (version,) = versions
    assert version.is_original
    assert version.file["filename"] == "sdxl_t2i_src.png"


def test_a_video_nothing_upscaled_lists_itself_as_its_original():
    video = dict(_source_row(), output_files=json.dumps(
        [{"filename": "wan_00001.mp4", "subfolder": "video", "type": "output"}]))
    assert [(version.label, version.file["filename"]) for version in displayed_versions(video)] == [
        ("Original", "wan_00001.mp4")]


def test_a_video_evolver_upscaled_lists_the_upscale_over_the_video_itself(tmp_path):
    upscale = tmp_path / "wan_00001_topaz.mp4"
    video = dict(_source_row(), output_files=json.dumps(
        [{"filename": "wan_00001.mp4", "subfolder": "video", "type": "output"}]))

    evolved, original = displayed_versions(video, upscale)

    assert (evolved.label, original.label) == ("Evolved", "Original")
    assert gallery.output_file_path(evolved.file, places_in(tmp_path / "output")) == upscale
    assert original.file["filename"] == "wan_00001.mp4"
    assert evolved.params == {}


def _non_ai_video_playing(enhanced):
    return {"prompt_id": "video", "workflow_name": "non-ai:a collection clips",
            "output_files": json.dumps([{"filename": enhanced.name, "library_path": str(enhanced)}])}


def _filed(tmp_path, stage, name):
    video = tmp_path / "items" / stage / "videos/2D/landscape/non_AI/clips/a_collection" / name
    video.parent.mkdir(parents=True, exist_ok=True)
    video.write_bytes(b"video")
    return video


def test_a_video_playing_its_evolved_copy_lists_that_copy_over_its_original_among_the_originals(tmp_path):
    enhanced = _filed(tmp_path, "enhanced", "video one_apo8_iris2.mp4")
    original = _filed(tmp_path, "originals", "video one.mp4")

    evolved, its_original = displayed_versions(_non_ai_video_playing(enhanced))

    assert (evolved.label, evolved.file["library_path"]) == ("Evolved", str(enhanced))
    assert (its_original.label, its_original.file["path"]) == ("Original", str(original))


def test_a_video_playing_its_evolved_copy_lists_its_original_whatever_its_file_type(tmp_path):
    enhanced = _filed(tmp_path, "enhanced", "video one_apo8_iris2.mp4")
    original = _filed(tmp_path, "originals", "video one.mkv")

    _evolved, its_original = displayed_versions(_non_ai_video_playing(enhanced))

    assert its_original.file["path"] == str(original)


def test_an_evolved_copy_is_marked_as_made_by_topaz_and_its_original_is_not(tmp_path):
    enhanced = _filed(tmp_path, "enhanced", "video one_apo8_iris2.mp4")
    _filed(tmp_path, "originals", "video one.mp4")

    assert [version.made_by_topaz for version in displayed_versions(_non_ai_video_playing(enhanced))] == [
        True, False]


def test_a_video_playing_its_evolved_copy_lists_only_that_copy_while_its_original_is_away(tmp_path):
    enhanced = _filed(tmp_path, "enhanced", "video one_apo8_iris2.mp4")

    assert [version.label for version in displayed_versions(_non_ai_video_playing(enhanced))] == ["Evolved"]


def _folded(tmp_path, count=1):
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    for i in range(1, count + 1):
        _add_and_fold(db, f"e{i}", f"image_enhance_0000{i}_.png",
                      enhance_scale=float(i + 1))
    return db.get_generation("src")


def test_removing_an_enhancement_leaves_the_others(tmp_path):
    row = _folded(tmp_path, count=2)
    updates = remove_versions(row, ["image_enhance_00002_.png"])
    after = dict(row, **updates)
    assert [lvl.label for lvl in enhancement_versions(after)] == ["Enhancement 1/1", "Original"]
    older = json.loads(row["enhance_history"])[1]
    assert older["filename"] == "image_enhance_00001_.png"
    assert older["params"] == {"enhance_scale": 2.0}
    assert json.loads(after["enhance_history"]) == [older], (
        "the removed enhancement's record goes with it, "
        "and with that the place in Latest it had lifted the image to")


def test_removing_the_last_enhancement_leaves_a_plain_image(tmp_path):
    row = _folded(tmp_path, count=1)
    after = dict(row, **remove_versions(row, ["image_enhance_00001_.png"]))
    assert after["original_files"] is None
    assert after["enhance_history"] is None
    assert not gallery.is_enhanced_row(after)
    assert enhancement_versions(after) == []


def test_removing_the_original_keeps_every_enhancement_named(tmp_path):
    row = _folded(tmp_path, count=2)
    after = dict(row, **remove_versions(row, ["sdxl_t2i_src.png"]))
    versions = enhancement_versions(after)
    assert [lvl.label for lvl in versions] == ["Enhancement 2/2", "Enhancement 1/2"]
    assert versions[0].params == {"enhance_scale": 3.0}
    assert gallery.is_enhanced_row(after)


def test_removing_an_inline_tails_enhancement_untags_its_base_render():
    row = dict(
        _source_row(),
        params_json=json.dumps({"enhance": False}),
        output_files=json.dumps([
            {"filename": "enhanced.png", "subfolder": "image"},
            {"filename": "base.png", "subfolder": "image", "role": "original"},
        ]),
    )
    after = dict(row, **remove_versions(row, ["enhanced.png"]))
    assert json.loads(after["output_files"]) == [
        {"filename": "base.png", "subfolder": "image"}
    ]
    assert not gallery.is_enhanced_row(after)


def test_removing_every_version_changes_nothing(tmp_path):
    row = _folded(tmp_path, count=1)
    assert remove_versions(
        row, ["image_enhance_00001_.png", "sdxl_t2i_src.png"]) == {}, \
        "an image with no file left is a deleted item, which is the gallery's own delete"


def test_removing_a_name_the_row_never_held_changes_nothing(tmp_path):
    assert remove_versions(_folded(tmp_path), ["someone_elses.png"]) == {}


def test_describe_still_names_a_version_recorded_the_old_way():
    assert describe_enhance_params({
        "enhance_scale": 2.0, "enhance_steps": 20, "enhance_denoise": 0.15,
        "enhance_detail_fix": True, "enhance_detail_denoise": 0.45,
        "enhance_face_detector": "teeth_yolov8n.pt", "enhance_hand_detector": "",
    }) == "2x · 20 steps · 0.15 redraw · teeth 0.45"
    assert describe_enhance_params({
        "enhance_detail_fix": True, "enhance_detail_denoise": 0.45,
        "enhance_face_detector": "face_yolov8m.pt",
        "enhance_hand_detector": "hand_yolov8s.pt",
    }) == "faces 0.45 & hands 0.45"



def _spoken(text):
    parts = detail_parts.match_fix_command(text)
    assert parts
    return parts


def _install_detectors(monkeypatch, *files):
    monkeypatch.setattr(detail_parts, "list_detector_files", lambda: list(files))


def test_a_spoken_fix_redoes_the_latest_enhancement_with_the_parts_pass(
        tmp_path, monkeypatch):
    _install_detectors(monkeypatch, "teeth_yolov8n.pt", "face_yolov8m.pt")
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    _add_and_fold(db, "e1", "image_enhance_00001_.png",
                  enhance_scale=3.0, enhance_steps=40, enhance_denoise=0.35,
                  checkpoint="driftwood_v1.safetensors")
    row = db.get_generation("src")

    params = fix_params_for(row, _spoken("fix teeth"),
                            EnhanceSettings(params={"enhance_scale": 1.5}))

    assert params["enhance_scale"] == 3.0, \
        "the ask is the same enhancement plus the fix, at the scale and model the image was finished at"
    assert params["enhance_steps"] == 40
    assert params["checkpoint"] == "driftwood_v1.safetensors"
    assert params["input_image"] == "image/sdxl_t2i_src.png [output]"
    assert params["enhance_detail_fixes"] == {"teeth": DEFAULT_FIX_DENOISE}


def test_a_spoken_fix_on_an_unenhanced_image_runs_at_the_current_settings(monkeypatch):
    _install_detectors(monkeypatch, "hand_yolov8s.pt")
    params = fix_params_for(_source_row(), _spoken("fix hands"),
                            EnhanceSettings(params={"enhance_steps": 33}))
    assert params["enhance_steps"] == 33
    assert params["enhance_detail_fixes"] == {"hands": DEFAULT_FIX_DENOISE}


def test_a_spoken_fix_runs_the_part_asked_for_and_not_the_panels_other_ticks(
        monkeypatch):
    _install_detectors(monkeypatch, "teeth_yolov8n.pt", "face_yolov8m.pt",
                       "hand_yolov8s.pt", "eyes_yolov8n.pt")
    pane = EnhanceSettings(params={"enhance_detail_fixes": {
        "faces": 0.4, "hands": 0.5, "teeth": 0.6, "eyes": 0.3}})

    params = fix_params_for(_source_row(), _spoken("fix teeth"), pane)

    assert params["enhance_detail_fixes"] == {"teeth": 0.6}, \
        "a spoken fix is asked for with the Enhance pane out of sight, so its other ticks stay out"


def test_a_spoken_fix_can_ask_for_several_parts_at_once(monkeypatch):
    _install_detectors(monkeypatch, "hand_yolov8s.pt", "teeth_yolov8n.pt")

    params = fix_params_for(_source_row(), _spoken("fix hands and teeth"))

    assert params["enhance_detail_fixes"] == {
        "hands": DEFAULT_FIX_DENOISE, "teeth": DEFAULT_FIX_DENOISE}


def test_a_part_with_nothing_to_find_it_is_dropped_from_a_combination(monkeypatch):
    _install_detectors(monkeypatch, "hand_yolov8s.pt")

    params = fix_params_for(_source_row(), _spoken("fix hands and mouth"))

    assert params["enhance_detail_fixes"] == {"hands": DEFAULT_FIX_DENOISE}, (
        "ComfyUI refuses the whole prompt for one detector it cannot find")


def test_a_spoken_fix_runs_the_part_at_the_number_the_panel_gives_it(monkeypatch):
    _install_detectors(monkeypatch, "hand_yolov8s.pt")
    params = fix_params_for(
        _source_row(), _spoken("fix hands"),
        EnhanceSettings(params={"enhance_detail_fixes": {"hands": 0.7}}))
    assert params["enhance_detail_fixes"] == {"hands": 0.7}, \
        "nobody says a denoise out loud, so the pane gives the number"


def test_a_spoken_fix_with_no_detector_for_the_part_declines(monkeypatch):
    _install_detectors(monkeypatch, "face_yolov8m.pt", "hand_yolov8s.pt")
    assert fix_params_for(_source_row(), _spoken("fix teeth")) is None


def test_successive_spoken_fixes_accumulate_rather_than_trade_away(
        tmp_path, monkeypatch):
    _install_detectors(monkeypatch, "eyes_yolov8n.pt", "teeth_yolov8n.pt")
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    _add_and_fold(db, "e1", "image_enhance_00001_.png",
                  enhance_detail_fixes={"teeth": 0.5})

    params = fix_params_for(db.get_generation("src"), _spoken("fix eyes"))

    assert params["enhance_detail_fixes"] == {
        "teeth": 0.5, "eyes": DEFAULT_FIX_DENOISE}, \
        "every enhancement starts again from the original, so a pass left out is a fix undone"


def test_a_spoken_fix_accumulates_onto_a_version_recorded_the_old_way(
        tmp_path, monkeypatch):
    _install_detectors(monkeypatch, "eyes_yolov8n.pt", "teeth_yolov8n.pt")
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    _add_and_fold(db, "e1", "image_enhance_00001_.png",
                  enhance_detail_fix=True, enhance_detail_denoise=0.45,
                  enhance_face_detector="teeth_yolov8n.pt",
                  enhance_hand_detector="")

    params = fix_params_for(db.get_generation("src"), _spoken("fix eyes"))

    assert params["enhance_detail_fixes"] == {
        "teeth": 0.45, "eyes": DEFAULT_FIX_DENOISE}


def test_asking_again_for_a_part_already_fixed_fixes_it_harder(tmp_path, monkeypatch):
    _install_detectors(monkeypatch, "hand_yolov8s.pt")
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    _add_and_fold(db, "e1", "image_enhance_00001_.png",
                  enhance_detail_fixes={"hands": 0.45})

    params = fix_params_for(db.get_generation("src"), _spoken("fix hands"))

    assert params["enhance_detail_fixes"] == {"hands": 0.55}, (
        "the same fix again would draw the same hands")


def test_a_part_fixed_as_hard_as_a_fix_goes_reads_as_the_duplicate_it_is(
        tmp_path, monkeypatch):
    _install_detectors(monkeypatch, "eyes_yolov8n.pt", "teeth_yolov8n.pt")
    db = Database(tmp_path / "t.db")
    _seed_source(db)
    first = fix_params_for(db.get_generation("src"), _spoken("fix teeth"))
    first["enhance_detail_fixes"] = {"teeth": 1.0}
    _add_and_fold(db, "e1", "image_enhance_00001_.png",
                  **{k: first[k] for k in gallery.ENHANCE_SETTING_KEYS})
    row = db.get_generation("src")

    assert version_matching_params(row, fix_params_for(row, _spoken("fix teeth"))) == 0
    assert version_matching_params(row, fix_params_for(row, _spoken("fix eyes"))) is None


def test_the_prompts_a_fix_ran_with_are_part_of_what_its_version_is():
    hands = next(part for part in detail_parts.part_table() if part.name == "hands")
    ran = {"enhance_detail_fixes": {"hands": 0.45}, "enhance_fix_prompts": {}}
    edited = dict(ran, enhance_fix_prompts={"hands": {"prompt": "open palms", "avoid": "fists"}})

    assert version_settings(ran)["enhance_fix_prompts"] == {
        "hands": {"prompt": hands.prompt, "avoid": hands.avoid, "lora": "", "strength": 1.0}}
    assert version_settings(ran) != version_settings(edited)


def test_a_version_made_before_fixes_had_prompts_of_their_own_records_none():
    assert "enhance_fix_prompts" not in version_settings({"enhance_detail_fixes": {"hands": 0.45}})


def test_a_version_made_before_fixes_had_prompts_is_the_one_that_gives_each_part_its_own():
    before = {"enhance_detail_fixes": {"hands": 0.45}}

    assert full_settings(before) == full_settings(dict(before, enhance_fix_prompts={}))


def test_a_folders_prompts_for_a_fix_are_kept_with_its_settings():
    prompts = {"hands": {"prompt": "open palms", "avoid": "fists"}}
    stored = EnhanceSettings(params={"enhance_fix_prompts": prompts}).to_json()

    assert EnhanceSettings.parse(stored).params["enhance_fix_prompts"] == prompts


def test_a_spoken_fix_redraws_toward_the_prompts_the_panel_gives_that_part(monkeypatch):
    _install_detectors(monkeypatch, "hand_yolov8s.pt", "teeth_yolov8n.pt")
    pane = EnhanceSettings(params={"enhance_fix_prompts": {
        "hands": {"prompt": "open palms", "avoid": "fists"},
        "teeth": {"prompt": "even teeth", "avoid": "gaps"}}})

    params = fix_params_for(_source_row(), _spoken("fix hands"), pane)

    assert params["enhance_fix_prompts"] == {"hands": {"prompt": "open palms", "avoid": "fists"}}


def test_a_folder_stored_with_the_old_detail_pass_still_fixes_what_it_asked_for():
    raw = json.dumps({"auto": True, "params": {
        "enhance_detail_fix": True, "enhance_detail_denoise": 0.45,
        "enhance_face_detector": "teeth_yolov8n.pt"}})
    assert EnhanceSettings.parse(raw).params["enhance_detail_fixes"] == {"teeth": 0.45}


def test_an_enhancements_settings_are_fields_under_the_enhance_panes_labels_in_its_order(
        titled_models):
    titled_models({"driftwood_v1": "Driftwood v1", "sharp_4x": "Sharp 4x"})

    assert enhance_settings_fields({
        "enhance_scale": 2.0, "enhance_steps": 20, "enhance_denoise": 0.15,
        "checkpoint": "driftwood_v1.safetensors", "upscale_model": "sharp_4x.pth",
        "enhance_detail_fixes": {"faces": 0.45},
    }) == [("Model", "Driftwood v1"), ("Upscaler", "Sharp 4x"), ("Scale", "2x"),
           ("Steps", "20"), ("Redraw amount", "0.15")]
    assert enhance_settings_fields({"checkpoint": MATCH_SOURCE_MODEL}) == []


def test_each_fix_says_its_amount_and_its_lora_in_the_order_the_fixes_are_drawn(titled_models):
    titled_models({"steady_hands": "Steady Hands 1.0"})

    assert fix_details({
        "enhance_detail_fixes": {"hands": 0.6, "faces": 0.45},
        "enhance_fix_prompts": {"hands": {"lora": "steady_hands.safetensors", "strength": 0.8}},
    }) == {"faces": "0.45", "hands": "0.6 · Steady Hands 1.0 0.8"}
    assert list(fix_details({"enhance_detail_fixes": {"hands": 0.6, "faces": 0.45}})) == [
        "faces", "hands"]
