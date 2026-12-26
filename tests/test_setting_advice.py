from __future__ import annotations

import pytest

import origenerator.setting_advice as advice_module
from origenerator.setting_advice import (
    STRENGTH_BELOW_ONE,
    files_not_installed,
    fix_lora_model_warning,
    fresh_settings,
    not_installed,
    not_installed_advice,
    not_offered_advice,
    recommendations,
    recommended_choices,
    setting_advice,
    trigger_word_advice,
)
from origenerator.setting_advice import lora_recommendations as real_lora_recommendations
from origenerator.workflows import WORKFLOW_REGISTRY, lora_rows, model_dropdowns
from origenerator.workflows.base import ParamDef, ParamType
from origenerator.workflows.lora_rows import lora_strength

MODELS = {
    "example_model.safetensors": {
        "name": "Example Model",
        "samplers": {"euler_ancestral": ["normal", "simple"], "dpmpp_2m": ["karras"]},
        "steps": [20, 40],
        "cfg": [3, 6],
        "start": {"sampler_name": "euler_ancestral", "scheduler": "normal", "steps": 30,
                  "cfg": 4},
    },
}
LORAS = {
    "example_speed_high": {"name": "Example Speed", "strength": [1, 1],
                                       "cfg": [1, 1], "steps": [4, 8], "shift": [5, 5]},
    "example_speed_low": {"name": "Example Speed", "strength": [1, 1],
                                      "cfg": [1, 1], "steps": [4, 8], "shift": [5, 5]},
}


@pytest.fixture(autouse=True)
def _recommendations(monkeypatch):
    monkeypatch.setattr(advice_module, "model_recommendations", lambda: MODELS)
    monkeypatch.setattr(advice_module, "lora_recommendations", lambda: LORAS)


def _image(**changes):
    return {"checkpoint": "example_model.safetensors", "sampler_name": "euler_ancestral",
            "scheduler": "normal", "steps": 30, "cfg": 4.0, **changes}


def _said(params):
    return {key: advice.text for key, advice in setting_advice(params).items()}


def test_an_image_on_its_models_recommended_settings_gets_no_advice():
    assert _said(_image()) == {}


def test_a_sampler_the_models_page_does_not_name_is_advised_against():
    advice = _said(_image(sampler_name="heun"))
    assert advice == {"sampler_name": "Example Model's page recommends euler_ancestral "
                                      "or dpmpp_2m."}


def test_a_step_spacing_the_models_page_does_not_pair_with_its_sampler_is_advised_against():
    advice = _said(_image(sampler_name="dpmpp_2m", scheduler="normal"))
    assert advice == {"scheduler": "Example Model's page pairs dpmpp_2m with karras."}


def test_a_sampler_the_models_page_names_without_a_step_spacing_takes_any_good_one(monkeypatch):
    page = dict(MODELS["example_model.safetensors"], samplers={"euler_ancestral": [],
                                                               "dpmpp_sde": ["karras"]})
    monkeypatch.setattr(advice_module, "model_recommendations",
                        lambda: {"example_model.safetensors": page})

    assert _said(_image(scheduler="karras")) == {}


def test_steps_and_prompt_strength_outside_the_models_range_are_advised_against():
    advice = _said(_image(steps=50, cfg=7.5))
    assert advice == {"steps": "Example Model's page recommends 20\u201340 steps.",
                      "cfg": "Example Model's page recommends 3\u20136."}


def test_a_model_with_no_page_gets_only_the_step_spacing_its_sampler_wants():
    unknown = _image(checkpoint="another_model.safetensors", sampler_name="dpmpp_2m",
                     steps=80, cfg=12.0)
    assert _said(unknown) == {"scheduler": "dpmpp_2m works best with karras or "
                                                    "exponential."}


def test_euler_takes_any_step_spacing():
    assert _said(_image(checkpoint="another.safetensors", sampler_name="euler",
                                   scheduler="karras")) == {}


