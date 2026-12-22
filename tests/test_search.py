from __future__ import annotations

import json

import pytest

from origenerator import gallery, model_titles, search
from origenerator.gallery.signatures import workflow_model_keys
from origenerator.generation_state import GenerationSource


def _row(prompt_id, positive, **given):
    negative = given.get("negative", "")
    seed = given.get("seed", 1)
    stored = {"positive_prompt": positive, "negative_prompt": negative, "seed": seed}
    stored.update(given.get("params") or {})
    return {
        "prompt_id": prompt_id,
        "workflow_name": given.get("workflow", "sdxl_t2i"),
        "positive_prompt": positive,
        "negative_prompt": negative,
        "seed": seed,
        "status": "completed",
        "output_files": json.dumps([f"{prompt_id}.png"]) if given.get("output", True) else None,
        "params_json": json.dumps(stored),
    }


def _folders_holding(names_by_row):
    return [gallery.NamedFolder(f"{prompt_id} {name}", name, (prompt_id,))
            for prompt_id, names in (names_by_row or {}).items() for name in names]


def _index(rows, folder_names=None):
    index = search.GallerySearch()
    index.update(rows, folders=_folders_holding(folder_names))
    return index


def _hits(index, query, **kwargs):
    return [result.row["prompt_id"] for result in index.search(query, **kwargs).results]


def test_stop_words_are_dropped_from_a_query():
    assert search.query_words("a pair of dolls on the beach") == (
        "pair", "dolls", "beach")


def test_a_query_of_nothing_but_stop_words_keeps_them():
    assert search.query_words("the of") == ("the", "of")


def test_a_repeated_word_is_searched_once():
    assert search.query_words("beach beach sunset") == ("beach", "sunset")


@pytest.mark.parametrize(("plural", "singular"), [
    ("dolls", "doll"), ("berries", "berry"), ("dresses", "dress"),
    ("women", "woman"), ("men", "man"), ("children", "child"),
])
def test_a_plural_and_its_singular_are_one_key(plural, singular):
    rows = [_row("g1", f"three {singular} in a garden")]
    assert _hits(_index(rows), plural) == ["g1"]


def test_a_written_number_and_its_digit_are_one_key():
    rows = [_row("g1", "two lamps on a table")]
    assert _hits(_index(rows), "2 lamps") == ["g1"]
    assert _hits(_index([_row("g2", "3 lamps")]), "three lamps") == ["g2"]


def test_a_prompt_several_generations_share_is_not_taken_apart_per_generation(monkeypatch):
    taken_apart = []
    words = search._words
    monkeypatch.setattr(search, "_words",
                        lambda text: taken_apart.append(text) or words(text))
    prompt = "a vermilion kite on a quay"
    _index([_row(f"g{n}", prompt) for n in range(3)])
    assert taken_apart.count(prompt) <= 1, (
        "every seed of a settings folder repeats its prompt, and taking it apart once per row "
        "was most of what a large library's first draw took")


class _Asked(dict):
    def __init__(self, table):
        super().__init__(table)
        self.about = {}

    def get(self, word, default=None):
        self.about[word] = self.about.get(word, 0) + 1
        return super().get(word, default)


def test_a_word_two_prompts_share_is_not_stemmed_twice(monkeypatch):
    stemmed = _Asked(search._IRREGULAR_PLURALS)
    monkeypatch.setattr(search, "_IRREGULAR_PLURALS", stemmed)
    _index([_row("g1", "a vermilion kite"), _row("g2", "a vermilion hat")])
    assert stemmed.about.get("vermilion", 0) <= 1


def test_a_synonym_satisfies_a_term_the_prompt_never_used():
    rows = [_row("g1", "two dolls on a couch"),
            _row("g2", "two tall ladies at the beach"),
            _row("g3", "a single lady in the rain"),
            _row("g4", "an empty street at dawn")]
    assert set(_hits(_index(rows), "two women")) == {"g1", "g2"}


