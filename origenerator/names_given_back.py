from __future__ import annotations

import json
from pathlib import Path

from origenerator.config import LIBRARY_STATE_DIR

NAMES_GIVEN_BACK = LIBRARY_STATE_DIR / "names_given_back.json"


def give_back_the_names_in(listed: Path, db) -> int:
    try:
        folder_then = json.loads(listed.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 0
    recorded = db.list_item_numbers()
    given_back = {prompt_id: (folder_key, recorded[prompt_id][1])
                  for prompt_id, folder_key in folder_then.items() if prompt_id in recorded}
    if given_back:
        db.record_item_numbers(given_back)
    listed.unlink()
    return len(given_back)
