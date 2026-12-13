import _winapi
import os
from dataclasses import replace
from pathlib import Path

from app_support.testing import give_the_trash_a_place_in_pcloud

from origenerator import library_filing
from origenerator.library_filing import (
    file_into_library,
    file_what_comfyui_left,
    saved_in_its_run_folder,
    saving_into_its_run_folder,
)
from origenerator.output_places import OutputPlaces
from origenerator.trash import Trash


def _places(tmp_path: Path) -> OutputPlaces:
    library = tmp_path / "library"
    return OutputPlaces(comfyui=tmp_path / "comfyui saves", images=library / "images",
                        videos=library / "videos", scripts=library / "scripts",
                        audio=library / "sounds", trash=tmp_path / "trash")


def test_a_run_saves_into_a_folder_of_its_own_in_comfyuis_folder(tmp_path):
    payload = {"9": {"class_type": "SaveImage",
                     "inputs": {"images": ["8", 0], "filename_prefix": "image/alpha_t2i"}}}

    handed = saving_into_its_run_folder(payload, _places(tmp_path), "run-one")

    assert handed["9"]["inputs"]["filename_prefix"] == "origenerator/run-one/image/alpha_t2i"
    assert payload["9"]["inputs"]["filename_prefix"] == "image/alpha_t2i"


def _saved_by_comfyui(places: OutputPlaces, prompt_id: str, subfolder: str, name: str,
                      data: bytes = b"new") -> Path:
    path = places.run(prompt_id) / subfolder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _listed(prompt_id: str, subfolder: str, name: str, **extra) -> dict:
    return {"filename": name, "subfolder": f"origenerator/{prompt_id}/{subfolder}",
            "type": "output", **extra}


def test_a_video_runs_folder_answers_for_it_the_way_comfyui_reports_a_video_with_sound(
        tmp_path):
    places = _places(tmp_path)
    payload = {"19": {"class_type": "VHS_VideoCombine",
                      "inputs": {"filename_prefix": "origenerator/run-five/video/beta_i2v"}}}
    for name in ("beta_i2v_00001.png", "beta_i2v_00001.mp4", "beta_i2v_00001-audio.mp4"):
        _saved_by_comfyui(places, "run-five", "video", name)

    assert saved_in_its_run_folder(payload, places, "run-five") == {"outputs": {"19": {
        "images": [_listed("run-five", "video", "beta_i2v_00001-audio.mp4")]}}}


def test_a_silent_video_runs_folder_answers_for_it_with_the_video_alone(tmp_path):
    places = _places(tmp_path)
    payload = {"19": {"class_type": "VHS_VideoCombine",
                      "inputs": {"filename_prefix": "origenerator/run-six/video/beta_i2v"}}}
    for name in ("beta_i2v_00001.png", "beta_i2v_00001.mp4"):
        _saved_by_comfyui(places, "run-six", "video", name)

    assert saved_in_its_run_folder(payload, places, "run-six") == {"outputs": {"19": {
        "images": [_listed("run-six", "video", "beta_i2v_00001.mp4")]}}}


def test_a_save_into_a_folder_that_is_not_the_runs_own_answers_for_nothing(tmp_path):
    places = _places(tmp_path)
    payload = {"7": {"class_type": "SaveImage", "inputs": {"filename_prefix": "image/alpha_t2i"}}}
    elsewhere = places.comfyui / "image" / "alpha_t2i_00001_.png"
    elsewhere.parent.mkdir(parents=True)
    elsewhere.write_bytes(b"not this run's")

    assert saved_in_its_run_folder(payload, places, "run-seven") == {"outputs": {}}


def test_a_finished_image_is_filed_in_the_images_folder_after_the_highest_number_there(
        tmp_path):
    places = _places(tmp_path)
    places.images.mkdir(parents=True)
    (places.images / "alpha_t2i_00041_.png").write_bytes(b"old")
    _saved_by_comfyui(places, "run-one", "image", "alpha_t2i_00001_.png")

    filed = file_into_library([_listed("run-one", "image", "alpha_t2i_00001_.png")],
                              places, "run-one")

    assert filed == [{"filename": "alpha_t2i_00042_.png", "subfolder": "image", "type": "output"}]
    assert (places.images / "alpha_t2i_00042_.png").read_bytes() == b"new"
    assert (places.images / "alpha_t2i_00041_.png").read_bytes() == b"old"


