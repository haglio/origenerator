from __future__ import annotations

import json
import logging
import math
import os
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from functools import partial
from pathlib import Path

from origenerator import graphics_card, local_llm
from origenerator.config import LOCAL_LLM_ANSWERS_WITHIN_S, LOCAL_LLM_BASE_URL, LOCAL_LLM_MODEL
from origenerator.prompts import COLLECTION_NOTES_SYSTEM_PROMPT

logger = logging.getLogger(__name__)

WINDOW_TOKENS = 40960
BATCH_CHARS = 90_000
GROWTH = 0.1
SITTING_BUDGET_S = 5 * 60
TOLD_CHARS = 80_000
_NOTE_TOKENS = 600
_PATTERNS_TOKENS = 1200
_NEARLY_FULL_TOKENS = 256


@dataclass
class CollectionNotes:
    prompt_count: int
    batches: int
    batch_notes: list[str] = field(default_factory=list)
    patterns: str = ""
    batch_chars: int = BATCH_CHARS

    @property
    def complete(self) -> bool:
        return bool(self.patterns)

    def as_told(self, limit_chars: int = TOLD_CHARS) -> str:
        told = [f"NOTES ON THE COLLECTION ({self.prompt_count} prompts)", "", "PATTERNS",
                self.patterns, ""]
        spent = 0
        for index, note in enumerate(self.batch_notes, 1):
            section = f"Batch {index}:\n{note}"
            if spent + len(section) > limit_chars:
                break
            spent += len(section)
            told.extend([section, ""])
        return "\n".join(told).rstrip("\n")


def batches(prompts: list[str], limit: int) -> Iterator[list[str]]:
    batch: list[str] = []
    size = 0
    for prompt in prompts:
        if batch and size + len(prompt) > limit:
            yield batch
            batch, size = [], 0
        batch.append(prompt)
        size += len(prompt)
    if batch:
        yield batch


def due(notes: CollectionNotes | None, prompt_count: int) -> bool:
    if prompt_count <= 0:
        return False
    if notes is None or not notes.complete:
        return True
    return prompt_count >= notes.prompt_count + math.ceil(notes.prompt_count * GROWTH)


def read(path: Path) -> CollectionNotes | None:
    try:
        return CollectionNotes(**json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def write(path: Path, notes: CollectionNotes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(asdict(notes), indent=1), encoding="utf-8")
    os.replace(partial, path)


def _numbered(prompts: list[str]) -> str:
    return "\n".join(f"{i}. {prompt}" for i, prompt in enumerate(prompts, 1))


def _note_request(batch: list[str]) -> str:
    return (
        f"Below are {len(batch)} prompts from the collection, numbered, one per line. "
        "Write notes of at most 250 words on this batch: the subjects and settings "
        "that recur, how a typical prompt is built (its parts, their order, its "
        "length, phrases that come back), the ways the prompts differ from one "
        "another, and anything that stands out. Quote short phrases. Notes only, "
        f"no preamble.\n\n{_numbered(batch)}"
    )


def _patterns_request(notes: CollectionNotes) -> str:
    joined = "\n\n".join(f"Batch {i}:\n{note}" for i, note in enumerate(notes.batch_notes, 1))
    return (
        f"Here are notes written on each batch of the whole collection ({notes.prompt_count} "
        "prompts). Under the heading PATTERNS, write at most 400 words on what runs "
        "through the whole collection: the subjects, the settings, how the prompts are "
        "built, the phrases that keep coming back, and the ways the prompts vary. "
        f"Nothing before the heading and nothing after the words.\n\nNOTES\n{joined}"
    )


def _messages(user_text: str) -> list[dict]:
    return [{"role": "system", "content": COLLECTION_NOTES_SYSTEM_PROMPT},
            {"role": "user", "content": user_text}]


def _fills_the_window(answer: dict, answer_tokens: int) -> bool:
    return local_llm.tokens_read(answer) >= WINDOW_TOKENS - answer_tokens - _NEARLY_FULL_TOKENS


def take(prompts: list[str], notes: CollectionNotes | None, *, ask: Callable,
         let_go: Callable[[], None], budget_s: float, **pace) -> CollectionNotes:
    batch_chars = pace.get("batch_chars", BATCH_CHARS)
    clock = pace.get("clock", time.monotonic)
    started = clock()
    if notes is None or notes.prompt_count != len(prompts) or notes.complete:
        notes = CollectionNotes(prompt_count=len(prompts), batches=0,
                                batch_chars=notes.batch_chars if notes else batch_chars)
    groups = list(batches(prompts, notes.batch_chars))
    notes.batches = len(groups)
    while len(notes.batch_notes) < len(groups):
        if clock() - started >= budget_s:
            let_go()
            return notes
        batch = groups[len(notes.batch_notes)]
        batch_started = clock()
        answer = ask(_messages(_note_request(batch)), temperature=0.6, timeout=LOCAL_LLM_ANSWERS_WITHIN_S,
                     json_answer=False, reads_tokens=WINDOW_TOKENS, answers_tokens=_NOTE_TOKENS,
                     stays_loaded=None)
        if _fills_the_window(answer, _NOTE_TOKENS):
            notes.batch_chars //= 2
            notes.batch_notes = []
            groups = list(batches(prompts, notes.batch_chars))
            notes.batches = len(groups)
            logger.info("Collection notes: a batch filled the model's window; batches of %d "
                        "characters from here, started over", notes.batch_chars)
            continue
        notes.batch_notes.append(local_llm.text_of(answer))
        logger.info("Collection notes: batch %d of %d, %d prompts, %d tokens, %.0f s",
                    len(notes.batch_notes), len(groups), len(batch),
                    local_llm.tokens_read(answer), clock() - batch_started)
    if clock() - started >= budget_s:
        let_go()
        return notes
    answer = ask(_messages(_patterns_request(notes)), temperature=0.8, timeout=LOCAL_LLM_ANSWERS_WITHIN_S,
                 json_answer=False, reads_tokens=WINDOW_TOKENS, answers_tokens=_PATTERNS_TOKENS,
                 stays_loaded="0")
    notes.patterns = local_llm.text_of(answer)
    logger.info("Collection notes written: %d prompts in %d batches, %.0f s this sitting",
                notes.prompt_count, notes.batches, clock() - started)
    return notes


def are_due(db, path: Path) -> bool:
    return due(read(path), len(db.requests.distinct_positive_prompts()))


def take_a_sitting(db, client, path: Path, *, wait=None, **model_door) -> None:
    waiting = wait or graphics_card.wait_for_the_graphics_card
    if not waiting(client, "Origenerator's notes on the collection", deadline_s=0):
        return
    model = {"base_url": LOCAL_LLM_BASE_URL, "model": LOCAL_LLM_MODEL}
    try:
        notes = take(db.requests.distinct_positive_prompts(), read(path),
                     ask=partial(model_door.get("ask", local_llm.ask), **model),
                     let_go=partial(model_door.get("let_go", local_llm.let_go), **model),
                     budget_s=SITTING_BUDGET_S)
    except Exception as e:  # noqa: BLE001 -- Ollama down or refusing: the next turn tries again
        logger.info("Collection notes: the model could not be asked (%s)", e)
        return
    finally:
        graphics_card.let_go_of_the_graphics_card()
    write(path, notes)
