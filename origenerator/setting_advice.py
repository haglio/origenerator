from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from origenerator import config
from origenerator.base_models import filed_apart, loras_offered_beside
from origenerator.content import load_content
from origenerator.lora_versions import newest_offered_version
from origenerator.model_titles import kept_by_stem, model_stem, model_title
from origenerator.one_look import once_a_look
from origenerator.trigger_words import (
    lacks_trigger_word,
    trigger_words,
    with_trigger_word,
    with_trigger_words_swapped,
)
from origenerator.workflows.base import SAMPLER_OPTIONS, SCHEDULER_OPTIONS, ParamDef, ParamType
from origenerator.workflows.derived_size import (
    measure_image_size,
    override_size,
    scale_to_total_pixels,
)
from origenerator.workflows.duration import seconds_for_frames
from origenerator.workflows.lora_rows import LORA_KEYS, strength_key_of
from origenerator.workflows.model_files import NO_LORA, is_installed, is_no_lora
from origenerator.workflows.pose_transfer import STRUCTURE_IMAGE, is_on
from origenerator.workflows.wan_experts import FIRST_PASS_LORA_KEYS, SECOND_PASS_LORA_KEYS

GOOD_STEP_SPACING = {
    "dpmpp_2m": ("karras", "exponential"),
    "dpmpp_2m_sde": ("karras", "exponential"),
    "dpmpp_2m_sde_gpu": ("karras", "exponential"),
    "dpmpp_3m_sde": ("exponential", "karras"),
    "dpmpp_3m_sde_gpu": ("exponential", "karras"),
    "dpmpp_sde": ("karras",),
    "dpmpp_sde_gpu": ("karras",),
    "dpmpp_2s_ancestral": ("karras",),
    "dpm_2": ("karras",),
    "dpm_2_ancestral": ("karras",),
    "lms": ("karras",),
    "ddim": ("ddim_uniform", "normal"),
    "lcm": ("sgm_uniform", "simple"),
}
_PASSES = ("high", "low")
_STRENGTHS = ("cfg", "cfg_high", "cfg_low")
_SHARED_GOOD_RANGE = (0.6, 0.8)
_LORA_GROUPS = {
    LORA_KEYS: "Good range while another LoRA is picked",
    FIRST_PASS_LORA_KEYS: "Good range while another LoRA is picked for this pass",
    SECOND_PASS_LORA_KEYS: "Good range while another LoRA is picked for this pass",
}
STRENGTH_BELOW_ONE = ("Below 1 the Negative prompt works backwards: what you get is pulled toward "
                      "what it names, and at 0 the Positive prompt is ignored altogether.")
_LONGEST_TRIGGER_WORD_IN_WORDS = 5
NOT_INSTALLED = "Not installed anymore, so nothing can be made with it."


def _shown(value) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) else str(value)


class _PromptRewrite(NamedTuple):
    fixed: Callable[[str], str]

    writes = "positive_prompt"
    follow_up = None


class Advice(NamedTuple):
    text: str
    value: object
    fix: object
    shown: Callable[[object], str] = _shown
    old_words: tuple[str, ...] = ()
    new_words: tuple[str, ...] = ()
    in_scenes: bool = False

    writes = ""

    @property
    def value_shown(self) -> str:
        return self.shown(self.value)

    @property
    def fix_shown(self) -> str:
        return self.shown(self.fix)

    @property
    def said(self) -> str:
        word = self.new_words[0] if self.new_words and self.new_words != self.old_words else ""
        its_word = f" and its trigger word, {word}" if word else ""
        return f"{self.text} Click to use {self.fix_shown}{its_word}."

    def fixed(self, _held) -> object:
        return self.fix

    @property
    def follow_up(self) -> _PromptRewrite | None:
        return _PromptRewrite(self.prompt_after) if self.new_words else None

    def prompt_after(self, prompt: str) -> str:
        if not self.new_words:
            return prompt
        return with_trigger_words_swapped(prompt, self.old_words, self.new_words,
                                          in_scenes=self.in_scenes)


