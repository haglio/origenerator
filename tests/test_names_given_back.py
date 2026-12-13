from __future__ import annotations

import json

import pytest

from origenerator.names_given_back import give_back_the_names_in

CODE_THEN = "image/example site then/0123456789ab"
CODE_NOW = "image/example site now/ba9876543210"


@pytest.fixture
def listed(tmp_path):
    def list_names(names: dict):
        path = tmp_path / "names_had_on_2026_12_05.json"
        path.write_text(json.dumps(names), encoding="utf-8")
        return path
    return list_names


def test_an_item_listed_gets_its_whole_name_back(db, listed):
    db.record_item_numbers({"gen-one": (CODE_NOW, 3), "gen-two": (CODE_NOW, 4)})

    assert give_back_the_names_in(listed({"gen-one": [CODE_THEN, 7]}), db) == 1

    assert db.list_item_numbers() == {"gen-one": (CODE_THEN, 7), "gen-two": (CODE_NOW, 4)}


def test_a_name_given_back_stays(db, listed):
    db.record_item_numbers({"gen-one": (CODE_NOW, 3)})
    give_back_the_names_in(listed({"gen-one": [CODE_THEN, 7]}), db)

    db.record_item_numbers({"gen-one": (CODE_NOW, 3)})

    assert db.list_item_numbers() == {"gen-one": (CODE_THEN, 7)}


def test_a_name_another_item_has_now_is_not_given_twice(db, listed):
    db.record_item_numbers({"gen-one": (CODE_NOW, 3), "newer": (CODE_THEN, 7)})

    assert give_back_the_names_in(listed({"gen-one": [CODE_THEN, 7]}), db) == 0

    assert db.list_item_numbers() == {"gen-one": (CODE_NOW, 3), "newer": (CODE_THEN, 7)}


def test_two_items_that_took_each_others_names_both_get_their_own_back(db, listed):
    db.record_item_numbers({"gen-one": (CODE_NOW, 3), "gen-two": (CODE_THEN, 7)})

    give_back_the_names_in(listed({"gen-one": [CODE_THEN, 7], "gen-two": [CODE_NOW, 3]}), db)

    assert db.list_item_numbers() == {"gen-one": (CODE_THEN, 7), "gen-two": (CODE_NOW, 3)}


def test_an_item_gone_since_is_given_nothing(db, listed):
    give_back_the_names_in(listed({"gone": [CODE_THEN, 7]}), db)

    assert db.list_item_numbers() == {}


def test_the_list_is_used_once(db, listed):
    path = listed({})

    give_back_the_names_in(path, db)

    assert not path.exists()


def test_with_no_list_nothing_changes(db, tmp_path):
    db.record_item_numbers({"gen-one": (CODE_NOW, 3)})

    assert give_back_the_names_in(tmp_path / "names_had_on_2026_12_05.json", db) == 0

    assert db.list_item_numbers() == {"gen-one": (CODE_NOW, 3)}
