from __future__ import annotations

from dataclasses import replace

import pytest
from funestra.main_hud import OSR2_DRIVING, OSR2_PARKED, OSR2_RETRACTED
from funestra.osr2_turns import TCODE_OFF, TCODE_ON
from funestra.osr2_visualizer import DRIVEN_BY_FUNSCRIPT, DRIVEN_BY_ROBOT_HAND

from origenerator import osr2_beat_here
from origenerator.gui import omnipause
from origenerator.gui.osr2_driving import Osr2Driving
from tests.osr2_seat_support import DRIVING_SCRIPT, SeatedSlideshow


@pytest.fixture
def slideshow(tmp_path):
    return SeatedSlideshow(tmp_path)


@pytest.fixture
def device():
    return {"on": True}


@pytest.fixture
def broker():
    return []


@pytest.fixture
def driving(qapp, slideshow, device, broker):
    omnipause.freeze(False)
    driving = Osr2Driving(lambda: slideshow, hosted=False, device_on=lambda: device["on"],
                          ask_the_broker=broker.append)
    driving.control.set_state(OSR2_DRIVING)
    yield driving
    omnipause.freeze(False)


def test_a_video_with_a_funscript_drives_the_osr2_and_the_robot_hand_stops(driving, slideshow):
    slideshow.forget_what_it_was_told()

    slideshow.shows(status=DRIVING_SCRIPT)
    driving.reconcile()

    assert slideshow.genau_told() == ["PAUSE", TCODE_ON]
    assert slideshow.told() == [TCODE_ON]
    assert driving.control.source() == DRIVEN_BY_FUNSCRIPT


def test_a_video_with_no_funscript_is_driven_by_the_robot_hand(driving, slideshow):
    assert slideshow.told()[-1] == TCODE_OFF
    assert slideshow.genau_told()[-2:] == [TCODE_ON, "RESUME"]
    assert driving.control.source() == DRIVEN_BY_ROBOT_HAND


def test_a_funscripts_resting_stretch_is_driven_by_the_robot_hand(driving, slideshow):
    slideshow.shows(status=DRIVING_SCRIPT)
    driving.reconcile()
    slideshow.forget_what_it_was_told()

    slideshow.shows(status=replace(DRIVING_SCRIPT, funscript_driving=False))
    driving.reconcile()

    assert slideshow.told() == [TCODE_OFF]
    assert slideshow.genau_told() == [TCODE_ON, "RESUME"]


def test_with_genau_showing_the_robot_hand_drives_whatever_the_funscript_says(driving, slideshow):
    slideshow.shows(status=DRIVING_SCRIPT)
    driving.reconcile()
    slideshow.forget_what_it_was_told()

    slideshow.shows(kino_shows=False)
    driving.reconcile()

    assert slideshow.told() == [TCODE_OFF]
    assert slideshow.genau_told() == [TCODE_ON, "RESUME"]


def test_switching_control_off_parks_the_osr2(driving, slideshow):
    slideshow.forget_what_it_was_told()

    driving.control.set_state(OSR2_PARKED)

    assert slideshow.genau_told() == [TCODE_OFF, "RESUME", "PARK"]


def test_switching_control_off_asks_the_broker_to_park_the_osr2_and_on_again_to_resume(driving, broker):
    broker.clear()

    driving.control.set_state(OSR2_PARKED)
    driving.control.set_state(OSR2_DRIVING)

    assert broker == ["PARK", "RESUME"]


def test_pulling_the_osr2_back_retracts_it(driving, slideshow):
    slideshow.forget_what_it_was_told()

    driving.control.set_state(OSR2_RETRACTED)

    assert slideshow.genau_told() == [TCODE_OFF, "RESUME", "RETRACT"]


def test_a_paused_room_stops_the_robot_hand_and_parks_the_osr2(driving, slideshow):
    slideshow.forget_what_it_was_told()

    omnipause.freeze(True)

    assert slideshow.genau_told() == ["PAUSE", TCODE_ON, "PARK"]


def test_an_osr2_switched_off_leaves_genau_playing_on_its_own(driving, slideshow, device):
    slideshow.forget_what_it_was_told()
    device["on"] = False

    driving.reconcile()

    assert slideshow.genau_told() == ["PAUSE", TCODE_ON, "PLAY_WITHOUT_THE_OSR2 1"]


def test_saying_the_same_turn_again_tells_nobody_anything(driving, slideshow):
    slideshow.forget_what_it_was_told()

    driving.reconcile()

    assert (slideshow.told(), slideshow.genau_told()) == ([], [])


