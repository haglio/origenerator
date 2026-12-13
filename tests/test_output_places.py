import _winapi
import os
from pathlib import Path

from origenerator import config, output_places
from origenerator.output_places import OutputPlaces
from tests.comfyui_folders import SUITE_FOLDERS
from tests.library_items import library_places

A_PLACE = "items/originals/videos/2D/portrait/AI/origenerator/a_workflow"


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def test_a_subfolder_that_starts_at_the_items_is_in_the_library_and_any_other_is_in_comfyuis_folder(tmp_path):
    places = library_places(tmp_path)

    assert places.folder(A_PLACE) == tmp_path / "library" / A_PLACE
    assert places.folder("sketches/kept") == places.comfyui / "sketches" / "kept"
    assert places.folder("") == places.comfyui


def test_a_file_named_with_its_folder_is_found_in_the_place_that_folder_names(tmp_path):
    places = library_places(tmp_path)

    assert places.file(f"{A_PLACE}/video one.mp4") == tmp_path / "library" / A_PLACE / "video one.mp4"
    assert places.file("loose.png") == places.comfyui / "loose.png"
    assert places.file(".hidden/c.png") == places.comfyui / ".hidden" / "c.png"


def test_a_folder_reads_back_as_the_subfolder_a_record_names(tmp_path):
    places = library_places(tmp_path)

    for subfolder in (A_PLACE, "sketches/kept", ""):
        assert places.subfolder_of(places.folder(subfolder)) == subfolder
    assert places.subfolder_of(tmp_path / "library" / "videos") is None
    assert places.subfolder_of(tmp_path / "elsewhere") is None


def test_what_was_made_here_is_found_among_the_originals_and_the_enhanced_images_alone(tmp_path):
    places = library_places(tmp_path)
    an_enhanced_image = "items/enhanced/images/2D/portrait/AI/origenerator/a_workflow"
    kept = {
        _touch(places.folder(A_PLACE) / "a.mp4"): A_PLACE,
        _touch(places.folder(an_enhanced_image) / "b.png"): an_enhanced_image,
    }
    for elsewhere in ("items/inbox/videos/2D/unspecified_geometry/AI/origenerator/a_workflow",
                      "items/enhanced/videos/2D/portrait/AI/origenerator/a_workflow",
                      "items/trash/videos/2D/portrait/AI/origenerator/a_workflow",
                      "items/originals/videos/2D/portrait/AI/external_site/a_site",
                      "items/originals/videos/2D/portrait/non_AI/full/other"):
        _touch(places.folder(elsewhere) / "c.mp4")

    assert dict(places.files()) == kept


def test_what_another_program_saved_in_comfyuis_folder_is_found_there_but_no_runs_files_scratch_or_link(tmp_path):
    places = library_places(tmp_path)
    kept = {
        _touch(places.folder("sketches") / "a.png"): "sketches",
        _touch(places.comfyui / "loose.png"): "",
    }
    _touch(places.run("run-one") / "image" / "c.png")
    _touch(places.comfyui / "VRGDG_TEMP" / "TextFiles" / "note_00001_.txt")
    elsewhere = tmp_path / "elsewhere"
    _touch(elsewhere / "d.png")
    _winapi.CreateJunction(str(elsewhere), str(places.folder("linked")))

    assert dict(places.files()) == kept


def test_which_place_a_folder_is_is_worked_out_once_for_that_folder(tmp_path, monkeypatch):
    places = library_places(tmp_path)
    worked = []
    parts_within = output_places._parts_within
    monkeypatch.setattr(output_places, "_parts_within",
                        lambda folder, home: worked.append(folder) or parts_within(folder, home))
    videos = places.folder(A_PLACE)
    places.subfolder_of(videos)
    once = len(worked)

    answers = {places.subfolder_of(videos) for _ in range(3)}

    assert (answers, len(worked)) == ({A_PLACE}, once), (
        "worked out again for every video handed to a slideshow, it cost a double-click on Latest a second")


def test_the_apps_places_are_the_library_the_settings_name_and_the_trash_its_deletes_go_to():
    assert OutputPlaces(
        comfyui=config.OUTPUT_PLACES.comfyui, library=config.LIBRARY_ROOT, trash=config.TRASH_DIR,
        numbers_given=config.LIBRARY_STATE_DIR / "numbers_given.json") == config.OUTPUT_PLACES


def test_browse_for_a_video_opens_among_the_videos_the_library_holds(tmp_path):
    assert library_places(tmp_path).videos_to_browse == tmp_path / "library" / "items" / "originals" / "videos"


def test_the_suites_comfyui_saves_in_the_suites_own_folder_where_the_gallery_looks():
    suites_own = Path(os.environ["ORIGENERATOR_STATE_DIR"])

    assert suites_own in config.OUTPUT_PLACES.comfyui.parents
    assert suites_own in config.OUTPUT_PLACES.library.parents
    assert SUITE_FOLDERS.places == config.OUTPUT_PLACES
