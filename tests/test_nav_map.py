from __future__ import annotations

import json

import pytest

from origenerator import gallery
from origenerator.generation_state import GenerationSource
from origenerator.nav_map import (
    FiledRows,
    actions_lines,
    beyond_the_row,
    config_family,
    group_keys,
    one_per_stretch,
    seed_group,
    surroundings,
)


def _image(prompt_id, prompt, *, seed, **given):
    steps = given.get("steps", 50)
    checkpoint = given.get("checkpoint", "model_a.safetensors")
    return {
        "prompt_id": prompt_id,
        "workflow_name": "sdxl_t2i",
        "positive_prompt": prompt,
        "image_actions": json.dumps([given["shows"]]) if given.get("shows") else None,
        "seed": seed,
        "params_json": json.dumps({"positive_prompt": prompt, "seed": seed,
                                   "steps": steps, "checkpoint": checkpoint,
                                   **({"lora": given["lora"]} if "lora" in given else {})}),
        "output_files": json.dumps([{"filename": f"{prompt_id}.png"}]),
    }


def _ids(rows) -> list[str]:
    return [row["prompt_id"] for row in rows]


def test_the_seed_row_is_the_rest_of_the_items_own_settings_folder():
    current = _image("g2", "a red fox in snow", seed=2)
    sibling = _image("g1", "a red fox in snow", seed=1)
    other_config = _image("g3", "a red fox in snow", seed=3, steps=30)

    row = seed_group(current, [sibling, other_config, current], image_index={})

    assert _ids(row) == ["g2", "g1"]


def _video(prompt_id, prompt, *, noise_seed, frame, **given):
    lora = given.get("lora", "lora_a")
    return {
        "prompt_id": prompt_id,
        "workflow_name": "wan22_i2v",
        "positive_prompt": prompt,
        "video_actions": json.dumps([given["action"]]) if given.get("action") else None,
        "seed": None,
        "params_json": json.dumps({
            "positive_prompt": prompt, "noise_seed": noise_seed, "input_image": frame,
            "unet_high": "wan_high.safetensors", "unet_low": "wan_low.safetensors",
            "lora_high": f"{lora}_high.safetensors", "lora_low": f"{lora}_low.safetensors",
        }),
        "output_files": json.dumps([{"filename": f"{prompt_id}.mp4"}]),
    }


def test_beyond_an_images_row_lie_the_nearest_other_configurations_of_its_model():
    current = _image("g1", "a red fox sleeping in deep snow", seed=1)
    sibling = _image("g2", "a red fox sleeping in deep snow", seed=2)
    near = _image("g3", "a red fox running in deep snow", seed=3)
    nearer = _image("g4", "a red fox sleeping in snow", seed=4)
    far = _image("g5", "a blue car parked by the harbor", seed=5)
    other_model = _image("g6", "a red fox sleeping in deep snow", seed=6,
                         checkpoint="model_b.safetensors")

    beyond = beyond_the_row(current, [far, near, sibling, nearer, other_model, current],
                            image_index={})

    assert _ids(beyond) == ["g4", "g3", "g5"]


def test_beyond_an_images_row_its_own_lora_comes_before_a_likelier_prompt():
    current = _image("g1", "a red fox sleeping in deep snow", seed=1, lora="look_a.safetensors")
    likelier_prompt = _image("g2", "a red fox sleeping in snow", seed=2,
                             lora="look_b.safetensors")
    same_lora = _image("g3", "a blue car parked by the harbor", seed=3,
                       lora="look_a.safetensors")

    beyond = beyond_the_row(current, [current, likelier_prompt, same_lora], image_index={})

    assert _ids(beyond) == ["g3", "g2"], (
        "beyond an image lie the other configurations of its own model, the same LoRA first, "
        "then the prompt that reads most like this one")



def test_an_images_column_is_the_videos_animated_from_it_each_named_for_its_action():
    image = _image("i1", "a fox", seed=1)
    other_image = _image("i2", "a fox", seed=2)
    index = gallery.build_image_config_index([image, other_image])
    runs = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")
    sleeps = _video("v2", "the fox sleeps", noise_seed=6, frame="i1.png", action="beta")
    elsewhere = _video("v3", "the fox runs", noise_seed=7, frame="i2.png", action="alpha")

    around = surroundings(image, [image, other_image, runs, sleeps, elsewhere],
                          image_index=index)

    assert [(row["prompt_id"], label) for row, label in around.actions] == [
        ("v1", "alpha"), ("v2", "beta")]


