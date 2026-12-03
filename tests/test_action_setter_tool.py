from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from app_support import wrong_actions
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from shared_ui.tick_control import TickControl

from origenerator import action_setter, config, gallery
from origenerator.action_setter_tool import (
    ON_ITS_OWN,
    AnswersTold,
    SetterHost,
    ThrownInto,
    asks_to_keep_going,
    the_setter_tool,
    waiting_folders,
)
from origenerator.db import Database, NewGeneration
from origenerator.gui.action_setter_window import ask_to_keep_going
from origenerator.item_actions import ItemActions, actions_of
from origenerator.media import ItemType, MediaType, ShownFile
from origenerator.output_places import OutputPlaces
from origenerator.sent_back import Returned, SentBack
from tests import gestures
from tests.media_files import write_mp4


def _a_finished_image(db, prompt_id: str, seed: int, prompt: str = "a red kite") -> None:
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="sdxl_t2i",
                         workflow_version="v1", seed=seed, workflow_json="{}",
                         params_json=json.dumps({"positive_prompt": prompt, "seed": seed})))
    db.update_generation(prompt_id, status="completed", thumbnail_path=f"{prompt_id}_thumb.jpg",
                         output_files=json.dumps([{"filename": f"{prompt_id}.png",
                                                   "subfolder": ""}]))


def _an_image_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 6)).save(path)


def _waiting(db, tmp_path, side=MediaType.IMAGE, first="", **kwargs):
    return waiting_folders(db, OutputPlaces.in_one_folder(tmp_path), side, first, **kwargs)


def _in_each(folders) -> list[list[str]]:
    return [[item["prompt_id"] for item in folder["items"]] for folder in folders]


