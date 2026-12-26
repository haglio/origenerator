from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QRadioButton

from origenerator.gallery.signatures import settings_signature
from origenerator.gui.param_fields import FormHelpers, WorkflowTraits
from origenerator.gui.param_form import ParamForm
from origenerator.media import MediaType
from origenerator.sites import DURATION, LANDSCAPE, NAMED_AS_TODAY, PORTRAIT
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
    index = next((each for each in range(row.count())
                  if row.itemText(each) == shown or row.itemText(each).startswith(f"{shown} (")), -1)
    assert index >= 0, f"{key} offers {_offered(form, key)}, not {shown}"
    row.setCurrentIndex(index)
    row.activated.emit(index)


def _size_shown(form, geometry: str) -> str:
    return next(radio.toolTip() for radio in form._geometry.findChildren(QRadioButton)
                if radio.text() == geometry)


def _geometries_picked(form) -> list[str]:
    return [radio.text() for radio in form._geometry.findChildren(QRadioButton) if radio.isChecked()]


def _geometry_picked(form) -> str:
    return _geometries_picked(form)[0]


def _geometries_offered(form) -> list[str]:
    return [radio.text() for radio in form._geometry.findChildren(QRadioButton)]


def _shown(form, *keys) -> list[str]:
    return [_row(form, key).currentText() for key in keys]


def test_a_site_images_rows_are_named_as_the_other_workflows_name_them(form):
    labels = {pd.key: pd.label for pd in form.definitions()}

    assert (labels["resolution"], labels["aspect_ratio"], labels["style"]) == (
        "Width", "Height", "Style")
    assert _offered(form, "model")[:3] == ["Alpha", "Beta", "Gamma"]


def test_an_image_picks_portrait_square_or_landscape_in_the_place_of_a_width_and_a_height(form):
    form.set_values(AS_TODAY)
    form._sections["Size"].fold_as_if_pressed(False)
    form.show()

    assert not _row(form, "resolution").isVisibleTo(form)
    assert not _row(form, "aspect_ratio").isVisibleTo(form)
    assert form._swap_dimensions_btn is None
    assert _geometries_offered(form) == ["Portrait", "Square", "Landscape"]
    assert _geometry_picked(form) == "Portrait"
    assert form.output_size() == (700, 900)


def test_the_row_that_picks_portrait_square_or_landscape_is_labeled_geometry(form):
    labels = [label.text() for label in form._sections["Size"].findChildren(QLabel)]

    assert "Geometry" in labels


def test_picking_landscape_asks_for_the_images_size_lying_down(form):
    form.set_values(AS_TODAY)

    form._geometry.press(LANDSCAPE)

    values = form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("900x700", "9:7")


def test_a_square_image_shows_square_picked(form):
    form.set_values({**AS_TODAY, "aspect_ratio": "1:1", "resolution": "800x800"})

    assert _geometry_picked(form) == "Square"


def test_each_quality_says_its_size_in_the_geometry_picked(form):
    form.set_values(AS_TODAY)

    assert _offered(form, "quality") == ["Low (70 × 90)", "Top (700 × 900)"]

    form._geometry.press(LANDSCAPE)

    assert _offered(form, "quality") == ["Low (90 × 70)", "Top (900 × 700)"]
    assert form.get_values()["quality"] == "Top"


def test_picking_a_quality_keeps_the_geometry_at_that_qualitys_size(form):
    form.set_values(AS_TODAY)

    _pick(form, "quality", "Low")

    values = form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("70x90", "7:9")


def test_picking_a_model_of_other_geometries_keeps_the_size_standing_or_lying_as_it_was(form):
    form.set_values({**AS_TODAY, "aspect_ratio": "9:7", "resolution": "900x700"})

    _pick(form, "model", "Gamma")

    values = form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("480x270", "16:9")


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


def test_an_image_whose_record_says_no_size_shows_no_geometry_picked_and_keeps_its_record(form):
    form.set_values({**AS_TODAY, "aspect_ratio": "", "resolution": ""})

    values = form.get_values()
    assert (_geometries_picked(form), values["resolution"], values["aspect_ratio"]) == ([], "", "")
    assert _geometries_offered(form) == ["Portrait", "Square", "Landscape"]