def test_an_images_column_has_one_video_per_action_since_a_repeat_differs_only_by_seed():
    image = _image("i1", "a fox", seed=1)
    index = gallery.build_image_config_index([image])
    first = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")
    again = _video("v2", "the fox runs", noise_seed=6, frame="i1.png", action="alpha")
    sleeps = _video("v3", "the fox sleeps", noise_seed=7, frame="i1.png", action="beta")

    around = surroundings(image, [image, first, again, sleeps], image_index=index)

    assert [(row["prompt_id"], label) for row, label in around.actions] == [
        ("v1", "alpha"), ("v3", "beta")]


def test_a_videos_column_is_its_source_image_then_that_images_other_actions():
    image = _image("i1", "a fox", seed=1)
    index = gallery.build_image_config_index([image])
    runs = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")
    runs_again = _video("v2", "the fox runs", noise_seed=6, frame="i1.png", action="alpha")
    sleeps = _video("v3", "the fox sleeps", noise_seed=7, frame="i1.png", action="beta")

    around = surroundings(runs, [image, runs, runs_again, sleeps], image_index=index)

    assert [(row["prompt_id"], label) for row, label in around.actions] == [
        ("i1", "Source image"), ("v3", "beta")]
    assert _ids(around.seeds) == ["v2"]


def test_videos_no_action_was_set_on_are_each_others_seeds_not_rows_of_the_column():
    image = _image("i1", "a fox", seed=1)
    index = gallery.build_image_config_index([image])
    unsorted = [_video(f"v{n}", "the fox runs", noise_seed=n, frame="i1.png") for n in range(3)]

    around = surroundings(unsorted[0], [image, *unsorted], image_index=index)

    assert [(row["prompt_id"], label) for row, label in around.actions] == [("i1", "Source image")]
    assert _ids(around.seeds) == ["v1", "v2"]


def _made_by_another_site(row: dict) -> dict:
    return {**row, "source": GenerationSource.OUTSIDE}


def test_another_sites_video_has_its_source_image_and_that_images_other_videos_in_its_column():
    image = _made_by_another_site(_image("i1", "a fox", seed=1))
    index = gallery.build_image_config_index([image])
    runs, runs_again, sleeps = (
        _made_by_another_site(_video(f"v{n}", "the fox", noise_seed=n, frame="i1.png", action=action))
        for n, action in enumerate(("alpha", "alpha", "beta"), start=1))
    library = [image, runs, runs_again, sleeps]
    its_record_names = FiledRows(actions=(runs_again, sleeps), seeds=(runs_again,))

    around = surroundings(runs, library, image_index=index, filed=its_record_names)

    assert [(row["prompt_id"], label) for row, label in around.actions] == [
        ("i1", "Source image"), ("v3", "beta")]
    assert _ids(around.seeds) == ["v2"]
    assert _ids(surroundings(image, library, image_index=index).group) == ["v1", "v2", "v3"]


def test_a_video_made_here_shares_its_column_with_the_video_its_starting_frame_came_from():
    frame = {**_image("f1", "a fox", seed=1), "source": GenerationSource.STARTING_FRAME}
    index = gallery.build_image_config_index([frame])
    frames_own_video = _made_by_another_site(
        _video("v1", "the fox", noise_seed=1, frame="f1.png", action="alpha"))
    made_here = _video("v2", "the fox", noise_seed=2, frame="f1.png", action="beta")

    around = surroundings(made_here, [frame, frames_own_video, made_here], image_index=index)

    assert [(row["prompt_id"], label) for row, label in around.actions] == [("v1", "alpha")]


def test_each_generation_names_its_own_row_by_the_action_it_shows():
    image = _image("i1", "a fox", seed=1)
    index = gallery.build_image_config_index([image])
    runs = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")
    library = [image, runs]

    assert surroundings(runs, library, image_index=index).label == "alpha"
    assert surroundings(image, library, image_index=index).label == "Source image"


def test_a_source_image_carries_the_action_it_shows_beside_being_a_source():
    image = _image("i1", "a fox", seed=1, shows="beta")
    index = gallery.build_image_config_index([image])
    runs = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")

    around = surroundings(runs, [image, runs], image_index=index)

    assert [label for _row, label in around.actions] == ["Source image, beta"]


