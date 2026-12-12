from __future__ import annotations

import sqlite3
import threading
from contextlib import closing

import pytest
from app_support.bell import ListeningBell

from origenerator.db_connection import SqliteFile


@pytest.fixture
def file(tmp_path) -> SqliteFile:
    database = SqliteFile(tmp_path / "example.db")
    with database.connect() as conn:
        conn.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
    return database


def test_what_a_block_wrote_is_there_for_the_next_one(file):
    with file.connect() as conn:
        conn.execute("INSERT INTO notes (body) VALUES (?)", ("scene one",))

    with file.connect() as conn:
        assert [r["body"] for r in conn.execute("SELECT body FROM notes")] == ["scene one"]


def test_the_log_names_the_rows_this_file_changed_since_it_was_last_asked(file):
    log = file.log_own_changes("notes", "body")
    log.changed_since_last_asked()
    with file.connect() as conn:
        conn.execute("INSERT INTO notes (body) VALUES ('scene one'), ('scene two')")
        conn.execute("UPDATE notes SET body = 'scene three' WHERE body = 'scene two'")

    assert log.changed_since_last_asked() == {"scene one", "scene two", "scene three"}
    assert log.changed_since_last_asked() == set()


def test_the_log_cannot_say_what_another_connection_changed(file):
    log = file.log_own_changes("notes", "body")
    log.changed_since_last_asked()
    with closing(sqlite3.connect(file.path)) as other, other:
        other.execute("INSERT INTO notes (body) VALUES ('scene one')")

    assert log.changed_since_last_asked() is None
    assert log.changed_since_last_asked() == set()


def test_the_log_cannot_say_anything_the_first_time_it_is_asked(file):
    assert file.log_own_changes("notes", "body").changed_since_last_asked() is None


def _write_half_a_batch(file):
    with file.connect() as conn:
        conn.execute("INSERT INTO notes (body) VALUES (?)", ("scene two",))
        raise ValueError("half a batch")


def test_a_block_that_raises_writes_nothing(file):
    with pytest.raises(ValueError, match="half a batch"):
        _write_half_a_batch(file)

    with file.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 0


def test_rows_come_back_by_column_name(file):
    with file.connect() as conn:
        conn.execute("INSERT INTO notes (body) VALUES (?)", ("scene three",))
        row = conn.execute("SELECT id, body FROM notes").fetchone()

    assert row["body"] == "scene three"


def test_the_version_moves_with_every_commit_though_the_watcher_never_writes(file):
    before = file.version()
    with file.connect() as conn:
        conn.execute("INSERT INTO notes (body) VALUES ('example')")
    assert file.version() != before


def test_a_long_read_leaves_the_file_free_for_every_other_thread(file):
    reading, done_reading = threading.Event(), threading.Event()

    def read_for_a_long_time():
        with file.reading() as conn:
            conn.execute("SELECT id, body FROM notes").fetchall()
            reading.set()
            done_reading.wait()

    long_read = threading.Thread(target=read_for_a_long_time, daemon=True)
    long_read.start()
    reading.wait()
    try:
        with file.connect() as conn:
            assert conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 0
    finally:
        done_reading.set()
        long_read.join()


def test_a_read_inside_a_block_sees_what_the_block_has_written(file):
    with file.connect() as conn:
        conn.execute("INSERT INTO notes (body) VALUES ('example')")
        with file.reading() as reader:
            assert reader.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 1


def _another_app_hears_of(file, statement: str) -> bool:
    listening = ListeningBell(file.path)
    try:
        with file.connect() as conn:
            conn.execute(statement)
        return listening.wait(0)
    finally:
        listening.close()


def test_the_other_apps_hear_a_write_once_it_is_kept(file):
    assert _another_app_hears_of(file, "INSERT INTO notes (body) VALUES ('scene one')")


def test_the_other_apps_hear_nothing_of_a_read(file):
    assert not _another_app_hears_of(file, "SELECT body FROM notes")
