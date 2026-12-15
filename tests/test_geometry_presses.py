from __future__ import annotations

from origenerator.geometry_presses import GEOMETRY_PRESSES


def test_a_press_says_which_geometries_stay_in():
    assert GEOMETRY_PRESSES == {
        "geometry_both": (True, True), "geometry_portrait": (True, False),
        "geometry_landscape": (False, True), "geometry_none": (False, False)}
