import pytest

from tests import real_db


def test_a_database_made_outside_a_tests_own_folder_is_refused_rather_than_written_into_the_checkout(
        monkeypatch):
    monkeypatch.setattr(real_db, "THIS_TESTS_FOLDER", None)
    with pytest.raises(RuntimeError, match="outside a test"):
        real_db.database_of([])
