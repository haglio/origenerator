from __future__ import annotations

from pathlib import Path

from funestra.osr2_visualizer import DriveHud, publish_drive
from funestra.robot_hand import WaveformShape

from origenerator.gui.funestra_program import genau_beside
from origenerator.gui.osr2_controls_state import osr2_controls_hud
from origenerator.gui.robot_hand_on_genau import RobotHandOnGenau


def _told(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _following(tmp_path, hand=None, *, readout=None):
    hand = hand or RobotHandOnGenau()
    genau = genau_beside(tmp_path)
    hand.follow(genau, readout)
    return hand, genau


def test_a_press_on_the_osr2_controls_is_told_to_the_slideshows_genau(tmp_path):
    hand, genau = _following(tmp_path)

    assert hand.press("robot_hand_amplitude_up") is True
    assert hand.press("robot_hand_center_40") is True

    assert _told(genau.command) == ["AMPLITUDE_UP", "CENTER 40"]


def test_a_press_that_is_no_robot_hand_press_is_left_to_others(tmp_path):
    hand, genau = _following(tmp_path)

    assert hand.press("genau_next_flick") is False
    assert _told(genau.command) == []


def test_with_no_slideshow_a_press_goes_nowhere_and_is_still_taken():
    assert RobotHandOnGenau().press("robot_hand_speed_up") is True


def test_what_genau_says_of_the_robot_hand_is_what_the_robot_hand_is_left_on(tmp_path):
    hand, genau = _following(tmp_path)
    publish_drive(genau.drive, DriveHud(speed=72, amplitude=90, center=40,
                                        shape=WaveformShape.TRIANGLE.value))
    genau.status.write_text("locked=1\nlearned=1\nrobot_hand_off=0\n", encoding="utf-8")

    assert hand.saved() == {"speed": 72, "amplitude": 90, "center": 40,
                            "shape": WaveformShape.TRIANGLE.value,
                            "human_inspired": True, "robot_hand_off": False}


def test_a_new_slideshows_genau_is_given_the_settings_the_last_one_was_left_on(tmp_path):
    hand, genau = _following(tmp_path / "first")
    publish_drive(genau.drive, DriveHud(speed=72, amplitude=100, center=50,
                                        shape=WaveformShape.TRIANGLE.value))
    genau.status.write_text("locked=1\nlearned=1\n", encoding="utf-8")
    hand.hear()

    _, next_genau = _following(tmp_path / "second", hand)

    assert _told(next_genau.command) == ["SPEED 72", "CYCLE_SHAPE", "LEARNED_ON"]


def test_the_controls_draw_what_the_slideshow_says_the_osr2_is_doing(tmp_path):
    readout = tmp_path / "osr2_readout.txt"
    hand, _ = _following(tmp_path, readout=readout)
    assert hand.drawn() is None

    publish_drive(readout, DriveHud(speed=55, position=300))

    assert hand.drawn() == DriveHud(speed=55, position=300)
    assert hand.drawn() == DriveHud(speed=55, position=300)


def test_the_settings_saved_come_back_on_the_next_launch(tmp_path):
    left = RobotHandOnGenau()
    left.take_saved({"speed": 61, "amplitude": 30, "center": 44, "shape": "sine",
                     "human_inspired": False, "robot_hand_off": True})
    reopened = RobotHandOnGenau()

    reopened.take_saved(left.saved())
    _, genau = _following(tmp_path, reopened)

    assert _told(genau.command) == ["SPEED 61", "AMP 30", "CENTER 44", "ROBOT_HAND_OFF"]


def test_the_settings_saved_before_this_version_still_come_back(tmp_path):
    hand = RobotHandOnGenau()

    hand.take_saved({"speed": 61, "amplitude": 100, "center": 50, "shape": "sine",
                     "human_inspired": True, "robot_hand_off": False})
    _, genau = _following(tmp_path, hand)

    assert _told(genau.command) == ["SPEED 61", "LEARNED_ON"]


def test_a_saved_shape_the_robot_hand_has_no_longer_leaves_the_controls_drawn_with_the_one_it_opens_on():
    hand = RobotHandOnGenau()

    hand.take_saved({"shape": "wobble"})

    assert osr2_controls_hud(hand.settings).drive == osr2_controls_hud().drive


def test_settings_that_no_longer_read_leave_genau_as_it_opens(tmp_path):
    hand = RobotHandOnGenau()

    hand.take_saved({"speed": "fast", "shape": 3})
    _, genau = _following(tmp_path, hand)

    assert _told(genau.command) == []