def test_a_speed_lora_on_both_passes_asks_for_its_own_settings():
    video = {"lora_high": "example_speed_high.safetensors",
             "lora_low": "example_speed_low.safetensors", "lora_strength_high": 0.8,
             "lora_strength_low": 1.0, "steps": 20, "cfg_high": 3.5, "cfg_low": 1.0,
             "shift_high": 8.0}
    assert _said(video) == {
        "lora_strength_high": "Example Speed's page recommends a strength of 1.",
        "steps": "With the Example Speed LoRA, its page recommends 4\u20138 steps.",
        "cfg_high": "With the Example Speed LoRA, its page recommends 1.",
        "shift_high": "With the Example Speed LoRA, its page recommends 5.",
    }


def test_a_speed_lora_on_one_pass_leaves_the_shared_settings_alone():
    video = {"lora_high": "None", "lora_low": "example_speed_low.safetensors",
             "lora_strength_low": 1.0, "steps": 20, "cfg_high": 3.5, "cfg_low": 1.0,
             "shift_high": 8.0}
    assert _said(video) == {}


def test_a_known_model_starts_a_fresh_image_on_its_recommended_settings():
    defaults = {"checkpoint": "example_model.safetensors", "sampler_name": "euler",
                "scheduler": "normal", "steps": 50, "cfg": 7.5, "seed": 0}
    assert fresh_settings(defaults, "example_model.safetensors") == {
        **defaults, "sampler_name": "euler_ancestral", "steps": 30, "cfg": 4}
    assert fresh_settings(defaults, "another_model.safetensors") == defaults


def test_a_models_samplers_and_the_spacings_its_page_pairs_are_its_recommended_choices():
    assert recommended_choices(_image(sampler_name="dpmpp_2m")) == {
        "sampler_name": ("euler_ancestral", "dpmpp_2m"), "scheduler": ("karras",)}


def test_without_a_page_only_the_spacing_its_sampler_wants_is_recommended():
    unknown = _image(checkpoint="another_model.safetensors", sampler_name="dpmpp_2m")
    assert recommended_choices(unknown) == {"sampler_name": (),
                                            "scheduler": ("karras", "exponential")}
    assert recommended_choices(dict(unknown, sampler_name="euler")) == {"sampler_name": (),
                                                                       "scheduler": ()}


def test_a_sampler_off_the_page_still_hears_which_step_spacing_it_wants():
    advice = _said(_image(sampler_name="dpmpp_sde", scheduler="normal"))
    assert advice == {
        "sampler_name": "Example Model's page recommends euler_ancestral or dpmpp_2m.",
        "scheduler": "dpmpp_sde works best with karras."}


def test_a_number_outside_its_models_range_is_set_to_the_nearer_end():
    advice = setting_advice(_image(steps=50, cfg=2.5))
    assert (advice["steps"].fix, advice["cfg"].fix) == (40, 3)


def test_a_dropdown_off_its_recommendation_is_set_to_the_nearest_recommended_choice():
    assert setting_advice(_image(sampler_name="heun"))["sampler_name"].fix == "euler_ancestral"
    assert setting_advice(_image(sampler_name="dpmpp_2m_sde"))["sampler_name"].fix == "dpmpp_2m"
    assert setting_advice(_image(scheduler="beta"))["scheduler"].fix == "simple"


def test_a_speed_loras_settings_are_set_to_what_its_page_recommends():
    video = {"lora_high": "example_speed_high.safetensors",
             "lora_low": "example_speed_low.safetensors", "lora_strength_high": 0.8,
             "lora_strength_low": 1.0, "steps": 20, "cfg_high": 3.5, "cfg_low": 1.0,
             "shift_high": 8.0}
    fixes = {key: advice.fix for key, advice in setting_advice(video).items()}
    assert fixes == {"lora_strength_high": 1, "steps": 8, "cfg_high": 1, "shift_high": 5}


def test_a_number_outside_its_definitions_good_range_is_advised_against():
    steps = ParamDef("steps", "Steps", ParamType.INT, 30, good=(20, 40))
    advice = setting_advice({"steps": 50}, [steps])
    assert (advice["steps"].text, advice["steps"].fix) == ("Good range: 20\u201340.", 40)


