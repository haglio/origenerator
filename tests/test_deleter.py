from __future__ import annotations

from app_support.processes import SESSION_MARK

from origenerator.deleter import Deleter


def test_a_program_a_claude_session_started_deletes_for_that_session():
    assert Deleter.running_this({SESSION_MARK: "1"}) is Deleter.CLAUDE


def test_a_program_no_claude_session_started_deletes_for_the_person_using_it():
    assert Deleter.running_this({"PATH": "somewhere"}) is Deleter.PERSON
