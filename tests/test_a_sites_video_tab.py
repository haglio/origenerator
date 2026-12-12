from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from app_support.threading_utils import wait_until
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication, QLabel

from origenerator import site_items
from origenerator.comfyui_client import ComfyUIClient
from origenerator.db import Database, NewGeneration
from origenerator.generation_state import GenerationSource
from origenerator.gui.generate_tab import GenerateTab
from origenerator.gui.generation_drag import generation_mime
from origenerator.library_views import NO_VIEWS, TabViews
from origenerator.media import MediaType
from origenerator.workflows.outside import VideoKind, outside_workflow
from tests.comfyui_folders import SUITE_FOLDERS
from tests.site_support import write_a_site_that_makes_videos_from_images

OLDER = {"positive_prompt": "a green pear on a marble counter", "model": "First Video",
         "quality": "Big", "aspect_ratio": "7:9", "resolution": "560x720",
         "input_image": "a pear.png [output]"}
ANOTHER_IMAGE = {"positive_prompt": "a purple plum on a slate shelf", "model": "Alpha",
                 "quality": "Top", "aspect_ratio": "7:9", "resolution": "700x900", "seed": 7}


@pytest.fixture
def tab_on_an_older_video(qtbot, tmp_path, monkeypatch, installed_models):
    return _tab_on_an_older_video(qtbot, tmp_path, monkeypatch)


def _tab_on_an_older_video(qtbot, tmp_path, monkeypatch, views=NO_VIEWS):
    write_a_site_that_makes_videos_from_images(monkeypatch, tmp_path)
    db = Database(tmp_path / "t.db")
    name = outside_workflow("a-site", MediaType.VIDEO, VideoKind.IMAGE_TO_VIDEO)
    db.insert_generation(NewGeneration(
        prompt_id="older", workflow_name=name, workflow_version="outside",
        positive_prompt=OLDER["positive_prompt"], seed=None, params_json=json.dumps(OLDER),
        workflow_json="{}", source=GenerationSource.OUTSIDE))
    db.update_generation("older", status="completed", output_files=json.dumps(
        [{"filename": "older.mp4", "subfolder": "video"}]))
    db.insert_generation(NewGeneration(
        prompt_id="another", workflow_name=outside_workflow("a-site", MediaType.IMAGE),
        workflow_version="outside", positive_prompt=ANOTHER_IMAGE["positive_prompt"], seed=7,
        params_json=json.dumps(ANOTHER_IMAGE), workflow_json="{}",
        source=GenerationSource.OUTSIDE))
    db.update_generation("another", status="completed", output_files=json.dumps(
        [{"filename": "a plum.png", "subfolder": "image"}]))
    tab = GenerateTab(ComfyUIClient(folders=SUITE_FOLDERS), db, views=views)
    qtbot.addWidget(tab)
    tab._viewport.show_media = MagicMock()
    tab.show_saved_generation(db.get_generation("older"), [])
    return tab


class _TokensLeftOnly:
    def costs(self, _model: str, _duration: str) -> dict[str, int]:
        return {}

    def tokens_left(self) -> int:
        return 2328

    def ask(self, _model: str, _duration: str, _qualities: tuple[str, ...]) -> None:
        pass

    def when_priced(self, _show) -> None:
        pass


def test_a_sites_tab_shows_the_tokens_its_site_says_are_left(qtbot, tmp_path, monkeypatch,
                                                             installed_models):
    tab = _tab_on_an_older_video(qtbot, tmp_path, monkeypatch,
                                 TabViews(site_prices=lambda _workflow: _TokensLeftOnly()))

    assert tab._param_form.findChild(QLabel, "tokensLeft").text() == "of 2,328 left"


def _pick(tab, shown: str) -> None:
    row = tab._param_form._widgets["quality"]
    index = row.findText(shown)
    row.setCurrentIndex(index)
    row.activated.emit(index)


def test_picking_an_older_videos_own_quality_again_says_generate_will_draw_a_random_seed_again(
        tab_on_an_older_video, qtbot):
    tab = tab_on_an_older_video
    wait_until(lambda: tab._generate_btn.text() == "Generate with random seed",
               pump=QApplication.processEvents)

    _pick(tab, "Rough")
    wait_until(lambda: tab._generate_btn.text() == "Generate", pump=QApplication.processEvents)
    _pick(tab, "Fine")

    wait_until(lambda: tab._generate_btn.text() == "Generate with random seed",
               pump=QApplication.processEvents)


def test_another_of_the_sites_images_dropped_on_start_image_is_the_one_the_site_is_asked_to_make(
        tab_on_an_older_video):
    tab = tab_on_an_older_video
    mime = generation_mime("another")

    tab._param_form._widgets["input_image"].dropEvent(QDropEvent(
        QPointF(1, 1), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))

    asked = site_items.settings_of_its_start_image(tab._db, "a-site", tab.current_config().params)
    assert asked == ANOTHER_IMAGE
