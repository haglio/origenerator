from __future__ import annotations

import json

from app_support import flick_folder
from app_support.video_names import UPSCALE_SUFFIX
from PIL import Image

from origenerator import library_move
from origenerator.db import Database, NewGeneration
from origenerator.funscript import funscript_path_for
from origenerator.generation_state import GenerationSource
from origenerator.media import MediaType
from origenerator.output_places import OutputPlaces
from origenerator.starting_frames import NO_WORKFLOW_MADE_IT
from origenerator.workflows.non_ai import non_ai_workflow
from origenerator.workflows.outside import outside_workflow


def _listed(*files):
    return json.dumps([{"filename": name, "subfolder": subfolder, "type": "output"} for subfolder, name in files])


def _row(workflow_name, *files, orientation="landscape", before_it_was_enhanced=None):
    return {"workflow_name": workflow_name, "shape": orientation, "params_json": "{}", "output_files": _listed(*files),
            "original_files": before_it_was_enhanced}


def test_an_image_made_here_is_planned_into_its_workflows_folder_among_the_originals_by_its_orientation(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    library = tmp_path / "library"

    moves = library_move.moves_of_what_was_made_here(
        [_row("sdxl_t2i", ("image", "one.png"), orientation="portrait")], places, library,
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert moves == [(tmp_path / "output" / "image" / "one.png",
                      library / "items/originals/images/2D/portrait/AI/origenerator/T2I_SDXL/one.png")]


def test_an_image_whose_orientation_was_never_recorded_is_planned_by_the_orientation_it_measures(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    saved = tmp_path / "output" / "image" / "tall.png"
    saved.parent.mkdir(parents=True)
    Image.new("RGB", (20, 40)).save(saved)

    (_was, home), = library_move.moves_of_what_was_made_here(
        [_row("sdxl_t2i", ("image", "tall.png"), orientation=None)], places, tmp_path / "library",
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


def test_an_image_a_site_made_is_planned_among_the_originals_under_that_site_as_it_is_filed_when_made(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    library = tmp_path / "library"

    moves = library_move.moves_of_what_was_made_here(
        [_row(outside_workflow("madeup", MediaType.IMAGE), ("image", "madeup_image_00001_.webp"), orientation="portrait")],
        places, library, thumb_dir=tmp_path / "records" / "thumbnails")

    assert moves == [(tmp_path / "output" / "image" / "madeup_image_00001_.webp",
                      library / "items/originals/images/2D/portrait/AI/external_site/madeup/madeup_image_00001_.webp")]


def test_a_file_of_a_workflow_no_longer_known_is_planned_into_the_trash_under_that_workflows_name(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")

    moves = library_move.moves_of_what_was_made_here(
        [_row("a_retired_workflow", ("image", "old.png"))], places, tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert moves == [(tmp_path / "output" / "image" / "old.png", tmp_path / "library/items/trash/images/2D/landscape"
                      / "AI/origenerator/a_retired_workflow/old.png")]


def test_a_starting_frame_is_never_planned_into_the_trash_as_a_retired_workflows_file(tmp_path):
    frame = tmp_path / "records" / "starting frames" / "frame.png"
    starting_frame = {"workflow_name": NO_WORKFLOW_MADE_IT, "shape": "landscape", "params_json": "{}",
                      "output_files": json.dumps([{"filename": frame.name, "path": str(frame)}])}

    moves = library_move.moves_of_what_was_made_here(
        [starting_frame], OutputPlaces.in_one_folder(tmp_path / "output"), tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert moves == []


def test_an_enhanced_version_is_planned_among_the_enhanced_filed_as_its_image_is(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    filed_as = "images/2D/landscape/AI/origenerator/T2I_SDXL"

    moves = library_move.moves_of_what_was_made_here(
        [_row("sdxl_t2i", ("image", "enhanced.png"), ("image", "one.png"),
              before_it_was_enhanced=_listed(("image", "one.png")))],
        places, tmp_path / "library", thumb_dir=tmp_path / "records" / "thumbnails")

    assert [home for _was, home in moves] == [tmp_path / "library/items/enhanced" / filed_as / "enhanced.png",
                                              tmp_path / "library/items/originals" / filed_as / "one.png"]


def test_an_enhanced_starting_frame_is_planned_among_the_enhanced_under_what_made_its_video(tmp_path):
    frame_itself = json.dumps([{"filename": "vid1.jpg", "path": str(tmp_path / "frames" / "vid1.jpg")}])
    frame = {**_row("starting frame", ("image", "enhanced.png"), before_it_was_enhanced=frame_itself),
             "prompt_id": "frame"}
    video = {**_row("wan22_t2v"), "prompt_id": "vid1"}

    moves = library_move.moves_of_what_was_made_here(
        [frame, video], OutputPlaces.in_one_folder(tmp_path / "output"), tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert [home for _was, home in moves] == [
        tmp_path / "library/items/enhanced/images/2D/landscape/AI/origenerator/T2V_WAN_2.2/enhanced.png"]


def test_the_plan_is_kept_in_a_file_for_the_mover_and_told_in_counts(tmp_path):
    made, home, old = tmp_path / "output/one.png", tmp_path / "library/items/one.png", tmp_path / "output/old.png"

    counts = library_move.kept_for_the_mover([(made, home), (old, None)], tmp_path / "state" / "plan.json")

    assert counts == {"to move": 1, "with no home": 1}
    assert json.loads((tmp_path / "state" / "plan.json").read_text(encoding="utf-8")) == {
        "moves": [[str(made), str(home)]], "with no home": [str(old)]}


def _a_gallery_with_one_tall_image(tmp_path) -> Database:
    gallery = Database(tmp_path / "gallery.db")
    gallery.insert_generation(NewGeneration(
        prompt_id="a", workflow_name="sdxl_t2i", workflow_version="1", positive_prompt=None, negative_prompt=None,
        seed=None, params_json="{}", workflow_json="{}", source="generated"))
    gallery.update_generation("a", status="completed", output_files=_listed(("image", "one.png")))
    gallery.update_generation("a", shape="portrait")
    return gallery


def _asked(tmp_path, *argv: str) -> int:
    return library_move.main([*argv, str(tmp_path / "plan.json")], db_path=tmp_path / "gallery.db",
                             places=OutputPlaces.in_one_folder(tmp_path / "output"), library=tmp_path / "library",
                             thumb_dir=tmp_path / "records" / "thumbnails")


def test_the_command_plans_the_gallerys_files_into_the_file_it_is_handed_and_prints_only_counts(tmp_path, capsys):
    _a_gallery_with_one_tall_image(tmp_path)

    code = _asked(tmp_path)

    assert (code, json.loads(capsys.readouterr().out)) == (0, {"to move": 1, "with no home": 0})
    assert json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["moves"] == [[
        str(tmp_path / "output" / "image" / "one.png"),
        str(tmp_path / "library/items/originals/images/2D/portrait/AI/origenerator/T2I_SDXL/one.png")]]


def test_told_the_files_have_moved_the_gallerys_records_name_each_files_home_and_a_second_telling_changes_nothing(
        tmp_path, capsys):
    gallery = _a_gallery_with_one_tall_image(tmp_path)
    _asked(tmp_path)
    capsys.readouterr()

    codes = [_asked(tmp_path, library_move.THE_FILES_HAVE_MOVED), _asked(tmp_path, library_move.THE_FILES_HAVE_MOVED)]

    assert (codes, [json.loads(line) for line in capsys.readouterr().out.splitlines()]) == (
        [0, 0], [{"records that follow": 1}, {"records that follow": 0}])
    assert json.loads(gallery.get_generation("a")["output_files"]) == [{
        "filename": "one.png", "subfolder": "items/originals/images/2D/portrait/AI/origenerator/T2I_SDXL",
        "type": "output"}]


def test_a_record_of_a_file_with_a_place_of_its_own_follows_the_movers_plan_to_that_files_home(tmp_path, capsys):
    gallery = _a_gallery_with_one_tall_image(tmp_path)
    was, home = tmp_path / "library/videos/a source/theirs.mp4", tmp_path / "library/items/originals/theirs.mp4"
    gallery.update_generation("a", output_files=json.dumps([{"filename": "theirs.mp4", "library_path": str(was)}]))
    (tmp_path / "plan.json").write_text(json.dumps({"moves": [[str(was), str(home), "originals non_AI videos", 5]]}),
                                        encoding="utf-8")

    _asked(tmp_path, library_move.THE_FILES_HAVE_MOVED)

    assert json.loads(capsys.readouterr().out) == {"records that follow": 1}
    assert json.loads(gallery.get_generation("a")["output_files"]) == [
        {"filename": "theirs.mp4", "library_path": str(home)}]


def test_a_non_ai_video_is_in_the_gallery_folder_its_new_home_names_once_it_has_moved(tmp_path, capsys):
    gallery = Database(tmp_path / "gallery.db")
    was = tmp_path / "library/videos/non_AI/sample/full/video one.mp4"
    home = tmp_path / "library/items/originals/videos/2D/landscape/non_AI/full/sample/video one.mp4"
    gallery.insert_rows([{
        "prompt_id": "a", "source": GenerationSource.NON_AI, "workflow_name": non_ai_workflow("sample set"),
        "workflow_version": "non_ai", "status": "completed", "workflow_json": "{}",
        "params_json": json.dumps({"folder": "sample/set", "title": "Video One"}),
        "output_files": json.dumps([{"filename": was.name, "library_path": str(was)}])}])
    (tmp_path / "plan.json").write_text(json.dumps({"moves": [[str(was), str(home), "originals non_AI videos", 5]]}),
                                        encoding="utf-8")

    _asked(tmp_path, library_move.THE_FILES_HAVE_MOVED)
    _asked(tmp_path, library_move.THE_FILES_HAVE_MOVED)

    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == [
        {"records that follow": 2}, {"records that follow": 0}]
    followed = gallery.get_generation("a")
    assert (followed["workflow_name"], json.loads(followed["params_json"])) == (
        non_ai_workflow("sample full"), {"folder": "sample/full", "title": "Video One"})


def test_the_enhanced_version_evolver_made_of_a_video_is_recorded_at_its_home_once_it_has_moved(tmp_path, capsys):
    gallery = _a_gallery_with_one_tall_image(tmp_path)
    was = tmp_path / "library/videos/kino/2D/AI/portrait/origenerator/made_00001_topaz.mp4"
    home = tmp_path / "library/items/enhanced/videos/2D/portrait/AI/origenerator/a_workflow/made_00001_topaz.mp4"
    gallery.set_evolver_upscale("a", str(was), "2026-01-01T00:00:00+00:00")
    (tmp_path / "plan.json").write_text(json.dumps({"moves": [[str(was), str(home), "enhanced AI videos", 5]]}),
                                        encoding="utf-8")

    _asked(tmp_path, library_move.THE_FILES_HAVE_MOVED)

    assert json.loads(capsys.readouterr().out) == {"records that follow": 1}
    recorded = gallery.get_generation("a")
    assert (recorded["evolver_upscale"], recorded["evolver_upscaled_at"]) == (str(home), "2026-01-01T00:00:00+00:00")


def test_a_videos_funscript_is_planned_into_the_funscripts_tree_where_its_videos_home_keeps_one(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    funscript = funscript_path_for(tmp_path / "output" / "video" / "one.mp4", places=places)
    funscript.parent.mkdir(parents=True)
    funscript.write_text("{}", encoding="utf-8")

    _the_video, the_funscript = library_move.moves_of_what_was_made_here(
        [_row("wan22_i2v", ("video", "one.mp4"))], places, tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert the_funscript == (funscript, tmp_path / "library/funscripts/non_trash/videos/2D/landscape/AI/origenerator"
                             / "I2V_WAN_2.2" / "one.funscript")


def test_a_videos_funscript_filed_the_older_way_under_its_name_is_planned_with_it_as_the_app_plays_it(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")
    funscript = _kept(places.scripts / "one.funscript")

    _the_video, the_funscript = library_move.moves_of_what_was_made_here(
        [_row("wan22_i2v", ("video", "one.mp4"))], places, tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert the_funscript == (funscript, tmp_path / "library/funscripts/non_trash/videos/2D/landscape/AI/origenerator"
                             / "I2V_WAN_2.2" / "one.funscript")


def _kept(file):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"made up")
    return file


def test_evolvers_copies_of_a_video_made_here_are_planned_with_it_each_by_what_it_is(tmp_path):
    lanes, library = tmp_path / "lanes", tmp_path / "library"
    places = OutputPlaces.in_one_folder(tmp_path / "output", down_the_lanes=(lanes / "sorted", lanes / "kino"))
    sent = _kept(lanes / "sorted/origenerator/landscape/one.mp4")
    enhanced = _kept(lanes / f"kino/landscape/origenerator/one{UPSCALE_SUFFIX}.mp4")
    thrown_away = _kept(flick_folder.trash_folder_in(lanes / "kino") / f"landscape/one{UPSCALE_SUFFIX}.mp4")
    _kept(lanes / "sorted/a site/landscape/someone elses.mp4")

    moves = library_move.moves_of_what_was_made_here(
        [_row("wan22_i2v", ("video", "one.mp4"))], places, library, thumb_dir=tmp_path / "records" / "thumbnails")

    filed = "videos/2D/landscape/AI/origenerator/I2V_WAN_2.2"
    assert moves == [(tmp_path / "output/video/one.mp4", library / "items/originals" / filed / "one.mp4"),
                     (enhanced, library / "items/enhanced" / filed / enhanced.name),
                     (thrown_away, library / "items/trash" / filed / thrown_away.name),
                     (sent, library / "items/originals" / filed / "one.mp4")]


def test_a_workflow_no_longer_known_is_filed_under_its_name_without_being_written_among_the_workflows_folders(
        tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "output")

    (_was, home), = library_move.moves_of_what_was_made_here(
        [_row("a retired workflow", ("image", "old.png"))], places, tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    assert (home.parent.name, (tmp_path / "records").exists()) == ("a_retired_workflow", False)


def test_evolvers_copies_of_a_video_whose_workflow_is_no_longer_known_follow_it_into_the_trash(tmp_path):
    lanes = tmp_path / "lanes"
    places = OutputPlaces.in_one_folder(tmp_path / "output", down_the_lanes=(lanes / "sorted", lanes / "kino"))
    sent = _kept(lanes / "sorted/origenerator/landscape/old.mp4")
    enhanced = _kept(lanes / f"kino/landscape/origenerator/old{UPSCALE_SUFFIX}.mp4")

    moves = library_move.moves_of_what_was_made_here(
        [_row("a_retired_workflow", ("video", "old.mp4"))], places, tmp_path / "library",
        thumb_dir=tmp_path / "records" / "thumbnails")

    trash = tmp_path / "library/items/trash/videos/2D/landscape/AI/origenerator/a_retired_workflow"
    assert moves == [(tmp_path / "output/video/old.mp4", trash / "old.mp4"), (enhanced, trash / enhanced.name),
                     (sent, trash / "old.mp4")]


def test_a_run_started_from_a_file_that_moved_names_that_files_home_wherever_its_settings_or_graph_name_it(
        tmp_path, capsys):
    gallery = _a_gallery_with_one_tall_image(tmp_path)
    by_reference, by_path = "image/one.png [output]", str(tmp_path / "output" / "image" / "one.png")
    gallery.insert_generation(NewGeneration(
        prompt_id="b", workflow_name="wan22_i2v", workflow_version="1", source="generated",
        params_json=json.dumps({"input_image": by_reference, "browsed": by_path, "words": "one.png", "steps": 4}),
        workflow_json=json.dumps({"3": {"inputs": {"image": by_reference, "others": [by_path, 7]}}})))
    _asked(tmp_path)
    capsys.readouterr()

    _asked(tmp_path, library_move.THE_FILES_HAVE_MOVED)
    _asked(tmp_path, library_move.THE_FILES_HAVE_MOVED)

    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == [
        {"records that follow": 2}, {"records that follow": 0}]
    filed = "items/originals/images/2D/portrait/AI/origenerator/T2I_SDXL/one.png"
    started_from = gallery.get_generation("b")
    assert json.loads(started_from["params_json"]) == {
        "input_image": f"{filed} [output]", "browsed": str(tmp_path / "library" / filed), "words": "one.png",
        "steps": 4}
    assert json.loads(started_from["workflow_json"]) == {
        "3": {"inputs": {"image": f"{filed} [output]", "others": [str(tmp_path / "library" / filed), 7]}}}
