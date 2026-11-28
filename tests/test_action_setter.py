from __future__ import annotations

import json

from origenerator.action_setter import Locks, SetterSession, waiting
from origenerator.gallery.enhance import enhance_file_stem
from origenerator.generation_state import GenerationSource
from origenerator.item_actions import ItemActions, stored
from origenerator.media import ItemType, MediaType
from tests.action_store import ActionStore

_SET = ItemActions(("alpha", "beta"), ("first box",))


def _items(*prompt_ids, before=None):
    return [_folder(prompt_id, {"prompt_id": prompt_id, "actions": before})
            for prompt_id in prompt_ids]


def _folder(key, *items):
    return {"key": key, "items": list(items)}


def test_a_press_saves_its_actions_on_every_item_in_the_folder_on_screen(db):
    store = ActionStore(db, items=("waiting", "next"), had={"set before": ItemActions(("gamma",))})
    session = SetterSession([_folder("folder", {"prompt_id": "waiting"},
                                     {"prompt_id": "set before"}), *_items("next")],
                            store, MediaType.IMAGE)

    session.set_as("two", _SET)
    session.undo()

    assert store.item_actions == {"set before": ItemActions(("gamma",))}
    assert (session.current["key"], session.remaining) == ("folder", 2)


def test_a_press_saves_its_actions_on_the_item_on_screen_and_the_next_one_comes_up(db):
    store = ActionStore(db, items=("first", "second"))
    session = SetterSession(_items("first", "second"), store, MediaType.IMAGE)

    session.set_as("two", _SET)

    assert (store.item_actions, store.sides) == (
        {"first": _SET}, [MediaType.IMAGE])
    assert (session.current["key"], session.remaining) == ("second", 1)


def test_a_press_with_nothing_on_screen_does_nothing(db):
    store = ActionStore(db, MediaType.VIDEO)
    session = SetterSession([], store, MediaType.VIDEO)

    session.set_as("two", _SET)

    assert (store.item_actions, session.current) == ({}, None)


def test_skipping_sends_the_item_to_the_back_of_the_line_without_actions(db):
    store = ActionStore(db, items=("first", "second"))
    session = SetterSession(_items("first", "second"), store, MediaType.IMAGE)

    session.skip()

    assert store.item_actions == {}
    assert (session.current["key"], session.remaining) == ("second", 2)


def test_undo_puts_back_every_action_the_press_replaced_and_puts_the_item_on_screen_again(db):
    before = ItemActions(("gamma",))
    store = ActionStore(db, items=("second",), had={"first": before})
    session = SetterSession(_items("first", "second"), store, MediaType.IMAGE)
    session.set_as("two", _SET)

    session.undo()

    assert store.item_actions == {"first": before}
    assert (session.current["key"], session.remaining) == ("first", 2)


def test_undo_takes_an_item_nobody_had_given_actions_back_to_none(db):
    store = ActionStore(db, MediaType.VIDEO, items=("first",))
    session = SetterSession(_items("first"), store, MediaType.VIDEO)
    session.set_as("two", _SET)

    session.undo()

    assert (store.item_actions, store.sides) == ({}, [MediaType.VIDEO] * 2)


def test_undo_with_nothing_pressed_yet_changes_nothing(db):
    store = ActionStore(db, items=("first",))
    session = SetterSession(_items("first"), store, MediaType.IMAGE)

    session.undo()

    assert (store.item_actions, session.current["key"]) == ({}, "first")


def test_the_session_says_what_the_last_press_was_and_whether_it_can_be_undone(db):
    session = SetterSession(_items("first", "second"), ActionStore(db), MediaType.IMAGE)
    before = (session.last, session.can_undo)

    session.set_as("two", _SET)
    after = (session.last, session.can_undo)
    session.undo()

    assert (before, after, (session.last, session.can_undo)) == (
        (None, False), (("two", _SET), True), (None, False))


class _Bin:
    def __init__(self):
        self.thrown = []

    def away(self, prompt_id):
        self.thrown.append(prompt_id)

    def back(self, prompt_id):
        self.thrown.remove(prompt_id)


def test_trash_throws_the_item_on_screen_away_and_the_next_one_comes_up(db):
    rubbish = _Bin()
    session = SetterSession(_items("first", "second"), ActionStore(db), MediaType.IMAGE, rubbish)

    session.trash()

    assert (rubbish.thrown, session.current["key"], session.remaining) == (
        ["first"], "second", 1)