def test_an_image_nothing_was_animated_from_is_no_source_and_names_only_its_action():
    shows_an_action = _image("i1", "a fox", seed=1, shows="beta")
    shows_none = _image("i2", "a fox", seed=2)
    index = gallery.build_image_config_index([shows_an_action, shows_none])
    library = [shows_an_action, shows_none]

    assert surroundings(shows_an_action, library, image_index=index).label == "beta"
    assert surroundings(shows_none, library, image_index=index).label == ""



def test_a_videos_seed_row_is_its_action_animated_from_its_images_other_seeds():
    one = _image("i1", "a fox", seed=1)
    two = _image("i2", "a fox", seed=2)
    another_config = _image("i3", "a hare", seed=3)
    index = gallery.build_image_config_index([one, two, another_config])
    current = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")
    same_action = _video("v2", "the fox runs", noise_seed=9, frame="i2.png", action="alpha")
    other_action = _video("v3", "the fox sleeps", noise_seed=5, frame="i2.png", action="beta")
    other_family = _video("v4", "the hare runs", noise_seed=5, frame="i3.png", action="alpha")

    around = surroundings(
        current, [one, two, another_config, current, same_action, other_action, other_family],
        image_index=index)

    assert _ids(around.seeds) == ["v2"]


def test_a_videos_own_twins_join_its_row_and_it_is_known_by_id_not_by_object():
    image = _image("i1", "a fox", seed=1)
    index = gallery.build_image_config_index([image])
    current = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")
    twin = _video("v2", "the fox runs", noise_seed=6, frame="i1.png", action="alpha")

    around = surroundings(dict(current), [image, current, twin], image_index=index)

    assert _ids(around.seeds) == ["v2"]


def test_a_video_made_from_no_image_the_library_holds_keeps_its_own_folder_as_its_row():
    current = _video("v1", "the fox runs", noise_seed=5, frame="gone.png", action="alpha")
    reroll = _video("v2", "the fox runs", noise_seed=6, frame="gone.png", action="alpha")

    around = surroundings(current, [current, reroll], image_index={})

    assert (_ids(around.seeds), around.label) == (["v2"], "alpha")


def test_videos_made_from_one_image_the_library_no_longer_holds_still_share_a_column():
    runs = _video("v1", "the fox runs", noise_seed=5, frame="gone.png", action="alpha")
    sleeps = _video("v2", "the fox sleeps", noise_seed=6, frame="gone.png", action="beta")
    elsewhere = _video("v3", "the fox runs", noise_seed=7, frame="also gone.png", action="alpha")
    library = [runs, sleeps, elsewhere]

    around = surroundings(runs, library, image_index={})

    assert [(row["prompt_id"], label) for row, label in around.actions] == [("v2", "beta")]
    assert _sharing_a_key(group_keys(library, image_index={}), "v1") == {"v1", "v2"}


def test_an_action_loop_plays_the_image_and_every_video_of_it_twins_included():
    image = _image("i1", "a fox", seed=1)
    index = gallery.build_image_config_index([image])
    runs = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")
    runs_again = _video("v2", "the fox runs", noise_seed=6, frame="i1.png", action="alpha")
    sleeps = _video("v3", "the fox sleeps", noise_seed=7, frame="i1.png", action="beta")

    around = surroundings(runs, [image, runs, runs_again, sleeps], image_index=index)

    assert _ids(around.group) == ["i1", "v2", "v3"]



def test_the_whole_library_names_each_video_for_its_images_actions_then_its_own():
    source = _image("i1", "a fox", seed=1, shows="beta")
    plain = _image("i2", "a fox", seed=2)
    index = gallery.build_image_config_index([source, plain])
    runs = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")

    assert actions_lines([source, plain, runs], image_index=index) == {
        "i1": "Source image, beta", "i2": "", "v1": "beta, alpha"}


def test_an_action_a_video_shares_with_its_image_is_named_once():
    source = _image("i1", "a fox", seed=1, shows="beta")
    index = gallery.build_image_config_index([source])
    again = _video("v1", "the fox again", noise_seed=5, frame="i1.png", action="beta")

    assert actions_lines([source, again], image_index=index)["v1"] == "beta"