def test_a_new_slideshows_genau_is_given_the_robot_hands_settings_and_the_max_intensity(
        qapp, tmp_path, device):
    first = SeatedSlideshow(tmp_path / "first")
    second = SeatedSlideshow(tmp_path / "second")
    in_front = [first]
    driving = Osr2Driving(lambda: in_front[0], hosted=False, device_on=lambda: device["on"])
    driving.robot_hand.take_saved({"speed": 70, "amplitude": 100, "center": 50})
    driving.control.set_max_intensity(60)

    in_front[0] = second
    driving.reconcile()

    assert second.genau_told()[:2] == ["SPEED 70", "SET_MAX_INTENSITY 60"]
    assert "SET_MAX_INTENSITY 60" in second.told()


def test_a_new_max_intensity_reaches_the_robot_hand_and_the_funscript(driving, slideshow):
    slideshow.forget_what_it_was_told()

    driving.control.set_max_intensity(40)

    assert slideshow.genau_told() == ["SET_MAX_INTENSITY 40"]
    assert slideshow.told() == ["SET_MAX_INTENSITY 40"]


def test_a_window_still_loading_tells_the_osr2_nothing_until_it_shows(qapp, slideshow, device):
    omnipause.freeze(False)
    driving = Osr2Driving(lambda: slideshow, hosted=False, device_on=lambda: device["on"],
                          waits_for_the_window=True)
    driving.control.set_state(OSR2_DRIVING)
    before = (driving.control.source(), slideshow.genau_told())

    driving.the_window_is_up()

    assert (before[0], before[1][-3:]) == (None, [TCODE_OFF, "RESUME", "PARK"])
    assert (driving.control.source(), slideshow.genau_told()[-2:]) == (
        DRIVEN_BY_ROBOT_HAND, [TCODE_ON, "RESUME"])


def test_with_no_slideshow_nothing_drives(qapp, device):
    driving = Osr2Driving(lambda: None, hosted=False, device_on=lambda: device["on"])

    driving.control.set_state(OSR2_DRIVING)

    assert driving.control.source() is None


def test_in_fun_time_this_app_never_drives(qapp, slideshow):
    driving = Osr2Driving(lambda: slideshow, hosted=True, device_on=lambda: True)

    driving.control.set_state(OSR2_DRIVING)

    assert (driving.robot_hand, slideshow.genau_told()) == (None, [])


def test_playing_again_lets_the_funscript_drive_again(driving, slideshow):
    slideshow.shows(status=DRIVING_SCRIPT)
    omnipause.freeze(True)
    slideshow.forget_what_it_was_told()

    omnipause.freeze(False)

    assert slideshow.genau_told() == ["PAUSE", TCODE_ON]
    assert slideshow.told() == [TCODE_ON]


def test_quitting_the_app_lets_go_of_the_beat(qapp, monkeypatch):
    let_go = []
    monkeypatch.setattr(osr2_beat_here, "let_go_of_the_beat", lambda: let_go.append(True))
    Osr2Driving(lambda: None, hosted=True)

    qapp.aboutToQuit.emit()

    assert let_go, "the port the Generate tab hears Genau's pace on is given back"


def test_pausing_asks_the_broker_to_park_the_osr2_and_playing_again_to_resume(driving, broker):
    broker.clear()

    omnipause.freeze(True)
    omnipause.freeze(False)

    assert broker == ["PARK", "RESUME"]


def test_quitting_under_a_pause_leaves_the_osr2_parked(driving, broker, qapp):
    broker.clear()
    omnipause.freeze(True)

    qapp.aboutToQuit.emit()

    assert set(broker) == {"PARK"}


def test_quitting_while_the_osr2_is_driven_asks_the_broker_to_park_it(driving, broker, qapp):
    broker.clear()

    qapp.aboutToQuit.emit()

    assert broker == ["PARK"]


def test_quitting_leaves_a_retracted_osr2_retracted(driving, broker, qapp):
    driving.control.set_state(OSR2_RETRACTED)
    broker.clear()

    qapp.aboutToQuit.emit()

    assert broker == ["RETRACT"]


def test_quitting_in_fun_time_leaves_the_osr2_to_fun_time(driving, broker, qapp):
    driving.leave_the_device_to_the_session()
    broker.clear()

    qapp.aboutToQuit.emit()

    assert broker == []