class MissingTriggerWords(NamedTuple):
    lora: str
    words: tuple[str, ...]
    in_scenes: bool = False

    writes = "positive_prompt"
    follow_up = None

    @property
    def value_shown(self) -> str:
        return model_title(self.lora)

    @property
    def said(self) -> str:
        if len(self.words) == 1:
            return (f"{self.value_shown}'s trigger word, {self.words[0]}, isn't in the "
                    "Positive prompt. Click to add it.")
        return (f"{self.value_shown}'s trigger words, {spoken_list(self.words, 'and')}, aren't in "
                f"the Positive prompt. Click to add {self.words[0]}.")

    def fixed(self, prompt: str) -> str:
        return with_trigger_word(prompt, self.words, in_scenes=self.in_scenes)


_SHAPES_FAR_APART = 1.25


class _SetTo(NamedTuple):
    writes: str
    fix: int

    follow_up = None

    def fixed(self, _held) -> int:
        return self.fix


class StructureShape(NamedTuple):
    structure: tuple[int, int]
    size: tuple[int, int]
    fit: tuple[int, int]

    writes = "width"

    @property
    def value_shown(self) -> str:
        return _size_shown(self.structure)

    @property
    def said(self) -> str:
        matched = ("the Structure image's own size" if self.fit == self.structure
                   else "the same shape as the Structure image")
        return (f"{self._the_two_sizes()}, so the pose will only fill part of it. Click to make "
                f"the image {_size_shown(self.fit)}, {matched}.")

    def _the_two_sizes(self) -> str:
        structure, size = _size_shown(self.structure), _size_shown(self.size)
        switched = self.structure == self.size[::-1]
        if switched or not _shapes_far_apart(self.structure, self.size[::-1]):
            return (f"The Structure image is {structure} and the image you are making is {size}, "
                    f"the same {'size' if switched else 'shape'} with its width and height switched")
        wider = self.structure[0] / self.structure[1] > self.size[0] / self.size[1]
        return (f"The Structure image is {structure}, {'wider' if wider else 'taller'} than the "
                f"image you are making, which is {size}")

    def fixed(self, _held) -> int:
        return self.fit[0]

    @property
    def follow_up(self) -> _SetTo:
        return _SetTo("height", self.fit[1])


def _size_shown(size: tuple[int, int]) -> str:
    return f"{size[0]} × {size[1]}"


def _shapes_far_apart(one: tuple[int, int], other: tuple[int, int]) -> bool:
    ratio = (one[0] / one[1]) / (other[0] / other[1])
    return max(ratio, 1 / ratio) > _SHAPES_FAR_APART


def structure_shape_advice(params: dict, definitions) -> dict[str, StructureShape]:
    if not is_on(params):
        return {}
    structure = measure_image_size(params[STRUCTURE_IMAGE])
    size = override_size(params)
    if structure is None or size is None or not _shapes_far_apart(structure, size):
        return {}
    width_row = next(pd for pd in definitions if pd.key == "width")
    fit = scale_to_total_pixels(*structure, megapixels=size[0] * size[1] / (1024 * 1024),
                                steps=int(width_row.step or 16))
    return {STRUCTURE_IMAGE: StructureShape(structure, size, fit)}


def _lora_trained_elsewhere(fix: str, trained: str) -> str:
    return ("A LoRA works best on the model it was trained on. On another model it can do little "
            "or make the fix look wrong.\n"
            f"To fix this, either turn off the {fix.capitalize()} fix or change Model to "
            f"{model_title(trained)}.")


def fix_lora_model_warning(runs_on: frozenset[str] | None, trained_on: dict[str, str],
                           offered, *, matching_the_source: bool) -> str:
    for fix, trained in trained_on.items():
        if trained not in offered:
            continue
        lora = f"The {fix.capitalize()} fix's LoRA was trained on {model_title(trained)}"
        if runs_on is None:
            return (f"{lora}, and there's no guarantee the source images here were made with it.\n"
                    + _lora_trained_elsewhere(fix, trained))
        others = sorted(runs_on - {trained})
        if others:
            used = model_title(others[0])
            differs = (f"but Model is set to {used}" if not matching_the_source
                       else f"but the source image was made with {used}" if len(runs_on) == 1
                       else f"but some of the source images were made with {used}")
            return f"{lora}, {differs}.\n" + _lora_trained_elsewhere(fix, trained)
    return ""