def test_a_prompt_strength_below_one_is_warned_about_before_its_good_range():
    cfg = ParamDef("cfg", "Prompt strength", ParamType.FLOAT, 7.5, good=(3, 8))
    found = setting_advice({"cfg": 0.5}, [cfg])["cfg"]
    assert (found.text, found.fix) == (f"{STRENGTH_BELOW_ONE} Good range: 3\u20138.", 3)


def test_a_prompt_strength_of_exactly_one_gets_no_warning():
    cfg = ParamDef("cfg", "Prompt strength", ParamType.FLOAT, 1.0, good=(1.0, 3.5))
    assert setting_advice({"cfg": 1.0}, [cfg]) == {}


def test_only_the_pass_whose_strength_is_below_one_is_warned_about():
    passes = [
        ParamDef("cfg_high", "Prompt strength (first pass)", ParamType.FLOAT, 3.5, good=(3, 4)),
        ParamDef("cfg_low", "Prompt strength (second pass)", ParamType.FLOAT, 3.5, good=(3, 4)),
    ]
    advice = setting_advice({"cfg_high": 0.5, "cfg_low": 3.0}, passes)
    assert {key: (found.text, found.fix) for key, found in advice.items()} == {
        "cfg_high": (f"{STRENGTH_BELOW_ONE} Good range: 3\u20134.", 3)}


def test_a_prompt_strength_below_one_is_warned_about_even_with_no_range_to_hold_it_to():
    found = setting_advice({"cfg": 0.5})["cfg"]
    assert (found.text, found.value, found.fix) == (STRENGTH_BELOW_ONE, 0.5, 1.0)


def test_a_number_its_models_page_judges_is_not_held_to_its_definitions_range():
    cfg = ParamDef("cfg", "Prompt strength", ParamType.FLOAT, 4.0, good=(3, 4))
    assert setting_advice(_image(cfg=5.5), [cfg]) == {}
    assert setting_advice(_image(cfg=7.5), [cfg])["cfg"].text == (
        "Example Model's page recommends 3\u20136.")


def test_a_number_a_speed_loras_page_judges_is_not_held_to_its_definitions_range():
    steps = ParamDef("steps", "Steps", ParamType.INT, 20, good=(20, 30))
    video = {"lora_high": "example_speed_high.safetensors",
             "lora_low": "example_speed_low.safetensors", "lora_strength_high": 1.0,
             "lora_strength_low": 1.0, "steps": 6, "cfg_high": 1.0, "cfg_low": 1.0,
             "shift_high": 5.0}
    assert setting_advice(video, [steps]) == {}


def test_a_models_page_is_quoted_for_every_setting_it_speaks_for_even_when_followed():
    assert recommendations(_image(sampler_name="dpmpp_2m", scheduler="karras")) == {
        "sampler_name": "Example Model's page recommends euler_ancestral or dpmpp_2m.",
        "scheduler": "Example Model's page pairs dpmpp_2m with karras.",
        "steps": "Example Model's page recommends 20\u201340 steps.",
        "cfg": "Example Model's page recommends 3\u20136.",
    }


def test_a_speed_loras_page_is_quoted_for_every_setting_it_speaks_for():
    video = {"lora_high": "example_speed_high.safetensors",
             "lora_low": "example_speed_low.safetensors", "lora_strength_high": 1.0,
             "lora_strength_low": 1.0, "steps": 6, "cfg_high": 1.0, "cfg_low": 1.0,
             "shift_high": 5.0}
    assert recommendations(video) == {
        "lora_strength_high": "Example Speed's page recommends a strength of 1.",
        "lora_strength_low": "Example Speed's page recommends a strength of 1.",
        "cfg_high": "With the Example Speed LoRA, its page recommends 1.",
        "cfg_low": "With the Example Speed LoRA, its page recommends 1.",
        "steps": "With the Example Speed LoRA, its page recommends 4\u20138 steps.",
        "shift_high": "With the Example Speed LoRA, its page recommends 5.",
    }


