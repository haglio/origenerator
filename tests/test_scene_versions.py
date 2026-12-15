from __future__ import annotations

import json
from pathlib import Path

from origenerator.db import Database
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.scene_versions import join_versions_by_footage, name_families, name_tokens
from origenerator.workflows.non_ai import non_ai_workflow


def test_a_name_loses_its_processing_suffixes_and_splits_into_words():
    assert name_tokens("Scene-Name_apo8_iris2") == ("scene", "name")


def test_a_hand_added_tag_the_plain_strip_leaves_stays_a_word():
    assert name_tokens("Jane-Doe-lA0JUsAd_3_apf2_iris2") == ("jane", "doe", "la0jusad", "3")


def test_a_clean_enhanced_copy_shares_the_originals_family():
    families = name_families(["scene", "scene_apo8_iris2"])

    assert families == {"scene": "scene", "scene_apo8_iris2": "scene"}


def test_a_hand_made_version_with_an_extra_number_folds_into_its_original():
    families = name_families(["Jane-Doe-lA0JUsAd", "Jane-Doe-lA0JUsAd_3_apf2_iris2"])

    assert set(families.values()) == {"Jane-Doe-lA0JUsAd"}


def test_differently_numbered_scenes_stay_separate():
    families = name_families(["Ada-Roe-1", "Ada-Roe-2"])

    assert families["Ada-Roe-1"] != families["Ada-Roe-2"]


def test_a_number_in_brackets_names_a_different_scene_not_a_version():
    stems = ["Jane Doe - Example Studio", "Jane Doe - Example Studio (2)",
             "Jane Doe - Example Studio (3)_apo8_iris2"]

    assert len(set(name_families(stems).values())) == 3, (
        "he ruled every bracketed-number pair a different scene (2026-12-14)")


def test_a_video_alone_is_its_own_family():
    assert name_families(["solo"]) == {"solo": "solo"}


def test_scenes_sharing_only_a_name_stay_separate_families():
    stems = ["Jane Doe", "Jane Doe - Cut to Length", "Jane-Doe-&-Ada-Roe-b4t7k1qz"]

    assert len(set(name_families(stems).values())) == 3


def test_a_word_off_the_hand_added_list_keeps_titles_apart():
    assert len(set(name_families(["Jane Doe Scene", "Jane Doe Scene extended"]).values())) == 2


def test_a_hand_trimmed_cut_stays_with_the_video_it_came_from():
    stems = ["Jane Doe 4471_720p", "Jane Doe 4471_720p - trimmed_2_apo8_iris2"]

    assert len(set(name_families(stems).values())) == 1


def test_three_scenes_each_with_an_enhanced_copy_form_three_families():
    stems = [stem for n in (1, 2, 3) for stem in (f"clip-{n}", f"clip-{n}_apo8_iris2")]

    families = name_families(stems)

    assert len(set(families.values())) == 3
    assert all(families[f"clip-{n}_apo8_iris2"] == families[f"clip-{n}"] for n in (1, 2, 3))


def _item(db, folder: str, name: str, *, seconds: float | None = 60.0, group: str | None = None,
          cut_from: str | None = None) -> str:
    prompt_id = f"{folder}/{name}"
    params = {"folder": folder, **({"version_group": group} if group else {})}
    db.insert_rows([{
        "prompt_id": prompt_id, "source": GenerationSource.NON_AI, "workflow_name": non_ai_workflow(folder),
        "workflow_version": 1, "status": GenerationStatus.COMPLETED, "workflow_json": "{}",
        "params_json": json.dumps(params), "created_at": "2026-12-14T00:00:00+00:00",
        "output_files": json.dumps([{"filename": name, "library_path": f"C:/library/{folder}/{name}"}]),
    }])
    if seconds is not None:
        db.fill_in("video_seconds", {prompt_id: seconds})
    if cut_from is not None:
        db.set_cut_from(prompt_id, cut_from)
    return prompt_id


def _groups(db) -> dict[str, str | None]:
    return {row["prompt_id"]: json.loads(row["params_json"]).get("version_group")
            for row in db.list_generations()}


SCENE = [f"{n:016x}" for n in range(16)]
OTHER_SCENE = [f"{(n + 1) * 0x9E3779B97F4A7C15 & ((1 << 64) - 1):016x}" for n in range(16)]


def _measured_as(prints: dict[str, list[str]]):
    asked: list[str] = []

    def fingerprint(video: Path, seconds: float) -> list[str] | None:
        asked.append(video.name)
        return prints.get(video.name)

    return fingerprint, asked


def test_two_videos_of_one_folder_showing_the_same_footage_become_versions_of_one_scene(tmp_path):
    db = Database(tmp_path / "test.db")
    _item(db, "sample full", "video one.mp4", group="video one")
    _item(db, "sample full", "beta cut.mp4", group="beta cut")
    _item(db, "sample full", "video two.mp4", group="video two")
    fingerprint, _ = _measured_as({"video one.mp4": SCENE, "beta cut.mp4": SCENE, "video two.mp4": OTHER_SCENE})

    join_versions_by_footage(db, fingerprint=fingerprint)

    assert _groups(db) == {"sample full/video one.mp4": "beta cut", "sample full/beta cut.mp4": "beta cut",
                           "sample full/video two.mp4": "video two"}


def test_videos_of_different_lengths_are_never_measured(tmp_path):
    db = Database(tmp_path / "test.db")
    _item(db, "sample full", "video one.mp4", seconds=60.0, group="video one")
    _item(db, "sample full", "beta cut.mp4", seconds=95.0, group="beta cut")
    fingerprint, asked = _measured_as({"video one.mp4": SCENE, "beta cut.mp4": SCENE})

    join_versions_by_footage(db, fingerprint=fingerprint)

    assert asked == []
    assert set(_groups(db).values()) == {"video one", "beta cut"}


def test_a_video_measured_once_is_never_measured_again(tmp_path):
    db = Database(tmp_path / "test.db")
    _item(db, "sample full", "video one.mp4", group="video one")
    _item(db, "sample full", "video two.mp4", group="video two")
    fingerprint, asked = _measured_as({"video one.mp4": SCENE, "video two.mp4": OTHER_SCENE})

    join_versions_by_footage(db, fingerprint=fingerprint)
    join_versions_by_footage(db, fingerprint=fingerprint)

    assert sorted(asked) == ["video one.mp4", "video two.mp4"]


def test_a_pass_measures_no_more_than_its_allowance(tmp_path):
    db = Database(tmp_path / "test.db")
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        _item(db, "sample full", name, group=name)
    fingerprint, asked = _measured_as({})

    join_versions_by_footage(db, fingerprint=fingerprint, allowance=2)

    assert len(asked) == 2


def test_a_clip_cut_from_a_full_video_is_left_out_of_the_footage_comparison(tmp_path):
    db = Database(tmp_path / "test.db")
    full = _item(db, "sample clips", "video one.mp4", group="video one")
    _item(db, "sample clips", "beta cut.mp4", group="beta cut", cut_from=full)
    fingerprint, asked = _measured_as({"video one.mp4": SCENE, "beta cut.mp4": SCENE})

    join_versions_by_footage(db, fingerprint=fingerprint)

    assert "beta cut.mp4" not in asked
    assert set(_groups(db).values()) == {"video one", "beta cut"}
