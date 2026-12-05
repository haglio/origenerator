from __future__ import annotations

import logging
import threading

import shiboken6
from PySide6.QtWidgets import QWidget

from origenerator import collection_notes, config
from origenerator.collection_notes import CollectionNotes
from origenerator.db import Database, NewGeneration, NewRequest
from origenerator.db_requests import Turn
from origenerator.graphics_card import Waited, leave_the_graphics_card
from origenerator.gui.request_answering import RequestAnswerer
from origenerator.prompt_edit import ADD, REWRITTEN, TOO_BUSY, PromptRevision, unanswered
from origenerator.queue_line import ModelHold
from tests.waiting import until


class _Jobs:
    def __init__(self):
        self.let_go = 0
        self.model_hold = ModelHold(self._count)

    def _count(self):
        self.let_go += 1


_THE_REVISION = PromptRevision("a lantern", "", "a lit lantern", "", "lit", ADD, REWRITTEN)
_A_CLIENT = object()


def _answerer(qtbot, tmp_path, *, work_out, wait=lambda comfyui, holder, **settings: True,
              client=_A_CLIENT, **stand_ins):
    db = Database(tmp_path / "t.db")
    jobs = stand_ins.pop("jobs", _Jobs())
    parent = QWidget()
    qtbot.addWidget(parent)
    answerer = RequestAnswerer(db, jobs, client, notes_path=tmp_path / "notes.json",
                               work_out=work_out, wait_for_the_graphics_card=wait, parent=parent,
                               leave_the_graphics_card=stand_ins.pop("leave_the_graphics_card", lambda: None),
                               has_loaded=stand_ins.pop("has_loaded", lambda: True), **stand_ins)
    return answerer, db, jobs, parent


def test_the_model_is_asked_off_the_ui_thread_with_the_items_exchange_and_the_notes(
        qtbot, tmp_path):
    seen = {}

    def work_out(positive, negative, words, **known):
        seen.update(thread=threading.current_thread(), exchange=known["exchange"], notes=known["notes"],
                    asked=(positive, negative, words))
        return _THE_REVISION

    answerer, db, jobs, parent = _answerer(qtbot, tmp_path, work_out=work_out)
    db.record_request(NewRequest(prompt_id="g1", source_prompt_id="src", heard="", asked="a hat"))
    db.requests.record_turns("g1", [("a hat", "Gave her a hat.")])
    collection_notes.write(tmp_path / "notes.json", CollectionNotes(
        prompt_count=3, batches=1, batch_notes=["a note"], patterns="the patterns"))
    answers = []

    answerer.ask("g1", ("a woman, a hat", "blurry"), "no hat", owner=parent, then=answers.append)

    assert jobs.model_hold
    until(lambda: answers == [_THE_REVISION])
    assert seen["asked"] == ("a woman, a hat", "blurry", "no hat")
    assert [(turn.said, turn.answered) for turn in seen["exchange"]] == [("a hat", "Gave her a hat.")]
    assert seen["notes"].patterns == "the patterns"
    assert seen["thread"] is not threading.main_thread(), (
        "a finished request can be a call to the local LLM, and a second of network wait on the "
        "window's thread is a second of frozen slideshow, at the one moment the app must not "
        "stutter")
    assert jobs.let_go == 1


def test_what_was_asked_since_the_item_was_shown_follows_its_saved_exchange(qtbot, tmp_path):
    seen = {}

    def work_out(positive, negative, words, **known):
        seen.update(exchange=known["exchange"])
        return _THE_REVISION

    answerer, db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=work_out)
    db.record_request(NewRequest(prompt_id="g1", source_prompt_id="src", heard="", asked="a hat"))
    db.requests.record_turns("g1", [("a hat", "Gave her a hat.")])
    answers = []

    answerer.ask("g1", ("a woman, a hat, a scarf", "blurry"), "no scarf",
                 since=[Turn("a scarf", "Gave her a scarf.")], owner=parent, then=answers.append)

    until(lambda: answers == [_THE_REVISION])
    assert [(turn.said, turn.answered) for turn in seen["exchange"]] == [
        ("a hat", "Gave her a hat."), ("a scarf", "Gave her a scarf.")]


