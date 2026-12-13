import os
from dataclasses import replace
from pathlib import Path

from app_support.testing import give_the_trash_a_place_in_pcloud

from origenerator import library_filing
from origenerator.library_filing import (
    file_into_library,
    saved_in_its_run_folder,
    saving_into_its_run_folder,
)
from origenerator.output_places import OutputPlaces
from origenerator.trash import Trash
from tests.library_items import item_place


def _places(tmp_path: Path) -> OutputPlaces:
    return OutputPlaces(comfyui=tmp_path / "comfyui saves", library=tmp_path / "library", trash=tmp_path / "trash")


def _home(kind: str, _saved: Path | None = None) -> str:
    return f"items/originals/{kind}s/2D/portrait/AI/origenerator/example_workflow"


IMAGES, VIDEOS = _home("image"), _home("video")


def _file(files: list[dict], places: OutputPlaces, prompt_id: str) -> list[dict]:
    return file_into_library(files, places, prompt_id, home_of=_home)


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
    places.folder(IMAGES).mkdir(parents=True)
    (places.folder(IMAGES) / "alpha_t2i_00041_.png").write_bytes(b"old")
    _saved_by_comfyui(places, "run-one", "image", "alpha_t2i_00001_.png")

    filed = _file([_listed("run-one", "image", "alpha_t2i_00001_.png")],
                              places, "run-one")

    assert filed == [{"filename": "alpha_t2i_00042_.png", "subfolder": IMAGES, "type": "output"}]
    assert (places.folder(IMAGES) / "alpha_t2i_00042_.png").read_bytes() == b"new"
    assert (places.folder(IMAGES) / "alpha_t2i_00041_.png").read_bytes() == b"old"


def test_a_number_an_image_in_trash_still_holds_is_passed_over(tmp_path):
    places = _places(tmp_path)
    places.folder(IMAGES).mkdir(parents=True)
    (places.folder(IMAGES) / "alpha_t2i_00041_.png").write_bytes(b"old")
    (places.folder(IMAGES) / "alpha_t2i_00042_.png").write_bytes(b"deleted")
    Trash.of(places).store([places.folder(IMAGES) / "alpha_t2i_00042_.png"])
    _saved_by_comfyui(places, "run-one", "image", "alpha_t2i_00001_.png")

    filed = _file([_listed("run-one", "image", "alpha_t2i_00001_.png")],
                              places, "run-one")

    assert filed[0]["filename"] == "alpha_t2i_00043_.png"


def test_a_finished_videos_files_are_filed_together_under_one_number(tmp_path):
    places = _places(tmp_path)
    places.folder(VIDEOS).mkdir(parents=True)
    (places.folder(VIDEOS) / "beta_i2v_00761-audio.mp4").write_bytes(b"old")
    for name in ("beta_i2v_00001-audio.mp4", "beta_i2v_00001.mp4", "beta_i2v_00001.png"):
        _saved_by_comfyui(places, "run-two", "video", name)

    filed = _file([_listed("run-two", "video", "beta_i2v_00001-audio.mp4"),
                               _listed("run-two", "video", "beta_i2v_00001.mp4", role="silent")],
                              places, "run-two")

    assert [(f["subfolder"], f["filename"]) for f in filed] == [
        (VIDEOS, "beta_i2v_00762-audio.mp4"), (VIDEOS, "beta_i2v_00762.mp4")]
    assert filed[1]["role"] == "silent"
    assert sorted(p.name for p in places.folder(VIDEOS).iterdir()) == [
        "beta_i2v_00761-audio.mp4", "beta_i2v_00762-audio.mp4", "beta_i2v_00762.mp4",
        "beta_i2v_00762.png"]


def test_a_finished_video_passes_over_every_number_worn_anywhere_among_the_items(tmp_path):
    library = tmp_path / "library"
    places = _places(tmp_path)
    for worn in ("items/enhanced/videos/2D/portrait/AI/origenerator/a_workflow/beta_i2v_00006__topaz.mp4",
                 "items/inbox/videos/2D/unspecified_geometry/AI/origenerator/a_workflow/beta_i2v_00008_ (2).mp4",
                 "items/trash/flicks/2D/portrait/AI/origenerator/a_workflow/beta_i2v_00011__topaz.mp4"):
        (library / worn).parent.mkdir(parents=True)
        (library / worn).write_bytes(b"filed")
    _saved_by_comfyui(places, "run-two", "video", "beta_i2v_00001_.mp4")

    filed = _file([_listed("run-two", "video", "beta_i2v_00001_.mp4")], places, "run-two")

    assert filed[0]["filename"] == "beta_i2v_00012_.mp4"


def test_a_file_comfyui_reports_outside_the_runs_own_folder_is_left_where_it_is(tmp_path):
    places = _places(tmp_path)
    already = places.folder(IMAGES) / "alpha_t2i_00007_.png"
    already.parent.mkdir(parents=True)
    already.write_bytes(b"kept")
    record = {"filename": "alpha_t2i_00007_.png", "subfolder": IMAGES, "type": "output"}

    assert _file([record], places, "run-three") == [record]
    assert already.read_bytes() == b"kept"


def test_the_runs_folder_goes_once_everything_in_it_is_filed(tmp_path):
    places = _places(tmp_path)
    _saved_by_comfyui(places, "run-four", "image", "alpha_t2i_00001_.png")

    _file([_listed("run-four", "image", "alpha_t2i_00001_.png")], places, "run-four")

    assert not places.run("run-four").exists()


