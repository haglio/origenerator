from __future__ import annotations

import uuid

import pytest
from app_support import bell, live_session, win32

from origenerator import live_session_mark


def test_the_trainers_ask_for_the_very_mark_every_production_funestra_holds():
    assert live_session_mark.LIVE_SESSION == live_session.LIVE_SESSION


def test_a_held_mark_reads_as_a_funestra_playing_and_a_free_one_as_none(monkeypatch):
    name = f"Local\\origenerator-test-{uuid.uuid4().hex}"
    monkeypatch.setattr(live_session_mark, "LIVE_SESSION", name)
    held = win32.share_mutex(name)
    try:
        while_held = live_session_mark.is_live()
    finally:
        win32.release_mutex(held)

    assert (while_held, live_session_mark.is_live()) == (True, False)


@pytest.fixture
def bells_of_the_tests_own(monkeypatch):
    began = f"origenerator-test-{uuid.uuid4().hex}"
    monkeypatch.setattr(live_session_mark, "BEGAN_BELLS", (bell.bell_name(began),))
    return began


def test_a_trainer_waiting_hears_a_production_funestra_begin(bells_of_the_tests_own, monkeypatch):
    monkeypatch.setattr(live_session_mark, "is_live", lambda: True)
    waiting = live_session_mark.SessionNews()
    try:
        bell.ring(bells_of_the_tests_own)

        assert waiting.began_within(None)
    finally:
        waiting.close()


def test_a_ring_with_no_session_holding_the_mark_is_no_session_beginning(bells_of_the_tests_own, monkeypatch):
    monkeypatch.setattr(live_session_mark, "is_live", lambda: False)
    waiting = live_session_mark.SessionNews()
    try:
        bell.ring(bells_of_the_tests_own)

        assert not waiting.began_within(None)
    finally:
        waiting.close()


def test_a_wait_no_session_interrupts_ends_when_its_time_is_up(bells_of_the_tests_own):
    waiting = live_session_mark.SessionNews()
    try:
        assert not waiting.began_within(0)
    finally:
        waiting.close()


def test_with_every_bell_taken_the_wait_still_takes_its_time_and_looks_at_the_mark(monkeypatch):
    monkeypatch.setattr(live_session_mark, "BEGAN_BELLS", ())
    monkeypatch.setattr(live_session_mark, "is_live", lambda: True)
    slept = []

    began = live_session_mark.SessionNews(sleep=slept.append).began_within(5)

    assert (began, slept) == (True, [5])


def test_the_trainers_listen_on_the_very_bells_a_beginning_session_rings():
    assert live_session_mark.BEGAN_BELLS == tuple(bell.bell_name(live_session.BEGAN, slot)
                                                  for slot in range(bell.LISTENERS_PER_PATH))
