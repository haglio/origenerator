from __future__ import annotations

import pytest
from funestra import funestra_verbs, genau_controls
from funestra.robot_hand_presses import genau_line
from PySide6.QtCore import Qt

from origenerator.gui.motion_hud import apply_motion_key


class _Motion:
    def __init__(self):
        self.asked = []

    def press(self, action):
        line = genau_line(action)
        if line is None:
            return False
        self.asked.append(line)
        return True


_KEYS = [
    (Qt.Key.Key_J, funestra_verbs.SPEED_DOWN),
    (Qt.Key.Key_L, funestra_verbs.SPEED_UP),
    (Qt.Key.Key_7, genau_controls.AMPLITUDE_DOWN),
    (Qt.Key.Key_9, genau_controls.AMPLITUDE_UP),
    (Qt.Key.Key_U, genau_controls.CENTER_DOWN),
    (Qt.Key.Key_O, genau_controls.CENTER_UP),
    (Qt.Key.Key_I, genau_controls.CYCLE_SHAPE),
]


@pytest.mark.parametrize(("key", "asked"), _KEYS, ids=lambda v: getattr(v, "name", None))
def test_each_motion_key_asks_genaus_robot_hand_for_its_own_move(key, asked):
    motion = _Motion()

    handled = apply_motion_key(motion, key)

    assert handled is True
    assert motion.asked == [asked], (
        "the driver belongs to the whole app, since the device should not care which window is "
        "in front, so every surface that can drive it answers the same keys through this one "
        "helper, and the keys are Genau's own so the habit carries; the signs are the point: J "
        "and L are the same call in opposite directions, as are 7/9 and U/O, and a pair that "
        "agreed would leave one of the two keys doing nothing a user could see")


@pytest.mark.parametrize("key", [Qt.Key.Key_K, Qt.Key.Key_Slash, Qt.Key.Key_Semicolon],
                         ids=lambda v: getattr(v, "name", None))
def test_a_key_the_cluster_does_not_answer_falls_through_untouched(key):
    motion = _Motion()

    assert apply_motion_key(motion, key) is False
    assert motion.asked == []


def test_no_driver_means_every_key_falls_through():
    assert apply_motion_key(None, Qt.Key.Key_J) is False, (
        "inside a Fun Time session the OSR2 is the Main Funestra's alone and this app holds no "
        "driver, so none of these keys may be swallowed here")


def test_space_is_no_motion_key_since_it_pauses_the_room_as_in_fun_time():
    assert apply_motion_key(_Motion(), Qt.Key.Key_Space) is False


@pytest.mark.parametrize(("key", "faster"), [(Qt.Key.Key_J, False), (Qt.Key.Key_L, True)])
def test_j_and_l_step_the_playback_speed_while_the_robot_hand_is_not_driving_as_in_fun_time(
        key, faster):
    motion, stepped = _Motion(), []

    handled = apply_motion_key(motion, key, robot_hand_drives=lambda: False,
                               playback_speed=stepped.append)

    assert (handled, stepped, motion.asked) == (True, [faster], [])
