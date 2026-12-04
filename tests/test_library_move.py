from __future__ import annotations

import json

from PIL import Image

from origenerator import library_move
from origenerator.db import Database, NewGeneration
from origenerator.output_places import OutputPlaces


def _listed(*files):
    return json.dumps([{"filename": name, "subfolder": subfolder, "type": "output"} for subfolder, name in files])


def _row(workflow_name, *files, shape="landscape", before_it_was_enhanced=None):
    return {"workflow_name": workflow_name, "shape": shape, "params_json": "{}", "output_files": _listed(*files),
            "original_files": before_it_was_enhanced}


def test_an_image_made_here_is_planned_into_its_workflows_folder_among_the_originals_by_its_shape(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    library = tmp_path / "library"

    moves = library_move.moves_of_what_was_made_here(
        [_row("sdxl_t2i", ("image", "one.png"), shape="portrait")], places, library,
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert moves == [(tmp_path / "output" / "image" / "one.png",
                      library / "items/originals/images/2D/portrait/AI/origenerator/T2I_SDXL/one.png")]


def test_an_image_whose_shape_was_never_recorded_is_planned_by_the_shape_it_measures(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    saved = tmp_path / "output" / "image" / "tall.png"
    saved.parent.mkdir(parents=True)
    Image.new("RGB", (20, 40)).save(saved)

    (_was, home), = library_move.moves_of_what_was_made_here(
        [_row("sdxl_t2i", ("image", "tall.png"), shape=None)], places, tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert home == tmp_path / "library/items/originals/images/2D/portrait/AI/origenerator/T2I_SDXL/tall.png"


def test_a_video_made_here_is_planned_among_the_videos_and_a_file_with_a_place_of_its_own_is_not_planned(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    from_outside = {"workflow_name": "outside", "shape": "landscape", "params_json": "{}", "output_files": json.dumps(
        [{"filename": "theirs.mp4", "library_path": str(tmp_path / "elsewhere" / "theirs.mp4")}])}

    moves = library_move.moves_of_what_was_made_here(
        [_row("wan22_i2v", ("video", "one.mp4")), from_outside], places, tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert [home.relative_to(tmp_path / "library").parts[:8] for _was, home in moves] == [
        ("items", "originals", "videos", "2D", "landscape", "AI", "origenerator", "I2V_WAN_2.2")]


def test_a_file_of_a_workflow_no_longer_known_is_planned_with_no_home(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")

    moves = library_move.moves_of_what_was_made_here(
        [_row("a workflow taken out long ago", ("image", "old.png"))], places, tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert moves == [(tmp_path / "output" / "image" / "old.png", None)]


def test_an_enhanced_version_is_planned_among_the_enhanced_filed_as_its_image_is(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    filed_as = "images/2D/landscape/AI/origenerator/T2I_SDXL"

    moves = library_move.moves_of_what_was_made_here(
        [_row("sdxl_t2i", ("image", "enhanced.png"), ("image", "one.png"),
              before_it_was_enhanced=_listed(("image", "one.png")))],
        places, tmp_path / "library", thumb_dir=tmp_path / "records" / "thumbnails")

    assert [home for _was, home in moves] == [tmp_path / "library/items/enhanced" / filed_as / "enhanced.png",
                                              tmp_path / "library/items/originals" / filed_as / "one.png"]


def test_the_plan_is_kept_in_a_file_for_the_mover_and_told_in_counts(tmp_path):
    made, home, old = tmp_path / "output/one.png", tmp_path / "library/items/one.png", tmp_path / "output/old.png"

    counts = library_move.kept_for_the_mover([(made, home), (old, None)], tmp_path / "state" / "plan.json")

    assert counts == {"to move": 1, "with no home": 1}
    assert json.loads((tmp_path / "state" / "plan.json").read_text(encoding="utf-8")) == {
        "moves": [[str(made), str(home)]], "with no home": [str(old)]}


def test_the_command_plans_the_gallerys_files_into_the_file_it_is_handed_and_prints_only_counts(tmp_path, capsys):
    gallery = Database(tmp_path / "gallery.db")
    gallery.insert_generation(NewGeneration(
        prompt_id="a", workflow_name="sdxl_t2i", workflow_version="1", positive_prompt=None, negative_prompt=None,
        seed=None, params_json="{}", workflow_json="{}", source="generated"))
    gallery.update_generation("a", status="completed", output_files=_listed(("image", "one.png")))
    gallery.update_generation("a", shape="portrait")

    code = library_move.main([str(tmp_path / "plan.json")], db_path=tmp_path / "gallery.db",
                             places=OutputPlaces.in_one_folder(tmp_path / "output"), library=tmp_path / "library",
                             thumb_dir=tmp_path / "records" / "thumbnails")

    assert (code, json.loads(capsys.readouterr().out)) == (0, {"to move": 1, "with no home": 0})
    assert json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["moves"] == [[
        str(tmp_path / "output" / "image" / "one.png"),
        str(tmp_path / "library/items/originals/images/2D/portrait/AI/origenerator/T2I_SDXL/one.png")]]