def trigger_word_advice(params: dict, lora_keys, *,
                        in_scenes: bool = False) -> dict[str, MissingTriggerWords]:
    words = {key: _warned_trigger_words(params[key]) for key in lora_keys
             if not is_no_lora(params.get(key))}
    return {key: MissingTriggerWords(params[key], found, in_scenes) for key, found in words.items()
            if found and lacks_trigger_word(params["positive_prompt"], found,
                                            in_scenes=in_scenes)}


def _warned_trigger_words(lora: str) -> tuple[str, ...]:
    return tuple(word for word in trigger_words(lora)
                 if len(word.split()) <= _LONGEST_TRIGGER_WORD_IN_WORDS)


def model_recommendations() -> dict:
    return load_content().get("model_recommendations") or {}


def lora_recommendations() -> dict:
    return kept_by_stem(config.LORA_RECOMMENDATIONS_PATH)


def _lora_page(loras: dict, lora) -> dict | None:
    page = loras.get(model_stem(lora or ""))
    return None if page is None else {"name": model_title(lora), **page}


def fresh_settings(defaults: dict, checkpoint: str | None) -> dict:
    start = model_recommendations().get(checkpoint or "", {}).get("start") or {}
    return {**defaults, **{key: value for key, value in start.items() if key in defaults}}


def recommended_choices(params: dict) -> dict[str, tuple[str, ...]]:
    samplers = _model_page(params).get("samplers") or {}
    sampler = params.get("sampler_name")
    spacings = samplers.get(sampler) or GOOD_STEP_SPACING.get(sampler) or ()
    return {"sampler_name": tuple(samplers), "scheduler": tuple(spacings)}


def _model_page(params: dict) -> dict:
    return model_recommendations().get(params.get("checkpoint") or "") or {}


class _Range(NamedTuple):
    said: str
    span: tuple
    shown: Callable[[object], str] = _shown

    def advice(self, value) -> Advice | None:
        if not _outside(value, self.span):
            return None
        return Advice(self.said, value, _nearest(value, self.span), self.shown)


class _Choices(NamedTuple):
    said: str
    good: tuple[str, ...]
    order: list[str]

    def advice(self, value) -> Advice | None:
        if value in self.good:
            return None
        return Advice(self.said, value, _nearest_choice(value, self.good, self.order))


def setting_advice(params: dict, definitions=()) -> dict[str, Advice]:
    rules = {**_good_ranges(params, definitions), **_shared_strength_ranges(params),
             **_recommended(params)}
    found = {key: rule.advice(params.get(key)) for key, rule in rules.items()}
    for key in _STRENGTHS:
        if params.get(key) is not None and float(params[key]) < 1.0:
            found[key] = _backwards(params[key], found.get(key))
    return {key: advice for key, advice in found.items() if advice is not None}


def _backwards(strength, usual: Advice | None) -> Advice:
    if usual is None:
        return Advice(STRENGTH_BELOW_ONE, strength, 1.0)
    return usual._replace(text=f"{STRENGTH_BELOW_ONE} {usual.text}")


def recommendations(params: dict) -> dict[str, str]:
    rules = {**_shared_strength_ranges(params), **_recommended(params)}
    return {key: rule.said for key, rule in rules.items()}


def not_installed(params: dict, definitions, keys) -> dict[str, str]:
    return {pd.key: params[pd.key] for pd in _files_left_unoffered(params, definitions, keys)
            if _is_missing(pd.folder, params[pd.key])}


def _is_missing(folder: str, chosen) -> bool:
    return not is_no_lora(chosen) and not is_installed(folder, chosen)


@once_a_look
def _offered_in_this_look(workflow) -> list[ParamDef]:
    return workflow.param_definitions()


def files_not_installed(params: dict, workflow) -> list[str]:
    folders = workflow.folder_of_each_file
    if not any(_is_missing(folder, params.get(key)) for key, folder in folders.items()):
        return []
    return list(not_installed(params, _offered_in_this_look(workflow), folders).values())