def test_every_word_of_the_query_has_to_be_satisfied():
    rows = [_row("g1", "a red lamp on a wooden table"),
            _row("g2", "a red lamp")]
    assert _hits(_index(rows), "red lamp table") == ["g1"]


def test_a_word_nothing_reaches_is_named_back():
    rows = [_row("g1", "a red lamp")]
    outcome = _index(rows).search("red aardvark")
    assert outcome.results == ()
    assert outcome.unmatched == ("aardvark",)


def test_a_query_whose_words_are_all_present_but_never_together_names_nothing():
    rows = [_row("g1", "a red lamp"), _row("g2", "a wooden table")]
    outcome = _index(rows).search("lamp table")
    assert outcome.results == ()
    assert outcome.unmatched == ()


def test_the_negative_prompt_is_not_searched():
    rows = [_row("g1", "a quiet street", negative="rain, blur"),
            _row("g2", "rain over a quiet street")]
    assert _hits(_index(rows), "rain") == ["g2"]


def test_a_decimal_is_one_word_not_two():
    rows = [_row("g1", "a (red:1.2) lamp"), _row("g2", "two red lamps")]
    assert _hits(_index(rows), "two lamps") == ["g2"]


def test_bare_numbers_in_a_model_name_are_not_searchable():
    rows = [_row("g1", "a quiet street", workflow="wan22_i2v", params={
        "unet_high": "example_2.2_high.safetensors",
        "unet_low": "example_2.2_low.safetensors",
    })]
    index = _index(rows)
    assert _hits(index, "two streets") == []
    assert _hits(index, "example") == ["g1"]


def test_a_model_or_lora_name_is_searchable():
    rows = [_row("g1", "a quiet street", workflow="wan22_i2v", params={
        "unet_high": "example_high.safetensors",
        "unet_low": "example_low.safetensors",
        "lora_high": "driftstyle_high.safetensors",
        "lora_low": "driftstyle_low.safetensors",
    }), _row("g2", "a quiet street")]
    assert _hits(_index(rows), "driftstyle") == ["g1"]


def test_a_seed_lands_on_the_one_generation_carrying_it():
    rows = [_row("g1", "a quiet street", seed=778899),
            _row("g2", "a quiet street", seed=112233)]
    assert _hits(_index(rows), "778899") == ["g1"]


def _made_as(prompt_id, filename, **file):
    return dict(_row(prompt_id, "a quiet street"),
                output_files=json.dumps([{"filename": filename, **file}]))


@pytest.mark.parametrize("typed", [
    "wan_loop_00042_", "wan_loop_00042_.mp4", "WAN_LOOP_00042_.MP4",
    "wan_loop_00042_ (2).mp4", "wan_loop_00042__topaz.mp4", "  wan_loop_00042_  ",
    "wan_loop_00042_-audio.mp4"])
def test_a_file_name_finds_the_item_it_was_made_as_whatever_the_library_did_to_it(typed):
    rows = [_made_as("made", "wan_loop_00042_.mp4"), _made_as("other", "wan_loop_00043_.mp4")]
    assert _hits(_index(rows), typed) == ["made"]


def test_a_file_name_finds_an_item_brought_in_from_the_library():
    rows = [_made_as("brought in", "", library_path="C:/library/videos/an example clip.mp4"),
            _made_as("other", "wan_loop_00043_.mp4")]
    assert _hits(_index(rows), "an example clip") == ["brought in"]


def test_a_file_name_only_a_deleted_item_has_still_finds_the_item_named_for_it():
    rows = [_made_as("deleted", "Example-Name-sample-clip.mp4"), _made_as("kept", "clip_00043_.mp4")]
    names = {"deleted": "Example-Name-sample-clip", "kept": "Example-Name-sample-clip"}
    index = search.GallerySearch()
    index.update(rows, item_name=names.get)

    assert _hits(index, "Example-Name-sample-clip", within={"kept"}) == ["kept"]