def test_an_item_nothing_was_asked_of_starts_with_no_exchange(qtbot, tmp_path):
    seen = {}

    def work_out(positive, negative, words, **known):
        seen.update(exchange=known["exchange"], notes=known["notes"], examples=known["examples"])
        return _THE_REVISION

    answerer, _db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=work_out)
    answers = []

    answerer.ask("fresh", ("a woman", ""), "a hat", owner=parent, then=answers.append)

    until(lambda: answers == [_THE_REVISION])
    assert seen == {"exchange": [], "notes": None, "examples": []}


def test_his_own_prompts_that_touch_the_request_are_gathered_newest_first_for_the_model(
        qtbot, tmp_path):
    seen = {}

    def work_out(positive, negative, words, **known):
        seen["examples"] = known["examples"]
        return _THE_REVISION

    answerer, db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=work_out)
    for pid, prompt, negative in (("g1", "a dog on a park bench, wagging tail", "blurry, cats"),
                                  ("g2", "a cat on a windowsill", ""),
                                  ("g3", "two dogs chasing a stick, wagging tails", None)):
        db.insert_generation(NewGeneration(prompt_id=pid, workflow_name="sdxl_t2i", workflow_version="v002",
                             positive_prompt=prompt, negative_prompt=negative, params_json="{}",
                             workflow_json="{}", source="generated"))
    answers = []

    answerer.ask("fresh", ("a woman", ""), "add a dog", owner=parent, then=answers.append)

    until(lambda: answers == [_THE_REVISION])
    assert seen["examples"] == [("two dogs chasing a stick, wagging tails", ""),
                                ("a dog on a park bench, wagging tail", "blurry, cats")]


def test_every_prompt_of_his_goes_along_for_the_way_he_adds_a_thing(qtbot, tmp_path):
    seen = {}

    def work_out(positive, negative, words, **known):
        seen["his_prompts"] = known["his_prompts"]
        return _THE_REVISION

    answerer, db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=work_out)
    scenes = ("a park, a bench, autumn", "a sofa, a lamp, evening", "a beach, a pier, noon")
    for number, prompt in enumerate([*scenes, *(f"{scene}, a dog, wagging tail" for scene in scenes)]):
        pid = f"g{number}"
        db.insert_generation(NewGeneration(prompt_id=pid, workflow_name="sdxl_t2i", workflow_version="v002",
                             positive_prompt=prompt, negative_prompt="blurry, cats", params_json="{}",
                             workflow_json="{}", source="generated"))
    answers = []

    answerer.ask("fresh", ("a woman", ""), "add a dog", owner=parent, then=answers.append)

    until(lambda: answers == [_THE_REVISION])
    assert seen["his_prompts"] == tuple(
        (prompt, "blurry, cats")
        for prompt in [*scenes, *(f"{scene}, a dog, wagging tail" for scene in scenes)])


def test_the_line_is_let_go_even_when_the_one_who_asked_is_gone(qtbot, tmp_path):
    answerer, _db, jobs, _parent = _answerer(
        qtbot, tmp_path, work_out=lambda *args, **settings: _THE_REVISION)
    owner = QWidget()
    answers = []
    answerer.ask("g1", ("a woman", ""), "a hat", owner=owner, then=answers.append)
    owner.deleteLater()
    shiboken6.delete(owner)

    qtbot.waitUntil(lambda: jobs.let_go == 1, timeout=5000)

    assert answers == []


def test_a_comfyui_that_stays_busy_answers_that_what_the_model_needs_is_too_busy_and_why(
        qtbot, tmp_path):
    def never(*args, **settings):
        raise AssertionError("the model was asked")

    answerer, _db, _jobs, parent = _answerer(
        qtbot, tmp_path, work_out=never,
        wait=lambda comfyui, holder, **settings: Waited(False, "ComfyUI is still making something"))
    answers = []

    answerer.ask("g1", ("a woman, a hat, soft light", "blurry"), "no hat", owner=parent,
                 then=answers.append)

    qtbot.waitUntil(lambda: bool(answers), timeout=5000)
    assert (answers[0].positive, answers[0].negative) == ("a woman, a hat, soft light", "blurry")
    assert answers[0].answer == f"{TOO_BUSY} ComfyUI is still making something."


def test_with_no_comfyui_the_card_is_not_waited_for(qtbot, tmp_path):
    def never_wait(comfyui, holder, **settings):
        raise AssertionError("waited")

    answerer, _db, _jobs, parent = _answerer(
        qtbot, tmp_path, work_out=lambda *args, **settings: _THE_REVISION, wait=never_wait,
        client=None)
    answers = []

    answerer.ask("g1", ("a woman", ""), "a hat", owner=parent, then=answers.append)

    until(lambda: answers == [_THE_REVISION])


