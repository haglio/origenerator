from __future__ import annotations

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from origenerator.gui.pick_a_frame_window import PickAFrameWindow


class _Frames:
    count, fps = 121, 24.0

    def __init__(self):
        self.read: list[int] = []

    def frame_at(self, index):
        self.read.append(index)
        return Image.new("RGB", (32, 48), (index, 0, 0)) if index < self.count else None


def _window(qtbot, at=0):
    frames = _Frames()
    window = PickAFrameWindow(frames, "5E1F02A9 004", at=at)
    qtbot.addWidget(window)
    return window, frames


def test_the_window_is_titled_by_the_video_it_picks_from(qtbot):
    window, _ = _window(qtbot)

    assert window.windowTitle() == "Pick a frame of 5E1F02A9 004"


def test_it_opens_on_the_frame_the_box_holds(qtbot):
    window, frames = _window(qtbot, at=78)

    assert window.index == 78
    assert frames.read[-1] == 78
    assert window.time_line.text() == "0:03.25 / 0:05.04   frame 79 of 121"


def test_the_step_buttons_move_one_frame_and_stop_at_the_ends(qtbot):
    window, _ = _window(qtbot, at=1)

    window.back.click()
    window.back.click()
    assert window.index == 0
    window.forward.click()
    assert window.index == 1


def test_the_arrow_keys_step_one_frame(qtbot):
    window, _ = _window(qtbot, at=120)

    qtbot.keyClick(window, Qt.Key.Key_Right)
    assert window.index == 120
    qtbot.keyClick(window, Qt.Key.Key_Left)
    assert window.index == 119


def test_the_bar_goes_to_the_frame_at_the_time_dragged_to(qtbot):
    window, frames = _window(qtbot)

    window.bar.scrubbed.emit(2500)

    assert window.index == 60
    assert frames.read[-1] == 60


def test_use_this_frame_closes_with_the_frame_picked(qtbot):
    window, _ = _window(qtbot, at=10)
    window.forward.click()

    window.use.click()

    assert window.result() == QDialog.DialogCode.Accepted
    assert window.index == 11
    assert window.use.isDefault()
    assert window.use.text() == "Use this frame"
