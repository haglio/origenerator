from __future__ import annotations

import json

from origenerator.names_given_back import give_back_the_names_in

FOLDER_THEN = "image/example site then/0123456789ab"
FOLDER_NOW = "image/example site now/0123456789ab"


def test_an_item_listed_gets_back_the_folder_its_name_was_made_from(db, tmp_path):
    db.record_item_numbers({"gen-one": (FOLDER_NOW, 3), "gen-two": (FOLDER_NOW, 4)})
    listed = tmp_path / "names_given_back.json"
    listed.write_text(json.dumps({"gen-one": FOLDER_THEN}), encoding="utf-8")

    give_back_the_names_in(listed, db)

    assert db.list_item_numbers() == {"gen-one": (FOLDER_THEN, 3), "gen-two": (FOLDER_NOW, 4)}


def test_the_list_is_used_once(db, tmp_path):
    db.record_item_numbers({"gen-one": (FOLDER_NOW, 3)})
    listed = tmp_path / "names_given_back.json"
    listed.write_text(json.dumps({"gen-one": FOLDER_THEN}), encoding="utf-8")

    give_back_the_names_in(listed, db)

    assert not listed.exists()


def test_an_item_gone_since_is_given_nothing(db, tmp_path):
    listed = tmp_path / "names_given_back.json"
    listed.write_text(json.dumps({"gone": FOLDER_THEN}), encoding="utf-8")

    give_back_the_names_in(listed, db)

    assert db.list_item_numbers() == {}


def test_with_no_list_nothing_changes(db, tmp_path):
    db.record_item_numbers({"gen-one": (FOLDER_NOW, 3)})

    give_back_the_names_in(tmp_path / "names_given_back.json", db)

    assert db.list_item_numbers() == {"gen-one": (FOLDER_NOW, 3)}