def test_items_whose_names_hold_what_was_typed_are_found_though_another_items_file_wears_it():
    rows = [_made_as("the file", "Example Name.mp4"), _made_as("the name", "clip_00043_.mp4"),
            _made_as("the longer name", "clip_00044_.mp4"), _made_as("other", "clip_00045_.mp4")]
    names = {"the name": "Example Name", "the longer name": "Example Name - Sample Series 4"}
    index = search.GallerySearch()
    index.update(rows, item_name=lambda prompt_id: names.get(prompt_id, ""))

    assert _hits(index, "Example Name") == ["the file", "the name", "the longer name"]


def test_the_first_few_characters_of_a_file_name_find_the_item_it_was_made_as():
    rows = [_made_as("made", "A1B2C3D4-0000-4000-8000-000000000001_topaz.mp4"),
            _made_as("other", "e5f6a7b8-0000-4000-8000-000000000002.mp4")]
    assert _hits(_index(rows), "a1b2c3d4") == ["made"]


def test_the_code_leading_a_name_finds_every_item_of_its_folder():
    rows = [_row("g1", "a quiet street"), _row("g2", "a quiet street"),
            _row("g3", "a quiet street")]
    names = {"g1": "3FA9C0D2 004", "g2": "3FA9C0D2 005", "g3": "77B1E0AA 004"}
    index = search.GallerySearch()
    index.update(rows, item_name=names.get)

    assert _hits(index, "3fa9c0d2") == ["g1", "g2"]


def test_a_whole_name_lands_on_its_item_alone():
    rows = [_row("image", "a quiet street"), _row("made from it", "a quiet street"),
            _row("numbered alike", "a quiet street")]
    names = {"image": "3FA9C0D2 004", "made from it": "77B1E0AA 000",
             "numbered alike": "77B1E0AA 004"}
    folders = {"made from it": ["3FA9C0D2 004"], "numbered alike": ["3FA9C0D2 001"]}
    index = search.GallerySearch()
    index.update(rows, _folders_holding(folders), item_name=names.get)

    assert _hits(index, "3FA9C0D2 004") == ["image"]


def test_the_start_of_a_name_finds_the_items_whose_names_start_that_way():
    rows = [_row("g1", "a quiet street"), _row("g2", "a quiet street"),
            _row("g3", "a quiet street")]
    names = {"g1": "79BB46F1 000", "g2": "79BB0C2A 004", "g3": "3FA9C0D2 004"}
    index = search.GallerySearch()
    index.update(rows, item_name=names.get)

    assert _hits(index, "79BB") == ["g1", "g2"]
    assert _hits(index, "79bb46f1 0") == ["g1"]


def test_any_word_of_a_title_finds_the_video_that_wears_it():
    rows = [_row("n1", ""), _row("n2", "")]
    names = {"n1": "Jane Doe - A Day Out", "n2": "Sample Studio - video two"}
    index = search.GallerySearch()
    index.update(rows, item_name=names.get)

    assert _hits(index, "day") == ["n1"]
    assert _hits(index, "studio two") == ["n2"]


def test_a_word_under_four_letters_is_never_taken_for_the_start_of_a_name():
    rows = [_row("g1", "a bed by a window"), _row("g2", "a quiet street")]
    names = {"g1": "11111111 000", "g2": "BED00000 000"}
    index = search.GallerySearch()
    index.update(rows, item_name=names.get)

    assert _hits(index, "bed") == ["g1"]


def test_a_word_that_starts_a_name_still_finds_the_prompts_that_use_it():
    rows = [_row("g1", "a face at a window"), _row("g2", "a quiet street")]
    names = {"g1": "11111111 000", "g2": "FACE0000 000"}
    index = search.GallerySearch()
    index.update(rows, item_name=names.get)

    assert _hits(index, "face") == ["g1", "g2"]