def test_a_number_an_image_in_trash_still_holds_is_passed_over(tmp_path):
    places = _places(tmp_path)
    places.images.mkdir(parents=True)
    (places.images / "alpha_t2i_00041_.png").write_bytes(b"old")
    (places.images / "alpha_t2i_00042_.png").write_bytes(b"deleted")
    Trash(places.trash).store([places.images / "alpha_t2i_00042_.png"])
    _saved_by_comfyui(places, "run-one", "image", "alpha_t2i_00001_.png")

    filed = file_into_library([_listed("run-one", "image", "alpha_t2i_00001_.png")],
                              places, "run-one")

    assert filed[0]["filename"] == "alpha_t2i_00043_.png"


def test_a_finished_videos_files_are_filed_together_under_one_number(tmp_path):
    places = _places(tmp_path)
    places.folder("video").mkdir(parents=True)
    (places.folder("video") / "beta_i2v_00761-audio.mp4").write_bytes(b"old")
    for name in ("beta_i2v_00001-audio.mp4", "beta_i2v_00001.mp4", "beta_i2v_00001.png"):
        _saved_by_comfyui(places, "run-two", "video", name)

    filed = file_into_library([_listed("run-two", "video", "beta_i2v_00001-audio.mp4"),
                               _listed("run-two", "video", "beta_i2v_00001.mp4", role="silent")],
                              places, "run-two")

    assert [(f["subfolder"], f["filename"]) for f in filed] == [
        ("video", "beta_i2v_00762-audio.mp4"), ("video", "beta_i2v_00762.mp4")]
    assert filed[1]["role"] == "silent"
    assert sorted(p.name for p in places.folder("video").iterdir()) == [
        "beta_i2v_00761-audio.mp4", "beta_i2v_00762-audio.mp4", "beta_i2v_00762.mp4",
        "beta_i2v_00762.png"]


def test_a_finished_video_passes_over_every_number_a_video_in_kinos_library_wears(tmp_path):
    places = replace(_places(tmp_path), down_the_lanes=(tmp_path / "kino",))
    places.folder("video").mkdir(parents=True)
    (places.folder("video") / "beta_i2v_00002_.mp4").write_bytes(b"old")
    for orientation, name in (("portrait", "beta_i2v_00004__topaz.mp4"),
                        ("landscape", "beta_i2v_00006__topaz (1).mp4")):
        filed_by_kino = tmp_path / "kino" / "2D" / "AI" / orientation / "sample site" / name
        filed_by_kino.parent.mkdir(parents=True)
        filed_by_kino.write_bytes(b"kino's")
    _saved_by_comfyui(places, "run-two", "video", "beta_i2v_00001_.mp4")

    filed = file_into_library([_listed("run-two", "video", "beta_i2v_00001_.mp4")],
                              places, "run-two")

    assert filed[0]["filename"] == "beta_i2v_00007_.mp4"


def test_in_a_reorganized_library_a_finished_video_passes_over_every_number_worn_anywhere_among_the_items(tmp_path):
    library = tmp_path / "library"
    places = replace(_places(tmp_path), reorganized_library=library)
    for worn in ("items/enhanced/videos/2D/portrait/AI/origenerator/a_workflow/beta_i2v_00006__topaz.mp4",
                 "items/inbox/videos/2D/unspecified_geometry/AI/origenerator/a_workflow/beta_i2v_00004_.mp4"):
        (library / worn).parent.mkdir(parents=True)
        (library / worn).write_bytes(b"filed")
    _saved_by_comfyui(places, "run-two", "video", "beta_i2v_00001_.mp4")

    filed = file_into_library([_listed("run-two", "video", "beta_i2v_00001_.mp4")], places, "run-two")

    assert filed[0]["filename"] == "beta_i2v_00007_.mp4"


def test_a_finished_video_passes_over_every_number_a_copy_still_down_a_lane_wears(tmp_path):
    lanes = (tmp_path / "evolver", tmp_path / "genau")
    places = replace(_places(tmp_path), down_the_lanes=lanes)
    for copy in (lanes[0] / "0_inbox" / "origenerator" / "beta_i2v_00008_ (2).mp4",
                 lanes[1] / "flicks" / "2D" / "AI" / "beta_i2v_00011__topaz.mp4",
                 lanes[1] / "trash" / "beta_i2v_00009__topaz.mp4"):
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(b"a sent video's copy")
    _saved_by_comfyui(places, "run-two", "video", "beta_i2v_00001_.mp4")

    filed = file_into_library([_listed("run-two", "video", "beta_i2v_00001_.mp4")],
                              places, "run-two")

    assert filed[0]["filename"] == "beta_i2v_00012_.mp4", (
        "a name a copy down a lane still wears is the name Evolver deletes by when that send is taken back")