def test_with_no_page_only_the_step_spacing_its_sampler_wants_is_quoted():
    unknown = _image(checkpoint="another_model.safetensors", sampler_name="dpmpp_2m")
    assert recommendations(unknown) == {
        "scheduler": "dpmpp_2m works best with karras or exponential."}


_DURATION = ParamDef("frame_count", "Duration", ParamType.INT, 81, min_val=5, max_val=161,
                     step=4, unit="s", shown_in_seconds_at=16, good=(81, 161))


def test_a_durations_fix_is_shown_in_seconds():
    found = setting_advice({"frame_count": 201}, [_DURATION])["frame_count"]
    assert (found.fix, found.fix_shown) == (161, "10 s")


def test_an_advice_says_the_value_it_advises_against_the_way_it_says_its_fix():
    advice = setting_advice(_image(sampler_name="heun", steps=50, cfg=7.5, frame_count=201),
                            [_DURATION])
    assert {key: found.value_shown for key, found in advice.items()} == {
        "sampler_name": "heun", "steps": "50", "cfg": "7.5", "frame_count": "12.6 s"}


_PICKERS = [
    ParamDef("checkpoint", "Model", ParamType.DROPDOWN, "installed_a.safetensors",
             options=["installed_a.safetensors", "installed_b.safetensors"], folder="checkpoints"),
    ParamDef("lora_high", "LoRA", ParamType.DROPDOWN, "None",
             options=["None", "installed_lora.safetensors"], folder="loras"),
    ParamDef("vae", "VAE", ParamType.STR, ""),
]
_FILE_KEYS = ("checkpoint", "lora_high", "vae")


def test_a_chosen_model_its_dropdown_does_not_offer_is_not_installed():
    params = {"checkpoint": "gone.safetensors", "lora_high": "None", "vae": "any.safetensors"}

    assert not_installed(params, _PICKERS, _FILE_KEYS) == {"checkpoint": "gone.safetensors"}


def test_an_item_whose_files_are_all_installed_is_known_to_be_without_listing_a_dropdown(
        installed_models, monkeypatch):
    workflow = WORKFLOW_REGISTRY["wan22_i2v"]
    params = {**workflow.default_params(), "unet_high": "high.safetensors",
              "unet_low": "low.safetensors", "lora_high": "look.safetensors"}
    installed_models.add("diffusion_models", "high.safetensors")
    installed_models.add("diffusion_models", "low.safetensors")
    installed_models.add("loras", "look.safetensors", lora=True)
    files_not_installed(params, workflow)
    listed = []
    monkeypatch.setattr(model_dropdowns, "list_model_files",
                        lambda *asked, **how: listed.append(asked) or [])
    monkeypatch.setattr(lora_rows, "list_lora_files",
                        lambda *asked, **how: listed.append(asked) or [])

    assert files_not_installed(params, workflow) == []
    assert listed == []


def test_a_lora_left_on_none_is_never_called_not_installed():
    params = {"checkpoint": "installed_a.safetensors", "lora_high": "None"}

    assert not_installed(params, _PICKERS, _FILE_KEYS) == {}


def test_a_key_not_asked_about_is_never_called_not_installed():
    params = {"checkpoint": "gone.safetensors", "lora_high": "gone_lora.safetensors"}

    assert not_installed(params, _PICKERS, ("lora_high",)) == {"lora_high": "gone_lora.safetensors"}


def test_a_missing_model_is_answered_with_the_workflows_own_default():
    found = not_installed_advice({"checkpoint": "gone.safetensors"}, _PICKERS,
                                 {"checkpoint": "installed_b.safetensors"})

    assert found["checkpoint"].fix == "installed_b.safetensors"
    assert found["checkpoint"].text == "Not installed anymore, so nothing can be made with it."
    assert (found["checkpoint"].value_shown, found["checkpoint"].fix_shown) == (
        "gone", "installed_b")


def test_a_missing_model_whose_default_is_gone_too_is_answered_with_the_first_installed_one():
    found = not_installed_advice({"checkpoint": "gone.safetensors"}, _PICKERS,
                                 {"checkpoint": "also_gone.safetensors"})

    assert found["checkpoint"].fix == "installed_a.safetensors"


