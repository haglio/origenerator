from __future__ import annotations

from app_support.gallery_rows import made_here, source_of

from origenerator import gallery
from origenerator.gallery_contract import LANES
from origenerator.generation_state import GenerationSource, GenerationStatus, in_sight
from origenerator.media import ItemType
from origenerator.video_audio import LONGEST_S, SHORTEST_S

COLUMN = "audio"
MADE = "made"
FAILED_ONCE = "failed once"
FAILED = "failed"
_STILL_OWED = (None, FAILED_ONCE)
_SENT_TO_KINO = LANES["evolver"]["sent"]


def _awaits_audio(row: dict) -> bool:
    return (row.get("status") == GenerationStatus.COMPLETED
            and row.get(COLUMN) in _STILL_OWED
            and in_sight(row) and source_of(row) != GenerationSource.NON_AI
            and gallery.item_type_of(row) is ItemType.VIDEO)


def _of_a_length_audio_is_made_for(row: dict) -> bool:
    seconds = row.get("video_seconds")
    return seconds is None or SHORTEST_S <= seconds <= LONGEST_S


def _has_a_prompt(row: dict) -> bool:
    return bool((row.get("positive_prompt") or "").strip())


def is_owed(row: dict) -> bool:
    return (_awaits_audio(row) and _has_a_prompt(row)
            and _of_a_length_audio_is_made_for(row))


def left_out_for_their_length(rows: list[dict]) -> list[dict]:
    return [row for row in rows
            if _awaits_audio(row) and not _of_a_length_audio_is_made_for(row)]


def left_out_for_having_no_prompt(rows: list[dict]) -> list[dict]:
    return [row for row in rows
            if _awaits_audio(row) and _of_a_length_audio_is_made_for(row)
            and not _has_a_prompt(row)]


def made_here_and_sent_to_kino(row: dict) -> bool:
    return made_here(row) and bool(row.get(_SENT_TO_KINO))


def _turn(row: dict) -> tuple[bool, bool, bool]:
    return (row.get(COLUMN) == FAILED_ONCE,
            not made_here_and_sent_to_kino(row),
            not row.get("favorite"))


def after_a_failure(row: dict) -> str:
    return FAILED if row.get(COLUMN) == FAILED_ONCE else FAILED_ONCE


def owed(rows: list[dict]) -> list[dict]:
    return sorted((row for row in rows if is_owed(row)), key=_turn)