def test_a_file_comfyui_reports_outside_the_runs_own_folder_is_left_where_it_is(tmp_path):
    places = _places(tmp_path)
    already = places.folder("image") / "alpha_t2i_00007_.png"
    already.parent.mkdir(parents=True)
    already.write_bytes(b"kept")
    record = {"filename": "alpha_t2i_00007_.png", "subfolder": "image", "type": "output"}

    assert file_into_library([record], places, "run-three") == [record]
    assert already.read_bytes() == b"kept"


def test_the_runs_folder_goes_once_everything_in_it_is_filed(tmp_path):
    places = _places(tmp_path)
    _saved_by_comfyui(places, "run-four", "image", "alpha_t2i_00001_.png")

    file_into_library([_listed("run-four", "image", "alpha_t2i_00001_.png")], places, "run-four")

    assert not places.run("run-four").exists()


def test_what_another_program_saved_in_a_folder_of_comfyuis_is_filed_where_that_folder_names(
        tmp_path):
    places = _places(tmp_path)
    left = places.comfyui / "video" / "gamma_anim_00001.mp4"
    left.parent.mkdir(parents=True)
    left.write_bytes(b"theirs")

    assert file_what_comfyui_left(places) == 1

    assert (places.folder("video") / "gamma_anim_00001.mp4").read_bytes() == b"theirs"
    assert not (places.comfyui / "video").exists()


def test_a_file_saved_there_without_comfyuis_number_is_filed_under_its_own_name(tmp_path):
    places = _places(tmp_path)
    left = places.comfyui / "sketches" / "delta.png"
    left.parent.mkdir(parents=True)
    left.write_bytes(b"theirs")

    assert file_what_comfyui_left(places) == 1

    assert (places.folder("sketches") / "delta.png").read_bytes() == b"theirs"
    assert not (places.comfyui / "sketches").exists()


def test_a_file_without_comfyuis_number_stays_put_when_its_name_is_taken_in_the_library(
        tmp_path):
    places = _places(tmp_path)
    taken = places.folder("sketches") / "delta.png"
    taken.parent.mkdir(parents=True)
    taken.write_bytes(b"already there")
    left = places.comfyui / "sketches" / "delta.png"
    left.parent.mkdir(parents=True)
    left.write_bytes(b"theirs")

    assert file_what_comfyui_left(places) == 0

    assert taken.read_bytes() == b"already there"
    assert left.read_bytes() == b"theirs"


def test_what_a_run_saved_in_its_own_folder_is_left_there_for_its_item(tmp_path):
    places = _places(tmp_path)
    waiting = _saved_by_comfyui(places, "run-nine", "image", "alpha_t2i_00001_.png")

    assert file_what_comfyui_left(places) == 0

    assert waiting.is_file()


def test_what_another_program_left_passes_over_a_number_held_in_trash(tmp_path):
    places = _places(tmp_path)
    places.images.mkdir(parents=True)
    (places.images / "alpha_t2i_00001_.png").write_bytes(b"deleted")
    Trash(places.trash).store([places.images / "alpha_t2i_00001_.png"])
    left = places.comfyui / "image" / "alpha_t2i_00001_.png"
    left.parent.mkdir(parents=True)
    left.write_bytes(b"theirs")

    file_what_comfyui_left(places)

    assert (places.images / "alpha_t2i_00002_.png").read_bytes() == b"theirs"


def test_the_old_links_and_an_add_ons_scratch_folder_are_left_alone(tmp_path):
    places = _places(tmp_path)
    kept = places.images / "alpha_t2i_00003_.png"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"kept")
    places.comfyui.mkdir()
    _winapi.CreateJunction(str(places.images), str(places.comfyui / "image"))
    scratch = places.comfyui / "VRGDG_TEMP" / "TextFiles" / "note_00001_.txt"
    scratch.parent.mkdir(parents=True)
    scratch.write_bytes(b"scratch")

    assert file_what_comfyui_left(places) == 0

    assert kept.read_bytes() == b"kept"
    assert scratch.read_bytes() == b"scratch"