def test_a_number_some_other_file_already_wears_is_passed_over(tmp_path):
    places = _places(tmp_path)
    places.folder(VIDEOS).mkdir(parents=True)
    (places.folder(VIDEOS) / "beta_i2v_00004-audio.mp4").write_bytes(b"old")
    (places.folder(VIDEOS) / "beta_i2v_00005.png").write_bytes(b"a stray sidecar")
    _saved_by_comfyui(places, "run-twelve", "video", "beta_i2v_00001-audio.mp4")
    _saved_by_comfyui(places, "run-twelve", "video", "beta_i2v_00001.png")

    filed = _file([_listed("run-twelve", "video", "beta_i2v_00001-audio.mp4")],
                              places, "run-twelve")

    assert filed[0]["filename"] == "beta_i2v_00006-audio.mp4"
    assert (places.folder(VIDEOS) / "beta_i2v_00006.png").read_bytes() == b"new"


def test_a_run_comfyui_reports_with_windows_separators_is_filed_all_the_same(tmp_path):
    places = _places(tmp_path)
    _saved_by_comfyui(places, "run-thirteen", "image", "alpha_t2i_00001_.png")
    reported = {"filename": "alpha_t2i_00001_.png",
                "subfolder": r"origenerator\run-thirteen\image", "type": "output"}

    filed = _file([reported], places, "run-thirteen")

    assert (filed[0]["subfolder"], filed[0]["filename"]) == (IMAGES, "alpha_t2i_00001_.png")
    assert (places.folder(IMAGES) / "alpha_t2i_00001_.png").is_file()


def test_a_run_of_many_images_lists_the_images_folder_once(tmp_path, monkeypatch):
    places = _places(tmp_path)
    places.folder(IMAGES).mkdir(parents=True)
    names = [f"alpha_t2i_0000{n}_.png" for n in range(1, 5)]
    for name in names:
        _saved_by_comfyui(places, "run-one", "image", name)
    listed = []
    listdir = os.listdir
    monkeypatch.setattr(os, "listdir", lambda folder: (
        listed.append(folder) if Path(folder) == places.folder(IMAGES) else None) or listdir(folder))

    filed = _file([_listed("run-one", "image", name) for name in names],
                              places, "run-one")

    assert [f["filename"] for f in filed] == [f"alpha_t2i_0000{n}_.png" for n in range(1, 5)]
    assert len(listed) == 1


def _remembering(tmp_path) -> OutputPlaces:
    return replace(_places(tmp_path), numbers_given=tmp_path / "numbers_given.json")


def test_after_the_first_filing_the_library_is_never_walked_again(tmp_path, monkeypatch):
    places = _remembering(tmp_path)
    copy = item_place(tmp_path / "library", "enhanced", "beta_i2v_00008__topaz.mp4")
    copy.parent.mkdir(parents=True)
    copy.write_bytes(b"a sent video's copy")
    _saved_by_comfyui(places, "run-one", "video", "beta_i2v_00001_.mp4")
    _file([_listed("run-one", "video", "beta_i2v_00001_.mp4")], places, "run-one")
    walked = []
    rglob = Path.rglob
    monkeypatch.setattr(Path, "rglob", lambda path, *a, **k: walked.append(path) or rglob(path, *a, **k))
    _saved_by_comfyui(places, "run-two", "video", "beta_i2v_00001_.mp4")

    filed = _file([_listed("run-two", "video", "beta_i2v_00001_.mp4")],
                              places, "run-two")

    assert filed[0]["filename"] == "beta_i2v_00010_.mp4"
    assert walked == []


def test_a_number_once_given_is_never_given_again_after_every_copy_of_it_is_gone(tmp_path):
    places = _remembering(tmp_path)
    _saved_by_comfyui(places, "run-one", "video", "beta_i2v_00001_.mp4")
    first = _file([_listed("run-one", "video", "beta_i2v_00001_.mp4")],
                              places, "run-one")
    (places.folder(VIDEOS) / first[0]["filename"]).unlink()
    _saved_by_comfyui(places, "run-two", "video", "beta_i2v_00001_.mp4")

    again = _file([_listed("run-two", "video", "beta_i2v_00001_.mp4")],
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
    filed = [_file([_listed(run, "image", "alpha_t2i_00001_.png")], places, run)
             for run in ("run-one", "run-two")]

    assert others_could_file == [False, False]
    assert sorted(entry["filename"] for files in filed for entry in files) == [
        "alpha_t2i_00001_.png", "alpha_t2i_00002_.png"]


def test_the_home_a_finished_video_is_filed_in_is_asked_of_the_file_it_saved(tmp_path):
    places = _places(tmp_path)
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


def test_a_number_a_video_in_the_trash_in_pcloud_still_holds_is_passed_over(tmp_path, monkeypatch):
    places = _places(tmp_path)
    held = give_the_trash_a_place_in_pcloud(places.library, monkeypatch) / "items/trash/videos/VR/alpha_i2v_00042_.mp4"
    held.parent.mkdir(parents=True)
    held.write_bytes(b"deleted")
    _saved_by_comfyui(places, "run-one", "video", "alpha_i2v_00001_.mp4")

    filed = _file([_listed("run-one", "video", "alpha_i2v_00001_.mp4")], places, "run-one")

    assert filed[0]["filename"] == "alpha_i2v_00043_.mp4"
