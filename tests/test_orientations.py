from __future__ import annotations

import ast
from pathlib import Path

from origenerator.gallery.orientations import (
    BOTH,
    LANDSCAPE,
    ORIENTATIONS,
    ORIENTATIONS_AND_BOTH,
    PORTRAIT,
    SEPARATE,
    TOGETHER,
    on_orientation,
    orientation_covers,
    orientation_holding,
    orientation_holds,
    the_one_orientation_on,
    the_orientation_of,
)


def test_each_orientations_side_holds_that_orientation_and_both_holds_each():
    holds = {orientation: {of_item for of_item in ORIENTATIONS if orientation_holds(orientation, of_item)}
             for orientation in (*ORIENTATIONS_AND_BOTH, None)}

    assert holds == {PORTRAIT: {PORTRAIT}, LANDSCAPE: {LANDSCAPE},
                     BOTH: {PORTRAIT, LANDSCAPE}, None: {PORTRAIT, LANDSCAPE}}


def test_a_orientations_side_holds_that_one_orientation_and_both_holds_no_one_orientation():
    assert [the_one_orientation_on(orientation) for orientation in (*ORIENTATIONS_AND_BOTH, None)] == [
        PORTRAIT, LANDSCAPE, None, None]


def test_a_set_of_orientations_belongs_to_the_side_that_holds_exactly_those_orientations():
    assert [the_orientation_of(orientations) for orientations in (
        [PORTRAIT], [LANDSCAPE, LANDSCAPE], [LANDSCAPE, PORTRAIT], [])] == [
        PORTRAIT, LANDSCAPE, BOTH, None]


def test_the_lists_two_arrangements_each_draw_every_orientation_once():
    for arrangement in (SEPARATE, TOGETHER):
        assert sorted(of_item for orientation in arrangement for of_item in ORIENTATIONS
                      if orientation_holds(orientation, of_item)) == sorted(ORIENTATIONS)


def test_narrowing_to_a_side_keeps_what_it_holds_in_order():
    things = [("one", PORTRAIT), ("two", LANDSCAPE), ("three", PORTRAIT)]

    assert on_orientation(things, PORTRAIT, lambda thing: thing[1]) == [
        ("one", PORTRAIT), ("three", PORTRAIT)]
    assert on_orientation(things, LANDSCAPE, lambda thing: thing[1]) == [("two", LANDSCAPE)]


def test_a_side_holding_every_orientation_narrows_without_measuring_a_thing():
    def never(_thing):
        raise AssertionError("an orientation was read")

    for orientation in (BOTH, None):
        assert on_orientation(iter(["one", "two"]), orientation, never) == ["one", "two"]


def test_a_side_covers_each_side_whose_every_orientation_it_holds():
    covering = {(orientation, other) for orientation in ORIENTATIONS_AND_BOTH for other in ORIENTATIONS_AND_BOTH
                if orientation_covers(orientation, other)}

    assert covering == {(PORTRAIT, PORTRAIT), (LANDSCAPE, LANDSCAPE),
                        (BOTH, PORTRAIT), (BOTH, LANDSCAPE), (BOTH, BOTH)}


def test_a_orientation_is_found_on_whichever_drawn_side_holds_it():
    assert orientation_holding(PORTRAIT, SEPARATE) == PORTRAIT
    assert orientation_holding(LANDSCAPE, SEPARATE) == LANDSCAPE
    assert orientation_holding(PORTRAIT, TOGETHER) == BOTH
    assert orientation_holding(LANDSCAPE, TOGETHER) == BOTH


def test_a_orientation_nothing_asked_for_is_on_no_list():
    assert orientation_holding(None, SEPARATE) is None
    assert orientation_holding(None, TOGETHER) is None


_PACKAGE = Path(__file__).resolve().parents[1] / "origenerator"
_ORIENTATIONS_MODULE = _PACKAGE / "gallery" / "orientations.py"


def _names(operand):
    for node in ast.walk(operand):
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, ast.Attribute):
            yield node.attr


def _comparisons_outside_the_orientations_module():
    for path in sorted(_PACKAGE.rglob("*.py")):
        if path == _ORIENTATIONS_MODULE:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Compare):
                yield (f"{path.relative_to(_PACKAGE.parent).as_posix()}:{node.lineno}",
                       [node.left, *node.comparators])


def _names_both(operand) -> bool:
    return (any(name in ("BOTH", "_BOTH") for name in _names(operand))
            or any(isinstance(node, ast.Constant) and node.value == "both"
                   for node in ast.walk(operand)))


def test_only_the_orientations_module_says_what_both_holds():
    assert [where for where, operands in _comparisons_outside_the_orientations_module()
            if any(_names_both(operand) for operand in operands)] == []


def test_the_words_stored_tree_keys_are_built_from_never_change():
    assert (PORTRAIT, LANDSCAPE, BOTH) == ("portrait", "landscape", "both")
