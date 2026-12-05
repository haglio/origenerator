from __future__ import annotations

from enum import StrEnum

from app_support import gallery_rows
from app_support.gallery_rows import source_of


class GenerationStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    ERROR = "error"


class GenerationSource(StrEnum):
    GENERATED = gallery_rows.GENERATED
    IMPORTED = "imported"
    EXPERIMENT = "experiment"
    BASE_RENDER = "base_render"
    STROKE_TRIM = "stroke_trim"
    OUTSIDE = gallery_rows.OUTSIDE
    STARTING_FRAME = gallery_rows.STARTING_FRAME
    LEFT_OUT = gallery_rows.LEFT_OUT
    REPLACED = "replaced"
    NON_AI = "non_ai"
    REMAKE = "remake"
    AUDIO = "audio"


MADE_ELSEWHERE = tuple(sorted(GenerationSource(source) for source in gallery_rows.MADE_ELSEWHERE))
OUT_OF_SIGHT = (GenerationSource.STARTING_FRAME, GenerationSource.LEFT_OUT,
                GenerationSource.REPLACED, GenerationSource.REMAKE, GenerationSource.AUDIO)
UNLISTED = (GenerationSource.LEFT_OUT, GenerationSource.REPLACED)
FOLDED_INTO_ANOTHER_ITEM = (GenerationSource.BASE_RENDER, GenerationSource.AUDIO)
GIVES_WAY_TO_HIS_JOBS = (GenerationSource.EXPERIMENT, GenerationSource.AUDIO)
FAILS_WITHOUT_A_WORD = (GenerationSource.REMAKE, GenerationSource.AUDIO)
KEPT_OUT_OF_THE_JOB_QUEUE = (GenerationSource.AUDIO,)


def in_sight(row: dict) -> bool:
    return source_of(row) not in OUT_OF_SIGHT


def shown_in_the_job_queue(row: dict) -> bool:
    return source_of(row) not in KEPT_OUT_OF_THE_JOB_QUEUE


def made_by_no_model(row: dict) -> bool:
    return source_of(row) == GenerationSource.NON_AI


def on_the_map(row: dict) -> bool:
    return in_sight(row) or source_of(row) == GenerationSource.STARTING_FRAME