def test_a_failure_answers_with_nothing_and_logs_only_its_kind(qtbot, tmp_path, caplog):
    def boom(positive, negative, words, **settings):
        raise ValueError(f"cannot read {positive!r} or {negative!r} for {words!r}")

    answerer, _db, jobs, parent = _answerer(qtbot, tmp_path, work_out=boom)
    answers = []

    with caplog.at_level(logging.INFO, logger="origenerator.gui.request_answering"):
        answerer.ask("g1", ("gamma form, an example lantern", "example flaws"), "no example lantern",
                     owner=parent, then=answers.append)
        qtbot.waitUntil(lambda: answers == [None], timeout=5000)

    assert caplog.messages[0] == "Could not work out a request (ValueError)"
    assert jobs.let_go == 1


def _how_it_ended(qtbot, tmp_path, caplog, **stand_ins):
    ticks = iter([100.0, 112.5])
    answerer, _db, _jobs, parent = _answerer(qtbot, tmp_path, clock=lambda: next(ticks),
                                             **stand_ins)
    with caplog.at_level(logging.INFO, logger="origenerator.gui.request_answering"):
        _answered(qtbot, answerer, parent, "no example lantern")
    return caplog.messages[-1]


def test_a_request_the_model_answered_is_logged_with_the_seconds_it_took(qtbot, tmp_path, caplog):
    assert _how_it_ended(qtbot, tmp_path, caplog, work_out=_the_revision) == (
        "A Request was answered by the model in 12.5 s")


def test_a_request_the_model_gave_no_answer_to_is_logged_with_the_seconds_it_took(
        qtbot, tmp_path, caplog):
    def no_answer(*_args, **_known):
        raise TimeoutError("an example lantern")

    assert _how_it_ended(qtbot, tmp_path, caplog, work_out=no_answer) == (
        "The model gave no answer to a Request in 12.5 s")


def test_a_request_whose_model_stopped_short_is_logged_as_unanswered(qtbot, tmp_path, caplog):
    def stopped_short(positive, negative, words, **_known):
        return unanswered("a lantern", "", "more example lanterns")

    assert _how_it_ended(qtbot, tmp_path, caplog, work_out=stopped_short) == (
        "The model gave no answer to a Request in 12.5 s")


def test_a_request_with_no_graphics_card_is_logged_with_the_seconds_it_took(qtbot, tmp_path, caplog):
    assert _how_it_ended(qtbot, tmp_path, caplog, work_out=None,
                         wait=lambda comfyui, holder, **settings: False) == (
        "A Request could not get the graphics card in 12.5 s")


def test_the_settings_he_may_change_ride_along_to_the_model(qtbot, tmp_path):
    seen = {}

    def work_out(positive, negative, words, **given):
        seen.update(given)
        return _THE_REVISION

    answerer, _db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=work_out)
    answers = []

    answerer.ask(None, ("a woman", ""), "fewer steps", settings=("told",), owner=parent,
                 then=answers.append)

    until(lambda: answers == [_THE_REVISION])
    assert seen["settings"] == ("told",)


def test_a_request_about_a_story_is_worked_out_scene_by_scene(qtbot, tmp_path):
    told = {}

    def work_out(positive, negative, words, **given):
        told.update(given)
        return _THE_REVISION

    answerer, _db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=work_out)
    answers = []

    answerer.ask(None, ("a dog", ""), "a hat", in_scenes=True, owner=parent, then=answers.append)

    until(lambda: answers == [_THE_REVISION])
    assert told["in_scenes"] is True


def _answered(qtbot, answerer, parent, words="a hat"):
    answers = []
    answerer.ask("g1", ("a woman", ""), words, owner=parent, then=answers.append)
    until(lambda: len(answers) == 1)
    return answers[0]


def _the_revision(*_args, **_known):
    return _THE_REVISION


def test_the_model_stays_on_the_graphics_card_after_an_answer_until_it_is_sent_away(qtbot, tmp_path):
    left = []
    answerer, _db, jobs, parent = _answerer(qtbot, tmp_path, work_out=_the_revision,
                                            leave_the_graphics_card=lambda: left.append("left"))

    _answered(qtbot, answerer, parent)

    assert jobs.model_hold.stays
    assert left == []
    jobs.model_hold.send_away()()
    assert left == ["left"]


