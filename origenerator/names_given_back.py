from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from origenerator.config import LIBRARY_STATE_DIR
from origenerator.db_schema import hold_every_recorded_name, let_go_of_every_recorded_name
from origenerator.gallery.item_numbers import ItemNumber, item_name

NAMES_GIVEN_BACK = LIBRARY_STATE_DIR / "names_had_on_2026_12_05.json"


def give_back_the_names_in(listed: Path, db) -> int:
    try:
        had = json.loads(listed.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 0
    recorded = {prompt_id: ItemNumber(*item) for prompt_id, item in db.list_item_numbers().items()}
    given_back = _free_to_give({prompt_id: ItemNumber(*item) for prompt_id, item in had.items()
                                if prompt_id in recorded}, recorded)
    with closing(sqlite3.connect(db.path)) as conn, conn:
        _rename(conn, given_back)
    listed.unlink()
    return len(given_back)


def _free_to_give(had: dict[str, ItemNumber],
                  recorded: dict[str, ItemNumber]) -> dict[str, ItemNumber]:
    staying = {item_name(item) for prompt_id, item in recorded.items() if prompt_id not in had}
    return {prompt_id: item for prompt_id, item in had.items() if item_name(item) not in staying}


def _rename(conn, names: dict[str, ItemNumber]) -> None:
    conn.execute("BEGIN IMMEDIATE")
    let_go_of_every_recorded_name(conn)
    conn.executemany("UPDATE item_numbers SET folder_key = ?, number = ? WHERE prompt_id = ?",
                     [(*item, prompt_id) for prompt_id, item in names.items()])
    hold_every_recorded_name(conn)
