from __future__ import annotations

import json
from functools import partial

import pytest
from app_support import haglio_settings
from PySide6.QtCore import QPoint

from origenerator import sites
from origenerator.db import Database
from origenerator.generation_state import GenerationSource, GenerationStatus
from origenerator.gui import gallery_view
from origenerator.gui.gallery_view import GalleryView
from origenerator.gui.site_generations import SiteGenerations
from origenerator.media import MediaType
from origenerator.site_generation import Made
from origenerator.workflows import workflow_named
from origenerator.workflows.outside import outside_workflow
from tests.gallery_view_support import (
    _menu_offering,
    _open_all_items,
    _reroll_client,
    _selected_folder,
)
from tests.test_site_generations import FakeSite, Later
from tests.test_site_items import _webp

ITS_IMAGES = outside_workflow("madeup", MediaType.IMAGE)
ITS_WORKFLOW = workflow_named(ITS_IMAGES)
ASKED = {"positive_prompt": "a red apple", "model": "Made Up", "seed": 5}


@pytest.fixture
def gallery(qtbot, monkeypatch, tmp_path):
    written = tmp_path / "haglio_settings.json"
    written.write_text(json.dumps({**haglio_settings.example_inside(tmp_path), sites.SETTING: {
        "madeup": {"image": "https://example.com/create"}}}), encoding="utf-8")
    monkeypatch.setenv(haglio_settings.SETTINGS_ENV, str(written))
    site, later = FakeSite(Made("https://example.com/a.webp", seed="5"),
                           Made("https://example.com/b.webp", seed="6")), Later()
    monkeypatch.setattr(gallery_view, "SiteGenerations", partial(
        SiteGenerations, site=lambda: site, download=lambda address: _webp(), run_off=later))
    db = Database(tmp_path / "test.db")
    view = GalleryView(db, client=_reroll_client())
    qtbot.addWidget(view)
    return view, db, site, later


def _its_rows(db) -> list[dict]:
    return [row for row in db.list_generations() if row["workflow_name"] == ITS_IMAGES]


def test_generate_on_a_sites_image_asks_the_site_and_never_comfyui(gallery):
    view, db, site, later = gallery

    view._on_generate_requested(ITS_IMAGES, [ASKED])

    (row,) = _its_rows(db)
    assert (row["source"], row["status"]) == (GenerationSource.OUTSIDE, GenerationStatus.RUNNING)
    assert view._jobs.all_jobs == []
    view._client.submit_job.assert_not_called()
    later.run_one()
    assert len(site.asked) == 1
    assert _its_rows(db)[0]["status"] == GenerationStatus.COMPLETED


def test_an_image_a_site_is_making_shows_among_the_items_and_not_in_the_job_queue(gallery):
    view, db, _site, _later = gallery

    view._on_generate_requested(ITS_IMAGES, [ASKED])

    (row,) = _its_rows(db)
    assert [item.key for item in view._gallery_pane.inflight_items()] == [row["prompt_id"]]
    assert view._in_flight_items() == []


def test_a_second_image_can_be_asked_of_the_site_while_the_first_is_being_made(gallery):
    view, db, _site, later = gallery

    view._on_generate_requested(ITS_IMAGES, [ASKED])
    view._on_generate_requested(ITS_IMAGES, [{**ASKED, "seed": 6}])

    assert len(_its_rows(db)) == 2
    later.run_one()
    later.run_one()
    assert {row["status"] for row in _its_rows(db)} == {GenerationStatus.COMPLETED}



def test_generate_on_a_site_stands_on_the_new_folder_with_the_tile_being_made(gallery):
    view, db, _site, _later = gallery
    view.refresh()

    view._on_generate_requested(ITS_IMAGES, [ASKED])

    (row,) = _its_rows(db)
    folder = view.library.folder_key_for(ITS_IMAGES, {**ITS_WORKFLOW.default_params(), **ASKED})
    assert view.toc.item_for(folder) is not None
    assert _selected_folder(view) == folder
    assert list(view._gallery_pane._inflight_tiles) == [row["prompt_id"]]

def _its_tile_in_all(view, db) -> str:
    view._on_generate_requested(ITS_IMAGES, [ASKED])
    (row,) = _its_rows(db)
    view.refresh()
    _open_all_items(view)
    assert row["prompt_id"] in view._gallery_pane._inflight_tiles
    return row["prompt_id"]


def test_clicking_the_tile_of_an_image_a_site_is_making_opens_its_generate_tab(gallery):
    view, db, _site, _later = gallery
    prompt_id = _its_tile_in_all(view, db)
    key = view.library.folder_key_of(db.get_generation(prompt_id))
    view.generate_pane.setCurrentWidget(view.generate_pane.landing_tab())
    view.generate_pane.current_generate_tab().stop_watching()

    view._gallery_pane._on_inflight_clicked(prompt_id)

    assert view.generate_pane.current_generate_tab().watched_key() == key, (
        "a click on a tile a site is making answered with nothing, where a tile ComfyUI is "
        "making opens its Generate tab (his report, 2026-12-18)")


def test_right_clicking_the_tile_of_an_image_a_site_is_making_offers_the_item_menu(
        gallery, monkeypatch):
    view, db, _site, _later = gallery
    prompt_id = _its_tile_in_all(view, db)
    labels = _menu_offering(monkeypatch)

    view._gallery_pane._inflight_context_menu(prompt_id, QPoint(0, 0))

    (offered,) = labels
    assert "Copy name" in offered, (
        "a right-click on a tile a site is making offered no menu at all (his report, 2026-12-18)")
    assert not any(label.startswith("Cancel") for label in offered), (
        "what canceling a site's run does is his to decide")
