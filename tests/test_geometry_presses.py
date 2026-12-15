from __future__ import annotations

from funestra.inclusion_pair import geometry_pair

from origenerator.geometry_presses import GEOMETRY_PRESSES


def test_a_press_says_which_geometries_stay_in():
    assert {press: included for press, included in GEOMETRY_PRESSES.items()
            if press.startswith("geometry")} == {
        "geometry_both": (True, True), "geometry_portrait": (True, False),
        "geometry_landscape": (False, True), "geometry_none": (False, False)}


def test_every_press_funestras_hud_makes_is_one_of_them_meaning_the_same():
    funestras = {press.removeprefix("_"): included
                 for press, included in geometry_pair("").asked.items()}

    assert funestras.items() <= GEOMETRY_PRESSES.items()