def test_quoted_words_find_only_prompts_that_have_them_side_by_side_in_that_order():
    rows = [_row("g1", "two lamps on a bench"), _row("g2", "two cats near some lamps"),
            _row("g3", "lamps, two of them")]

    assert _hits(_index(rows), '"two lamps"') == ["g1"]


def test_quoted_words_bring_in_no_related_words():
    index = _index([_row("g1", "a pair of lamps on a bench")])

    assert _hits(index, "two lamps") == ["g1"]
    assert _hits(index, '"two lamps"') == []


def test_quoted_words_never_reach_across_a_comma():
    assert _hits(_index([_row("g1", "a red, car parked outside")]), '"red car"') == []


def test_a_quote_still_being_typed_runs_to_the_end_of_the_query():
    rows = [_row("g1", "two lamps on a bench"), _row("g2", "two cats near some lamps")]

    assert _hits(_index(rows), '"two lamps') == ["g1"]


def test_words_outside_the_quotes_keep_their_related_words():
    rows = [_row("g1", "two lamps on a couch"), _row("g2", "two lamps on a bench")]

    assert _hits(_index(rows), '"two lamps" sofa') == ["g1"]


def test_quoted_words_find_a_folder_named_with_them():
    index = _index([_row("a", "a cat"), _row("b", "a cat")],
                   {"a": ["Keepers from the beach trip"], "b": ["Trip to the beach"]})

    assert _hits(index, '"beach trip"') == ["a"]


def test_a_search_can_be_held_to_a_set_of_generations():
    rows = [_row("g1", "a red lamp"), _row("g2", "a red lamp")]
    assert _hits(_index(rows), "lamp", within={"g2"}) == ["g2"]


def test_a_word_outside_the_scope_still_counts_as_unmatched():
    rows = [_row("g1", "a red lamp"), _row("g2", "a wooden table")]
    outcome = _index(rows).search("lamp", within={"g2"})
    assert outcome.results == ()
    assert outcome.unmatched == ("lamp",)


def test_an_empty_query_matches_nothing_rather_than_everything():
    rows = [_row("g1", "a quiet street")]
    assert _index(rows).search("   ") == search.SearchOutcome((), ())


def test_what_made_an_item_ranks_below_what_it_shows_and_a_folders_name_ranks_with_that():
    shown = _row("g1", "a harbor at dawn")
    made_with = _row("g2", "a quiet street", params={"checkpoint": "harbor_xl.safetensors"})
    filed = _row("g3", "a quiet street")
    by_id = {result.row["prompt_id"]: result.score for result in _index(
        [shown, made_with, filed], {"g3": ("Harbor views",)}).search("harbor").results}
    assert by_id["g1"] > by_id["g2"], \
        "a model's or a LoRA's name answers what made the item, a different question"
    assert by_id["g3"] == by_id["g1"], (
        "a folder's name is the most deliberate word there is: chosen only to find it again")


def test_a_row_handed_over_twice_is_found_once():
    row = _row("g1", "a red lamp")
    assert _hits(_index([row, dict(row)]), "lamp") == ["g1"], \
        "the gallery's rows and the Trash's are handed over together, and may overlap"


def test_part_of_a_seed_finds_nothing():
    rows = [_row("g1", "a quiet street", seed=778899)]
    assert _hits(_index(rows), "7788") == []


def test_every_row_of_a_settings_folder_falls_under_one_model_and_lora_heading():
    one, other = (dict(_row(f"g{seed}", "a quiet street", seed=seed,
                            params={"checkpoint": "sample_xl.safetensors"}),
                       output_files=json.dumps([{"filename": f"g{seed}.png"}]))
                  for seed in (1, 2))
    assert gallery.settings_folder_key(one) == gallery.settings_folder_key(other)
    assert search.model_lora_heading(one) == search.model_lora_heading(other), \
        "a folder's one tile in the results is filed under a heading by one of its rows alone"