def made_with_files_not_installed(names: list[str]) -> str:
    shown = named_models(names)
    if len(names) == 1:
        return (f"This was made with {shown}, which isn't installed anymore, so no new ones "
                "can be made with it until an installed one is picked in its place.")
    return (f"This was made with {shown}, which aren't installed anymore, so no new ones "
            "can be made with them until installed ones are picked in their place.")


def not_installed_advice(missing: dict[str, str], definitions, defaults: dict, *,
                         in_scenes: bool = False) -> dict[str, Advice]:
    offered = {pd.key: pd.options for pd in definitions}
    found = {}
    for key, chosen in missing.items():
        usual = _in_place_of(NOT_INSTALLED, chosen, offered[key], defaults.get(key))
        newer = newest_offered_version(chosen, offered[key])
        found[key] = usual if newer is None else usual._replace(
            fix=newer, old_words=trigger_words(chosen), new_words=_warned_trigger_words(newer),
            in_scenes=in_scenes)
    return found


def lost_lora_advice(chosen, offered) -> Advice | None:
    if (is_no_lora(chosen) or is_installed("loras", chosen)
            or newest_offered_version(chosen, offered) is None):
        return None
    dropdown = ParamDef("lora", "LoRA", ParamType.DROPDOWN, NO_LORA, options=offered)
    return not_installed_advice({"lora": chosen}, [dropdown], {"lora": NO_LORA})["lora"]


def not_offered_advice(params: dict, definitions, keys, defaults: dict,
                       workflow: str) -> dict[str, Advice]:
    not_for_the_workflow = {
        pd.key: _in_place_of(_not_made_for(params[pd.key], workflow), params[pd.key],
                             pd.options, defaults.get(pd.key))
        for pd in _files_left_unoffered(params, definitions, keys)
        if is_installed(pd.folder, params[pd.key])}
    return {**_not_offered_beside_their_models(params, definitions, keys, defaults),
            **not_for_the_workflow}


def _not_offered_beside_their_models(params: dict, definitions, keys,
                                     defaults: dict) -> dict[str, Advice]:
    found = {}
    for pd in definitions:
        chosen, model = params.get(pd.key), params.get(pd.beside_model)
        if pd.key in keys and pd.beside_model and filed_apart(chosen, model):
            found[pd.key] = _in_place_of(_not_made_for(chosen, model_title(model)), chosen,
                                         loras_offered_beside(model, pd.options),
                                         defaults.get(pd.key))
    return found


def _files_left_unoffered(params: dict, definitions, keys) -> list[ParamDef]:
    return [pd for pd in definitions
            if pd.key in keys and pd.folder and pd.options and params.get(pd.key)
            and not is_no_lora(params[pd.key]) and params[pd.key] not in pd.options]


def _not_made_for(chosen, made_for: str) -> str:
    return f"{model_title(chosen)} isn't made for {made_for}, so it isn't offered here."


def _in_place_of(text: str, chosen: str, options: list, default) -> Advice:
    fix = default if default in options else options[0]
    return Advice(text, chosen, fix, model_title)


def _good_ranges(params: dict, definitions) -> dict[str, _Range]:
    return {pd.key: _Range(good_range_text(pd), pd.good, _shown_for(pd))
            for pd in definitions if pd.good and pd.key in params}


def _shared_strength_ranges(params: dict) -> dict[str, _Range]:
    rules: dict[str, _Range] = {}
    for keys, said in _LORA_GROUPS.items():
        picked = [key for key in keys if not is_no_lora(params.get(key))]
        if len(picked) > 1:
            shared = _Range(f"{said}: {_span(_SHARED_GOOD_RANGE)}.", _SHARED_GOOD_RANGE)
            rules.update(dict.fromkeys(map(strength_key_of, picked), shared))
    return rules


def _shown_for(pd: ParamDef) -> Callable[[object], str]:
    if not pd.shown_in_seconds_at:
        return _shown
    return lambda frames: f"{_shown(seconds_for_frames(frames, pd.shown_in_seconds_at, pd))} {pd.unit}"


