from __future__ import annotations

from origenerator.inclusion_presses import GEOMETRY_PRESSES, MEDIA_PRESSES


def test_a_press_says_which_geometries_stay_in():
    assert GEOMETRY_PRESSES == {
        "geometry_both": (True, True), "geometry_portrait": (True, False),
        "geometry_landscape": (False, True), "geometry_none": (False, False)}


def test_a_press_says_which_media_stay_in():
    assert set(MEDIA_PRESSES.values()) == {(True, True), (True, False), (False, True), (False, False)}
    assert not any(name.startswith("_") for name in MEDIA_PRESSES)
