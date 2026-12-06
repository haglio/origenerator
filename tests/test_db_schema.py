from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from origenerator import db_schema
from origenerator.db import Database
from origenerator.db_schema import ADDED_COLUMNS, FAVORITE_BEFORE_ITS_RENAME, GENERATION_COLUMNS

SCHEMA = {
    "combine_video_uses": (
        ("id", "INTEGER", 0, None, 1),
        ("intent", "TEXT", 1, None, 0),
        ("video_prompt_id", "TEXT", 1, None, 0),
        ("generation_prompt_id", "TEXT", 0, None, 0),
        ("created_at", "TEXT", 1, "datetime('now')", 0),
    ),
    "custom_folder_generations": (
        ("folder_id", "INTEGER", 1, None, 1),
        ("prompt_id", "TEXT", 1, None, 2),
        ("position", "INTEGER", 1, "0", 0),
    ),
    "custom_folder_items": (
        ("folder_id", "INTEGER", 1, None, 1),
        ("folder_key", "TEXT", 1, None, 2),
        ("level", "TEXT", 0, None, 0),
        ("ref_prompt_id", "TEXT", 0, None, 0),
        ("position", "INTEGER", 1, "0", 0),
    ),
    "custom_folders": (
        ("id", "INTEGER", 0, None, 1),
        ("name", "TEXT", 1, None, 0),
        ("created_at", "TEXT", 1, "datetime('now')", 0),
        ("side", "TEXT", 0, None, 0),
    ),
    "deletions": (
        ("prompt_id", "TEXT", 0, None, 1),
        ("row_json", "TEXT", 1, None, 0),
        ("batch_json", "TEXT", 1, None, 0),
        ("deleted_at", "TEXT", 1, "datetime('now')", 0),
    ),
    "item_numbers": (
        ("prompt_id", "TEXT", 0, None, 1),
        ("folder_key", "TEXT", 1, None, 0),
        ("number", "INTEGER", 1, None, 0),
    ),
    "folder_meta": (
        ("folder_key", "TEXT", 0, None, 1),
        ("custom_name", "TEXT", 0, None, 0),
        ("favorite", "INTEGER", 1, "0", 0),
        ("level", "TEXT", 0, None, 0),
        ("ref_prompt_id", "TEXT", 0, None, 0),
        ("favorite_after_id", "INTEGER", 0, None, 0),
        ("enhance_after_id", "INTEGER", 0, None, 0),
        ("enhance_settings", "TEXT", 0, None, 0),
    ),
    "generations": (
        ("id", "INTEGER", 0, None, 1),
        ("prompt_id", "TEXT", 1, None, 0),
        ("source", "TEXT", 1, "'generated'", 0),
        ("workflow_name", "TEXT", 1, None, 0),
        ("workflow_version", "TEXT", 1, None, 0),
        ("status", "TEXT", 1, "'pending'", 0),
        ("positive_prompt", "TEXT", 0, None, 0),
        ("negative_prompt", "TEXT", 0, None, 0),
        ("seed", "INTEGER", 0, None, 0),
        ("params_json", "TEXT", 1, None, 0),
        ("workflow_json", "TEXT", 1, None, 0),
        ("output_files", "TEXT", 0, None, 0),
        ("original_files", "TEXT", 0, None, 0),
        ("enhance_history", "TEXT", 0, None, 0),
        ("thumbnail_path", "TEXT", 0, None, 0),
        ("error_message", "TEXT", 0, None, 0),
        ("favorite", "INTEGER", 1, "0", 0),
        ("progress_json", "TEXT", 0, None, 0),
        ("experiment_verdict", "TEXT", 0, None, 0),
        ("duration_seconds", "REAL", 0, None, 0),
        ("created_at", "TEXT", 1, "datetime('now')", 0),
        ("completed_at", "TEXT", 0, None, 0),
        ("evolver_exported_at", "TEXT", 0, None, 0),
        ("evolver_unsent_at", "TEXT", 0, None, 0),
        ("genau_exported_at", "TEXT", 0, None, 0),
        ("genau_unsent_at", "TEXT", 0, None, 0),
        ("genau_requested_at", "TEXT", 0, None, 0),
        ("recipe_category", "TEXT", 0, None, 0),
        ("recipe_video_id", "TEXT", 0, None, 0),
        ("enhance_of", "TEXT", 0, None, 0),
        ("trimmed_from", "TEXT", 0, None, 0),
        ("provenance", "TEXT", 0, None, 0),
        ("image_state", "TEXT", 0, None, 0),
        ("shielded", "INTEGER", 1, "0", 0),
        ("backfill_of", "TEXT", 0, None, 0),
        ("fun_time_favorite_owed", "INTEGER", 1, "0", 0),
        ("remade_at", "TEXT", 0, None, 0),
        ("old_version_of", "TEXT", 0, None, 0),
        ("shape", "TEXT", 0, None, 0),
        ("image_actions", "TEXT", 0, None, 0),
        ("image_checked", "TEXT", 0, None, 0),
        ("video_actions", "TEXT", 0, None, 0),
        ("video_checked", "TEXT", 0, None, 0),
        ("combined_labels", "TEXT", 0, None, 0),
        ("why_it_cannot_be_made_again", "TEXT", 0, None, 0),
        ("evolver_upscale", "TEXT", 0, None, 0),
        ("evolver_upscaled_at", "TEXT", 0, None, 0),
        ("finale_id", "TEXT", 0, None, 0),
        ("watch_completions", "INTEGER", 1, "0", 0),
        ("watch_skips", "INTEGER", 1, "0", 0),
        ("watch_locks", "INTEGER", 1, "0", 0),
        ("web_url", "TEXT", 0, None, 0),
        ("library_id", "TEXT", 0, None, 0),
        ("upscale_provenance", "TEXT", 0, None, 0),
        ("video_seconds", "REAL", 0, None, 0),
        ("video_frames", "INTEGER", 0, None, 0),
        ("genau_flipped", "INTEGER", 1, "0", 0),
        ("video_resolution", "TEXT", 0, None, 0),
        ("video_aspect_ratio", "TEXT", 0, None, 0),
        ("trash_requested_at", "TEXT", 0, None, 0),
        ("enhance_requested_at", "TEXT", 0, None, 0),
    ),
    "requests": (
        ("prompt_id", "TEXT", 0, None, 1),
        ("source_prompt_id", "TEXT", 1, None, 0),
        ("heard", "TEXT", 1, None, 0),
        ("term", "TEXT", 0, None, 0),
        ("polarity", "TEXT", 0, None, 0),
        ("action", "TEXT", 0, None, 0),
        ("old_positive", "TEXT", 0, None, 0),
        ("old_negative", "TEXT", 0, None, 0),
        ("new_positive", "TEXT", 0, None, 0),
        ("new_negative", "TEXT", 0, None, 0),
        ("created_at", "TEXT", 1, "datetime('now')", 0),
        ("asked", "TEXT", 0, None, 0),
    ),
    "request_turns": (
        ("id", "INTEGER", 0, None, 1),
        ("prompt_id", "TEXT", 1, None, 0),
        ("said", "TEXT", 1, None, 0),
        ("answered", "TEXT", 1, "''", 0),
        ("old_positive", "TEXT", 1, "''", 0),
        ("old_negative", "TEXT", 1, "''", 0),
        ("new_positive", "TEXT", 1, "''", 0),
        ("new_negative", "TEXT", 1, "''", 0),
        ("created_at", "TEXT", 1, "datetime('now')", 0),
        ("settings_json", "TEXT", 1, "''", 0),
        ("made", "TEXT", 1, "''", 0),
    ),
    "seed_uses": (
        ("id", "INTEGER", 0, None, 1),
        ("kind", "TEXT", 1, None, 0),
        ("seed_key", "TEXT", 1, None, 0),
        ("seed", "INTEGER", 1, None, 0),
        ("width", "INTEGER", 0, None, 0),
        ("height", "INTEGER", 0, None, 0),
        ("thumbnail_path", "TEXT", 0, None, 0),
        ("created_at", "TEXT", 1, "datetime('now')", 0),
        ("media_type", "TEXT", 0, None, 0),
    ),
    "unstarted_asks": (
        ("id", "INTEGER", 0, None, 1),
        ("kind", "TEXT", 1, None, 0),
        ("asked_json", "TEXT", 1, None, 0),
        ("asked_at", "TEXT", 1, "datetime('now')", 0),
    ),
}