def test_beyond_a_videos_row_lie_videos_of_its_action_from_the_images_most_like_its_own():
    own = _image("i1", "a red fox sleeping in deep snow", seed=1)
    alike = _image("i2", "a red fox sleeping in snow", seed=2)
    unlike = _image("i3", "a blue car parked by the harbor", seed=3)
    index = gallery.build_image_config_index([own, alike, unlike])
    current = _video("v1", "it runs", noise_seed=1, frame="i1.png", action="alpha")
    far = _video("v2", "it runs", noise_seed=2, frame="i3.png", action="alpha")
    near = _video("v3", "it runs", noise_seed=3, frame="i2.png", action="alpha")
    another_action = _video("v4", "it sleeps", noise_seed=4, frame="i2.png", action="beta")

    beyond = beyond_the_row(current, [own, alike, unlike, current, far, near, another_action],
                            image_index=index)

    assert _ids(beyond) == ["v3", "v2"], (
        "the action is a bound, not a preference: another action is what the column is for")


def test_no_more_than_six_lie_beyond_a_row_however_many_are_near():
    current = _image("g0", "a red fox in snow", seed=0)
    alike = [_image(f"n{n}", "a red fox in snow at dawn", seed=n, steps=20 + n)
             for n in range(9)]

    assert len(beyond_the_row(current, [current, *alike], image_index={})) == 6, (
        "six fills the HUD's seed row, and widening must never dump a whole model's worth of "
        "images into a row meant to show close kin")


def test_nothing_lies_beyond_a_row_when_the_model_holds_nothing_else():
    current = _image("g1", "a red fox in snow", seed=1)
    sibling = _image("g2", "a red fox in snow", seed=2)
    other_model = _image("g3", "a red fox in snow", seed=3, checkpoint="model_b.safetensors")

    assert beyond_the_row(current, [current, sibling, other_model], image_index={}) == []


def test_a_generation_with_no_prompt_words_is_as_far_from_every_other_as_can_be():
    current = _image("g1", "", seed=1)
    wordy = _image("g3", "a red fox in snow", seed=3, steps=20)
    wordless = _image("g2", "", seed=2, steps=30)

    beyond = beyond_the_row(current, [current, wordy, wordless], image_index={})

    assert _ids(beyond) == ["g2", "g3"], (
        "with no prompt words there is nothing to tell the others apart but their ids")


def test_the_lora_that_animated_a_video_comes_before_a_likelier_image():
    own = _image("i1", "a red fox sleeping in deep snow", seed=1)
    alike = _image("i2", "a red fox sleeping in snow", seed=2)
    unlike = _image("i3", "a blue car parked by the harbor", seed=3)
    index = gallery.build_image_config_index([own, alike, unlike])
    current = _video("v1", "it runs", noise_seed=1, frame="i1.png", action="alpha")
    likelier_image = _video("v2", "it runs", noise_seed=2, frame="i2.png", action="alpha",
                            lora="lora_b")
    same_lora = _video("v3", "it runs", noise_seed=3, frame="i3.png", action="alpha")

    beyond = beyond_the_row(current, [own, alike, unlike, current, likelier_image, same_lora],
                            image_index=index)

    assert _ids(beyond) == ["v3", "v2"]


def test_a_run_of_generations_from_one_folder_is_stood_for_by_the_newest_of_them():
    newest_first = [_image("g5", "a red fox", seed=5), _image("g4", "a red fox", seed=4),
                    _image("g3", "a blue car", seed=3),
                    _image("g2", "a red fox", seed=2), _image("g1", "a red fox", seed=1)]

    assert _ids(one_per_stretch(newest_first, settings_of=gallery.settings_folder_key)) == ["g5", "g3", "g2"]


def test_every_video_no_model_made_stands_for_itself_however_many_sit_in_one_folder():
    kept_on_disk = [{**_image(f"n{n}", "", seed=0), "source": "non_ai",
                     "workflow_name": "non-ai:sample/full", "id": n} for n in (3, 2, 1)]

    assert _ids(one_per_stretch(kept_on_disk, settings_of=gallery.settings_folder_key)) == ["n3", "n2", "n1"], (
        "a scan files a folder of them one after another, which is no run of generations")


def test_an_enhanced_version_belongs_to_its_run_like_any_other_item():
    better = _image("g3", "a red fox", seed=2)
    better["params_json"] = json.dumps({**json.loads(better["params_json"]), "enhance": True})
    newest_first = [_image("g4", "a red fox", seed=4), better,
                    _image("g2", "a red fox", seed=2), _image("g1", "a red fox", seed=1)]

    assert _ids(one_per_stretch(newest_first, settings_of=gallery.settings_folder_key)) == ["g4"]