def test_only_generations_that_produced_something_are_searchable():
    rows = [_row("g1", "a red lamp"), _row("g2", "a red lamp", output=False)]
    assert _hits(_index(rows), "lamp") == ["g1"]


def test_a_hidden_starting_frame_is_never_found():
    rows = [_row("g1", "a red lamp"),
            {**_row("f1", "a red lamp"), "source": GenerationSource.STARTING_FRAME}]
    assert _hits(_index(rows), "lamp") == ["g1"]


def test_results_come_back_in_the_order_the_rows_were_given():
    rows = [_row("g3", "a quiet street", params={"checkpoint": "lamp_xl.safetensors"}),
            _row("g1", "a red lamp"), _row("g2", "a red lamp")]
    assert _hits(_index(rows), "lamp") == ["g3", "g1", "g2"], (
        "the view hands the rows over newest first and reads the results straight out; "
        "in score order they would reshuffle under the user each time the model's words landed")


def test_a_re_index_keeps_the_words_and_takes_the_fresh_row():
    first = _row("g1", "a red lamp")
    index = _index([first])
    updated = dict(first, favorite=1)
    index.update([updated])
    (result,) = index.search("lamp").results
    assert result.row is updated


def test_a_generation_that_leaves_the_gallery_leaves_the_index():
    index = _index([_row("g1", "a red lamp"), _row("g2", "a wooden table")])
    index.update([_row("g2", "a wooden table")])
    assert _hits(index, "lamp") == []


def _lora_row(prompt_id, lora, prompt="a quiet street"):
    return _row(prompt_id, prompt, workflow="wan22_i2v", params={
        "unet_high": "example_high.safetensors",
        "unet_low": "example_low.safetensors",
        "lora_high": f"{lora}_high.safetensors",
        "lora_low": f"{lora}_low.safetensors",
    })


def test_a_folder_name_finds_what_is_in_it():
    rows = [_row("a", "a cat on a windowsill"), _row("b", "a dog in a field")]
    index = _index(rows, {"a": ["Keepers from the beach trip"]})

    assert _hits(index, "beach trip") == ["a"]
    assert _hits(index, "beach cat") == ["a"]


def test_a_folder_name_reaches_related_words_like_a_prompt_does():
    index = _index([_row("a", "a portrait")], {"a": ["two women"]})

    assert _hits(index, "pair") == ["a"]


def test_renaming_a_folder_is_searchable_at_once():
    rows = [_row("a", "a cat")]
    index = search.GallerySearch()
    index.update(rows, _folders_holding({"a": ["Rejects"]}))
    assert index.search("rejects").folders == ("a Rejects",)

    index.update(rows, _folders_holding({"a": ["Keepers"]}))

    assert index.search("keepers").folders == ("a Keepers",)
    assert (index.search("rejects").folders, _hits(index, "rejects")) == ((), [])


@pytest.mark.parametrize(("query", "is_a_whole_name"), [
    ("I2V WAN 2.2", True), ("wan_high", False), ("styleA_low", False)])
def test_a_workflow_model_or_lora_folder_is_found_by_the_name_the_toc_shows(query, is_a_whole_name):
    rows = [_row("v1", "a dance", workflow="wan22_i2v", params={
        "unet_high": "wan_high.safetensors", "unet_low": "wan_low.safetensors",
        "lora_high": "styleA_high.safetensors", "lora_low": "styleA_low.safetensors",
    }), _row("i1", "a dance")]
    for row, made in zip(rows, ("v1.mp4", "i1.png"), strict=True):
        row["output_files"] = json.dumps([{"filename": made}])
    index = search.GallerySearch()
    index.update(rows, folders=gallery.named_folders(gallery.build_gallery_tree(rows), {}))

    assert (len(index.search(query).folders), _hits(index, query)) == (
        (1, []) if is_a_whole_name else (0, ["v1"]))


def _folders_index(rows, *folders):
    index = search.GallerySearch()
    index.update(rows, folders=[gallery.NamedFolder(*folder) for folder in folders])
    return index


