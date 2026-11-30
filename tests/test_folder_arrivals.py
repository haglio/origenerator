from __future__ import annotations

from origenerator.folder_arrivals import arrivals_in


def _item(number: int, *, favorite: bool = False, status: str = "completed") -> dict:
    return {"id": number, "prompt_id": f"p{number}", "favorite": 1 if favorite else 0,
            "status": status, "output_files": "[]" if status != "completed"
            else f'["item_{number}.png"]'}


def _favorite_from(mark: int | None) -> dict:
    return {"favorite": True, "favorite_after_id": mark, "enhance_after_id": None}


def _enhancing_from(mark: int | None) -> dict:
    return {"favorite": False, "favorite_after_id": None, "enhance_after_id": mark}


def _every_one(_key, _row) -> bool:
    return True


def test_an_item_that_arrives_in_a_favorite_folder_is_made_a_favorite_and_the_mark_moves_past_it():
    found = arrivals_in({"leaf": [_item(3), _item(5)]}, {"leaf": _favorite_from(4)},
                        would_enhance=_every_one)

    assert found.to_favorite == ["p5"]
    assert found.marks == {"leaf": (5, None)}


def test_an_item_waiting_to_be_made_is_made_a_favorite_as_it_arrives():
    found = arrivals_in({"leaf": [_item(5, status="pending")]}, {"leaf": _favorite_from(4)},
                        would_enhance=_every_one)

    assert found.to_favorite == ["p5"]


def test_an_item_taken_out_of_favorites_after_its_folder_made_it_one_is_left_out():
    found = arrivals_in({"leaf": [_item(3), _item(4)]}, {"leaf": _favorite_from(4)},
                        would_enhance=_every_one)

    assert found == arrivals_in({}, {}, would_enhance=_every_one)


def test_an_arrival_that_already_is_a_favorite_only_moves_the_mark():
    found = arrivals_in({"leaf": [_item(5, favorite=True)]}, {"leaf": _favorite_from(4)},
                        would_enhance=_every_one)

    assert (found.to_favorite, found.marks) == ([], {"leaf": (5, None)})


def test_a_folder_made_a_favorite_before_folders_favorited_their_items_favorites_nothing_on_its_own():
    found = arrivals_in({"leaf": [_item(5)]}, {"leaf": _favorite_from(None)},
                        would_enhance=_every_one)

    assert (found.to_favorite, found.marks) == ([], {})


def test_a_finished_image_that_arrives_where_enhance_is_on_is_enhanced():
    found = arrivals_in({"leaf": [_item(3), _item(5)]}, {"leaf": _enhancing_from(4)},
                        would_enhance=_every_one)

    assert [row["prompt_id"] for row in found.to_enhance["leaf"]] == ["p5"]
    assert found.marks == {"leaf": (None, 5)}


def test_enhance_passes_over_what_it_would_not_enhance():
    found = arrivals_in({"leaf": [_item(5)]}, {"leaf": _enhancing_from(4)},
                        would_enhance=lambda _key, _row: False)

    assert (found.to_enhance, found.marks) == ({}, {"leaf": (None, 5)})


def test_enhance_waits_on_an_item_still_being_made_and_comes_back_to_it():
    leaves = {"leaf": [_item(5, status="pending"), _item(6)]}

    found = arrivals_in(leaves, {"leaf": _enhancing_from(4)}, would_enhance=_every_one)
    assert ([row["prompt_id"] for row in found.to_enhance["leaf"]], found.marks) == (["p6"], {})

    leaves["leaf"][0] = _item(5)
    found = arrivals_in(leaves, {"leaf": _enhancing_from(4)}, would_enhance=_every_one)
    assert [row["prompt_id"] for row in found.to_enhance["leaf"]] == ["p5", "p6"]
    assert found.marks == {"leaf": (None, 6)}


def test_a_folder_with_both_switches_on_moves_both_marks():
    found = arrivals_in({"leaf": [_item(5)]},
                        {"leaf": {"favorite": True, "favorite_after_id": 4,
                                  "enhance_after_id": 2}},
                        would_enhance=_every_one)

    assert found.marks == {"leaf": (5, 5)}


def test_a_folder_with_its_switches_off_is_left_alone():
    found = arrivals_in({"leaf": [_item(5)]},
                        {"leaf": {"favorite": False, "favorite_after_id": None,
                                  "enhance_after_id": None}},
                        would_enhance=_every_one)

    assert found == arrivals_in({}, {}, would_enhance=_every_one)


def test_a_folder_made_a_favorite_before_folders_favorited_their_items_favorites_them_all_once_taken_up():
    leaves = {"leaf": [_item(3), _item(5, favorite=True), _item(4)]}

    found = arrivals_in(leaves, {"leaf": _favorite_from(None)}, would_enhance=_every_one,
                        older_favorites=True)

    assert (sorted(found.to_favorite), found.marks) == (["p3", "p4"], {"leaf": (5, None)})
