from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from origenerator.gui.motion_hud import apply_motion_key


class _Motion:
    def __init__(self):
        self.asked = []

    def __getattr__(self, name):
        python_looking_around = name.startswith("_")
        if python_looking_around:
            raise AttributeError(name)
        return lambda *args: self.asked.append((name, *args))


_KEYS = [
    (Qt.Key.Key_Space, ("toggle",)),
    (Qt.Key.Key_J, ("adjust_speed", -5)),
    (Qt.Key.Key_L, ("adjust_speed", 5)),
    (Qt.Key.Key_7, ("adjust_amplitude", -10)),
    (Qt.Key.Key_9, ("adjust_amplitude", 10)),
    (Qt.Key.Key_U, ("adjust_center", -5)),
    (Qt.Key.Key_O, ("adjust_center", 5)),
    (Qt.Key.Key_I, ("cycle_shape",)),
]


@pytest.mark.parametrize(("key", "asked"), _KEYS, ids=lambda v: getattr(v, "name", None))
def test_each_motion_key_asks_the_driver_for_its_own_move(key, asked):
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
    assert apply_motion_key(None, Qt.Key.Key_Space) is False, (
        "inside a Fun Time session the OSR2 is the Main Funestra's alone and this app holds no "
        "driver, so none of these keys may be swallowed here")


def test_space_reaches_the_switch_it_is_given_rather_than_the_motions_own():
    motion = _Motion()
    pressed = []

    apply_motion_key(motion, Qt.Key.Key_Space, on_drive_toggle=lambda: pressed.append(1))

    assert pressed == [1]
    assert motion.asked == [], (
        "driving the OSR2 is one switch, the one handed in, so Space never starts the motion "
        "beside a script already streaming")


@pytest.mark.parametrize(("key", "faster"), [(Qt.Key.Key_J, False), (Qt.Key.Key_L, True)])
def test_j_and_l_step_the_playback_speed_while_the_robot_hand_is_not_driving_as_in_fun_time(
        key, faster):
    motion, stepped = _Motion(), []

    handled = apply_motion_key(motion, key, robot_hand_drives=lambda: False,
                               playback_speed=stepped.append)

    assert (handled, stepped, motion.asked) == (True, [faster], [])
