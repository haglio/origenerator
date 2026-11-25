from __future__ import annotations

import pytest

from origenerator.gui.param_fields import WorkflowTraits
from origenerator.gui.param_form import ParamForm
from origenerator.media import MediaType
from origenerator.sites import NAMED_AS_TODAY
from origenerator.workflows.outside import OutsideWorkflow
from tests.site_support import write_a_site

AS_TODAY = {"model": "Alpha", "style": "Neon", "creativity": "Loose", "quality": "Top",
            "aspect_ratio": "7:9", "resolution": "700x900", NAMED_AS_TODAY: True}
FROM_BEFORE = {"model": "Alpha", "style": "Sepia", "creativity": "7", "quality": "Top",
               "aspect_ratio": "2:3", "resolution": "1280x1920"}


@pytest.fixture
def form(qtbot, monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)
    workflow = OutsideWorkflow("a-site", MediaType.IMAGE)
    made = ParamForm(workflow.param_definitions(),
                     WorkflowTraits(lora_keys=workflow.lora_keys, generates_here=False,
                                    site_options=workflow.site_options))
    qtbot.addWidget(made)
    return made


def _row(form, key):
    return form._widgets[key]


def _offered(form, key) -> list[str]:
    row = _row(form, key)
    return [row.itemText(index) for index in range(row.count())]


def _pick(form, key, shown: str) -> None:
    row = _row(form, key)
    index = row.findText(shown)
    assert index >= 0, f"{key} offers {_offered(form, key)}, not {shown}"
    row.setCurrentIndex(index)
    row.activated.emit(index)


def _shown(form, *keys) -> list[str]:
    return [_row(form, key).currentText() for key in keys]


def test_a_site_images_rows_are_named_as_the_other_workflows_name_them(form):
    labels = {pd.key: pd.label for pd in form.definitions()}

    assert (labels["resolution"], labels["aspect_ratio"], labels["style"]) == (
        "Width", "Height", "Style")
    assert _offered(form, "model")[:3] == ["Alpha", "Beta", "Gamma"]


def test_width_and_height_list_the_sizes_the_model_and_quality_allow(form):
    form.set_values(AS_TODAY)

    assert _offered(form, "resolution") == ["700", "800", "900"]
    assert _offered(form, "aspect_ratio") == ["900", "800", "700"]
    assert _shown(form, "resolution", "aspect_ratio") == ["700", "900"]
    assert form.output_size() == (700, 900)


def test_picking_a_width_picks_the_height_that_goes_with_it(form):
    form.set_values(AS_TODAY)

    _pick(form, "resolution", "900")

    assert _shown(form, "resolution", "aspect_ratio") == ["900", "700"]
    values = form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("900x700", "9:7")


def test_picking_a_height_picks_the_width_that_goes_with_it(form):
    form.set_values(AS_TODAY)

    _pick(form, "aspect_ratio", "800")

    assert form.get_values()["resolution"] == "800x800"


def test_picking_a_quality_keeps_the_shape_at_that_qualitys_size(form):
    form.set_values(AS_TODAY)

    _pick(form, "quality", "Low")

    assert _offered(form, "resolution") == ["70", "80", "90"]
    values = form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("70x90", "7:9")


def test_picking_a_model_of_other_shapes_keeps_the_size_standing_or_lying_as_it_was(form):
    form.set_values({**AS_TODAY, "aspect_ratio": "9:7", "resolution": "900x700"})

    _pick(form, "model", "Gamma")

    values = form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("480x270", "16:9")


def test_the_swap_button_picks_the_shape_lying_the_other_way(form):
    form.set_values(AS_TODAY)

    form.swap_dimensions()

    assert form.get_values()["aspect_ratio"] == "9:7"
    assert _shown(form, "resolution", "aspect_ratio") == ["900", "700"]


def test_swapping_a_square_leaves_it_square(form):
    form.set_values({**AS_TODAY, "aspect_ratio": "1:1", "resolution": "800x800"})

    form.swap_dimensions()

    assert form.get_values()["resolution"] == "800x800"


def test_style_lists_the_styles_of_the_model_picked(form):
    form.set_values(AS_TODAY)
    assert _offered(form, "style") == ["Default", "Neon"]

    _pick(form, "model", "Gamma")

    assert _offered(form, "style") == ["Default", "Sepia"]
    assert form.get_values()["style"] == "Default"


def test_style_is_left_off_under_a_model_that_has_none(form):
    form.set_values(AS_TODAY)
    assert not _row(form, "style").isHidden()

    _pick(form, "model", "Beta")

    assert _row(form, "style").isHidden()


def test_style_comes_back_with_a_model_that_has_styles(form):
    form.set_values(AS_TODAY)
    _pick(form, "model", "Beta")

    _pick(form, "model", "Alpha")

    assert not _row(form, "style").isHidden()


def test_an_older_image_keeps_what_its_record_says(form):
    form.set_values(FROM_BEFORE)

    values = form.get_values()
    assert {key: values[key] for key in FROM_BEFORE} == FROM_BEFORE
    assert NAMED_AS_TODAY not in values
    assert _shown(form, "resolution", "aspect_ratio", "creativity", "style") == [
        "1280", "1920", "7", "Sepia"]


def test_an_older_images_model_starts_on_the_model_that_made_it(form):
    form.set_values(FROM_BEFORE)

    assert _shown(form, "model") == ["Gamma"]
    assert _offered(form, "style") == ["Default", "Sepia"]


def test_picking_a_model_on_an_older_image_names_models_as_the_site_does_today(form):
    form.set_values(FROM_BEFORE)

    _pick(form, "model", "Alpha")

    values = form.get_values()
    assert (values["model"], values[NAMED_AS_TODAY]) == ("Alpha", True)
    assert values["style"] == "Default"
    assert (values["resolution"], values["aspect_ratio"]) == ("700x900", "7:9")


def test_an_image_made_since_says_its_models_are_named_as_today(form):
    form.set_values(AS_TODAY)

    values = form.get_values()
    assert (values["model"], values[NAMED_AS_TODAY]) == ("Alpha", True)
    assert _shown(form, "model") == ["Alpha"]


def test_every_pick_tells_the_tab_once_that_the_settings_changed(form):
    form.set_values(AS_TODAY)
    told = []
    form.changed.connect(lambda: told.append(form.get_values()["resolution"]))

    _pick(form, "quality", "Low")

    assert told[-1] == "70x90"