def test_nothing_moves_when_comfyuis_folder_is_where_every_output_is_kept(tmp_path):
    places = OutputPlaces.in_one_folder(tmp_path / "saves")
    kept = places.folder("video") / "beta_i2v_00001.mp4"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"kept")

    assert file_what_comfyui_left(places) == 0

    assert kept.read_bytes() == b"kept"


def test_nothing_moves_when_comfyuis_folder_holds_the_library_itself(tmp_path):
    library = tmp_path / "library"
    places = OutputPlaces(comfyui=library, images=library / "images",
                          videos=library / "videos", scripts=library / "scripts",
                          audio=library / "sounds")
    his = library / "projects" / "notes_00001_.txt"
    his.parent.mkdir(parents=True)
    his.write_bytes(b"his")

    assert file_what_comfyui_left(places) == 0

    assert his.read_bytes() == b"his"


def test_a_number_some_other_file_already_wears_is_passed_over(tmp_path):
    places = _places(tmp_path)
    places.folder("video").mkdir(parents=True)
    (places.folder("video") / "beta_i2v_00004-audio.mp4").write_bytes(b"old")
    (places.folder("video") / "beta_i2v_00005.png").write_bytes(b"a stray sidecar")
    _saved_by_comfyui(places, "run-twelve", "video", "beta_i2v_00001-audio.mp4")
    _saved_by_comfyui(places, "run-twelve", "video", "beta_i2v_00001.png")

    filed = file_into_library([_listed("run-twelve", "video", "beta_i2v_00001-audio.mp4")],
                              places, "run-twelve")

    assert filed[0]["filename"] == "beta_i2v_00006-audio.mp4"
    assert (places.folder("video") / "beta_i2v_00006.png").read_bytes() == b"new"


def test_a_run_comfyui_reports_with_windows_separators_is_filed_all_the_same(tmp_path):
    places = _places(tmp_path)
    _saved_by_comfyui(places, "run-thirteen", "image", "alpha_t2i_00001_.png")
    reported = {"filename": "alpha_t2i_00001_.png",
                "subfolder": r"origenerator\run-thirteen\image", "type": "output"}

    filed = file_into_library([reported], places, "run-thirteen")

    assert (filed[0]["subfolder"], filed[0]["filename"]) == ("image", "alpha_t2i_00001_.png")
    assert (places.images / "alpha_t2i_00001_.png").is_file()


def test_a_run_of_many_images_lists_the_images_folder_once(tmp_path, monkeypatch):
    places = _places(tmp_path)
    places.images.mkdir(parents=True)
    names = [f"alpha_t2i_0000{n}_.png" for n in range(1, 5)]
    for name in names:
        _saved_by_comfyui(places, "run-one", "image", name)
    listed = []
    listdir = os.listdir
    monkeypatch.setattr(os, "listdir", lambda folder: (
        listed.append(folder) if Path(folder) == places.images else None) or listdir(folder))

    filed = file_into_library([_listed("run-one", "image", name) for name in names],
                              places, "run-one")

    assert [f["filename"] for f in filed] == [f"alpha_t2i_0000{n}_.png" for n in range(1, 5)]
    assert len(listed) == 1


def _remembering(tmp_path) -> OutputPlaces:
    return replace(_places(tmp_path), down_the_lanes=(tmp_path / "genau",),
                   numbers_given=tmp_path / "numbers_given.json")


def test_after_the_first_filing_the_lanes_are_never_read_again(tmp_path, monkeypatch):
    places = _remembering(tmp_path)
    copy = tmp_path / "genau" / "flicks" / "beta_i2v_00008__topaz.mp4"
    copy.parent.mkdir(parents=True)
    copy.write_bytes(b"a sent video's copy")
    _saved_by_comfyui(places, "run-one", "video", "beta_i2v_00001_.mp4")
    file_into_library([_listed("run-one", "video", "beta_i2v_00001_.mp4")], places, "run-one")
    walked = []
    rglob = Path.rglob
    monkeypatch.setattr(Path, "rglob", lambda path, *a, **k: walked.append(path) or rglob(path, *a, **k))
    _saved_by_comfyui(places, "run-two", "video", "beta_i2v_00001_.mp4")

    filed = file_into_library([_listed("run-two", "video", "beta_i2v_00001_.mp4")],
                              places, "run-two")

    assert filed[0]["filename"] == "beta_i2v_00010_.mp4"
    assert walked == []