def test_a_search_that_is_a_folders_whole_name_finds_the_folder_and_not_what_it_holds():
    rows = [_row("v1", "a dance"), _row("v2", "a walk"), _row("i1", "a dance")]
    index = _folders_index(rows, ("wan", "I2V WAN 2.2", ("v1", "v2")),
                           ("sdxl", "T2I SDXL", ("i1",)))

    assert index.search("I2V WAN 2.2").folders == ("wan",)
    assert _hits(index, "I2V WAN 2.2") == [], "the folder stands for what it holds"


def _times_the_query_is_split(monkeypatch, folder_count):
    rows = [_row("v1", "a dance")]
    index = _folders_index(rows, *((f"f{n}", f"folder {n}", ("v1",)) for n in range(folder_count)))
    split = []
    real_words = search._words
    monkeypatch.setattr(search, "_words",
                        lambda text: split.append(text) or real_words(text))

    index.search("a dance")

    return split.count("a dance")


def test_a_search_splits_its_words_as_often_however_many_folders_the_toc_holds(monkeypatch):
    assert _times_the_query_is_split(monkeypatch, 1) == _times_the_query_is_split(monkeypatch, 50)


def test_a_search_that_is_only_part_of_a_folders_name_finds_its_items():
    rows = [_row("v1", "a dance"), _row("v2", "a walk")]
    index = _folders_index(rows, ("wan", "I2V WAN 2.2", ("v1", "v2")))

    assert index.search("wan dance").folders == ()
    assert _hits(index, "wan dance") == ["v1"]


def test_a_folder_outside_the_searched_folder_is_not_matched():
    rows = [_row("v1", "a dance"), _row("i1", "a dance")]
    index = _folders_index(rows, ("wan", "I2V WAN 2.2", ("v1",)))

    assert index.search("I2V WAN 2.2", within={"i1"}).folders == ()


def test_matched_folders_come_in_the_order_the_toc_lists_them():
    rows = [_row("v1", "a dance")]
    index = _folders_index(rows, ("wan", "WAN", ("v1",)), ("high", "wan", ("v1",)))

    assert index.search("wan").folders == ("wan", "high")


def test_an_unnamed_folders_row_is_reached_by_no_name():
    index = _index([_row("a", "a cat")])

    assert _hits(index, "keepers") == []


def test_results_group_under_one_heading_per_model_and_lora():
    rows = [_lora_row("g1", "driftstyle"), _lora_row("g2", "driftstyle"),
            _lora_row("g3", "emberstyle")]
    sections = search.group_by_model_lora(_index(rows).search("street").results)
    assert [[r.row["prompt_id"] for r in found] for _, found in sections] == [
        ["g1", "g2"], ["g3"]]
    assert "driftstyle" in sections[0][0]
    assert "emberstyle" in sections[1][0]


def test_the_biggest_combination_leads():
    rows = [_lora_row("g1", "emberstyle"), _lora_row("g2", "driftstyle"),
            _lora_row("g3", "driftstyle"), _lora_row("g4", "driftstyle")]
    sections = search.group_by_model_lora(_index(rows).search("street").results)
    assert [len(found) for _, found in sections] == [3, 1]


def test_a_heading_names_both_the_model_and_the_lora():
    heading = search.model_lora_heading(_lora_row("g1", "driftstyle"))
    assert "example_high" in heading
    assert "driftstyle_high" in heading


def test_an_overlay_group_extends_a_built_in_one_it_shares_a_word_with():
    synonyms = search._synonym_index((("doll", "marionette"),))
    assert "marionette" in synonyms["woman"]


def test_a_multi_word_overlay_entry_is_dropped_rather_than_shredded():
    synonyms = search._synonym_index((("alpha", "alpha form"),))
    assert "form" not in synonyms


def test_a_one_word_group_widens_nothing():
    assert "solo" not in search._synonym_index((("solo",),))