def test_picking_a_geometry_on_an_image_whose_record_says_no_size_gives_it_one(form):
    form.set_values({**AS_TODAY, "aspect_ratio": "", "resolution": ""})

    form._geometry.press(PORTRAIT)

    assert form.get_values()["resolution"] == "700x900"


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

    assert _offered(video_form, "quality") == ["Mid (180 × 320)", "Big (360 × 640)"]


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
    assert video_form._geometry.isVisibleTo(video_form)
    assert _geometry_picked(video_form) == "Portrait"
    assert video_form._swap_dimensions_btn is None


def test_each_geometry_says_its_size_at_the_quality_picked(video_form):
    video_form.set_values(A_GRAND_VIDEO)

    assert (_size_shown(video_form, "Portrait"), _size_shown(video_form, "Landscape")) == (
        "360 × 640", "640 × 360")

    _pick(video_form, "quality", "Mid")

    assert _size_shown(video_form, "Landscape") == "320 × 180"


def test_picking_landscape_asks_for_the_size_lying_down(video_form):
    video_form.set_values(A_GRAND_VIDEO)
    told = []
    video_form.changed.connect(lambda: told.append(video_form.get_values()["resolution"]))

    video_form._geometry.press(LANDSCAPE)

    values = video_form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("640x360", "16:9")
    assert told[-1] == "640x360"
    assert _geometry_picked(video_form) == "Landscape"


def test_an_older_video_shows_its_geometry_and_keeps_its_record_until_the_other_is_picked(video_form):
    video_form.set_values(A_VIDEO_FROM_BEFORE)

    assert _geometry_picked(video_form) == "Portrait"

    video_form._geometry.press(PORTRAIT)

    values = video_form.get_values()
    assert (values["resolution"], values["aspect_ratio"]) == ("720x1280", "2:3")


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
    assert form._geometry is None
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


def test_picking_an_older_videos_quality_again_puts_back_the_name_its_record_holds(
        form_of_a_video_from_an_image):
    form_of_a_video_from_an_image.set_values(A_VIDEO_FROM_AN_IMAGE)

    _pick(form_of_a_video_from_an_image, "quality", "Rough")
    _pick(form_of_a_video_from_an_image, "quality", "Fine")

    assert form_of_a_video_from_an_image.get_values()["quality"] == "Big"


def test_picking_an_older_videos_model_again_puts_back_the_name_its_record_holds(
        form_of_a_video_from_an_image):
    form_of_a_video_from_an_image.set_values(A_VIDEO_FROM_AN_IMAGE)
    as_recorded = form_of_a_video_from_an_image.get_values()

    _pick(form_of_a_video_from_an_image, "model", "Grand")
    _pick(form_of_a_video_from_an_image, "model", "Swift")
    _pick(form_of_a_video_from_an_image, "quality", "Fine")

    assert form_of_a_video_from_an_image.get_values() == as_recorded


def test_turning_an_older_video_and_turning_it_back_puts_back_what_its_record_holds(video_form):
    video_form.set_values(A_VIDEO_FROM_BEFORE)
    as_recorded = video_form.get_values()

    video_form._geometry.press(LANDSCAPE)
    video_form._geometry.press(PORTRAIT)

    assert video_form.get_values() == as_recorded


def test_picking_a_longer_duration_and_the_first_again_puts_back_what_the_record_holds(video_form):
    video_form.set_values({key: value for key, value in A_GRAND_VIDEO.items() if key != DURATION})
    as_recorded = video_form.get_values()

    _pick(video_form, DURATION, "10 seconds")
    _pick(video_form, DURATION, "5 seconds")

    assert video_form.get_values() == as_recorded


def test_picking_another_model_and_the_first_again_puts_back_what_an_images_record_holds(form):
    form.set_values({"model": "Alpha", "style": "Neon", "quality": "Top", "creativity": "Loose",
                     "aspect_ratio": "9:7", "resolution": "900x700", NAMED_AS_TODAY: True})
    as_recorded = form.get_values()

    _pick(form, "model", "Beta")
    _pick(form, "model", "Alpha")
    _pick(form, "style", "Neon")

    assert form.get_values() == as_recorded