def _recommended(params: dict) -> dict:
    rules = _model_recommends(params)
    for key, rule in _loras_recommend(params).items():
        rules.setdefault(key, rule)
    return rules


def _model_recommends(params: dict) -> dict:
    sampler = params.get("sampler_name")
    page = _model_page(params)
    name, choices = page.get("name"), recommended_choices(params)
    rules: dict = {}
    if choices["sampler_name"]:
        rules["sampler_name"] = _Choices(
            f"{name}'s page recommends {spoken_list(choices['sampler_name'], 'or')}.",
            choices["sampler_name"], SAMPLER_OPTIONS)
    if choices["scheduler"]:
        paired_by_page = bool((page.get("samplers") or {}).get(sampler))
        pairs = f"{name}'s page pairs {sampler}" if paired_by_page else f"{sampler} works best"
        rules["scheduler"] = _Choices(f"{pairs} with {spoken_list(choices['scheduler'], 'or')}.",
                                     choices["scheduler"], SCHEDULER_OPTIONS)
    for key, unit in (("steps", " steps"), ("cfg", "")):
        if page.get(key):
            rules[key] = _Range(f"{name}'s page recommends {_span(page[key])}{unit}.", page[key])
    return rules


def _loras_recommend(params: dict) -> dict:
    loras = lora_recommendations()
    rules: dict = {}
    for keys in _LORA_GROUPS:
        for key in keys:
            page = _lora_page(loras, params.get(key))
            if page is not None and page.get("strength"):
                rules[strength_key_of(key)] = _Range(
                    f"{page['name']}'s page recommends a strength of {_span(page['strength'])}.",
                    page["strength"])
    by_pass = _pages_by_pass(loras, params)
    for cfg_key, page in by_pass:
        if page is not None and page.get("cfg"):
            rules.setdefault(cfg_key, _Range(_with(page, "cfg"), page["cfg"]))
    pages = [page for _, page in by_pass]
    if pages and all(page is not None for page in pages):
        page = pages[0]
        if page.get("steps"):
            rules["steps"] = _Range(_with(page, "steps", " steps"), page["steps"])
        if page.get("shift"):
            rules["shift_high"] = _Range(_with(page, "shift"), page["shift"])
    return rules


def _pages_by_pass(loras: dict, params: dict) -> list[tuple[str, dict | None]]:
    if any(f"lora_{side}" in params for side in _PASSES):
        return [(f"cfg_{side}" if f"cfg_{side}" in params else "cfg",
                 _lora_page(loras, params.get(f"lora_{side}")))
                for side in _PASSES if f"lora_{side}" in params]
    picked = [page for page in (_lora_page(loras, params.get(key)) for key in LORA_KEYS
                                if not is_no_lora(params.get(key))) if page is not None]
    return [("cfg", picked[0])] if picked else []


def _with(page: dict, recommended: str, unit: str = "") -> str:
    return (f"With the {page['name']} LoRA, its page recommends "
            f"{_span(page[recommended])}{unit}.")


def good_range_text(pd: ParamDef) -> str:
    if pd.good is None:
        return ""
    low, high = pd.good
    if pd.shown_in_seconds_at:
        low, high = (seconds_for_frames(int(edge), pd.shown_in_seconds_at, pd) for edge in (low, high))
    unit = f" {pd.unit}" if pd.unit else ""
    return f"Good range: {_span((low, high))}{unit}."


def _outside(value, span) -> bool:
    if value is None or not span:
        return False
    low, high = span
    return not low <= float(value) <= high


def _nearest(value, span):
    low, high = span
    return low if float(value) < low else high


def _nearest_choice(current, choices, order: list[str]) -> str:
    def place(choice) -> int:
        return order.index(choice) if choice in order else len(order)
    return min(choices, key=lambda choice: (abs(place(choice) - place(current)), place(choice)))


def _span(span) -> str:
    low, high = span
    return _shown(low) if low == high else f"{_shown(low)}\u2013{_shown(high)}"


def named_models(names: list[str]) -> str:
    return spoken_list(map(model_title, names), "and")


def spoken_list(names, conjunction: str) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {conjunction} {names[-1]}"
