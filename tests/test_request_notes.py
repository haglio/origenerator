from __future__ import annotations

from origenerator.gui.request_notes import RequestNotes


def test_nothing_stays_up_until_a_request_is_being_said_or_worked_out():
    assert RequestNotes().staying == ""


def test_a_request_being_worked_out_stays_up_until_the_answer_to_it():
    notes = RequestNotes()
    asked = object()
    notes.working("working out no hat", asked)
    staying = notes.staying

    notes.answered(asked)

    assert (staying, notes.staying) == ("working out no hat", "")


def test_an_answer_to_another_request_leaves_the_one_being_worked_out_up():
    notes = RequestNotes()
    notes.working("working out no hat", object())

    notes.answered(object())

    assert notes.staying == "working out no hat"


def test_a_request_being_said_stays_up_over_one_being_worked_out_until_it_is_sent():
    notes = RequestNotes()
    notes.working("working out no hat", object())
    notes.dictating("Request: a red scarf")
    said = notes.staying

    notes.dictating("")

    assert (said, notes.staying) == ("Request: a red scarf", "working out no hat")