_LISTED_FROM_A_FOLDER = [
    ParamDef("checkpoint", "Model", ParamType.DROPDOWN, "installed_a.safetensors",
             options=["installed_a.safetensors", "installed_b.safetensors"],
             folder="checkpoints"),
]


def test_a_model_installed_but_not_offered_is_never_called_not_installed(installed_models):
    installed_models.add("checkpoints", "not_offered.safetensors", arch="sd15")

    assert not_installed({"checkpoint": "not_offered.safetensors"}, _LISTED_FROM_A_FOLDER,
                         ("checkpoint",)) == {}


def test_a_model_installed_but_not_made_for_the_workflow_says_so_and_a_click_uses_its_default(
        installed_models, titled_models):
    installed_models.add("checkpoints", "not_offered.safetensors", arch="sd15")
    titled_models({"not_offered": "Not Offered 1.5", "installed_b": "Installed B"})

    found = not_offered_advice({"checkpoint": "not_offered.safetensors"}, _LISTED_FROM_A_FOLDER,
                               ("checkpoint",), {"checkpoint": "installed_b.safetensors"},
                               "Example T2I")

    assert found["checkpoint"].said == ("Not Offered 1.5 (full size) isn't made for Example T2I, so it isn't "
                                        "offered here. Click to use Installed B.")
    assert found["checkpoint"].fixed("not_offered.safetensors") == "installed_b.safetensors"


_A_MODEL_AND_ITS_LORA = [
    ParamDef("unet", "Model", ParamType.DROPDOWN, "raw_model.safetensors",
             options=["raw_model.safetensors", "turbo_model.safetensors"]),
    ParamDef("lora", "LoRA", ParamType.DROPDOWN, "None", beside_model="unet",
             options=["None", "speed_up.safetensors", "a_look.safetensors"]),
]


def test_a_lora_offered_by_the_workflow_but_not_beside_the_model_names_the_model(
        recorded_base_models, titled_models):
    recorded_base_models({"turbo_model": "Krea 2 Turbo", "speed_up": "Krea 2 Raw"})
    titled_models({"turbo_model": "Turbo Model", "speed_up": "Speed Up"})

    found = not_offered_advice({"unet": "turbo_model.safetensors", "lora": "speed_up.safetensors"},
                               _A_MODEL_AND_ITS_LORA, ("unet", "lora"), {"lora": "None"},
                               "Example T2I")

    assert found["lora"].said == ("Speed Up isn't made for Turbo Model, so it isn't offered "
                                  "here. Click to use None.")


_STRENGTHS_ON_AN_IMAGE = [lora_strength(key, 1.0)
                           for key in ("lora_strength", "lora_strength_2", "lora_strength_3")]


def test_a_strength_takes_a_lower_good_range_while_another_lora_is_picked():
    image = {"lora": "first_look.safetensors", "lora_strength": 1.0,
               "lora_2": "second_look.safetensors", "lora_strength_2": 0.7,
               "lora_3": "None", "lora_strength_3": 1.0}

    advice = setting_advice(image, _STRENGTHS_ON_AN_IMAGE)

    assert {key: (found.text, found.fix) for key, found in advice.items()} == {
        "lora_strength": ("Good range while another LoRA is picked: 0.6\u20130.8.", 0.8)}


def test_the_tooltip_of_every_picked_strength_gives_the_range_while_loras_share_an_image():
    image = {"lora": "first_look.safetensors", "lora_strength": 1.0,
               "lora_2": "None", "lora_strength_2": 1.0,
               "lora_3": "second_look.safetensors", "lora_strength_3": 0.7}

    assert recommendations(image) == {
        "lora_strength": "Good range while another LoRA is picked: 0.6\u20130.8.",
        "lora_strength_3": "Good range while another LoRA is picked: 0.6\u20130.8."}
    assert recommendations(image | {"lora_3": "None"}) == {}