SQLITES_OWN_INDEXES = "sqlite_autoindex_"
DECLARED_INDEXES = (
    "idx_generations_asked_when_finished",
    "idx_generations_created",
    "idx_generations_status",
    "idx_generations_workflow",
)

EVOLVER_COLUMNS = (
    "prompt_id", "positive_prompt", "negative_prompt", "seed",
    "params_json", "output_files", "created_at",
)


@pytest.fixture
def opened(tmp_path) -> sqlite3.Connection:
    path = tmp_path / "origenerator.db"
    Database(path)
    conn = sqlite3.connect(path)
    yield conn
    conn.close()


def _columns(conn: sqlite3.Connection, table: str) -> tuple:
    return tuple(
        (row[1], row[2], row[3], row[4], row[5])
        for row in conn.execute(f"PRAGMA table_info({table})")
    )


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")
        if not row[0].startswith("sqlite_")
    }


def test_the_database_holds_exactly_these_tables(opened):
    assert _tables(opened) == set(SCHEMA)


@pytest.mark.parametrize("table", sorted(SCHEMA))
def test_a_tables_columns_are_what_they_have_always_been(opened, table):
    assert _columns(opened, table) == SCHEMA[table], (
        "an added column fails here on purpose: Evolver reads this file and every library's "
        "database is migrated in place, so a column is written down twice, there and here; "
        "older copies of the app open it too, so a stored name changes only with a step that moves what is saved")