def test_trash_throws_away_every_item_in_the_folder_each_as_it_is_shown(db):
    rubbish = _Bin()
    session = SetterSession([_folder("folder", {"prompt_id": "frame", "shown_id": "video"},
                                     {"prompt_id": "image"})],
                            ActionStore(db), MediaType.IMAGE, rubbish)

    session.trash()

    assert rubbish.thrown == ["video", "image"]


def test_undo_brings_a_trashed_item_back_and_puts_it_on_screen_again(db):
    rubbish = _Bin()
    store = ActionStore(db, items=("first", "second"))
    session = SetterSession(_items("first", "second"), store, MediaType.IMAGE, rubbish)
    session.trash()

    session.undo()

    assert (rubbish.thrown, store.item_actions, session.current["key"], session.remaining) == (
        [], {}, "first", 2)


def test_same_as_last_goes_by_the_last_press_past_an_item_trashed_since(db):
    session = SetterSession(_items("first", "second", "third"), ActionStore(db), MediaType.IMAGE,
                            _Bin())
    session.set_as("two", _SET)

    session.trash()

    assert (session.last, session.can_undo) == (("two", _SET), True)


def test_with_no_trash_to_throw_into_nothing_is_thrown_away(db):
    session = SetterSession(_items("first"), ActionStore(db), MediaType.IMAGE)

    session.trash()

    assert (session.current["key"], session.can_undo) == ("first", False)


def test_locks_hold_each_checkbox_as_it_was_left_until_they_are_let_go(tmp_path):
    path = tmp_path / "locks.json"
    Locks(path).hold(MediaType.IMAGE, "first box", True)
    Locks(path).hold(MediaType.VIDEO, "third box", False)

    held = Locks(path)
    before = (held.held(MediaType.IMAGE), held.held(MediaType.VIDEO))
    held.let_go(MediaType.IMAGE, "first box")

    assert before == ({"first box": True}, {"third box": False})
    assert Locks(path).held(MediaType.IMAGE) == {}


def test_locks_that_cannot_be_read_hold_nothing(tmp_path):
    path = tmp_path / "locks.json"
    path.write_text("not json", encoding="utf-8")

    assert Locks(path).held(MediaType.IMAGE) == {}


def _row(prompt_id, filename, *, created="2026-01-01 00:00:00", item_actions=None, **extra):
    files = [{"filename": filename, "subfolder": "", "type": "output"}] if filename else []
    actions, checked = stored(item_actions) if item_actions is not None else (None, None)
    return {
        "prompt_id": prompt_id, "workflow_name": "sdxl_t2i", "workflow_version": "v001",
        "status": "completed", "params_json": "{}",
        "output_files": json.dumps(files) if files else None, "created_at": created,
        "image_actions": actions, "image_checked": checked,
        "video_actions": actions, "video_checked": checked, **extra,
    }


def _ids(waiting_now):
    return [entry.holder["prompt_id"] for entry in waiting_now]


def test_only_finished_images_with_no_actions_yet_wait_for_their_actions():
    rows = [
        _row("image", "scene_00001_.png"),
        _row("given actions", "scene_00002_.png", item_actions=ItemActions(("alpha",))),
        _row("checked only", "scene_00005_.png", item_actions=ItemActions((), ("first box",))),
        _row("no-file", None),
    ]

    assert _ids(waiting(rows, MediaType.IMAGE)) == ["image", "checked only"]


def test_a_video_made_from_no_image_waits_among_the_images_as_itself():
    rows = [_row("made from words", "words_00001_.mp4"),
            _row("given actions", "words_00002_.mp4", item_actions=ItemActions(("alpha",)))]

    [entry] = waiting(rows, MediaType.IMAGE)

    assert (entry.holder["prompt_id"], entry.shown["prompt_id"]) == (
        "made from words", "made from words")


def test_a_video_made_from_an_image_leaves_its_image_actions_to_that_image():
    rows = [_row("image", "scene_00001_.png", item_actions=ItemActions(("alpha",))),
            _row("video", "video_00001_.mp4", params_json=json.dumps(
                {"input_image": "scene_00001_.png"}))]

    assert _ids(waiting(rows, MediaType.IMAGE)) == []