def test_picking_another_quality_and_the_first_again_puts_back_what_an_images_record_holds(form):
    form.set_values({"model": "Alpha", "style": "Neon", "quality": "Top", "creativity": "Loose",
                     "aspect_ratio": "9:7", "resolution": "900x700", NAMED_AS_TODAY: True})
    as_recorded = form.get_values()

    _pick(form, "quality", "Low")
    _pick(form, "quality", "Top")

    assert form.get_values() == as_recorded


def test_a_video_from_an_image_shows_the_start_image_it_is_given_and_holds_it(
        form_of_a_video_from_an_image):
    form = form_of_a_video_from_an_image
    form.set_values({**A_VIDEO_FROM_AN_IMAGE, "input_image": "a pear.png"})

    assert _row(form, "input_image").isVisibleTo(form)
    assert form.get_values()["input_image"] == "a pear.png"


class FakePrices:
    def __init__(self, costs=None, tokens_left=None):
        self.known = costs or {}
        self.left = tokens_left
        self.asked: list[tuple[str, str, tuple[str, ...]]] = []
        self._told: list = []

    def when_priced(self, show) -> None:
        self._told.append(show)

    def tell(self) -> None:
        for show in self._told:
            show()

    def costs(self, model: str, duration: str) -> dict[str, int]:
        return dict(self.known.get((model, duration), {}))

    def tokens_left(self) -> int | None:
        return self.left

    def ask(self, model: str, duration: str, qualities: tuple[str, ...]) -> None:
        self.asked.append((model, duration, tuple(qualities)))


def _priced_form(qtbot, workflow, prices) -> ParamForm:
    made = ParamForm(workflow.param_definitions(),
                     WorkflowTraits(lora_keys=workflow.lora_keys, generates_here=False,
                                    site_options=workflow.site_options),
                     FormHelpers(site_prices=prices))
    qtbot.addWidget(made)
    return made


@pytest.fixture
def priced_image_form(qtbot, monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)
    prices = FakePrices({("Alpha", ""): {"Low": 1, "Top": 1240}}, tokens_left=2328)
    return _priced_form(qtbot, OutsideWorkflow("a-site", MediaType.IMAGE), prices), prices


def test_each_quality_ends_with_what_it_costs_and_keeps_what_it_records(priced_image_form):
    form, _prices = priced_image_form
    form.set_values(AS_TODAY)

    assert _offered(form, "quality") == ["Low (70 × 90), 1 token", "Top (700 × 900), 1,240 tokens"]
    assert form.get_values()["quality"] == "Top"


def test_a_quality_that_costs_nothing_ends_with_free(qtbot, monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)
    prices = FakePrices({("Alpha", ""): {"Low": 0, "Top": 3}})
    form = _priced_form(qtbot, OutsideWorkflow("a-site", MediaType.IMAGE), prices)
    form.set_values(AS_TODAY)

    assert _offered(form, "quality") == ["Low (70 × 90), free", "Top (700 × 900), 3 tokens"]


def test_the_quality_rows_copy_button_copies_the_whole_line_with_the_tokens_left(priced_image_form):
    form, _prices = priced_image_form
    form.set_values(AS_TODAY)
    QApplication.clipboard().clear()

    form._copy_buttons["quality"].click()

    assert QApplication.clipboard().text() == "Top (700 × 900), 1,240 tokens of 2,328 left"


def _tokens_left(form) -> QLabel:
    return form.findChild(QLabel, "tokensLeft")


def test_the_tokens_left_show_at_the_end_of_the_quality_row(priced_image_form):
    form, _prices = priced_image_form
    form.set_values(AS_TODAY)
    form._sections["Size"].fold_as_if_pressed(False)
    form.show()

    assert _tokens_left(form).text() == "of 2,328 left"
    assert _tokens_left(form).isVisibleTo(form)
    assert _tokens_left(form).parentWidget() is _row(form, "quality").parentWidget()


def test_a_price_not_known_yet_shows_nothing_for_it(qtbot, monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)
    form = _priced_form(qtbot, OutsideWorkflow("a-site", MediaType.IMAGE), FakePrices())
    form.set_values(AS_TODAY)
    form._sections["Size"].fold_as_if_pressed(False)
    form.show()

    assert _offered(form, "quality") == ["Low (70 × 90)", "Top (700 × 900)"]
    assert not _tokens_left(form).isVisibleTo(form)


