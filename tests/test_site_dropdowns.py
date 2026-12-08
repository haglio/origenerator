from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QRadioButton

from origenerator.gallery.signatures import settings_signature
from origenerator.gui.param_fields import WorkflowTraits
from origenerator.gui.param_form import ParamForm
from origenerator.media import MediaType
from origenerator.sites import DURATION, NAMED_AS_TODAY
from origenerator.workflows.outside import OutsideWorkflow, VideoKind
from tests.site_support import (
    write_a_site,
    write_a_site_that_makes_videos,
    write_a_site_that_makes_videos_from_images,
)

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


def _size_shown(form, *, lying: bool) -> str:
    return next(radio.toolTip() for radio in form._shape.findChildren(QRadioButton)
                if radio.text() == ("Landscape" if lying else "Portrait"))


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


def test_the_swap_button_sits_between_the_width_and_height_rows_of_an_open_size_section(form):
    form._sections["Size"].fold_as_if_pressed(False)
    form.resize(500, 900)
    form.show()

    button = form._swap_dimensions_btn.geometry()
    content = form._sections["Size"].content()
    rows = [_row(form, key).mapTo(content, _row(form, key).rect().center()).y()
            for key in ("resolution", "aspect_ratio")]

    assert rows[0] < button.center().y() < rows[1]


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
    assert _row(form, "style").isVisibleTo(form)

    _pick(form, "model", "Beta")

    assert not _row(form, "style").isVisibleTo(form)


def test_style_comes_back_with_a_model_that_has_styles(form):
    form.set_values(AS_TODAY)
    _pick(form, "model", "Beta")

    _pick(form, "model", "Alpha")

    assert _row(form, "style").isVisibleTo(form)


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


@pytest.fixture
def video_form(qtbot, monkeypatch, tmp_path):
    write_a_site_that_makes_videos(monkeypatch, tmp_path)
    workflow = OutsideWorkflow("a-site", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO)
    made = ParamForm(workflow.param_definitions(),
                     WorkflowTraits(lora_keys=workflow.lora_keys, generates_here=False,
                                    site_options=workflow.site_options))
    qtbot.addWidget(made)
    return made


A_GRAND_VIDEO = {"model": "Grand", "quality": "Big", "aspect_ratio": "9:16",
                 "resolution": "360x640", DURATION: "10 seconds", NAMED_AS_TODAY: True}
A_VIDEO_FROM_BEFORE = {"model": "First Video", "quality": "Big", "aspect_ratio": "2:3",
                       "resolution": "720x1280"}


def test_a_videos_quality_lists_what_its_model_offers(video_form):
    video_form.set_values(A_GRAND_VIDEO)

    assert _offered(video_form, "quality") == ["Mid", "Big"]
    assert _offered(video_form, "resolution") == ["360", "640"]


def test_a_videos_duration_lists_what_its_model_offers(video_form):
    video_form.set_values(A_GRAND_VIDEO)

    assert _offered(video_form, DURATION) == ["5 seconds", "10 seconds"]
    assert _shown(video_form, DURATION) == ["10 seconds"]
    assert video_form.get_values()[DURATION] == "10 seconds"


def test_the_shortest_duration_is_kept_as_no_duration_at_all(video_form):
    video_form.set_values(A_GRAND_VIDEO)

    _pick(video_form, DURATION, "5 seconds")

    assert video_form.get_values()[DURATION] == ""


def test_a_video_with_no_duration_recorded_shows_the_shortest(video_form):
    video_form.set_values({**A_GRAND_VIDEO, DURATION: ""})

    assert _shown(video_form, DURATION) == ["5 seconds"]
    assert video_form.get_values()[DURATION] == ""


def test_picking_a_model_drops_a_quality_and_a_duration_it_does_not_offer(video_form):
    video_form.set_values(A_GRAND_VIDEO)

    _pick(video_form, "model", "Swift")

    values = video_form.get_values()
    assert (values["quality"], values[DURATION]) == ("Small", "")
    assert _offered(video_form, DURATION) == ["5 seconds"]
    assert (values["resolution"], values["aspect_ratio"]) == ("90x160", "9:16")


def test_an_older_video_starts_on_the_model_that_made_it_and_keeps_its_record(video_form):
    video_form.set_values(A_VIDEO_FROM_BEFORE)

    assert _shown(video_form, "model", "quality", "resolution", "aspect_ratio") == [
        "Swift", "Big", "720", "1280"]
    values = video_form.get_values()
    assert {key: values[key] for key in A_VIDEO_FROM_BEFORE} == A_VIDEO_FROM_BEFORE


def test_a_site_that_lists_no_creativity_shows_no_creativity_row(video_form):
    video_form.set_values(A_GRAND_VIDEO)

    video_form.show()

    assert not _row(video_form, "creativity").isVisibleTo(video_form)
    assert not video_form._sections["Calibration"].isVisibleTo(video_form)