def test_loras_share_a_video_pass_by_pass():
    video = {"lora_high": "a_look_high.safetensors", "lora_strength_high": 1.0,
             "lora_high_2": "another_look_high.safetensors", "lora_strength_high_2": 1.0,
             "lora_low": "a_look_low.safetensors", "lora_strength_low": 1.0}

    assert recommendations(video) == {
        "lora_strength_high": "Good range while another LoRA is picked for this pass: 0.6\u20130.8.",
        "lora_strength_high_2": "Good range while another LoRA is picked for this pass: 0.6\u20130.8."}


def test_a_loras_page_holds_its_strength_in_any_row_even_while_loras_share_its_pass():
    video = {"lora_high": "a_look_high.safetensors", "lora_strength_high": 1.0,
             "lora_low": "a_look_low.safetensors", "lora_strength_low": 1.0,
             "lora_low_2": "example_speed_low.safetensors", "lora_strength_low_2": 0.8}

    advice = setting_advice(video)

    assert (advice["lora_strength_low_2"].text, advice["lora_strength_low_2"].fix) == (
        "Example Speed's page recommends a strength of 1.", 1)
    assert advice["lora_strength_low"].text == (
        "Good range while another LoRA is picked for this pass: 0.6\u20130.8.")


_STYLE = "example_style.safetensors"
_STYLE_SAID = ("Example Style 1.0's trigger word, exmplstyle, isn't in the Positive prompt. "
               "Click to add it.")


@pytest.fixture
def worded_style(worded_loras, titled_models):
    worded_loras({"example_style": ["exmplstyle"]})
    titled_models({"example_style": "Example Style 1.0"})


def test_a_picked_lora_whose_trigger_word_the_prompt_lacks_says_so_by_its_title(worded_style):
    found = trigger_word_advice({"positive_prompt": "a portrait", "lora": _STYLE}, ("lora",))

    assert (found["lora"].said, found["lora"].value_shown) == (_STYLE_SAID, "Example Style 1.0")


def test_the_click_on_a_missing_trigger_word_puts_it_at_the_start_of_the_positive_prompt(
        worded_style):
    found = trigger_word_advice({"positive_prompt": "a portrait", "lora": _STYLE}, ("lora",))

    assert found["lora"].writes == "positive_prompt"
    assert found["lora"].fixed("a portrait, soft light") == "exmplstyle, a portrait, soft light"


def test_a_lora_whose_trigger_word_the_prompt_holds_gets_no_warning(worded_style):
    params = {"positive_prompt": "(Exmplstyle:1.1), a portrait", "lora": _STYLE}

    assert trigger_word_advice(params, ("lora",)) == {}


def test_a_lora_row_on_none_or_a_lora_with_no_word_written_down_gets_no_warning(worded_style):
    params = {"positive_prompt": "a portrait", "lora": "None",
              "lora_low": "example_plain.safetensors"}

    assert trigger_word_advice(params, ("lora", "lora_low")) == {}


def test_only_the_lora_rows_asked_about_are_checked(worded_style):
    params = {"positive_prompt": "a portrait", "lora": _STYLE, "lora_low": _STYLE}

    assert set(trigger_word_advice(params, ("lora_low",))) == {"lora_low"}


@pytest.fixture
def worded_actions(worded_loras, titled_models):
    worded_loras({"example_actions": ["alpha", "beta", "gamma", "delta"]})
    titled_models({"example_actions": "Example Actions 1.0"})


def test_a_lora_with_several_trigger_words_names_them_all_and_its_click_adds_the_first(
        worded_actions):
    found = trigger_word_advice({"positive_prompt": "a portrait",
                                 "lora": "example_actions.safetensors"}, ("lora",))["lora"]

    assert found.said == ("Example Actions 1.0's trigger words, alpha, beta, gamma and delta, "
                          "aren't in the Positive prompt. Click to add alpha.")
    assert found.fixed("a portrait") == "alpha, a portrait"


def test_a_lora_with_several_trigger_words_warns_only_while_none_of_them_is_in_the_prompt(
        worded_actions):
    params = {"positive_prompt": "a portrait, gamma", "lora": "example_actions.safetensors"}

    assert trigger_word_advice(params, ("lora",)) == {}