def test_the_stretches_are_read_by_when_each_item_was_made_not_where_it_is_listed():
    enhanced_later = {**_image("g1", "a red fox", seed=1), "id": 1}
    enhanced_later["params_json"] = json.dumps(
        {**json.loads(enhanced_later["params_json"]), "enhance": True})
    latest = [enhanced_later, {**_image("g4", "a blue car", seed=4), "id": 4},
              {**_image("g3", "a red fox", seed=3), "id": 3},
              {**_image("g2", "a red fox", seed=2), "id": 2}]

    assert _ids(one_per_stretch(latest, settings_of=gallery.settings_folder_key)) == ["g4", "g3"], (
        "Latest moves an image to where its enhancement falls, which would break a sitting's "
        "run into pieces, so a stretch is read off when its items were made")



def test_the_column_opens_on_the_same_seed_under_other_configurations():
    current = _image("g1", "a red fox in snow", seed=7)
    tweaked = _image("g2", "a red fox at dawn", seed=7)
    other_model = _image("g3", "a red fox at dawn", seed=7, checkpoint="model_b.safetensors")
    reroll = _image("g4", "a red fox in snow", seed=8)

    around = surroundings(current, [current, tweaked, other_model, reroll], image_index={})

    assert _ids(row for row, _label in around.configs) == ["g2"], (
        "a seed only means the same image where the same sampler draws from the same latent: one "
        "that matches across models is a coincidence, and across workflows not even that")


def test_a_configuration_sibling_is_not_also_one_of_the_actions_below_it():
    image = _image("i1", "a fox", seed=1)
    tweaked = _image("i2", "a fox at dawn", seed=1)
    index = gallery.build_image_config_index([image, tweaked])
    runs = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")

    around = surroundings(image, [image, tweaked, runs], image_index=index)

    assert _ids(row for row, _label in around.configs) == ["i2"]
    assert [(row["prompt_id"], label) for row, label in around.actions] == [("v1", "alpha")]


def test_a_video_has_no_configurations_of_its_own_because_its_seed_is_its_images():
    image = _image("i1", "a fox", seed=1)
    other_image = _image("i2", "a hare", seed=2)
    index = gallery.build_image_config_index([image, other_image])
    current = _video("v1", "it runs", noise_seed=5, frame="i1.png", action="alpha")
    elsewhere = _video("v2", "it runs", noise_seed=5, frame="i2.png", action="alpha")

    around = surroundings(current, [image, other_image, current, elsewhere],
                          image_index=index)

    assert around.configs == ()


def _a_library_of_two_images_and_their_videos():
    one = _image("i1", "a fox", seed=1)
    two = _image("i2", "a fox", seed=2)
    other = _image("i3", "a hare", seed=3, steps=30)
    index = gallery.build_image_config_index([one, two, other])
    videos = [
        _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha"),
        _video("v2", "the fox runs", noise_seed=6, frame="i1.png", action="alpha"),
        _video("v3", "the fox sleeps", noise_seed=7, frame="i1.png", action="beta"),
        _video("v4", "the fox runs", noise_seed=8, frame="i2.png", action="alpha"),
        _video("v5", "the hare runs", noise_seed=9, frame="i3.png", action="alpha"),
        _video("v6", "the fox runs", noise_seed=1, frame="gone.png", action="alpha"),
    ]
    return [one, two, other, *videos], index


def _sharing_a_key(keys: dict, prompt_id: str) -> set[str]:
    return {other for other, key in keys.items() if key == keys[prompt_id]}


def test_a_group_is_what_an_action_loop_plays_an_image_with_the_videos_made_from_it():
    library, index = _a_library_of_two_images_and_their_videos()

    keys = group_keys(library, image_index=index)

    for row in library:
        around = surroundings(row, library, image_index=index)
        assert _sharing_a_key(keys, row["prompt_id"]) == {row["prompt_id"], *_ids(around.group)}


def test_under_an_action_filter_a_group_is_what_a_seed_loop_plays():
    library, index = _a_library_of_two_images_and_their_videos()

    keys = group_keys(library, image_index=index, by_seed_group=True)

    for row in library:
        around = surroundings(row, library, image_index=index)
        assert _sharing_a_key(keys, row["prompt_id"]) == {row["prompt_id"], *_ids(around.seeds)}


