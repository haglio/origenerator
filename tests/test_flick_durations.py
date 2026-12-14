from __future__ import annotations

import pytest

from origenerator.media import ItemType
from origenerator.workflows import WORKFLOW_REGISTRY

FLICK_FORMS = [name for name, workflow in WORKFLOW_REGISTRY.items()
                if getattr(workflow, "item_type", None) is ItemType.FLICK]
LENGTHS_LISTED = {"minimax_h3_loop": [43, 60, 77],
                  "wan22_flf2v_loop": [5, 9, 13, 17, 21, 25, 29, 33, 37, 41, 45, 49]}


def _lengths(name: str) -> list:
    return [pd for pd in WORKFLOW_REGISTRY[name].param_definitions()
            if pd.key in ("frame_count", "scene_frames")]


def test_both_flick_forms_are_counted():
    assert sorted(FLICK_FORMS) == sorted(LENGTHS_LISTED)


@pytest.mark.parametrize("name", FLICK_FORMS)
def test_a_flick_forms_lengths_count_frames(name):
    for pd in _lengths(name):
        assert pd.shown_in_seconds_at is None
        assert pd.unit == "frames"


@pytest.mark.parametrize("name", FLICK_FORMS)
def test_a_flick_forms_lengths_list_every_length_it_makes_up_to_about_three_seconds(name):
    for pd in _lengths(name):
        assert pd.options == LENGTHS_LISTED[name]