def test_both_is_not_a_count_of_two():
    rows = [_row("g1", "she holds a cup in both hands"), _row("g2", "a pair of cups")]
    assert _hits(_index(rows), "two cups") == ["g2"]


def test_a_prompt_held_only_in_the_params_is_searchable():
    row = _row("g1", "", params={"positive_prompt": "a red lamp"})
    row["positive_prompt"] = None
    assert _hits(_index([row]), "lamp") == ["g1"]


def test_combinations_of_equal_size_are_ordered_alphabetically():
    rows = [_lora_row("g1", "emberstyle"), _lora_row("g2", "driftstyle")]
    sections = search.group_by_model_lora(_index(rows).search("street").results)
    headings = [heading for heading, _ in sections]
    assert headings == sorted(headings)


def test_a_model_several_generations_share_is_looked_for_on_the_disk_once(monkeypatch):
    looked_for = []
    installed = model_titles._installed
    monkeypatch.setattr(model_titles, "_installed",
                        lambda value: looked_for.append(value) or installed(value))
    key = workflow_model_keys("sdxl_t2i")[0]
    _index([_row(f"g{n}", f"a vermilion kite {n}", params={key: "example_model.safetensors"})
            for n in range(3)])
    assert looked_for.count("example_model.safetensors") <= 1, (
        "a library's first draw looked for each row's model file on the disk again, "
        "which was most of the seconds a hosted window took to show")


def test_an_item_whose_row_folders_and_name_are_unchanged_keeps_its_entry(monkeypatch):
    rows = [_row("a", "a red kite"), _row("b", "a blue boat")]
    index = search.GallerySearch()
    index.update(rows, _folders_holding({"a": ["Kites"]}), item_name=lambda pid: "k 000" if pid == "a" else "")
    made_again = []
    monkeypatch.setattr(search, "replace",
                        lambda entry, **changes: made_again.append(entry.row["prompt_id"]))

    index.update(rows, _folders_holding({"a": ["Kites"]}), item_name=lambda pid: "k 000" if pid == "a" else "")

    assert made_again == [], (
        "a job queued or landing updates the search, and only its own item's entry changes")


def test_an_item_moved_into_a_folder_is_found_by_the_folders_name():
    rows = [_row("a", "a red kite"), _row("b", "a blue boat")]
    index = _index(rows)

    index.update(rows, _folders_holding({"b": ["Harbor views"]}))

    assert [hit.row["prompt_id"] for hit in index.search("harbor").results] == ["b"]


def test_a_search_updated_change_by_change_finds_what_one_built_afresh_finds():
    scenes = ("a red kite", "a blue boat", "a green hill", "a red boat")
    rows = [_row(f"g{n}", scenes[n % 4], seed=n) for n in range(40)]
    folders = {"g1": ["Harbor"], "g2": ["Kites", "Favorites of mine"]}
    changes = (
        lambda rows, folders: ([_row("new", "a red kite at dusk"), *rows], folders),
        lambda rows, folders: ([r for r in rows if r["prompt_id"] != "g4"], folders),
        lambda rows, folders: (rows, {**folders, "g5": ["Harbor"]}),
        lambda rows, folders: ([{**r, "favorite": 1} if r["prompt_id"] == "g6" else r
                                for r in rows], folders),
    )
    index = _index(rows, folders)
    for change in changes:
        rows, folders = change(rows, folders)
        index.update(rows, _folders_holding(folders))
        afresh = _index([dict(r) for r in rows], folders)
        for query in ("red", "boat", "harbor", "kite dusk", "kites"):
            assert [hit.row["prompt_id"] for hit in index.search(query).results] == \
                [hit.row["prompt_id"] for hit in afresh.search(query).results], query


def test_a_generation_whose_prompt_changed_is_found_by_its_new_words_alone():
    index = _index([_row("a", "a red lantern")])

    index.update([_row("a", "a blue kite")])

    assert (_hits(index, "kite"), _hits(index, "lantern")) == (["a"], [])