def test_the_images_of_one_folder_wait_together_under_the_name_the_toc_gives_it(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_image(db, "gen-one", 1)
    _a_finished_image(db, "gen-two", 2)

    [folder] = _waiting(db, tmp_path)

    assert (folder["name"], sorted(_in_each([folder])[0])) == (
        gallery.folder_id(gallery.settings_folder_key(db.get_generation("gen-one"))),
        ["gen-one", "gen-two"])


def test_a_folder_waits_while_any_of_its_items_has_no_actions_and_shows_them_all(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_image(db, "gen-one", 1)
    _a_finished_image(db, "gen-two", 2)
    _a_finished_image(db, "all set", 3, "a blue kite")
    db.set_actions("gen-two", MediaType.IMAGE, ItemActions(("alpha",)))
    db.set_actions("all set", MediaType.IMAGE, ItemActions(("alpha",)))

    for prompt_id in ("gen-one", "gen-two", "all set"):
        _an_image_file(tmp_path / f"{prompt_id}.png")

    [folder] = _waiting(db, tmp_path)

    assert (sorted(_in_each([folder])[0]), sorted(Path(f.path).name for f in folder["shown"])) == (
        ["gen-one", "gen-two"], ["gen-one.png", "gen-two.png"])


def test_the_line_starts_with_the_folder_of_the_item_it_was_opened_on(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_image(db, "gen-one", 1)
    _a_finished_image(db, "gen-two", 2, "a blue kite")
    db.set_actions("gen-two", MediaType.IMAGE, ItemActions(("alpha",)))

    assert _in_each(_waiting(db, tmp_path, first="gen-two")) == [["gen-two"], ["gen-one"]], (
        "the user's ask: start with the item in front of them, then go on to the usual line")


def test_the_folder_it_was_opened_on_stands_in_the_line_once(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_image(db, "gen-one", 1)
    _a_finished_image(db, "gen-two", 2, "a blue kite")

    assert _in_each(_waiting(db, tmp_path, first="gen-two")) == [["gen-two"], ["gen-one"]]


def test_a_folder_carries_the_actions_its_items_share_and_none_when_they_differ(tmp_path):
    db = Database(tmp_path / "gallery.db")
    for prompt_id, seed, prompt in (("one", 1, "a red kite"), ("two", 2, "a red kite"),
                                    ("three", 3, "a blue kite"), ("four", 4, "a blue kite"),
                                    ("five", 5, "a blue kite")):
        _a_finished_image(db, prompt_id, seed, prompt)
    db.set_actions("two", MediaType.IMAGE, ItemActions((), ("first box",)))
    db.set_actions("three", MediaType.IMAGE, ItemActions(("alpha",)))
    db.set_actions("four", MediaType.IMAGE, ItemActions(("beta",)))

    assert sorted((sorted(_in_each([folder])[0]), folder["actions"])
                  for folder in _waiting(db, tmp_path)) == [
        (["five", "four", "three"], None), (["one", "two"], ItemActions((), ("first box",)))]


def test_each_answer_is_saved_and_then_told_to_whoever_asked_to_hear_it(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_image(db, "gen-one", 1)
    heard = []
    store = AnswersTold(db, lambda prompt_id, side, item_actions: heard.append(
        (prompt_id, side, item_actions, actions_of(db.get_generation(prompt_id), side))))

    store.set_actions("gen-one", MediaType.IMAGE, ItemActions(("alpha",), ("first box",)))

    assert heard == [("gen-one", MediaType.IMAGE, ItemActions(("alpha",), ("first box",)),
                      ItemActions(("alpha",), ("first box",)))]



def test_an_answer_taken_back_is_told_too(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_image(db, "gen-one", 1)
    heard = []
    store = AnswersTold(db, lambda prompt_id, side, item_actions: heard.append(
        (prompt_id, item_actions, actions_of(db.get_generation(prompt_id), side))))

    store.put_back(MediaType.IMAGE, store.set_actions("gen-one", MediaType.IMAGE,
                                                      ItemActions(("alpha",))))

    assert heard[-1] == ("gen-one", None, ItemActions())

def _a_finished_video(db, prompt_id: str, *, made_from: str | None = None,
                      workflow: str = "wan22_i2v") -> None:
    params = {"positive_prompt": f"{prompt_id} flies", "noise_seed": 3}
    if made_from:
        params["input_image"] = f"{made_from}.png"
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name=workflow,
                         workflow_version="v1", workflow_json="{}",
                         params_json=json.dumps(params)))
    db.update_generation(prompt_id, status="completed", thumbnail_path=f"{prompt_id}_thumb.jpg",
                         output_files=json.dumps([{"filename": f"{prompt_id}.mp4",
                                                   "subfolder": ""}]))


def test_a_video_made_from_no_image_waits_among_the_images_shown_by_its_first_frame(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_video(db, "vid")
    write_mp4(tmp_path / "vid.mp4")

    [folder] = _waiting(db, tmp_path)

    assert (_in_each([folder]), folder["shown"]) == (
        [["vid"]], [ShownFile("vid_thumb.jpg", MediaType.IMAGE, "vid_thumb.jpg")])


def test_opened_on_an_item_it_asks_whether_to_go_on_and_opened_on_its_own_it_never_does():
    assert (asks_to_keep_going("first"), asks_to_keep_going("")) == (ask_to_keep_going, None)


def test_a_video_said_to_have_the_wrong_actions_comes_first_in_the_line(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_video(db, "said")
    _a_finished_video(db, "favorite")
    db.set_generation_favorite("favorite", True)
    db.set_actions("said", MediaType.VIDEO, ItemActions(("beta",)))
    wrong_actions.say(tmp_path, tmp_path / "said.mp4")

    waiting = _waiting(db, tmp_path, MediaType.VIDEO,
                       returned=Returned(SentBack(tmp_path / "sent_back.json"), tmp_path))

    assert _in_each(waiting) == [["said"], ["favorite"]]


def test_an_item_sent_back_leaves_the_list_once_it_has_its_actions_again(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_video(db, "vid")
    kept = SentBack(tmp_path / "sent_back.json")
    kept.add(("vid",))
    db.set_actions("vid", MediaType.VIDEO, ItemActions(("beta",)))
    db.set_actions("vid", MediaType.IMAGE, ItemActions(("alpha",)))

    _waiting(db, tmp_path, MediaType.VIDEO, returned=Returned(kept, tmp_path))

    assert kept.ids() == ()


def test_each_item_in_line_says_which_item_is_shown_for_it(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_video(db, "vid")

    [folder] = _waiting(db, tmp_path, MediaType.VIDEO)

    assert folder["items"][0]["shown_id"] == "vid"


def test_a_trashed_item_goes_the_way_the_gallery_deletes_and_comes_back_as_it_restores(
        tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_image(db, "gen-one", 1)
    deleted, restored = [], []
    rubbish = ThrownInto(db, deleted.extend, restored.extend)

    rubbish.away("gen-one")
    rubbish.away("never-made")
    rubbish.back("gen-one")

    assert ([row["prompt_id"] for row in deleted], restored) == (["gen-one"], ["gen-one"])


def test_while_the_tool_is_open_its_listener_is_the_only_one_on_the_computer_that_hears(monkeypatch):
    made = []

    class _Hearing:
        def __init__(self, phrases, **kwargs):
            made.append(kwargs)
            self.said = SimpleNamespace(connect=lambda slot: None)

        def start(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr("origenerator.voice.hearing.Hearing", _Hearing)
    window = SimpleNamespace(words={"alpha"}, hear=lambda said: None,
                             closed=SimpleNamespace(connect=lambda slot: None))

    ON_ITS_OWN.listen(window)

    assert [kwargs.get("listens_alone") for kwargs in made] == [True]


def test_a_video_waiting_is_shown_by_its_own_file_playing_rather_than_its_thumbnail(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_video(db, "vid")
    write_mp4(tmp_path / "vid.mp4")

    [folder] = _waiting(db, tmp_path, MediaType.VIDEO)

    assert folder["shown"] == [
        ShownFile(str(tmp_path / "vid.mp4"), MediaType.VIDEO, "vid_thumb.jpg")]


def test_esc_in_the_tool_asks_whatever_opened_it_to_pause_or_play_everything(
        tmp_path, monkeypatch, qtbot):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "gallery.db")
    _a_finished_image(Database(config.DB_PATH), "gen-one", 1)
    asked = []
    window = the_setter_tool(host=SetterHost(lambda _db: None, lambda _window: None,
                                             lambda: asked.append("pause or play")))
    qtbot.addWidget(window)
    window.show()
    window.activateWindow()
    QTest.qWaitForWindowActive(window)

    gestures.press_key(window, Qt.Key.Key_Escape)

    assert asked == ["pause or play"]


def test_the_flicks_wait_in_a_line_of_their_own_and_the_videos_in_theirs(tmp_path):
    db = Database(tmp_path / "gallery.db")
    _a_finished_video(db, "vid")
    _a_finished_video(db, "loop", workflow="wan22_flf2v_loop")
    for made in ("vid", "loop"):
        write_mp4(tmp_path / f"{made}.mp4")

    assert (_in_each(_waiting(db, tmp_path, ItemType.VIDEO)),
            _in_each(_waiting(db, tmp_path, ItemType.FLICK))) == ([["vid"]], [["loop"]])


def test_with_nothing_waiting_the_tool_says_so_in_the_word_for_its_type_of_item(
        tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "gallery.db")

    assert [the_setter_tool(item_type) for item_type in ItemType] == [
        "Every image already has its actions.", "Every video already has its actions.",
        "Every flick already has its actions."]


def test_the_tool_for_flicks_offers_no_finale_checkbox_and_the_one_for_videos_does(
        tmp_path, monkeypatch, qtbot):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "gallery.db")
    _a_finished_video(Database(config.DB_PATH), "vid")
    _a_finished_video(Database(config.DB_PATH), "loop", workflow="wan22_flf2v_loop")
    offered = []
    for item_type in (ItemType.FLICK, ItemType.VIDEO):
        window = the_setter_tool(item_type)
        qtbot.addWidget(window)
        offered.append([box.text() for box in window.findChildren(TickControl)])

    assert offered == [[], ["third box"]]


def test_the_files_of_the_items_waiting_are_found_by_listing_each_folder_once(
        tmp_path, monkeypatch):
    db = Database(tmp_path / "gallery.db")
    for n in range(4):
        _a_finished_image(db, f"gen-{n}", n)
    asked_one_by_one = []
    real_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file",
                        lambda path: asked_one_by_one.append(path) or real_is_file(path))

    _waiting(db, tmp_path)

    assert [path for path in asked_one_by_one if tmp_path in path.parents] == []


def test_opening_the_tool_reads_the_library_once_and_works_out_who_holds_actions_once(
        tmp_path, monkeypatch):
    db = Database(tmp_path / "gallery.db")
    _a_finished_image(db, "gen-one", 1)
    _a_finished_image(db, "gen-two", 2)
    asked = []
    real_listing, real_holders = db.list_generations, action_setter.holders
    monkeypatch.setattr(db, "list_generations",
                        lambda *args, **kwargs: asked.append("listed") or real_listing(
                            *args, **kwargs))
    monkeypatch.setattr(action_setter, "holders",
                        lambda *args: asked.append("held") or real_holders(*args))

    _waiting(db, tmp_path)

    assert sorted(asked) == ["held", "listed"]
