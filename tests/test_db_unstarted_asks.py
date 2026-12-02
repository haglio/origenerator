from origenerator.db import Database


def test_an_ask_is_still_there_when_the_library_is_opened_again(tmp_path):
    Database(tmp_path / "test.db").record_unstarted("combine", {"image_id": "img"})

    kept = Database(tmp_path / "test.db").unstarted("combine")

    assert [asked for _number, asked in kept] == [{"image_id": "img"}]


def test_an_ask_that_was_dealt_with_is_forgotten(tmp_path):
    db = Database(tmp_path / "test.db")
    first = db.record_unstarted("combine", {"image_id": "one"})
    db.record_unstarted("combine", {"image_id": "two"})

    db.forget_unstarted(first)

    assert [asked["image_id"] for _number, asked in db.unstarted("combine")] == ["two"]


def test_asks_come_back_in_the_order_they_were_made_and_only_of_their_kind(tmp_path):
    db = Database(tmp_path / "test.db")
    for image_id in ("one", "two", "three"):
        db.record_unstarted("combine", {"image_id": image_id})
    db.record_unstarted("request", {"prompt_id": "elsewhere"})

    assert [asked["image_id"] for _number, asked in db.unstarted("combine")] == [
        "one", "two", "three"]
