from __future__ import annotations

import os
from collections.abc import Mapping
from enum import StrEnum

from app_support.processes import SESSION_MARK


class Deleter(StrEnum):
    PERSON = "person"
    CLAUDE = "claude"
    ORIGENERATOR = "origenerator"

    @classmethod
    def running_this(cls, environment: Mapping[str, str] = os.environ) -> Deleter:
        return cls.CLAUDE if SESSION_MARK in environment else cls.PERSON
