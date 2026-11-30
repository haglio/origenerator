from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing

from app_support.gallery_rows import FAVORITE_BEFORE_ITS_RENAME

from origenerator.db import Database, NewGeneration

PAGE = 4096
ONE_ROW_TO_A_PAGE = "x" * 2500


def _fill(path, count):
    db = Database(path)
    for i in range(count):
        db.insert_generation(NewGeneration(
            prompt_id=f"job-{i}",
            workflow_name="sdxl_t2i",
            workflow_version="v002",
            positive_prompt=f"marker-{i}-{ONE_ROW_TO_A_PAGE}",
            params_json="{}",
            workflow_json="{}",
        ))


def _journal_mode(path):
    conn = sqlite3.connect(path)
    try:
        return conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()


def _set_journal_mode(path, mode):
    conn = sqlite3.connect(path)
    try:
        conn.execute(f"PRAGMA journal_mode = {mode}")
    finally:
        conn.close()


def _copy_out_while_held_open(path, rows):
    staged = path.with_name("staged.db")
    _fill(staged, rows)
    _set_journal_mode(staged, "wal")
    holding = sqlite3.connect(staged)
    holding.execute(
        "INSERT INTO generations (prompt_id, workflow_name, workflow_version,"
        " params_json, workflow_json) VALUES ('job-in-the-log', 'sdxl_t2i', 'v002', '{}', '{}')"
    )
    holding.commit()
    for suffix in ("", "-wal", "-shm"):
        shutil.copyfile(f"{staged}{suffix}", f"{path}{suffix}")
    holding.close()


def _stray_write_over_a_page_header(path, marker):
    data = bytearray(path.read_bytes())
    page = data.index(marker.encode()) // PAGE
    data[page * PAGE:page * PAGE + 10] = b"Input #0, "
    path.write_bytes(bytes(data))
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA quick_check").fetchall() != [("ok",)]
    except sqlite3.DatabaseError:
        pass
    finally:
        conn.close()


def test_a_malformed_database_opens_with_every_row_still_readable(tmp_path):
    path = tmp_path / "origenerator.db"
    _fill(path, 12)
    _stray_write_over_a_page_header(path, "marker-5-")

    rows = Database(path).list_generations()

    assert [r["prompt_id"] for r in rows] == [
        f"job-{i}" for i in reversed(range(12)) if i != 5
    ], ("the gallery reads the whole table to build itself, so one page that cannot be read "
        "would keep the window from ever opening")


def test_the_damaged_file_is_kept_beside_the_rebuilt_one(tmp_path):
    path = tmp_path / "origenerator.db"
    _fill(path, 12)
    _stray_write_over_a_page_header(path, "marker-5-")
    damaged = path.read_bytes()

    Database(path)

    assert (tmp_path / "origenerator.db.corrupt").read_bytes() == damaged


def test_damage_to_the_newest_rows_does_not_cost_the_older_ones(tmp_path):
    path = tmp_path / "origenerator.db"
    _fill(path, 12)
    _stray_write_over_a_page_header(path, "marker-11-")

    rows = Database(path).list_generations()

    assert [r["prompt_id"] for r in rows] == [f"job-{i}" for i in reversed(range(11))]


def test_a_row_the_rebuilt_database_refuses_costs_only_itself(tmp_path):
    path = tmp_path / "origenerator.db"
    _fill(path, 6)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA writable_schema = ON")
        conn.execute("UPDATE sqlite_master SET sql = replace(sql, 'NOT NULL', '') "
                     "WHERE name = 'generations'")
        conn.commit()
    finally:
        conn.close()
    conn = sqlite3.connect(path)
    try:
        conn.execute("UPDATE generations SET workflow_name = NULL WHERE prompt_id = 'job-1'")
        conn.commit()
    finally:
        conn.close()
    _stray_write_over_a_page_header(path, "marker-3-")

    rows = Database(path).list_generations()

    assert [r["prompt_id"] for r in rows] == ["job-5", "job-4", "job-2", "job-0"], (
        "what a damaged file hands back is not to be trusted, "
        "and one row the fresh file will not take must not cost the rows around it")


def test_the_rebuilt_database_keeps_the_journal_mode_it_replaced(tmp_path):
    path = tmp_path / "origenerator.db"
    _fill(path, 6)
    _set_journal_mode(path, "wal")
    _stray_write_over_a_page_header(path, "marker-3-")

    Database(path)

    assert _journal_mode(path) == "wal", (
        "SQLite keeps the journal mode in the file, and the gallery's poll leans on WAL, "
        "where a reader never waits on the writer")


def test_the_damaged_files_write_ahead_log_goes_aside_with_it(tmp_path):
    path = tmp_path / "origenerator.db"
    _copy_out_while_held_open(path, rows=6)
    _stray_write_over_a_page_header(path, "marker-3-")

    Database(path)

    assert (tmp_path / "origenerator.db.corrupt-wal").exists()
    assert not (tmp_path / "origenerator.db-wal").exists()


def test_a_healthy_database_is_opened_untouched(tmp_path):
    path = tmp_path / "origenerator.db"
    _fill(path, 3)

    rows = Database(path).list_generations()

    assert [r["prompt_id"] for r in rows] == ["job-2", "job-1", "job-0"]
    assert [p.name for p in tmp_path.iterdir()] == ["origenerator.db"]


def test_a_database_damaged_before_the_table_rename_keeps_its_folders(tmp_path):
    path = tmp_path / "origenerator.db"
    _fill(path, 4)
    db = Database(path)
    folder_id = db.create_custom_collection("Mine")
    db.add_folders_to_custom_collection(folder_id, [("key-a", "L1", "job-0"),
                                                ("key-b", "L1", "job-1")])
    del db
    conn = sqlite3.connect(path)
    try:
        conn.execute("ALTER TABLE custom_folder_items RENAME TO custom_collection_members")
        conn.commit()
    finally:
        conn.close()
    _stray_write_over_a_page_header(path, "marker-2-")

    folders = Database(path).list_custom_collections()

    assert [f["folders"] for f in folders] == [["key-a", "key-b"]], (
        "a table missing under its new name raises nothing to the copy, "
        "which would report a clean salvage of no rows; and the salvage rebuilds every table "
        "from the one schema text, which is why no store keeps a schema of its own")


def test_a_database_damaged_before_favorites_had_their_name_keeps_every_favorite(tmp_path):
    path = tmp_path / "origenerator.db"
    _fill(path, 6)
    db = Database(path)
    db.set_generation_favorite("job-1", True)
    db.set_folder_favorite("image/sdxl_t2i", True)
    del db
    conn = sqlite3.connect(path)
    try:
        for table in ("generations", "folder_meta"):
            conn.execute(f"ALTER TABLE {table} RENAME COLUMN favorite TO {FAVORITE_BEFORE_ITS_RENAME}")
        conn.execute("INSERT INTO deletions (prompt_id, row_json, batch_json) VALUES (?, ?, '{}')",
                     ("gone", json.dumps({"prompt_id": "gone", FAVORITE_BEFORE_ITS_RENAME: 1})))
        conn.commit()
    finally:
        conn.close()
    _stray_write_over_a_page_header(path, "marker-3-")

    db = Database(path)

    with closing(sqlite3.connect(path)) as conn:
        held = [json.loads(row_json) for (row_json,) in conn.execute("SELECT row_json FROM deletions")]
    assert ({r["prompt_id"] for r in db.list_generations() if r["favorite"]},
            {key for key, meta in db.folder_meta_map().items() if meta["favorite"]},
            held) == ({"job-1"}, {"image/sdxl_t2i"}, [{"prompt_id": "gone", "favorite": 1}])
