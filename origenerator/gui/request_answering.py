from __future__ import annotations

import logging
import time
from functools import partial

import shiboken6
from PySide6.QtCore import QObject, Signal

from origenerator import collection_notes, config, graphics_card, local_llm, prompt_edit
from origenerator.gui.off_thread import run_off_thread

logger = logging.getLogger(__name__)

HOLDER = "Origenerator's Request"


def _exchange_of(db, about: str | None) -> list:
    return db.requests.exchange_of(about) if about else []


def _his_prompts(db) -> list[tuple[str, str]]:
    return db.requests.distinct_prompts()


def _how_it_ended(by_the_model: bool, revision) -> str:
    if not by_the_model:
        return "A Request could not get the graphics card in %.1f s"
    if revision is None or revision.action == prompt_edit.UNANSWERED:
        return "The model gave no answer to a Request in %.1f s"
    return "A Request was answered by the model in %.1f s"


def _say_it_is_loading(owner: QObject, loading) -> None:
    if shiboken6.isValid(owner):
        loading()


class RequestAnswerer(QObject):
    _loading = Signal(object, object)

    def __init__(self, db, jobs, client, *, parent=None, **stand_ins):
        super().__init__(parent)
        self._db = db
        self._hold = jobs.model_hold if jobs is not None else None
        self._client = client
        self._notes_path = stand_ins.get("notes_path", config.COLLECTION_NOTES_PATH)
        self._work_out = stand_ins.get("work_out", prompt_edit.work_out)
        self._wait_for_the_graphics_card = stand_ins.get(
            "wait_for_the_graphics_card", graphics_card.wait_for_the_graphics_card)
        self._leave_the_graphics_card = stand_ins.get(
            "leave_the_graphics_card", graphics_card.leave_the_graphics_card)
        self._clock = stand_ins.get("clock", time.monotonic)
        self._has_loaded = stand_ins.get("has_loaded", partial(
            local_llm.has_loaded, base_url=config.LOCAL_LLM_BASE_URL, model=config.REQUEST_LLM_MODEL))
        self._loading.connect(_say_it_is_loading)

    def ask(self, about: str | None, pair: tuple[str, str], words: str, *, owner: QObject, then,
            loading=None, **told) -> None:
        exchange = [*_exchange_of(self._db, about), *told.pop("since", ())]
        still_loaded = self._hold is not None and self._hold.hold()
        say_it_is_loading = partial(self._loading.emit, owner, loading or (lambda: None))
        run_off_thread(lambda: self._answer(pair, words, exchange, told, still_loaded,
                                            say_it_is_loading),
                       lambda answered: self._deliver(owner, then, answered),
                       owner=self, waits_long=True)

    def _answer(self, pair: tuple[str, str], words: str, exchange, told: dict, still_loaded: bool,
                say_it_is_loading):
        by_the_model, revision, began = still_loaded, None, self._clock()
        try:
            the_graphics_card = still_loaded or self._takes_the_graphics_card()
            by_the_model = bool(the_graphics_card)
            answer_by = began + config.REQUEST_ANSWERS_WITHIN_S
            if by_the_model and not still_loaded and not self._has_loaded():
                say_it_is_loading()
                answer_by = None
            revision = self._worked_out(pair, words, exchange, {**told, "answer_by": answer_by},
                                        the_graphics_card)
            return revision, by_the_model
        except Exception as exc:  # noqa: BLE001 -- answered with nothing, never raised off-thread
            logger.warning("Could not work out a request (%s)", type(exc).__name__)
            return None, by_the_model
        finally:
            logger.info(_how_it_ended(by_the_model, revision), self._clock() - began)
            if not by_the_model:
                graphics_card.let_go_of_the_graphics_card(holder=HOLDER)
            elif self._hold is None:
                self._leave_the_graphics_card()

    def _takes_the_graphics_card(self) -> graphics_card.Waited:
        if self._client is None:
            return graphics_card.Waited(True)
        return self._wait_for_the_graphics_card(
            self._client, HOLDER, deadline_s=config.REQUEST_ANSWERS_WITHIN_S)

    def _worked_out(self, pair: tuple[str, str], words: str, exchange, told: dict, the_graphics_card):
        if not the_graphics_card:
            return prompt_edit.unanswered(*pair, words, prompt_edit.too_busy(the_graphics_card.kept_by))
        return self._work_out(*pair, words, exchange=exchange,
                              notes=collection_notes.read(self._notes_path),
                              **prompt_edit.known_from(_his_prompts(self._db), words), **told)

    def _deliver(self, owner: QObject, then, answered) -> None:
        revision, model_stays = answered
        if self._hold is not None:
            self._hold.let_go(self._leave_the_graphics_card if model_stays else None)
        if not shiboken6.isValid(owner):
            logger.info("A request's answer came back after what asked for it was gone")
            return
        then(revision)