def test_the_declared_indexes_are_all_still_declared(opened):
    named = {
        row[0] for row in opened.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'")
        if not row[0].startswith(SQLITES_OWN_INDEXES)
    }

    assert named == set(DECLARED_INDEXES)


def test_evolvers_own_select_still_runs_against_this_database(opened):
    evolver_select = (
        "SELECT prompt_id, positive_prompt, negative_prompt, seed, "
        "params_json, output_files, created_at FROM generations"
    )

    assert opened.execute(evolver_select).fetchall() == []


def test_the_seven_columns_evolver_pins_are_in_the_snapshot():
    declared = {column for column, *_ in SCHEMA["generations"]}

    assert set(EVOLVER_COLUMNS) <= declared


def test_opened_read_only_as_evolver_opens_it_the_file_shows_the_whole_generations_table(tmp_path):
    path = tmp_path / "origenerator.db"
    Database(path)

    uri = f"file:{Path(path).as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        found = {row[1] for row in conn.execute("PRAGMA table_info(generations)")}

    assert found == {column for column, *_ in SCHEMA["generations"]}


def test_a_new_database_is_made_whole_or_not_at_all(tmp_path, monkeypatch):
    monkeypatch.setattr(db_schema, "SCHEMA", db_schema.SCHEMA + "\nCREATE TABLE half_made (;\n")
    path = tmp_path / "origenerator.db"

    with pytest.raises(sqlite3.OperationalError):
        Database(path)

    with closing(sqlite3.connect(path)) as conn:
        assert _tables(conn) == set()


def test_the_replayed_column_list_is_the_tables_own_order(opened):
    assert tuple(
        column for column, *_ in SCHEMA["generations"]) == GENERATION_COLUMNS


COLUMNS_AS_FIRST_SHIPPED_AND_NEVER_EDITED = {
    "combine_video_uses": {
        "id", "intent", "video_prompt_id", "generation_prompt_id", "created_at"},
    "custom_folder_generations": {"folder_id", "prompt_id", "position"},
    "custom_folder_items": {
        "folder_id", "folder_key", "level", "ref_prompt_id", "position"},
    "custom_folders": {"id", "name", "created_at"},
    "deletions": {"prompt_id", "row_json", "batch_json", "deleted_at"},
    "folder_meta": {"folder_key", "custom_name", "favorite"},
    "item_numbers": {"prompt_id", "folder_key", "number"},
    "generations": {
        "id", "prompt_id", "source", "workflow_name", "workflow_version",
        "status", "positive_prompt", "negative_prompt", "seed", "params_json",
        "workflow_json", "output_files", "thumbnail_path", "error_message",
        "created_at", "completed_at"},
    "requests": {
        "prompt_id", "source_prompt_id", "heard", "term", "polarity", "action",
        "old_positive", "old_negative", "new_positive", "new_negative",
        "created_at"},
    "request_turns": {"id", "prompt_id", "said", "answered", "old_positive", "old_negative",
                      "new_positive", "new_negative", "created_at"},
    "seed_uses": {
        "id", "kind", "seed_key", "seed", "width", "height", "thumbnail_path",
        "created_at"},
    "unstarted_asks": {"id", "kind", "asked_json", "asked_at"},
}