def test_a_video_brought_in_waits_among_the_images_to_be_saved_on_the_frame_taken_from_it():
    frame = _row("frame", "frame_00001_.png", source=GenerationSource.STARTING_FRAME)
    video = _row("theirs", "theirs_00001_.mp4", source=GenerationSource.OUTSIDE,
                 params_json=json.dumps({"input_image": "frame_00001_.png"}))

    [entry] = waiting([frame, video], MediaType.IMAGE)

    assert (entry.holder["prompt_id"], entry.shown["prompt_id"]) == ("frame", "theirs")


def test_only_finished_videos_with_no_actions_yet_wait_for_their_actions():
    rows = [
        _row("video", "scene_00001_.mp4"),
        _row("given actions", "scene_00002_.mp4", item_actions=ItemActions(("alpha",))),
        _row("image", "scene_00003_.png"),
    ]

    assert _ids(waiting(rows, MediaType.VIDEO)) == ["video"]


def test_an_enhancement_waiting_to_be_folded_is_not_a_second_image_to_label():
    rows = [
        _row("image", "scene_00001_.png"),
        _row("its-better-version", f"{enhance_file_stem()}_00001_.png"),
    ]

    assert _ids(waiting(rows, MediaType.IMAGE)) == ["image"]


def test_the_favorites_come_first_and_each_half_runs_newest_backwards():
    rows = [
        _row("plain-old", "a_00001_.png", created="2026-01-01 00:00:00"),
        _row("favorite-old", "b_00001_.png", created="2026-01-02 00:00:00", favorite=1),
        _row("plain-new", "c_00001_.png", created="2026-01-03 00:00:00"),
        _row("favorite-new", "d_00001_.png", created="2026-01-04 00:00:00", favorite=1),
    ]

    assert _ids(waiting(rows, MediaType.IMAGE)) == [
        "favorite-new", "favorite-old", "plain-new", "plain-old"]


def _made_from(prompt_id, workflow, start_file):
    return _row(prompt_id, f"{prompt_id}_00001_.mp4", workflow_name=workflow,
                params_json=json.dumps({"input_image": start_file}))


def test_the_starting_frames_of_flicks_come_before_the_other_images_favorites_first_in_each():
    rows = [
        _row("plain-new", "a_00001_.png", created="2026-01-05 00:00:00"),
        _row("start-old", "b_00001_.png", created="2026-01-01 00:00:00"),
        _row("start-new", "c_00001_.png", created="2026-01-03 00:00:00"),
        _row("favorite-plain", "d_00001_.png", created="2026-01-06 00:00:00", favorite=1),
        _row("favorite-start", "e_00001_.png", created="2026-01-02 00:00:00", favorite=1),
        _made_from("flick-one", "wan22_flf2v_loop", "b_00001_.png"),
        _made_from("flick-two", "wan22_flf2v_loop", "c_00001_.png"),
        _made_from("flick-three", "wan22_flf2v_loop", "e_00001_.png"),
        _made_from("not-a-flick", "wan22_i2v", "a_00001_.png"),
    ]

    assert _ids(waiting(rows, MediaType.IMAGE)) == [
        "favorite-start", "start-new", "start-old", "favorite-plain", "plain-new"]


def test_a_flick_made_from_no_image_waits_among_the_starting_frames_of_flicks():
    rows = [_row("plain-new", "a_00001_.png", created="2026-01-05 00:00:00"),
            _row("flick", "words_00001_.mp4", workflow_name="wan22_flf2v_loop",
                 created="2026-01-01 00:00:00")]

    assert _ids(waiting(rows, MediaType.IMAGE)) == ["flick", "plain-new"]


def test_the_flicks_starting_frames_do_not_go_first_in_the_setter_tool_for_flicks():
    rows = [_row("flick-new", "a_00001_.mp4", workflow_name="wan22_flf2v_loop",
                 created="2026-01-05 00:00:00"),
            _row("flick-old", "b_00001_.mp4", workflow_name="wan22_flf2v_loop",
                 created="2026-01-01 00:00:00")]

    assert _ids(waiting(rows, ItemType.FLICK)) == ["flick-new", "flick-old"]


def test_items_sent_back_for_their_actions_come_first_in_the_order_they_were_sent():
    rows = [
        _row("plain-old", "a_00001_.png", created="2026-01-01 00:00:00"),
        _row("favorite", "b_00001_.png", created="2026-01-02 00:00:00", favorite=1),
        _row("plain-new", "c_00001_.png", created="2026-01-03 00:00:00"),
    ]

    assert _ids(waiting(rows, MediaType.IMAGE, sent_back=("plain-old", "gone", "plain-new"))) == [
        "plain-old", "plain-new", "favorite"]