def test_a_request_asked_while_the_model_is_still_loaded_does_not_wait_for_the_card_again(
        qtbot, tmp_path):
    waited = []

    def wait(comfyui, holder, **settings):
        waited.append(holder)
        return True

    answerer, _db, jobs, parent = _answerer(qtbot, tmp_path, work_out=_the_revision, wait=wait)
    _answered(qtbot, answerer, parent)

    assert _answered(qtbot, answerer, parent, "a scarf") == _THE_REVISION

    assert len(waited) == 1
    assert jobs.model_hold.stays


def test_an_answer_given_without_the_card_leaves_no_model_to_send_away(qtbot, tmp_path):
    answerer, _db, jobs, parent = _answerer(qtbot, tmp_path, work_out=None,
                                            wait=lambda comfyui, holder, **settings: False)

    _answered(qtbot, answerer, parent)

    assert not jobs.model_hold.stays


def test_with_no_job_queue_to_send_it_away_the_model_leaves_as_soon_as_it_has_answered(
        qtbot, tmp_path):
    left = []
    answerer, _db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=_the_revision, jobs=None,
                                             leave_the_graphics_card=lambda: left.append("left"))

    _answered(qtbot, answerer, parent)

    assert left == ["left"]


def test_leaving_the_card_unloads_the_requests_model_and_gives_the_claim_back():
    done = []

    leave_the_graphics_card(unload=lambda **model: done.append(model), give_back=lambda: done.append("claim"))

    assert done == [{"base_url": config.LOCAL_LLM_BASE_URL, "model": config.REQUEST_LLM_MODEL},
                    "claim"]


def test_the_claim_is_given_back_though_the_model_could_not_be_told_to_leave():
    done = []

    def unload(**_model):
        raise OSError("Ollama is not running")

    leave_the_graphics_card(unload=unload, give_back=lambda: done.append("claim"))

    assert done == ["claim"]


def test_the_graphics_card_is_waited_for_no_longer_than_a_request_may_take(qtbot, tmp_path):
    waited = {}

    def wait(comfyui, holder, **settings):
        waited.update(settings)
        return True

    answerer, _db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=_the_revision, wait=wait)

    _answered(qtbot, answerer, parent)

    assert waited["deadline_s"] == config.REQUEST_ANSWERS_WITHIN_S == 10


def test_a_loaded_model_has_until_ten_seconds_after_the_request_to_answer(qtbot, tmp_path):
    seen = {}

    def work_out(*_args, **known):
        seen.update(known)
        return _THE_REVISION

    answerer, _db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=work_out, clock=lambda: 100.0)

    _answered(qtbot, answerer, parent)

    assert seen["answer_by"] == 110.0


def _asked_while_loading(qtbot, tmp_path, *, has_loaded):
    asked, loading = [], []

    def work_out(*_args, **known):
        asked.append(known["answer_by"])
        return _THE_REVISION

    answerer, _db, _jobs, parent = _answerer(qtbot, tmp_path, work_out=work_out, has_loaded=has_loaded)
    answers = []
    answerer.ask("g1", ("a woman", ""), "a hat", owner=parent, then=answers.append,
                 loading=lambda: loading.append(threading.current_thread()))
    until(lambda: answers == [_THE_REVISION])
    return asked, loading, (answerer, parent)


def test_a_model_that_must_load_first_is_said_to_be_loading_and_given_time_to_load(qtbot, tmp_path):
    asked, loading, _answering = _asked_while_loading(qtbot, tmp_path, has_loaded=lambda: False)

    until(lambda: loading == [threading.main_thread()])
    assert asked == [None]


def test_a_model_already_loaded_is_not_said_to_be_loading(qtbot, tmp_path):
    asked, loading, _answering = _asked_while_loading(qtbot, tmp_path, has_loaded=lambda: True)

    assert loading == []
    assert asked != [None]


def test_a_model_origenerator_still_holds_is_not_asked_about_or_said_to_be_loading(qtbot, tmp_path):
    loaded = iter([False])
    _asked, loading, (answerer, parent) = _asked_while_loading(
        qtbot, tmp_path, has_loaded=lambda: next(loaded))
    until(lambda: len(loading) == 1)
    answers, again = [], []

    answerer.ask("g1", ("a woman", ""), "a scarf", owner=parent, then=answers.append,
                 loading=lambda: again.append("loading"))

    until(lambda: answers == [_THE_REVISION])
    assert again == []
