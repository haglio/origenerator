from __future__ import annotations

import json
from collections.abc import Callable

WHAT_A_RUN_WAS_STARTED_WITH = ("params_json", "workflow_json")


def name_anew_in_every_run(db, named_anew: Callable[[str], str | None]) -> int:
    named = 0
    for row in db.list_generations():
        started_with = {column: json.loads(row[column] or "null") for column in WHAT_A_RUN_WAS_STARTED_WITH}
        now = {column: _each_name_anew(stored, named_anew) for column, stored in started_with.items()}
        if now != started_with:
            db.set_params_and_workflow(row["prompt_id"], **{
                column: row[column] if now[column] == started_with[column] else json.dumps(now[column])
                for column in WHAT_A_RUN_WAS_STARTED_WITH})
            named += 1
    return named


def _each_name_anew(stored, named_anew: Callable[[str], str | None]):
    if isinstance(stored, dict):
        return {key: _each_name_anew(held, named_anew) for key, held in stored.items()}
    if isinstance(stored, list):
        return [_each_name_anew(held, named_anew) for held in stored]
    if isinstance(stored, str):
        return named_anew(stored) or stored
    return stored
