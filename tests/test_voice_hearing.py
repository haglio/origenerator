from __future__ import annotations

import array
from unittest.mock import Mock

import pytest
from app_support.threading_utils import wait_until
from PySide6.QtWidgets import QApplication
from shared_ui.testing import appending_to
from voice_core.speech import HearsSpeech
from voice_core.testing import said, scripted_engines
from voice_core.whisper_reader import WhisperReader

from origenerator.voice.dictation import request_bias
from origenerator.voice.hearing import Hearing

ONE_30_MS_FRAME = 960
QUIET = bytes(ONE_30_MS_FRAME)
LOUD = array.array("h", [3000, -3000] * 240).tobytes()
ONE_UTTERANCE = [QUIET] * 15 + [LOUD] * 8 + [QUIET] * 20
PATIENCE_MS = 10_000


def _engines(readings, **more):
    return scripted_engines([said(*readings)], frames=ONE_UTTERANCE, **more)


def _said(qtbot, hearing):
    with qtbot.waitSignal(hearing.said, timeout=PATIENCE_MS) as arrived:
        hearing.start()
    hearing.close()
    return arrived.args[0]


def test_a_command_said_outright_arrives_as_its_own_words(qtbot):
    hearing = Hearing({"undo", "star it"}, engines=_engines(["star it"]))

    assert _said(qtbot, hearing) == "star it"


def test_a_word_arrives_with_the_time_it_began_to_be_said(qtbot):
    hearing = Hearing({"undo", "star it"}, engines=_engines(["star it"], clock=lambda: 50.0))

    with qtbot.waitSignal(hearing.said, timeout=PATIENCE_MS) as arrived:
        hearing.start()
    hearing.close()

    assert arrived.args[1] == pytest.approx(50.0, abs=2.0)


def test_a_sentence_arrives_as_the_words_it_was_taken_down_as(qtbot):
    hearing = Hearing({"undo"}, engines=_engines(
        ["[unk]"], take_down=lambda audio, hint: "make her hair longer"))

    assert _said(qtbot, hearing) == "make her hair longer"


def test_a_phrase_the_verifying_listener_reads_differently_arrives_as_the_sentence_it_was(qtbot):
    hearing = Hearing({"undo"}, engines=_engines(
        ["undo"], verifying_listener=lambda audio, hint: "undo the last one",
        take_down=lambda audio, hint: "undo the last one"))

    assert _said(qtbot, hearing) == "undo the last one"


def test_a_phrase_said_in_german_is_read_once_more_in_german_before_it_is_doubted(qtbot):
    hearing = Hearing({"genau"}, said_in={"genau": "de"}.get, engines=_engines(
        ["genau"], verifying_listener=lambda audio, hint: "Good night.",
        verifying_listener_in={"de": lambda audio, hint: "Genau."},
        take_down=lambda audio, hint: "good night"))

    assert _said(qtbot, hearing) == "genau"


def test_a_quiet_sound_with_no_words_in_it_is_not_worth_a_caption(qtbot):
    faint = array.array("h", [400, -400] * 240).tobytes()
    engines = scripted_engines([said(""), said("")], take_down=lambda audio, hint: " . . . ",
                               frames=[QUIET] * 15 + [faint] * 8 + [QUIET] * 20 + ONE_UTTERANCE[15:])
    hearing = Hearing({"undo"}, engines=engines)
    arrived = []
    hearing.said.connect(appending_to(arrived))

    with qtbot.waitSignal(hearing.said, timeout=PATIENCE_MS):
        hearing.start()
    hearing.close()

    assert arrived == [" . . . "], (
        "the pause detector hears quiet sounds so that a quiet word gets through, and a quiet"
        " sound with no words in it is a chair, not something to answer")


def test_a_sound_with_no_words_in_it_arrives_as_nothing_so_the_caption_can_say_so(qtbot):
    hearing = Hearing({"undo"}, engines=_engines([""], take_down=lambda audio, hint: ""))

    assert _said(qtbot, hearing) == ""


def test_a_phrase_that_cannot_be_taken_back_by_voice_is_heard_only_as_the_first_reading(qtbot):
    hearing = Hearing({"mic off", "audio off"}, never_repaired={"mic off"}, engines=_engines(
        ["mic audio off", "mic off"], take_down=lambda audio, hint: "my audio is off"))

    assert _said(qtbot, hearing) == "my audio is off"


def test_a_microphone_that_cannot_be_opened_is_reported_with_its_reason(qtbot):
    engines = _engines(["undo"])
    engines.sounddevice.RawInputStream = Mock(side_effect=OSError("no input device"))
    hearing = Hearing({"undo"}, engines=engines)

    with qtbot.waitSignal(hearing.failed, timeout=PATIENCE_MS) as failed:
        hearing.start()
    hearing.close()

    assert failed.args == ["no input device"]


def test_left_to_itself_it_listens_the_way_this_app_needs(qtbot, monkeypatch):
    built = Mock()
    monkeypatch.setattr("origenerator.voice.hearing.CommandListener", built)
    monkeypatch.setattr("origenerator.config.VOICE_MODEL_NAME", "a-model")
    monkeypatch.setattr("origenerator.config.VOICE_DEVICE_NAME", "a-microphone")

    hearing = Hearing({"undo", "genau"}, said_in={"genau": "de"}.get)
    hearing.start()
    hearing.close()

    _rules, settings, _events, engines = built.call_args.args
    assert (settings.model_name, settings.device_name) == ("a-model", "a-microphone")
    assert settings.pauses is not None
    assert settings.speech_hint == request_bias()
    assert settings.miss_dir is None, "nothing said here reaches the disk"
    assert isinstance(engines.verifying_listener, WhisperReader)
    assert isinstance(engines.take_down, WhisperReader)
    assert engines.take_down is not engines.verifying_listener
    assert set(engines.verifying_listener_in) == {"de"}
    assert isinstance(engines.verifying_listener_in["de"], WhisperReader)
    assert isinstance(engines.hears_speech, HearsSpeech)
    assert not settings.listens_alone, "a running Fun Time or Action Setter Tool may still be heard"


def test_a_hearing_told_to_listen_alone_has_every_other_listener_muted_while_it_runs(qtbot, monkeypatch):
    built = Mock()
    monkeypatch.setattr("origenerator.voice.hearing.CommandListener", built)

    hearing = Hearing({"undo"}, listens_alone=True)
    hearing.start()
    hearing.close()

    _rules, settings, _events, _engines = built.call_args.args
    assert settings.listens_alone


def test_a_phrase_the_verifying_listener_doubts_is_told_as_a_miss_before_its_words(qtbot):
    hearing = Hearing({"undo"}, engines=_engines(
        ["undo"], verifying_listener=lambda audio, hint: "good night",
        take_down=lambda audio, hint: "good night"))
    told = []
    hearing.missed_it.connect(lambda miss, spoken_at: told.append(("miss", miss.shown)))
    hearing.said.connect(lambda words, spoken_at: told.append(("said", words)))

    hearing.start()
    wait_until(lambda: len(told) == 2, pump=QApplication.processEvents)
    hearing.close()

    assert told == [("miss", "not sure enough of: undo (press Enter to accept)"),
                    ("said", "good night")]
