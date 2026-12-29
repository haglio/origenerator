from __future__ import annotations

import json

import pytest

from origenerator import content
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.item_names import ItemNames
from origenerator.video_names_and_groups import names_and_groups
from tests.library_items import file_an_item


@pytest.fixture
def library(tmp_path):
    return tmp_path / "library"


def _from_a_site(db, video, *, params: dict | None = None, **fields) -> None:
    db.insert_rows([{"prompt_id": f"item of {video.name}", "source": GenerationSource.OUTSIDE,
                     "workflow_name": "outside:Example Site", "workflow_version": "outside",
                     "status": GenerationStatus.COMPLETED, "workflow_json": "{}",
                     "params_json": json.dumps(params or {"positive_prompt": "a slow walk"}),
                     "output_files": json.dumps([{"filename": video.name, "library_path": str(video)}]),
                     **fields}])


def _shown_names(db) -> list[str]:
    names = ItemNames.from_rows(db, db.list_generations())
    return [names.of(row["prompt_id"]) for row in db.list_generations()]


def test_a_video_has_the_name_the_gallery_shows_for_its_item(db, library):
    _from_a_site(db, file_an_item(library, "originals", "scene one.mp4"))

    written = names_and_groups(db, library)

    [(place, entry)] = written.items()
    assert place == "items/originals/videos/2D/portrait/AI/origenerator/sample/scene one.mp4"
    assert [entry["name"]] == _shown_names(db)


def test_an_original_and_its_enhanced_copy_each_have_the_enhanced_ones_answers(db, library):
    alike = file_an_item(library, "originals", "scene one.mp4", intelligence="non_AI")
    _from_a_site(db, alike)
    file_an_item(library, "originals", "scene one.mp4")
    enhanced = file_an_item(library, "enhanced", "scene one_topaz.mp4")
    _from_a_site(db, enhanced, params={"positive_prompt": "a lighthouse at dusk"})

    written = names_and_groups(db, library)

    kept_at = "videos/2D/portrait/AI/origenerator/sample/scene one"
    original, its_enhanced = (written[f"items/originals/{kept_at}.mp4"],
                              written[f"items/enhanced/{kept_at}_topaz.mp4"])
    assert original == its_enhanced != written[alike.relative_to(library).as_posix()]


def test_an_original_the_gallery_cannot_play_has_its_enhanced_copys_answers(db, library):
    file_an_item(library, "originals", "scene one.mkv", intelligence="non_AI")
    _from_a_site(db, file_an_item(library, "enhanced", "scene one_topaz.mp4", intelligence="non_AI"))

    original, enhanced = (names_and_groups(db, library)[f"items/{kept}"] for kept in (
        "originals/videos/2D/portrait/non_AI/origenerator/sample/scene one.mkv",
        "enhanced/videos/2D/portrait/non_AI/origenerator/sample/scene one_topaz.mp4"))

    assert original == enhanced
    assert [original["name"]] == _shown_names(db)


def test_genaus_items_and_videos_no_model_made_are_there_and_vr_ones_are_not(db, library):
    _one_flick, flicks = content.genau_flick_words()
    for name, where in {"scene one.mp4": {"intelligence": "non_AI"},
                        "scene two.mp4": {"item_type": flicks},
                        "scene three.mp4": {"item_type": flicks, "intelligence": "non_AI"},
                        "scene four.mp4": {"presentation": "VR", "intelligence": "non_AI"}}.items():
        _from_a_site(db, file_an_item(library, "originals", name, **where))

    assert sorted(place.rsplit("/", 1)[-1] for place in names_and_groups(db, library)) == [
        "scene one.mp4", "scene three.mp4", "scene two.mp4"]


def test_a_video_the_gallery_has_no_item_for_is_there_with_no_answer(db, library):
    alone = file_an_item(library, "originals", "scene one.mp4")

    assert names_and_groups(db, library) == {alone.relative_to(library).as_posix(): {}}


_AT_DUSK = {"positive_prompt": "a lighthouse at dusk", "model": "Model A", "seed": "101"}


def _from_an_image(db, library, name: str, *, image: dict, action: str) -> str:
    frame = library / "frames" / f"{name}.jpg"
    _from_a_site(db, frame, params=image)
    video = file_an_item(library, "originals", name)
    _from_a_site(db, video, params={"positive_prompt": f"the {action} move", "input_image": str(frame)},
                 combined_labels=json.dumps([action]))
    return video.relative_to(library).as_posix()


def _grouped(written: dict[str, dict], group: str) -> list[set[str]]:
    by_id: dict[str, set[str]] = {}
    for place, entry in written.items():
        if group in entry:
            by_id.setdefault(entry[group], set()).add(place.rsplit("/", 1)[-1])
    return sorted(by_id.values(), key=sorted)


def test_videos_share_an_action_group_and_a_seed_group_exactly_when_funestra_groups_them(db, library):
    another_seed = {**_AT_DUSK, "seed": "102"}
    _from_an_image(db, library, "alpha.mp4", image=_AT_DUSK, action="alpha")
    _from_an_image(db, library, "beta.mp4", image=_AT_DUSK, action="beta")
    _from_an_image(db, library, "alpha again.mp4", image=another_seed, action="alpha")
    _from_a_site(db, file_an_item(library, "originals", "no seed.mp4"))
    _from_a_site(db, file_an_item(library, "originals", "no words.mp4", intelligence="non_AI"),
                 params={"folder": "sample"})

    written = names_and_groups(db, library)

    assert (_grouped(written, "action_group"), _grouped(written, "seed_group")) == (
        [{"alpha again.mp4"}, {"alpha.mp4", "beta.mp4"}, {"no seed.mp4"}],
        [{"alpha again.mp4", "alpha.mp4"}, {"beta.mp4"}])


def test_a_video_started_from_another_videos_frame_is_in_that_videos_action_group(db, library):
    db.insert_rows([{"prompt_id": "the frame", "workflow_name": "sdxl_t2i", "workflow_version": "1",
                     "status": GenerationStatus.COMPLETED, "workflow_json": "{}", "params_json": "{}",
                     "output_files": json.dumps([{"filename": "frame_00001_.png", "subfolder": ""}])}])
    _from_a_site(db, file_an_item(library, "originals", "the first.mp4"),
                 params={"positive_prompt": "a slow walk", "seed": "7", "input_image": "frame_00001_.png"})
    file_an_item(library, "originals", "wan22_i2v_00001_.mp4")
    db.insert_rows([{"prompt_id": "from the frame", "workflow_name": "wan22_i2v", "workflow_version": "1",
                     "status": GenerationStatus.COMPLETED, "workflow_json": "{}",
                     "params_json": json.dumps({"input_image": "frame_00001_.png"}),
                     "output_files": json.dumps([{"filename": "wan22_i2v_00001_.mp4", "subfolder": "video"}])}])

    assert _grouped(names_and_groups(db, library), "action_group") == [
        {"the first.mp4", "wan22_i2v_00001_.mp4"}]


def test_no_word_of_a_prompt_is_written(db, library):
    _from_an_image(db, library, "alpha.mp4", image=_AT_DUSK, action="alpha")

    written = json.dumps(names_and_groups(db, library))

    assert "seed_group" in written
    assert not [word for word in ("lighthouse", "dusk", "move") if word in written]
