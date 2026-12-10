from __future__ import annotations

from collections.abc import Mapping

from origenerator.names_in_what_runs_started_with import name_anew_in_every_run

RENAMED_SINCE_ITEMS_NAMED_THEM = {"galatea_sdxl.safetensors": "galatea_sdxl_1.0.safetensors"}


def follow(db, renamed: Mapping[str, str] = RENAMED_SINCE_ITEMS_NAMED_THEM) -> int:
    return name_anew_in_every_run(db, renamed.get)
