from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from app_support import haglio_settings
from PIL import Image
from shared_ui.tick_control import TickControl

from origenerator import sites
from origenerator.action_vocabulary import vocabulary
from origenerator.comfyui_client import ComfyUIClient
from origenerator.db import Database, NewGeneration
from origenerator.gui.action_row import action_checkbox
from origenerator.gui.generate_tab import GenerateTab
from origenerator.gui.param_sections import OTHER_TITLE, section_title
from origenerator.gui.saved_tabs import parse_tabs_state
from origenerator.item_actions import actions_of
from origenerator.media import MediaType
from origenerator.outside_videos import (
    Lent,
    Made,
    OutsideVideo,
    Record,
    rows_bringing_in,
)
from origenerator.starting_frames import FrameFolders
from origenerator.workflows import WORKFLOW_REGISTRY, workflow_named
from origenerator.workflows.outside import VideoKind, outside_workflow
from tests.comfyui_folders import SUITE_FOLDERS
from tests.site_support import write_a_site

_VIDEO = {"positive_prompt": "a slow walk on the shore", "seed": "11", "model": "Video Model",
          "style": "Video Style", "resolution": "720p", "aspect_ratio": "9:16",
          "quality": "High", "creativity": "Low"}
_IMAGE = {"positive_prompt": "a quiet shore", "negative_prompt": "rain", "seed": "22",
            "model": "Image Model", "style": "Image Style", "resolution": "1024",
            "aspect_ratio": "9:16", "quality": "Medium", "creativity": "High"}


def _brought_in(db, tmp_path, name: str, record: Record,
                kind: VideoKind | None = None) -> list[dict]:
    file = tmp_path / "outbox" / "portrait" / "a-site" / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(b"not really a video")
    made = rows_bringing_in(OutsideVideo(file, "a-site"), record,
                            FrameFolders(tmp_path / "frames", tmp_path / "thumbs"),
                            grab=lambda _path: Image.new("RGB", (64, 96)), lent=Lent(kind=kind))
    db.insert_rows(made)
    return [db.get_generation(row["prompt_id"]) for row in made]


