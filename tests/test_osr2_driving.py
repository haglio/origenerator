from __future__ import annotations

import pytest
from app_support.osr2_hold import PARK
from funestra.main_hud import OSR2_DRIVING, OSR2_PARKED

from origenerator.gui.osr2_driving import Osr2Driving
from origenerator.osr2_driver import drive_script
from origenerator.osr2_motion_driver import Osr2MotionDriver
from tests.osr2_fakes import FakeBroker

SCRIPT = drive_script([{"at": 0, "pos": 0}, {"at": 500, "pos": 100}, {"at": 1000, "pos": 0}])


class _Player:
    def position(self):
        return 0


class _Surface:
    def __init__(self):
        self.target = None

    def osr2_drive_target(self):
        return self.target

    def shows_a_video_with_a_script(self, name):
        self.target = (name, _Player(), SCRIPT)

    def shows_something_without_a_script(self):
        self.target = None


@pytest.fixture
def broker():
    return FakeBroker()


@pytest.fixture
def surface():
    return _Surface()


@pytest.fixture
def driving(qapp, monkeypatch, broker, surface):
    monkeypatch.setattr("origenerator.osr2_driver.Osr2Broker", lambda: broker)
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