def test_a_number_once_given_is_never_given_again_after_every_copy_of_it_is_gone(tmp_path):
    places = _remembering(tmp_path)
    _saved_by_comfyui(places, "run-one", "video", "beta_i2v_00001_.mp4")
    first = file_into_library([_listed("run-one", "video", "beta_i2v_00001_.mp4")],
                              places, "run-one")
    (places.folder("video") / first[0]["filename"]).unlink()
    _saved_by_comfyui(places, "run-two", "video", "beta_i2v_00001_.mp4")

    again = file_into_library([_listed("run-two", "video", "beta_i2v_00001_.mp4")],
                              places, "run-two")

    assert (first[0]["filename"], again[0]["filename"]) == (
        "beta_i2v_00001_.mp4", "beta_i2v_00002_.mp4")


def test_two_runs_finishing_together_are_numbered_into_the_library_one_after_the_other(
        tmp_path, monkeypatch):
    places = _places(tmp_path)
    for run in ("run-one", "run-two"):
        _saved_by_comfyui(places, run, "image", "alpha_t2i_00001_.png")
    file_one_place = library_filing._file_into_its_home
    others_could_file = []

    def filing_while_watching(*args):
        held = library_filing.filing_one_at_a_time.acquire(blocking=False)
        if held:
            library_filing.filing_one_at_a_time.release()
        others_could_file.append(held)
        return file_one_place(*args)

    monkeypatch.setattr(library_filing, "_file_into_its_home", filing_while_watching)
    filed = [file_into_library([_listed(run, "image", "alpha_t2i_00001_.png")], places, run)
             for run in ("run-one", "run-two")]

    assert others_could_file == [False, False]
    assert sorted(entry["filename"] for files in filed for entry in files) == [
        "alpha_t2i_00001_.png", "alpha_t2i_00002_.png"]


def test_a_finished_video_is_filed_where_the_reorganized_library_keeps_it(tmp_path):
    places = replace(_places(tmp_path), reorganized_library=tmp_path / "library")
    its_place = "items/originals/videos/2D/portrait/AI/origenerator/a_workflow"
    waiting = _saved_by_comfyui(places, "run-nine", "video", "beta_i2v_00001.mp4")
    asked = []

    def home_of(kind: str, saved: Path) -> str:
        asked.append((kind, saved))
        return its_place

    filed = file_into_library([_listed("run-nine", "video", "beta_i2v_00001.mp4")], places, "run-nine",
                              home_of=home_of)

    assert asked == [("video", waiting)]
    assert filed == [{"filename": "beta_i2v_00001.mp4", "subfolder": its_place, "type": "output"}]
    assert (tmp_path / "library" / its_place / "beta_i2v_00001.mp4").read_bytes() == b"new"


def test_a_number_a_video_in_the_reorganized_library_s_trash_still_holds_is_passed_over(tmp_path):
    places = replace(_places(tmp_path), reorganized_library=tmp_path / "library")
    home = "items/originals/videos/2D/portrait/AI/origenerator/example_workflow"
    deleted = places.folder(home) / "alpha_i2v_00042_.mp4"
    deleted.parent.mkdir(parents=True)
    deleted.write_bytes(b"deleted")
    Trash(places.trash).store([deleted])
    _saved_by_comfyui(places, "run-one", "video", "alpha_i2v_00001_.mp4")

    filed = file_into_library([_listed("run-one", "video", "alpha_i2v_00001_.mp4")], places, "run-one",
                              home_of=lambda kind, saved: home)

    assert filed[0]["filename"] == "alpha_i2v_00043_.mp4"


def test_a_number_a_video_in_the_trash_in_pcloud_still_holds_is_passed_over(tmp_path, monkeypatch):
    library = tmp_path / "library"
    places = replace(_places(tmp_path), reorganized_library=library)
    home = "items/originals/videos/2D/portrait/AI/origenerator/example_workflow"
    held = give_the_trash_a_place_in_pcloud(library, monkeypatch) / "items/trash/videos/VR/alpha_i2v_00042_.mp4"
    held.parent.mkdir(parents=True)
    held.write_bytes(b"deleted")
    _saved_by_comfyui(places, "run-one", "video", "alpha_i2v_00001_.mp4")

    filed = file_into_library([_listed("run-one", "video", "alpha_i2v_00001_.mp4")], places, "run-one",
                              home_of=lambda kind, saved: home)

    assert filed[0]["filename"] == "alpha_i2v_00043_.mp4"
