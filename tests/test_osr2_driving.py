from __future__ import annotations

from dataclasses import replace

import pytest
from app_support.osr2_hold import PARK
from funestra.main_hud import OSR2_DRIVING, OSR2_PARKED
from funestra.osr2_visualizer import DRIVEN_BY_FUNSCRIPT, DriveHud

from origenerator.gui.osr2_driving import Osr2Driving
from origenerator.osr2_motion_driver import Osr2MotionDriver
from origenerator.script_on_the_funestra import drive_script
from tests.osr2_fakes import FakeBroker

SCRIPT = drive_script([{"at": 0, "pos": 0}, {"at": 500, "pos": 100}, {"at": 1000, "pos": 0}])


class _OneLog(FakeBroker):
    def __init__(self):
        super().__init__()
        self.log = []

    def want(self, wanted):
        super().want(wanted)
        self.log.append(("robot hand wants the osr2", wanted))


class _Player:
    def __init__(self, log):
        self._log = log

    def position(self):
        return 0

    def let_the_script_drive(self, drives):
        self._log.append(("funestra drives", drives))

    def set_max_intensity(self, level):
        pass


class _Surface:
    def __init__(self, log):
        self.target = None
        self._log = log

    def osr2_drive_target(self):
        return self.target

    def osr2_readout(self, hand):
        return replace(hand, driven=DRIVEN_BY_FUNSCRIPT)

    def shows_a_video_with_a_script(self, name):
        self.target = (name, _Player(self._log), SCRIPT)

    def shows_something_without_a_script(self):
        self.target = None


@pytest.fixture
def broker():
    return _OneLog()


@pytest.fixture
def surface(broker):
    return _Surface(broker.log)


@pytest.fixture
def driving(qapp, monkeypatch, broker, surface):
    monkeypatch.setattr("origenerator.script_on_the_funestra.ask_the_broker", broker.ask)
    driving = Osr2Driving(lambda: surface, hosted=False, motion=Osr2MotionDriver(broker=broker))
    driving.control.set_state(OSR2_DRIVING)
    broker.asked.clear()
    yield driving
    driving.driver.stop()
    driving.motion.stop()


def test_one_script_following_another_never_parks_the_osr2(driving, broker, surface):
    surface.shows_a_video_with_a_script("video one")
    driving.reconcile()
    surface.shows_a_video_with_a_script("video two")
    driving.reconcile()

    assert driving.driver.active
    assert PARK not in broker.asked


def test_a_script_following_the_robot_hand_never_parks_the_osr2(driving, broker, surface):
    surface.shows_a_video_with_a_script("video one")
    driving.reconcile()

    assert (driving.driver.active, driving.motion.active) == (True, False)
    assert PARK not in broker.asked


def test_the_robot_hand_following_a_script_never_parks_the_osr2(driving, broker, surface):
    surface.shows_a_video_with_a_script("video one")
    driving.reconcile()
    surface.shows_something_without_a_script()
    driving.reconcile()

    assert (driving.driver.active, driving.motion.active) == (False, True)
    assert PARK not in broker.asked


def test_switching_control_off_during_a_script_parks_the_osr2(driving, broker, surface):
    surface.shows_a_video_with_a_script("video one")
    driving.reconcile()
    driving.control.set_state(OSR2_PARKED)

    assert not driving.driver.active
    assert broker.asked[-1] == PARK


def test_a_script_ending_after_the_robot_hand_handed_over_while_paused_leaves_the_osr2_parked(
        driving, broker, surface):
    for device in (driving.motion, driving.driver):
        device.set_frozen(True)
    surface.shows_a_video_with_a_script("video one")
    driving.reconcile()
    surface.shows_something_without_a_script()
    driving.reconcile()

    assert driving.motion.active
    assert broker.asked[-1] == PARK


def test_the_robot_hand_lets_go_before_the_slideshows_funestra_takes_the_osr2(
        driving, broker, surface):
    broker.log.clear()
    surface.shows_a_video_with_a_script("video one")
    driving.reconcile()

    assert broker.log == [("robot hand wants the osr2", False), ("funestra drives", True)]


def test_the_robot_hand_takes_the_osr2_back_once_the_slideshows_funestra_lets_go(
        driving, broker, surface):
    surface.shows_a_video_with_a_script("video one")
    driving.reconcile()
    broker.log.clear()

    surface.shows_something_without_a_script()
    driving.reconcile()

    assert broker.log == [("funestra drives", False), ("robot hand wants the osr2", True)]


def test_with_funscripts_off_the_robot_hand_drives_through_a_video_with_a_script(
        driving, surface):
    surface.shows_a_video_with_a_script("video one")
    driving.reconcile()

    driving.control.set_funscripts_on(False)

    assert (driving.driver.active, driving.motion.active) == (False, True)


def test_funscripts_turned_back_on_take_the_osr2_from_the_robot_hand(driving, surface):
    surface.shows_a_video_with_a_script("video one")
    driving.control.set_funscripts_on(False)

    driving.control.set_funscripts_on(True)

    assert (driving.driver.active, driving.motion.active) == (True, False)


def test_funscripts_off_are_remembered_and_put_back(driving):
    driving.set_funscripts_on(False)

    assert driving.funscripts_on() is False
    driving.set_funscripts_on("nonsense")
    assert driving.funscripts_on() is False


def test_the_readout_is_the_one_of_the_funestra_in_front_while_funscripts_are_on(driving, surface):
    hand = DriveHud(speed=40)

    with_funscripts = driving.readout(hand)
    driving.control.set_funscripts_on(False)

    assert with_funscripts == surface.osr2_readout(hand)
    assert driving.readout(hand) == hand


def test_with_no_slideshow_in_front_the_readout_is_the_robot_hands(qapp, broker):
    driving = Osr2Driving(lambda: None, hosted=False, motion=Osr2MotionDriver(broker=broker))

    assert driving.readout(DriveHud(speed=40)) == DriveHud(speed=40)
