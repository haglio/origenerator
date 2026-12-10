from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache

from origenerator.output_files import READINGS_KEPT

BEFORE_EVERY_RECORD = datetime.min.replace(tzinfo=UTC)


@lru_cache(maxsize=READINGS_KEPT)
def moment_of(stamp: str | None) -> datetime:
    if not stamp:
        return BEFORE_EVERY_RECORD
    moment = datetime.fromisoformat(stamp)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def stored_stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