def test_what_the_site_says_it_costs_never_enters_the_settings(priced_image_form, qtbot, monkeypatch,
                                                                tmp_path):
    form, _prices = priced_image_form
    unpriced = _priced_form(qtbot, OutsideWorkflow("a-site", MediaType.IMAGE), FakePrices())
    for each in (form, unpriced):
        each.set_values({**AS_TODAY, "seed": 7})

    assert form.get_values() == unpriced.get_values()


def test_a_form_asks_for_its_models_prices_once_shown_and_again_for_a_model_picked(priced_image_form):
    form, prices = priced_image_form
    form.set_values(AS_TODAY)

    assert prices.asked == []
    form.show()
    assert prices.asked[-1] == ("Alpha", "", ("Low", "Top"))
    _pick(form, "model", "Gamma")
    assert prices.asked[-1] == ("Gamma", "", ("Low", "Top"))


def test_prices_read_while_a_form_is_shown_appear_in_it(qtbot, monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)
    prices = FakePrices()
    form = _priced_form(qtbot, OutsideWorkflow("a-site", MediaType.IMAGE), prices)
    form.set_values(AS_TODAY)
    form.show()

    prices.known, prices.left = {("Alpha", ""): {"Top": 4}}, 5
    prices.tell()

    assert _offered(form, "quality") == ["Low (70 × 90)", "Top (700 × 900), 4 tokens"]
    assert _tokens_left(form).text() == "of 5 left"


def test_a_quality_that_says_no_size_ends_with_what_it_costs(qtbot, monkeypatch, tmp_path):
    write_a_site_that_makes_videos_from_images(monkeypatch, tmp_path)
    prices = FakePrices({("Swift", "5 seconds"): {"Fine": 55}})
    form = _priced_form(qtbot, OutsideWorkflow("a-site", MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO),
                        prices)
    form.set_values(A_VIDEO_FROM_AN_IMAGE)

    assert _offered(form, "quality") == ["Rough", "Fine, 55 tokens"]
    assert form.get_values()["quality"] == "Big"


def test_a_videos_site_action_rows_list_what_its_model_offers(video_form):
    video_form.set_values({**A_GRAND_VIDEO, "site_action_1": "Bow"})

    assert _offered(video_form, "site_action_1") == ["None", "Spin", "Bow"]
    assert _offered(video_form, "site_action_2") == ["None", "Spin", "Bow"]
    values = video_form.get_values()
    assert (values["site_action_1"], values["site_action_2"]) == ("Bow", "")


def test_picking_a_model_drops_a_site_action_it_does_not_offer(video_form):
    video_form.set_values({**A_GRAND_VIDEO, "site_action_1": "Bow", "site_action_2": "Spin"})

    _pick(video_form, "model", "Swift")

    values = video_form.get_values()
    assert (values["site_action_1"], values["site_action_2"]) == ("", "Spin")
    assert _offered(video_form, "site_action_1") == ["None", "Jump", "Spin"]


def test_a_site_action_the_site_no_longer_lists_stays_shown_on_an_older_video(video_form):
    video_form.set_values({**A_GRAND_VIDEO, "site_action_1": "Curtsy"})

    assert _offered(video_form, "site_action_1") == ["None", "Spin", "Bow", "Curtsy"]
    assert _shown(video_form, "site_action_1") == ["Curtsy"]


def test_a_videos_site_actions_key_its_folder_the_same_in_either_order(monkeypatch, tmp_path):
    write_a_site_that_makes_videos(monkeypatch, tmp_path)
    name = OutsideWorkflow("a-site", MediaType.VIDEO, VideoKind.TEXT_TO_VIDEO).name

    one_way = settings_signature(name, json.dumps({**A_GRAND_VIDEO, "site_action_1": "Spin", "site_action_2": "Bow"}))
    the_other = settings_signature(name, json.dumps({**A_GRAND_VIDEO, "site_action_1": "Bow", "site_action_2": "Spin"}))

    assert one_way == the_other