@pytest.mark.parametrize("table", sorted(SCHEMA))
def test_every_column_either_shipped_with_the_table_or_the_migration_adds_it(table):
    assert {column for column, *_ in SCHEMA[table]} == (
        COLUMNS_AS_FIRST_SHIPPED_AND_NEVER_EDITED[table] | set(ADDED_COLUMNS.get(table, ())))



def _todays_table_without(conn: sqlite3.Connection, table: str, dropped: set) -> None:
    columns = []
    for name, type_, not_null, default, pk in SCHEMA[table]:
        if name in dropped:
            continue
        parts = [name, type_]
        if pk:
            parts.append("PRIMARY KEY")
        if not_null:
            parts.append("NOT NULL")
        if default is not None:
            # SQLite needs parentheses around a function default such as datetime('now') and accepts them on a literal.
            parts.append(f"DEFAULT ({default})")
        columns.append(" ".join(parts))
    conn.execute(f"CREATE TABLE {table} ({', '.join(columns)})")


@pytest.mark.parametrize("table", sorted(ADDED_COLUMNS))
def test_a_database_made_before_these_columns_gains_every_one(tmp_path, table):
    path = tmp_path / f"older-{table}.db"
    with sqlite3.connect(path) as conn:
        _todays_table_without(conn, table, set(ADDED_COLUMNS[table]))

    Database(path)

    with sqlite3.connect(path) as conn:
        found = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    assert found == {column for column, *_ in SCHEMA[table]}


def test_opening_a_database_that_is_already_up_to_date_changes_nothing_in_it(tmp_path):
    path = tmp_path / "older.db"
    with sqlite3.connect(path) as conn:
        for table in ADDED_COLUMNS:
            _todays_table_without(conn, table, set(ADDED_COLUMNS[table]))
    Database(path)
    with sqlite3.connect(path) as conn:
        once = conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()

    Database(path)

    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall() == once


@pytest.mark.parametrize("table", sorted(ADDED_COLUMNS))
def test_a_migrated_column_is_declared_the_way_the_schema_declares_it(tmp_path, table):
    path = tmp_path / f"older-{table}.db"
    with sqlite3.connect(path) as conn:
        _todays_table_without(conn, table, set(ADDED_COLUMNS[table]))

    Database(path)

    with sqlite3.connect(path) as conn:
        migrated = {row[1]: (row[2], row[3], row[4]) for row in
                    conn.execute(f"PRAGMA table_info({table})")}
    fresh = {name: (type_, not_null, default)
             for name, type_, not_null, default, _ in SCHEMA[table]}
    for column in ADDED_COLUMNS[table]:
        assert migrated[column] == fresh[column], column