def test_an_entry_longer_than_five_words_is_never_warned_about(worded_loras, titled_models):
    worded_loras({"example_scene": ["one two three four five six"],
                  "example_mixed": ["alpha", "one two three four five six"]})
    titled_models({"example_mixed": "Example Mixed 1.0"})
    params = {"positive_prompt": "a portrait", "lora": "example_scene.safetensors",
              "lora_low": "example_mixed.safetensors"}

    found = trigger_word_advice(params, ("lora", "lora_low"))

    assert list(found) == ["lora_low"]
    assert found["lora_low"].said == ("Example Mixed 1.0's trigger word, alpha, isn't in the "
                                      "Positive prompt. Click to add it.")


def test_a_trigger_word_of_five_words_is_still_one_to_warn_about(worded_loras):
    worded_loras({"example_scene": ["one two three four five"]})
    params = {"positive_prompt": "a portrait", "lora": "example_scene.safetensors"}

    assert set(trigger_word_advice(params, ("lora",))) == {"lora"}


def test_a_setting_advices_click_uses_its_fix_whatever_the_setting_holds():
    found = setting_advice(_image(steps=50))["steps"]

    assert (found.writes, found.fixed(50), found.said) == (
        "", 40, "Example Model's page recommends 20\N{EN DASH}40 steps. Click to use 40.")


_LORA_ON_ANOTHER_MODEL = (
    "A LoRA works best on the model it was trained on. On another model it can do little or make "
    "the fix look wrong.\nTo fix this, either turn off the Hands fix or change Model to "
    "Trained On v1.")


@pytest.mark.parametrize(("runs_on", "matching", "differs"), [
    ({"picked.safetensors"}, False, "but Model is set to picked"),
    ({"picked.safetensors"}, True, "but the source image was made with picked"),
    ({"picked.safetensors", "trained_on.safetensors"}, True,
     "but some of the source images were made with picked"),
])
def test_a_fixs_lora_on_another_model_says_which_why_it_matters_and_the_two_ways_out(
        titled_models, runs_on, matching, differs):
    titled_models({"trained_on": "Trained On v1"})

    assert fix_lora_model_warning(runs_on, {"hands": "trained_on.safetensors"},
                                  ["picked.safetensors", "trained_on.safetensors"],
                                  matching_the_source=matching) == (
        f"The Hands fix's LoRA was trained on Trained On v1, {differs}.\n" + _LORA_ON_ANOTHER_MODEL)


def test_a_fixs_lora_held_against_models_nobody_can_know_says_there_is_no_guarantee(
        titled_models):
    titled_models({"trained_on": "Trained On v1"})

    assert fix_lora_model_warning(None, {"hands": "trained_on.safetensors"},
                                  ["trained_on.safetensors"], matching_the_source=True) == (
        "The Hands fix's LoRA was trained on Trained On v1, and there's no guarantee the source "
        "images here were made with it.\n" + _LORA_ON_ANOTHER_MODEL)


def test_no_model_advice_while_a_fixs_lora_has_its_model_or_that_model_is_not_installed():
    assert not fix_lora_model_warning({"trained_on.safetensors"},
                                      {"hands": "trained_on.safetensors"},
                                      ["trained_on.safetensors"], matching_the_source=False)
    assert not fix_lora_model_warning({"picked.safetensors"}, {"hands": "gone.safetensors"},
                                      ["picked.safetensors"], matching_the_source=False)
    assert not fix_lora_model_warning(None, {"hands": "gone.safetensors"}, ["picked.safetensors"],
                                      matching_the_source=True)


_LOOK_PICKER = [ParamDef("lora", "LoRA", ParamType.DROPDOWN, "None",
                         options=["None", "look_two.safetensors", "other.safetensors"])]


def _look_in_two_versions(installed_models, titled_models, worded_loras, *, old_word, new_word):
    titled_models({"look_one": "Example Look 1.0", "look_two": "Example Look 1.1"})
    worded_loras({"look_one": [old_word], "look_two": [new_word]})
    installed_models.add("loras", "look_two.safetensors", arch="krea2", lora=True)


