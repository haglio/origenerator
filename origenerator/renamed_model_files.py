from __future__ import annotations

import json
from collections.abc import Mapping

RENAMED_SINCE_ITEMS_NAMED_THEM = {"galatea_sdxl.safetensors": "galatea_sdxl_1.0.safetensors"}


def follow(db, renamed: Mapping[str, str] = RENAMED_SINCE_ITEMS_NAMED_THEM) -> int:
    followed = 0
    for row in db.list_generations():
        params, params_changed = _named_anew(row.get("params_json"), renamed)
        workflow, workflow_changed = _named_anew(row.get("workflow_json"), renamed)
        if params_changed or workflow_changed:
            db.set_params_and_workflow(row["prompt_id"], params_json=params, workflow_json=workflow)
            followed += 1
    return followed


def _named_anew(stored: str | None, renamed: Mapping[str, str]) -> tuple[str | None, bool]:
    if not stored or not any(old in stored for old in renamed):
        return stored, False
    value = json.loads(stored)
    anew = _each_name_anew(value, renamed)
    return (json.dumps(anew), True) if anew != value else (stored, False)


def _each_name_anew(value, renamed: Mapping[str, str]):
    if isinstance(value, dict):
        return {key: _each_name_anew(inner, renamed) for key, inner in value.items()}
    if isinstance(value, list):
        return [_each_name_anew(inner, renamed) for inner in value]
    if isinstance(value, str):
        return renamed.get(value, value)
    return value