def test_a_library_that_named_the_folder_holdings_the_old_way_keeps_them(tmp_path):
    path = tmp_path / "origenerator.db"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE custom_folders (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now')))")
        conn.execute(
            "CREATE TABLE custom_collection_members (folder_id INTEGER NOT NULL, "
            "folder_key TEXT NOT NULL, level TEXT, ref_prompt_id TEXT, "
            "position INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (folder_id, folder_key))")
        conn.execute("INSERT INTO custom_folders (id, name) VALUES (1, 'Favorites')")
        conn.executemany(
            "INSERT INTO custom_collection_members VALUES (?, ?, ?, ?, ?)",
            [(1, "image/sdxl_t2i", "settings", "i1", 0),
             (1, "image/flux_t2i", "settings", "i2", 1)])

    db = Database(path)

    assert "custom_folder_items" in db_schema.RENAMED_TABLES.values(), (
        "the entry stays for as long as a database written before the rename might be opened")
    assert db.list_custom_collections() == [
        {"id": 1, "name": "Favorites", "side": None,
         "folders": ["image/sdxl_t2i", "image/flux_t2i"], "items": []}]
    with sqlite3.connect(path) as conn:
        assert "custom_collection_members" not in _tables(conn)


def _a_library_that_kept_favorites_under_the_old_name(path: Path, *, both: bool = False) -> None:
    with sqlite3.connect(path) as conn:
        for table in ("generations", "folder_meta"):
            columns = [(FAVORITE_BEFORE_ITS_RENAME if name == "favorite" else name, *rest)
                       for name, *rest in SCHEMA[table]]
            if both:
                columns += [column for column in SCHEMA[table] if column[0] == "favorite"]
            declared = [f"{name} {type_}{' PRIMARY KEY' if pk else ''}{' NOT NULL' if not_null else ''}"
                        f"{f' DEFAULT ({default})' if default is not None else ''}"
                        for name, type_, not_null, default, pk in columns]
            conn.execute(f"CREATE TABLE {table} ({', '.join(declared)})")
        conn.executemany(
            "INSERT INTO generations (prompt_id, workflow_name, workflow_version, params_json,"
            f" workflow_json, {FAVORITE_BEFORE_ITS_RENAME}) VALUES (?, 'sdxl_t2i', 'v1', '{{}}', '{{}}', ?)",
            [("loved", 1), ("plain", 0)])
        conn.executemany(
            f"INSERT INTO folder_meta (folder_key, {FAVORITE_BEFORE_ITS_RENAME}) VALUES (?, ?)",
            [("image/sdxl_t2i", 1), ("image/flux_t2i", 0)])
        if both:
            conn.execute("UPDATE generations SET favorite = 1 WHERE prompt_id = 'plain'")


def _names(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def test_a_library_that_kept_its_favorites_under_the_old_name_keeps_every_one(tmp_path):
    path = tmp_path / "origenerator.db"
    _a_library_that_kept_favorites_under_the_old_name(path)

    Database(path)
    db = Database(path)

    assert ({pid: db.get_generation(pid)["favorite"] for pid in ("loved", "plain")},
            {key: meta["favorite"] for key, meta in db.folder_meta_map().items()}) == (
        {"loved": 1, "plain": 0}, {"image/sdxl_t2i": True, "image/flux_t2i": False})
    with closing(sqlite3.connect(path)) as conn:
        assert {table: _names(conn, table) for table in ("generations", "folder_meta")} == {
            table: [name for name, *_ in SCHEMA[table]] for table in ("generations", "folder_meta")}


def test_a_library_holding_both_names_keeps_a_favorite_either_one_marked(tmp_path):
    path = tmp_path / "origenerator.db"
    _a_library_that_kept_favorites_under_the_old_name(path, both=True)

    db = Database(path)

    assert {pid: db.get_generation(pid)["favorite"] for pid in ("loved", "plain")} == {
        "loved": 1, "plain": 1}
    with closing(sqlite3.connect(path)) as conn:
        assert set(_names(conn, "generations")) == {name for name, *_ in SCHEMA["generations"]}


def test_an_item_in_the_trash_from_before_the_rename_comes_back_a_favorite(tmp_path):
    path = tmp_path / "origenerator.db"
    _a_library_that_kept_favorites_under_the_old_name(path)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE deletions (prompt_id TEXT PRIMARY KEY, row_json TEXT NOT NULL,"
                     " batch_json TEXT NOT NULL, deleted_at TEXT NOT NULL DEFAULT (datetime('now')))")
        conn.execute("INSERT INTO deletions (prompt_id, row_json, batch_json) VALUES (?, ?, '{}')",
                     ("gone", json.dumps({"prompt_id": "gone", FAVORITE_BEFORE_ITS_RENAME: 1})))

    Database(path)

    with closing(sqlite3.connect(path)) as conn:
        held = json.loads(conn.execute("SELECT row_json FROM deletions").fetchone()[0])
    assert held == {"prompt_id": "gone", "favorite": 1}


def test_an_item_left_in_the_trash_under_the_old_name_after_its_columns_were_renamed_comes_back_a_favorite(
        tmp_path):
    path = tmp_path / "origenerator.db"
    Database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO deletions (prompt_id, row_json, batch_json) VALUES (?, ?, '{}')",
                     ("gone", json.dumps({"prompt_id": "gone", FAVORITE_BEFORE_ITS_RENAME: 1})))

    Database(path)

    with closing(sqlite3.connect(path)) as conn:
        held = json.loads(conn.execute("SELECT row_json FROM deletions").fetchone()[0])
    assert held == {"prompt_id": "gone", "favorite": 1}


def _row_with(params: dict) -> tuple:
    return ("p1", "sdxl_t2i", "v1", "completed", json.dumps(params), "{}")


def test_a_seed_kept_before_kinds_were_is_a_videos_when_a_sound_seed_was_kept_with_it(tmp_path):
    path = tmp_path / "origenerator.db"
    with sqlite3.connect(path) as conn:
        _todays_table_without(conn, "seed_uses", {"media_type"})
        conn.executemany(
            "INSERT INTO seed_uses (kind, seed_key, seed, created_at) VALUES (?, ?, ?, ?)",
            [("drawn", "noise_seed", 11, "2026-10-20 10:00:00"),
             ("drawn", "audio_seed", 12, "2026-10-20 10:00:01"),
             ("drawn", "noise_seed", 21, "2026-10-20 11:00:00"),
             ("canceled", "seed", 31, "2026-10-20 12:00:00"),
             ("canceled", "audio_seed", 32, "2026-10-20 12:00:00"),
             ("drawn", "seed", 41, "2026-10-20 12:00:00")])

    db = Database(path)

    assert {use["seed"]: use["media_type"] for use in db.list_seed_uses()} == {
        11: "video", 12: "video", 21: "image", 31: "video", 32: "video", 41: "image"}


def test_the_seed_a_tab_picked_for_its_next_press_is_forgotten_when_the_library_opens(tmp_path):
    path = tmp_path / "origenerator.db"
    Database(path)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO generations (prompt_id, workflow_name, workflow_version, status,"
            " params_json, workflow_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (*_row_with({"seed": 7}), "2026-10-20 10:00:00"))
        conn.executemany(
            "INSERT INTO seed_uses (kind, seed_key, seed, media_type, created_at)"
            " VALUES (?, 'seed', ?, 'image', ?)",
            [("drawn", 11, "2026-10-20 10:00:01"), ("drawn", 22, "2026-10-20 10:30:00"),
             ("canceled", 33, "2026-10-20 10:00:02")])

    db = Database(path)

    assert {use["seed"] for use in db.list_seed_uses()} == {22, 33}


def test_a_seed_picked_after_a_press_whose_item_is_in_the_trash_is_forgotten_too(tmp_path):
    path = tmp_path / "origenerator.db"
    Database(path)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO deletions (prompt_id, row_json, batch_json) VALUES (?, ?, ?)",
                     ("p1", json.dumps({"prompt_id": "p1", "created_at": "2026-10-20 10:00:00"}),
                      "{}"))
        conn.execute("INSERT INTO seed_uses (kind, seed_key, seed, media_type, created_at)"
                     " VALUES ('drawn', 'seed', 11, 'image', '2026-10-20 10:00:01')")

    db = Database(path)

    assert db.list_seed_uses() == []


def test_a_database_that_carried_branch_curation_loses_the_table(tmp_path):

    path = tmp_path / "origenerator.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE branch_curation (branch TEXT PRIMARY KEY, state_json TEXT NOT NULL)")
    Database(path)
    with sqlite3.connect(path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "branch_curation" not in tables


def test_a_day_another_site_gave_comes_back_a_day_and_a_midnight_made_here_stays(tmp_path):
    path = tmp_path / "test.db"
    Database(path).insert_rows([
        {"prompt_id": "from-a-site", "source": "outside", "workflow_name": "outside", "workflow_version": "v001", "params_json": "{}", "workflow_json": "{}",
         "created_at": "2025-03-02 00:00:00"},
        {"prompt_id": "its-frame", "source": "starting_frame", "workflow_name": "outside", "workflow_version": "v001", "params_json": "{}", "workflow_json": "{}",
         "created_at": "2025-03-01 00:00:00"},
        {"prompt_id": "made-here", "source": "generated", "workflow_name": "sdxl_t2i", "workflow_version": "v001", "params_json": "{}", "workflow_json": "{}",
         "created_at": "2025-03-03 00:00:00"}])

    Database(path)

    with closing(sqlite3.connect(path)) as conn:
        assert dict(conn.execute("SELECT prompt_id, created_at FROM generations")) == {
            "from-a-site": "2025-03-02", "its-frame": "2025-03-01",
            "made-here": "2025-03-03 00:00:00"}


def _a_library_from_before_images_were_images(path: Path) -> None:
    Database(path)
    with sqlite3.connect(path) as conn:
        conn.execute(f"ALTER TABLE generations RENAME COLUMN image_state TO {db_schema.IMAGE_STATE_BEFORE_ITS_RENAME}")
        conn.execute(
            "INSERT INTO generations (prompt_id, source, workflow_name, workflow_version, status,"
            f" params_json, workflow_json, {db_schema.IMAGE_STATE_BEFORE_ITS_RENAME})"
            " VALUES ('drawn', 'imported', 'sdxl_t2i', 'v1', 'completed', '{}', '{}', 'state one')")
        conn.execute(
            "INSERT INTO generations (prompt_id, source, workflow_name, workflow_version, status,"
            " params_json, workflow_json) VALUES ('theirs', 'outside', ?, 'outside', 'completed', '{}', '{}')",
            (db_schema.OUTSIDE_IMAGE_BEFORE_ITS_RENAME + "a-site",))
        conn.execute("INSERT INTO deletions (prompt_id, row_json, batch_json) VALUES (?, ?, '{}')",
                     ("gone", json.dumps({"prompt_id": "gone",
                                          db_schema.IMAGE_STATE_BEFORE_ITS_RENAME: "state two",
                                          "workflow_name": db_schema.OUTSIDE_IMAGE_BEFORE_ITS_RENAME
                                          + "a-site"})))
        conn.execute("INSERT INTO folder_meta (folder_key, favorite) VALUES (?, 1)",
                     ("image/" + db_schema.OUTSIDE_IMAGE_BEFORE_ITS_RENAME + "a-site",))


def test_a_library_that_kept_image_states_under_the_old_name_keeps_every_one(tmp_path):
    path = tmp_path / "origenerator.db"
    _a_library_from_before_images_were_images(path)

    db = Database(path)

    assert db.get_generation("drawn")["image_state"] == "state one"
    with closing(sqlite3.connect(path)) as conn:
        assert _names(conn, "generations") == [name for name, *_ in SCHEMA["generations"]]


def test_an_image_another_site_made_is_filed_under_the_new_workflow_name(tmp_path):
    path = tmp_path / "origenerator.db"
    _a_library_from_before_images_were_images(path)

    db = Database(path)

    assert db.get_generation("theirs")["workflow_name"] == "outside image:a-site"


def test_an_item_in_the_trash_from_before_images_were_images_comes_back_with_its_state(tmp_path):
    path = tmp_path / "origenerator.db"
    _a_library_from_before_images_were_images(path)

    Database(path)

    with closing(sqlite3.connect(path)) as conn:
        held = json.loads(conn.execute("SELECT row_json FROM deletions").fetchone()[0])
    assert held == {"prompt_id": "gone", "image_state": "state two",
                    "workflow_name": "outside image:a-site"}


def test_a_folder_of_another_sites_images_keeps_its_star_under_the_new_workflow_name(tmp_path):
    path = tmp_path / "origenerator.db"
    _a_library_from_before_images_were_images(path)

    db = Database(path)

    assert db.folder_meta_map()["image/outside image:a-site"]["favorite"]


def test_a_library_an_older_copy_gave_the_old_column_back_keeps_a_state_either_one_holds(tmp_path):
    path = tmp_path / "origenerator.db"
    Database(path)
    with sqlite3.connect(path) as conn:
        conn.execute(f"ALTER TABLE generations ADD COLUMN {db_schema.IMAGE_STATE_BEFORE_ITS_RENAME} TEXT")
        for prompt_id, state, old_state in (("new", "state one", None), ("old", None, "state two")):
            conn.execute(
                "INSERT INTO generations (prompt_id, source, workflow_name, workflow_version, status,"
                f" params_json, workflow_json, image_state, {db_schema.IMAGE_STATE_BEFORE_ITS_RENAME})"
                " VALUES (?, 'imported', 'sdxl_t2i', 'v1', 'completed', '{}', '{}', ?, ?)",
                (prompt_id, state, old_state))

    db = Database(path)

    assert {pid: db.get_generation(pid)["image_state"] for pid in ("new", "old")} == {
        "new": "state one", "old": "state two"}