def _gone_look(**kwargs):
    return not_installed_advice({"lora": "look_one.safetensors"}, _LOOK_PICKER, {"lora": "None"},
                                **kwargs)["lora"]


def test_a_trashed_version_is_answered_with_the_newest_and_says_its_trigger_word(
        installed_models, titled_models, worded_loras):
    _look_in_two_versions(installed_models, titled_models, worded_loras,
                          old_word="zzold", new_word="zznew")

    found = _gone_look()

    assert found.fix == "look_two.safetensors"
    assert found.said == ("Not installed anymore, so nothing can be made with it. "
                          "Click to use Example Look 1.1 and its trigger word, zznew.")


def test_switching_to_the_newest_version_swaps_every_mention_of_the_old_trigger_word(
        installed_models, titled_models, worded_loras):
    _look_in_two_versions(installed_models, titled_models, worded_loras,
                          old_word="zzold", new_word="zznew")

    assert _gone_look().prompt_after("ZZold, a scene, zzold again") == "zznew, a scene, zznew again"


def test_switching_adds_the_new_trigger_word_to_a_prompt_that_never_held_the_old_one(
        installed_models, titled_models, worded_loras):
    _look_in_two_versions(installed_models, titled_models, worded_loras,
                          old_word="zzold", new_word="zznew")

    assert _gone_look().prompt_after("a scene").startswith("zznew")


def test_versions_sharing_a_trigger_word_leave_the_prompt_as_it_was(
        installed_models, titled_models, worded_loras):
    _look_in_two_versions(installed_models, titled_models, worded_loras,
                          old_word="zzsame", new_word="zzsame")

    found = _gone_look()

    assert found.prompt_after("zzsame, a scene") == "zzsame, a scene"
    assert found.said.endswith("Click to use Example Look 1.1.")


def test_a_newest_version_with_no_recorded_word_leaves_the_prompt_as_it_was(
        installed_models, titled_models, worded_loras):
    _look_in_two_versions(installed_models, titled_models, worded_loras,
                          old_word="zzold", new_word="")

    assert _gone_look().prompt_after("zzold, a scene") == "zzold, a scene"


def test_a_lost_lora_with_no_other_version_is_answered_as_before(
        installed_models, titled_models, worded_loras):
    titled_models({"look_one": "Example Look 1.0"})

    assert _gone_look().fix == "None"


def test_a_loras_page_advice_is_read_from_the_librarys_records_by_its_name_without_extension(
        recommended_loras, titled_models):
    titled_models({"example_look": "Example Look 1.0"})
    recommended_loras({"example_look": {"strength": [0.8, 0.9], "steps": [6, 12]}})

    advice = real_lora_recommendations()

    assert advice == {"example_look": {"strength": [0.8, 0.9], "steps": [6, 12]}}


def test_a_lora_page_with_no_name_of_its_own_is_quoted_under_the_loras_title(
        monkeypatch, recommended_loras, titled_models):
    titled_models({"example_look": "Example Look 1.0"})
    recommended_loras({"example_look": {"strength": [0.8, 0.9]}})
    monkeypatch.setattr(advice_module, "lora_recommendations", real_lora_recommendations)

    said = _said({"lora": "example_look.safetensors", "lora_strength": 1.5})

    assert said["lora_strength"] == "Example Look 1.0's page recommends a strength of 0.8" + chr(0x2013) + "0.9."


def test_a_lora_on_a_form_of_one_pass_holds_its_steps_and_prompt_strength_to_its_page(
        monkeypatch, recommended_loras, titled_models):
    titled_models({"example_look": "Example Look 1.0"})
    recommended_loras({"example_look": {"steps": [6, 12], "cfg": [1, 2]}})
    monkeypatch.setattr(advice_module, "lora_recommendations", real_lora_recommendations)

    said = _said({"lora": "example_look.safetensors", "lora_strength": 1.0, "steps": 20,
                  "cfg": 4.0})

    assert said["steps"] == "With the Example Look 1.0 LoRA, its page recommends 6" + chr(0x2013) + "12 steps."
    assert said["cfg"] == "With the Example Look 1.0 LoRA, its page recommends 1" + chr(0x2013) + "2."