@pytest.fixture
def library(qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    image, video = _brought_in(db, tmp_path, "c1_topaz.mp4", Record(
        video=Made(_VIDEO), image=Made(_IMAGE), action="Wave"))
    tab =GenerateTab(ComfyUIClient(folders=SUITE_FOLDERS), db)
    qtbot.addWidget(tab)
    tab._viewport.show_media = MagicMock()
    return tab, db, video, image


def _shown(tab, keys) -> dict:
    values = tab._param_form.get_values()
    return {key: values[key] for key in keys}


def test_an_ai_video_shows_its_own_settings_under_its_site(library):
    tab, _db, video, image = library

    tab.show_saved_generation(video, [image])

    assert tab._workflow_dropdown.currentText() == "a-site"
    assert _shown(tab, ("positive_prompt", "model", "style", "resolution", "aspect_ratio",
                          "quality", "creativity")) == {key: value for key, value in _VIDEO.items()
                                                        if key != "seed"}
    assert tab._param_form.get_values()["seed"] == 11


def test_an_ai_video_from_a_site_of_both_kinds_shows_its_settings_under_its_site_and_kind(
        qtbot, tmp_path):
    db = Database(tmp_path / "t.db")
    image, video = _brought_in(db, tmp_path, "c1_topaz.mp4", Record(
        video=Made(_VIDEO), image=Made(_IMAGE), action="Wave"),
        kind=VideoKind.IMAGE_TO_VIDEO)
    tab = GenerateTab(ComfyUIClient(folders=SUITE_FOLDERS), db)
    qtbot.addWidget(tab)
    tab._viewport.show_media = MagicMock()

    tab.show_saved_generation(video, [image])

    assert tab._workflow_dropdown.currentText() == "I2V a-site"


def test_the_image_an_ai_video_was_made_from_shows_its_own_settings(library):
    tab, _db, _video, image = library

    tab.show_saved_generation(image, [image])

    assert tab._workflow_dropdown.currentText() == "a-site"
    assert _shown(tab, ("positive_prompt", "negative_prompt", "model", "style")) == {
        "positive_prompt": "a quiet shore", "negative_prompt": "rain",
        "model": "Image Model", "style": "Image Style"}
    assert tab._param_form.get_values()["seed"] == 22


def test_an_ai_video_shows_its_sites_video_fields_and_its_image_its_image_fields(library):
    tab, _db, video, image = library

    tab.show_saved_generation(video, [image])
    video_fields = set(tab._param_form._widgets)
    tab.show_saved_generation(image, [image])
    image_fields = set(tab._param_form._widgets)

    assert (video_fields, image_fields - video_fields) == (
        {"positive_prompt", "seed", "model", "style", "creativity", "resolution",
         "aspect_ratio", "quality", *sites.SITE_ACTIONS}, {"negative_prompt"})


def test_a_setting_an_ai_videos_record_lacks_shows_empty_rather_than_the_last_items(
        library, tmp_path):
    tab, db, video, image = library
    _frame, bare = _brought_in(db, tmp_path, "c2_topaz.mp4", Record(video=Made({"seed": "33"})))
    tab.show_saved_generation(video, [image])

    tab.show_saved_generation(bare, [])

    unrecorded = ("positive_prompt", "model", "style", "resolution", "aspect_ratio", "quality",
                  "creativity")
    assert _shown(tab, unrecorded) == dict.fromkeys(unrecorded, "")


def test_a_seed_the_site_did_not_record_reads_as_a_dash_and_one_it_recorded_as_0_as_0(
        library, tmp_path):
    tab, db, _video, _image = library
    _frame, unseeded = _brought_in(db, tmp_path, "c2_topaz.mp4",
                                   Record(video=Made({"positive_prompt": "a slow turn"})))
    _frame, zero = _brought_in(db, tmp_path, "c3_topaz.mp4", Record(video=Made({"seed": "0"})))

    tab.show_saved_generation(unseeded, [])
    unrecorded = tab._param_form._widgets["seed"].currentText()
    tab.show_saved_generation(zero, [])

    assert (unrecorded, tab._param_form._widgets["seed"].currentText()) == ("—", "0")


def test_an_ai_video_after_an_image_made_here_shows_none_of_that_images_prompts(
        library, tmp_path):
    tab, db, _video, _image = library
    _frame, bare = _brought_in(db, tmp_path, "c2_topaz.mp4", Record(video=Made({"seed": "33"})))
    params = dict(WORKFLOW_REGISTRY["sdxl_t2i"].default_params(),
                  positive_prompt="a red door", negative_prompt="fog", seed=1)
    db.insert_generation(NewGeneration(prompt_id="made-here", workflow_name="sdxl_t2i", workflow_version="v002",
                         positive_prompt="a red door", seed=1, params_json=json.dumps(params),
                         workflow_json="{}"))
    db.update_generation("made-here", status="completed",
                         output_files=json.dumps([{"filename": "door.png", "subfolder": "image"}]))
    made_here = db.get_generation("made-here")
    tab.show_saved_generation(made_here, [made_here])

    tab.show_saved_generation(bare, [])

    assert _shown(tab, ("positive_prompt",)) == {"positive_prompt": ""}
    assert "negative_prompt" not in tab._param_form.get_values()


def test_an_ai_videos_settings_can_be_edited_and_an_edit_counts_as_one(library, qtbot):
    tab, _db, video, image = library
    tab.show_saved_generation(video, [image])
    edits = []
    tab.user_edited.connect(lambda: edits.append(True))

    tab._param_form.set_values({"positive_prompt": "a fast walk on the shore"})

    assert tab._param_form.get_values()["positive_prompt"] == "a fast walk on the shore"
    assert edits


@pytest.mark.parametrize("shown", ["video", "image"])
def test_generate_is_grayed_on_an_ai_item_and_says_why(library, qtbot, shown):
    tab, _db, video, image = library

    tab.show_saved_generation({"video": video, "image": image}[shown], [image])
    qtbot.waitUntil(lambda: not tab._caption_timer.isActive())

    assert not tab._generate_pair.isEnabled()
    assert tab._generate_btn.toolTip() == "Another site made this — Origenerator can't remake it"


@pytest.mark.parametrize("shown", ["video", "image"])
def test_an_ai_item_has_no_request_section(library, shown):
    tab, _db, video, image = library

    tab.show_saved_generation({"video": video, "image": image}[shown], [image])

    assert tab._param_form.request_exchange() is None


def test_setting_an_ai_videos_actions_leaves_its_site_action(library):
    tab, db, video, image = library
    said_by_the_site = db.get_generation(video["prompt_id"])["action"]
    tab.show_saved_generation(video, [image])
    name = vocabulary(MediaType.VIDEO).checkboxes[0]

    tab._action.form().parentWidget().findChild(TickControl, action_checkbox(MediaType.VIDEO, name)).click()

    assert actions_of(db.get_generation(video["prompt_id"]), MediaType.VIDEO).checked == (name,)
    assert db.get_generation(video["prompt_id"])["action"] == said_by_the_site


@pytest.mark.parametrize("made", [MediaType.VIDEO, MediaType.IMAGE])
def test_every_setting_another_site_records_sits_in_a_section_of_the_form(made):
    workflow = workflow_named(outside_workflow("a-site", made))

    assert [pd.key for pd in workflow.param_definitions()
            if section_title(pd.key) == OTHER_TITLE] == []


def test_a_tab_left_on_an_ai_video_comes_back_after_a_restart(library):
    tab, _db, video, image = library
    tab.show_saved_generation(video, [image])
    state = {"tabs": [{"config": json.loads(json.dumps(tab.current_config().to_dict()))}],
             "current": 0}

    [tab], _current = parse_tabs_state(state)

    assert tab.config.workflow_name == outside_workflow("a-site")


@pytest.fixture
def a_site_that_makes_images(monkeypatch, tmp_path):
    written = tmp_path / "haglio_settings.json"
    written.write_text(json.dumps({**haglio_settings.example_inside(tmp_path), sites.SETTING: {
        "a-site": {"image": "https://example.com/create"}}}), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(written))


def _asked_for_by_generate(tab) -> list:
    asked = []
    tab.generate_requested.connect(lambda name, batch: asked.append((name, batch)))
    tab._generate_btn.click()
    return asked


def test_generate_works_on_an_image_of_a_site_whose_image_page_the_settings_name(
        library, a_site_that_makes_images):
    tab, _db, _video, image = library
    tab.show_saved_generation(image, [image])
    tab._param_form.set_values({"positive_prompt": "a loud shore"})

    assert tab._generate_pair.isEnabled()
    ((name, (asked,)),) = _asked_for_by_generate(tab)

    assert name == outside_workflow("a-site", MediaType.IMAGE)
    assert (asked["positive_prompt"], asked["model"], asked["seed"]) == (
        "a loud shore", "Image Model", 22)


def test_a_random_seed_is_left_for_the_site_to_pick(library, a_site_that_makes_images):
    tab, _db, _video, image = library
    tab.show_saved_generation(image, [image])
    tab._param_form.set_values({"positive_prompt": "a loud shore"})
    tab.use_random_seed()

    ((_name, (asked,)),) = _asked_for_by_generate(tab)

    assert "seed" not in asked
    assert asked["positive_prompt"] == "a loud shore"


def test_generate_stays_grayed_on_a_video_of_a_site_that_makes_only_images_here(
        library, a_site_that_makes_images):
    tab, _db, video, image = library

    tab.show_saved_generation(video, [image])

    assert not tab._generate_pair.isEnabled()


@pytest.fixture
def a_site_with_options(monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)


def test_an_image_from_before_the_dropdowns_opens_as_the_item_it_is(library, a_site_with_options):
    tab, _db, _video, image = library

    tab.show_saved_generation(image, [image])

    assert tab._would_remake_what_it_shows()
    assert _shown(tab, ("model", "style", "resolution", "aspect_ratio", "quality")) == {
        key: _IMAGE[key] for key in ("model", "style", "resolution", "aspect_ratio", "quality")}


def test_a_setting_picked_from_a_sites_dropdown_is_what_generate_asks_for(
        library, a_site_with_options):
    tab, _db, _video, image = library
    tab.show_saved_generation(image, [image])
    model = tab._param_form._widgets["model"]
    model.setCurrentIndex(model.findText("Gamma"))
    model.activated.emit(model.currentIndex())

    assert not tab._would_remake_what_it_shows()
    ((_name, (asked,)),) = _asked_for_by_generate(tab)

    assert (asked["model"], asked["style"], asked[sites.NAMED_AS_TODAY]) == ("Gamma", "Default", True)
