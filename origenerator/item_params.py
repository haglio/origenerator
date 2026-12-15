from __future__ import annotations

import json
from pathlib import Path

from app_support.gallery_records import library_file_of, params_of

from origenerator.generation_state import made_by_no_model


def non_ai_videos_in(db) -> list[dict]:
    return [row for row in db.list_generations() if made_by_no_model(row) and library_file_of(row)]


def first_video(row: dict) -> Path:
    return Path(library_file_of(row))


def keep_params(db, row: dict, changes: dict) -> bool:
    params = params_of(row)
    kept = {key: value for key, value in {**params, **changes}.items() if value is not None}
    if kept == params:
        return False
    row["params_json"] = json.dumps(kept)
    db.set_params_json(row["prompt_id"], row["params_json"])
    return True
