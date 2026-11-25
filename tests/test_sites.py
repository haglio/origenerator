from __future__ import annotations

import json
from urllib.parse import unquote

import pytest

from origenerator import sites
from tests.site_support import write_a_site


@pytest.fixture
def options(monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)
    return sites.image_options("a-site")


def _asked(address: str) -> dict:
    return json.loads(unquote(address.split("#ft=", 1)[1]))


def test_a_site_nobody_named_options_for_has_none(monkeypatch, tmp_path):
    write_a_site(monkeypatch, tmp_path)

    assert sites.image_options("another-site") is None


def test_a_sites_options_list_its_models_qualities_and_creativities(options):
    assert options.models == ("Alpha", "Beta", "Gamma")
    assert options.qualities == ("Low", "Top")
    assert options.creativities == ("Tight", "Loose")


def test_the_sizes_follow_the_model_and_the_quality(options):
    assert options.sizes_under("Alpha", "Top") == {"7:9": "700x900", "1:1": "800x800", "9:7": "900x700"}
    assert options.sizes_under("Gamma", "Low") == {"2:3": "20x30", "1:1": "25x25", "16:9": "48x27"}
    assert options.sizes_under("a model nobody listed", "Low") == {}


def test_the_styles_follow_the_model_and_a_model_can_have_none(options):
    assert options.styles_under("Gamma") == ("Default", "Sepia")
    assert options.styles_under("Beta") == ()


def test_a_record_from_before_a_model_was_renamed_asks_for_the_model_that_made_it(options):
    asked = _asked(sites.address_asking_for_an_image("a-site", {"model": "Alpha"}))

    assert ["Model", "Gamma"] in asked["settings"]


def test_a_record_named_as_the_site_names_models_today_asks_for_that_model(options):
    asked = _asked(sites.address_asking_for_an_image(
        "a-site", {"model": "Alpha", sites.NAMED_AS_TODAY: True}))

    assert ["Model", "Alpha"] in asked["settings"]


def test_no_style_is_asked_for_under_a_model_that_has_none(options):
    asked = _asked(sites.address_asking_for_an_image(
        "a-site", {"model": "Beta", "style": "Default", sites.NAMED_AS_TODAY: True}))

    assert [label for label, _value in asked["settings"]] == ["Model"]