def test_a_video_is_named_for_every_label_it_publishes_its_checked_boxes_included():
    source = {**_image("i1", "a fox", seed=1, shows="beta"), "image_checked": json.dumps(["first box"])}
    index = gallery.build_image_config_index([source])
    runs = {**_video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha"),
            "video_checked": json.dumps(["third box"])}

    assert actions_lines([source, runs], image_index=index)["v1"] == "beta, alpha, first box, third box"


def test_an_image_is_named_for_its_actions_then_its_checked_boxes_as_a_video_is():
    source = {**_image("i1", "a fox", seed=1, shows="beta"), "image_checked": json.dumps(["first box"])}
    alone = {**_image("i2", "a fox", seed=2, shows="gamma"), "image_checked": json.dumps(["second box"])}
    index = gallery.build_image_config_index([source, alone])
    runs = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")

    named = actions_lines([source, alone, runs], image_index=index)

    assert (named["i1"], named["i2"]) == ("Source image, beta, first box", "gamma, second box")


def _rows_asked_of(monkeypatch, name: str) -> list[str]:
    real = getattr(gallery, name)
    asked = []

    def asking(row, *args, **kwargs):
        asked.append(row["prompt_id"])
        return real(row, *args, **kwargs)

    monkeypatch.setattr(gallery, name, asking)
    return asked


@pytest.mark.parametrize("question", [seed_group, config_family])
def test_the_map_reads_folder_keys_only_of_rows_of_the_items_own_workflow(monkeypatch,
                                                                          question):
    current = _image("g1", "a red fox in snow", seed=1)
    sibling = _image("g2", "a red fox in snow", seed=1, steps=30)
    stranger = {**_image("g3", "a red fox in snow", seed=1), "workflow_name": "flux_t2i"}
    settings = _rows_asked_of(monkeypatch, "settings_folder_key")
    levels = _rows_asked_of(monkeypatch, "folder_key_at_level")

    question(current, [current, sibling, stranger], image_index={})

    assert set(settings + levels) == {"g1", "g2"}, (
        "only rows of the item's own workflow can share a settings folder or a model with it, "
        "and the workflow is a lookup where each folder key is a parse, so the map reads the "
        "keys of no other workflow's rows")


@pytest.mark.parametrize("question", [
    lambda rows, index: surroundings(rows[-1], rows, image_index=index),
    lambda rows, index: actions_lines(rows, image_index=index),
    lambda rows, index: group_keys(rows, image_index=index),
    lambda rows, index: beyond_the_row(rows[-1], rows, image_index=index),
], ids=["surroundings", "actions_lines", "group_keys", "beyond_the_row"])
def test_one_call_works_out_once_which_image_each_video_came_from(monkeypatch, question):
    one, two = _image("i1", "a fox", seed=1), _image("i2", "a fox", seed=2)
    index = gallery.build_image_config_index([one, two])
    rows = [one, two,
            _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha"),
            _video("v2", "the fox sleeps", noise_seed=6, frame="i2.png", action="beta")]
    asked = _rows_asked_of(monkeypatch, "source_image_id_in")

    question(rows, index)

    assert sorted(asked) == ["v1", "v2"], (
        "every question the map asks would walk the rows again, so one call of each of these "
        "works out once which image each video came from, for all its questions")


def test_a_video_with_another_prompt_from_the_same_image_is_down_the_column_never_in_the_row():
    image = _image("i1", "a fox", seed=1)
    index = gallery.build_image_config_index([image])
    current = _video("v1", "the fox runs", noise_seed=5, frame="i1.png", action="alpha")
    other_prompt = _video("v2", "the fox runs fast", noise_seed=6, frame="i1.png", action="alpha")

    around = surroundings(current, [image, current, other_prompt], image_index=index)

    assert (_ids(around.seeds), [row["prompt_id"] for row, _label in around.actions]) == (
        [], ["i1", "v2"])


def test_a_video_another_sites_record_puts_in_the_row_is_never_also_down_the_column():
    image = _made_by_another_site(_image("i1", "a fox", seed=1))
    index = gallery.build_image_config_index([image])
    current, recorded_seed = (
        _made_by_another_site(_video(f"v{n}", f"the fox take {n}", noise_seed=n, frame="i1.png"))
        for n in (1, 2))
    its_record_names = FiledRows(actions=(recorded_seed,), seeds=(recorded_seed,))

    around = surroundings(current, [image, current, recorded_seed], image_index=index,
                          filed=its_record_names)

    assert (_ids(around.seeds), [row["prompt_id"] for row, _label in around.actions]) == (
        ["v2"], ["i1"])