def test_a_sites_video_stays_in_the_folder_its_settings_put_it_in_before_the_site_had_dropdowns(
        monkeypatch, tmp_path):
    write_a_site_that_makes_videos(monkeypatch, tmp_path)
    name = OutsideWorkflow("a-site", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO).name

    keyed_by = json.loads(settings_signature(name, json.dumps(A_VIDEO_FROM_BEFORE)))

    assert sorted(keyed_by) == [
        "aspect_ratio", "creativity", "input_image", "model", "positive_prompt", "quality",
        "resolution", "style", "workflow_version"]


def test_an_older_images_dropdowns_offer_no_blank_and_no_model_under_its_old_name(form):
    form.set_values(FROM_BEFORE)

    assert _offered(form, "model") == ["Alpha", "Beta", "Gamma"]
    assert _offered(form, "creativity") == ["Tight", "Loose", "7"]


def test_an_older_videos_model_dropdown_offers_only_the_sites_models(video_form):
    video_form.set_values(A_VIDEO_FROM_BEFORE)

    assert _offered(video_form, "model") == ["Swift", "Grand"]


def test_a_video_picks_portrait_or_landscape_in_the_place_of_a_width_and_a_height(video_form):
    video_form.set_values(A_GRAND_VIDEO)
    video_form._sections["Size"].fold_as_if_pressed(False)
    video_form.show()

    assert not _row(video_form, "resolution").isVisibleTo(video_form)
    assert not _row(video_form, "aspect_ratio").isVisibleTo(video_form)
    assert video_form._shape.isVisibleTo(video_form)
    assert video_form._shape.lies_down() is False
    assert video_form._swap_dimensions_btn is None


def test_each_shape_says_its_size_at_the_quality_picked(video_form):
    video_form.set_values(A_GRAND_VIDEO)

    assert (_size_shown(video_form, lying=False), _size_shown(video_form, lying=True)) == (
        "360 × 640", "640 × 360")

    _pick(video_form, "quality", "Mid")

    assert _size_shown(video_form, lying=True) == "320 × 180"


def test_picking_landscape_asks_for_the_size_lying_down(video_form):
    video_form.set_values(A_GRAND_VIDEO)
    told = []
    video_form.changed.connect(lambda: told.append(video_form.get_values()["resolution"]))

    video_form._shape.press(True)

    values = video_form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("640x360", "16:9")
    assert told[-1] == "640x360"
    assert video_form._shape.lies_down() is True


def test_an_older_video_shows_its_shape_and_keeps_its_record_until_the_other_is_picked(video_form):
    video_form.set_values(A_VIDEO_FROM_BEFORE)

    assert video_form._shape.lies_down() is False

    video_form._shape.press(False)

    values = video_form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("720x1280", "2:3")


def test_an_image_keeps_its_width_and_height_rows(form):
    form._sections["Size"].fold_as_if_pressed(False)
    form.show()

    assert form._shape is None
    assert _row(form, "resolution").isVisibleTo(form)


@pytest.fixture
def form_of_a_video_from_an_image(qtbot, monkeypatch, tmp_path):
    write_a_site_that_makes_videos_from_images(monkeypatch, tmp_path)
    workflow = OutsideWorkflow("a-site", MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO)
    made = ParamForm(workflow.param_definitions(),
                     WorkflowTraits(lora_keys=workflow.lora_keys, generates_here=False,
                                    site_options=workflow.site_options))
    qtbot.addWidget(made)
    return made


A_VIDEO_FROM_AN_IMAGE = {"model": "First Video", "quality": "Big", "aspect_ratio": "7:9",
                         "resolution": "560x720"}


def test_a_video_from_an_image_offers_no_size_since_its_image_decides_it(form_of_a_video_from_an_image):
    form = form_of_a_video_from_an_image
    form.set_values(A_VIDEO_FROM_AN_IMAGE)
    form._sections["Size"].fold_as_if_pressed(False)

    assert not _row(form, "resolution").isVisibleTo(form)
    assert not _row(form, "aspect_ratio").isVisibleTo(form)
    assert form._shape is None
    assert form._swap_dimensions_btn is None
    assert form.get_values()["resolution"] == "560x720"


def test_a_video_from_an_image_offers_the_qualities_of_its_model_beside_the_one_it_recorded(
        form_of_a_video_from_an_image):
    form_of_a_video_from_an_image.set_values(A_VIDEO_FROM_AN_IMAGE)

    assert _offered(form_of_a_video_from_an_image, "model") == ["Swift", "Grand"]
    assert _offered(form_of_a_video_from_an_image, "quality") == ["Rough", "Fine"]


def test_an_older_video_from_an_image_starts_on_todays_name_for_its_quality_and_keeps_its_record(
        form_of_a_video_from_an_image):
    form_of_a_video_from_an_image.set_values(A_VIDEO_FROM_AN_IMAGE)

    assert _shown(form_of_a_video_from_an_image, "quality") == ["Fine"]
    assert form_of_a_video_from_an_image.get_values()["quality"] == "Big"


def test_picking_its_model_again_leaves_an_older_video_from_an_image_on_its_quality(
        form_of_a_video_from_an_image):
    form_of_a_video_from_an_image.set_values(A_VIDEO_FROM_AN_IMAGE)

    _pick(form_of_a_video_from_an_image, "model", "Swift")

    assert _shown(form_of_a_video_from_an_image, "quality") == ["Fine"]
