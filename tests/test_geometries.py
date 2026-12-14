from __future__ import annotations

import ast
from pathlib import Path

from origenerator.gallery.geometries import (
    BOTH,
    GEOMETRIES,
    GEOMETRIES_AND_BOTH,
    LANDSCAPE,
    PORTRAIT,
    SEPARATE,
    TOGETHER,
    geometry_covers,
    geometry_holding,
    geometry_holds,
    on_geometry,
    the_geometry_of,
    the_one_geometry_on,
)


def test_each_geometry_s_side_holds_that_geometry_and_both_holds_each():
    holds = {geometry: {of_item for of_item in GEOMETRIES if geometry_holds(geometry, of_item)}
             for geometry in (*GEOMETRIES_AND_BOTH, None)}

    assert holds == {PORTRAIT: {PORTRAIT}, LANDSCAPE: {LANDSCAPE},
                     BOTH: {PORTRAIT, LANDSCAPE}, None: {PORTRAIT, LANDSCAPE}}


def test_a_geometrys_side_holds_that_one_geometry_and_both_holds_no_one_geometry():
    assert [the_one_geometry_on(geometry) for geometry in (*GEOMETRIES_AND_BOTH, None)] == [
        PORTRAIT, LANDSCAPE, None, None]


def test_a_set_of_geometries_belongs_to_the_side_that_holds_exactly_those_geometries():
    assert [the_geometry_of(geometries) for geometries in (
        [PORTRAIT], [LANDSCAPE, LANDSCAPE], [LANDSCAPE, PORTRAIT], [])] == [
        PORTRAIT, LANDSCAPE, BOTH, None]


def test_the_lists_two_arrangements_each_draw_every_geometry_once():
    for arrangement in (SEPARATE, TOGETHER):
        assert sorted(of_item for geometry in arrangement for of_item in GEOMETRIES
                      if geometry_holds(geometry, of_item)) == sorted(GEOMETRIES)


def test_narrowing_to_a_side_keeps_what_it_holds_in_order():
    things = [("one", PORTRAIT), ("two", LANDSCAPE), ("three", PORTRAIT)]

    assert on_geometry(things, PORTRAIT, lambda thing: thing[1]) == [
        ("one", PORTRAIT), ("three", PORTRAIT)]
    assert on_geometry(things, LANDSCAPE, lambda thing: thing[1]) == [("two", LANDSCAPE)]


def test_a_side_holding_every_geometry_narrows_without_measuring_a_thing():
    def never(_thing):
        raise AssertionError("a geometry was read")

    for geometry in (BOTH, None):
        assert on_geometry(iter(["one", "two"]), geometry, never) == ["one", "two"]


def test_a_side_covers_each_side_whose_every_geometry_it_holds():
    covering = {(geometry, other) for geometry in GEOMETRIES_AND_BOTH for other in GEOMETRIES_AND_BOTH
                if geometry_covers(geometry, other)}

    assert covering == {(PORTRAIT, PORTRAIT), (LANDSCAPE, LANDSCAPE),
                        (BOTH, PORTRAIT), (BOTH, LANDSCAPE), (BOTH, BOTH)}


def test_a_geometry_is_found_on_whichever_drawn_side_holds_it():
    assert geometry_holding(PORTRAIT, SEPARATE) == PORTRAIT
    assert geometry_holding(LANDSCAPE, SEPARATE) == LANDSCAPE
    assert geometry_holding(PORTRAIT, TOGETHER) == BOTH
    assert geometry_holding(LANDSCAPE, TOGETHER) == BOTH


def test_a_geometry_nothing_asked_for_is_on_no_list():
    assert geometry_holding(None, SEPARATE) is None
    assert geometry_holding(None, TOGETHER) is None


_PACKAGE = Path(__file__).resolve().parents[1] / "origenerator"
_GEOMETRIES_MODULE = _PACKAGE / "gallery" / "geometries.py"


def _names(operand):
    for node in ast.walk(operand):
        if isinstance(node, ast.Name):
            yield node.id
        elif isinstance(node, ast.Attribute):
            yield node.attr


def _comparisons_outside_the_geometries_module():
    for path in sorted(_PACKAGE.rglob("*.py")):
        if path == _GEOMETRIES_MODULE:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Compare):
                yield (f"{path.relative_to(_PACKAGE.parent).as_posix()}:{node.lineno}",
                       [node.left, *node.comparators])


def _names_both(operand) -> bool:
    return (any(name in ("BOTH", "_BOTH") for name in _names(operand))
            or any(isinstance(node, ast.Constant) and node.value == "both"
                   for node in ast.walk(operand)))


def test_only_the_geometries_module_says_what_both_holds():
    assert [where for where, operands in _comparisons_outside_the_geometries_module()
            if any(_names_both(operand) for operand in operands)] == []


def test_the_words_stored_tree_keys_are_built_from_never_change():
    assert (PORTRAIT, LANDSCAPE, BOTH) == ("portrait", "landscape", "both")
