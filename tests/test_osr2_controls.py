from __future__ import annotations

import itertools
import os
import random
from dataclasses import replace

import pytest
from app_support.broker_state import BrokerState
from app_support.osr2_device import Osr2Mode, Osr2Trouble
from funestra import drive_layout
from funestra.hud_osr2 import state_for
from funestra.learned_model import LearnedModel, Phrase, classify
from funestra.main_hud import (
    BROKER_PRESS,
    FUNSCRIPTS_ON_OFF,
    OSR2_CONTROL_BUTTONS,
    OSR2_CONTROL_UNANSWERED,
    OSR2_DRIVING,
    OSR2_PARKED,
)
from funestra.main_hud_painter import hud_xy
from funestra.modes import MainMode, Osr2State
from funestra.osr2_part_painter import Osr2PartPainter
from funestra.osr2_visualizer import (
    DRIVEN_BY_FUNSCRIPT,
    DRIVEN_BY_NOTHING,
    DRIVEN_BY_PARKED,
    DRIVEN_BY_ROBOT_HAND,
)
from funestra.robot_hand import POSITION_MAX
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from origenerator import motion_engine
from origenerator.gui.osr2_control import Osr2Control
from origenerator.gui.osr2_controls import Osr2Controls
from origenerator.gui.osr2_controls_state import (
    Osr2Situation,
    drive_hud,
    osr2_controls_hud,
    osr2_controls_room,
    post_device_action,
)
from tests.motion_doubles import FakeMotion


def _controls(qtbot, motion=None, control=None):
    motion = motion if motion is not None else FakeMotion()
    controls = Osr2Controls(motion, control=control)
    qtbot.addWidget(controls)
    return controls, motion


def _said(mode, *, trouble=None) -> BrokerState:
    return BrokerState(pid=os.getpid(), mode=mode, trouble=trouble)


class _ABroker:
    def __init__(self, said: BrokerState | None) -> None:
        self.latest = said
        self.asked = 0
        self.listening = False
        self._news = None

    def ask(self, **_kw) -> BrokerState | None:
        self.asked += 1
        return self.latest

    def listen(self, on_news, **_kw) -> _ABroker:
        self._news, self.listening = on_news, True
        return self

    def close(self) -> None:
        self.listening = False

    def says(self, said: BrokerState | None) -> None:
        self.latest = said
        if self.listening:
            self._news()


def _a_broker(monkeypatch, said: BrokerState | None) -> _ABroker:
    broker = _ABroker(said)
    monkeypatch.setattr("origenerator.osr2.what_the_broker_says", broker.ask)
    monkeypatch.setattr("origenerator.osr2.listen_to_the_broker", broker.listen)
    return broker


def _press(controls, action):
    x, y, w, h = next(r for r, b in controls._painter.buttons if b.command == action)
    QTest.mousePress(controls, Qt.MouseButton.LeftButton, pos=QPoint(x + w // 2, y + h // 2))


def _slide(controls, along: float) -> None:
    max_intensity = next(t for t in controls._painter.tracks if t.axis == drive_layout.MAX_INTENSITY)
    x, y, w, h = max_intensity.rect
    QTest.mousePress(controls, Qt.MouseButton.LeftButton, pos=QPoint(x + round(along * (w - 1)), y + h // 2))


def test_the_osr2_controls_carry_no_filter_switches_of_their_own(qtbot):
    controls, _motion = _controls(qtbot)
    controls.drawing()
    for action in ("main_favorites", "main_enhanced"):
        assert action not in [b.command for _r, b in controls._painter.buttons]


def test_the_osr2_controls_are_up_while_nothing_drives_since_their_switch_is_what_starts_driving(qtbot):
    controls, motion = _controls(qtbot)
    controls.show()

    assert motion.active is False
    assert controls.isVisible()
    assert not controls._repaint.isActive()

    motion.active = True
    controls.refresh()

    assert controls.isVisible()
    assert controls._repaint.isActive()


def test_the_drawing_is_the_one_funestras_console_painter_paints(qtbot):
    controls, motion = _controls(qtbot)
    raw, size = controls.drawing()
    expected, expected_size = Osr2PartPainter().rgba(osr2_controls_hud(motion))
    assert (raw, size) == (expected, expected_size)


def test_cores_osr2_controls_are_the_consoles_osr2_section_alone(qtbot):
    controls, _motion = _controls(qtbot)
    controls.drawing()
    actions = [b.command for _rect, b in controls._painter.buttons]

    assert not any(a.endswith("_minimize") for a in actions)
    for gone in ("genau_prev_clip", "genau_next_clip", "main_lock", "genau_trash_clip",
                 "portrait_clip_seconds_down", "portrait_clip_seconds_up",
                 "landscape_clip_seconds_down", "landscape_clip_seconds_up"):
        assert gone not in actions, gone
    for kept in ("robot_hand_learned_on", "robot_hand_off",
                 "robot_hand_cycle_shape", "robot_hand_release",
                 "robot_hand_speed_up", "robot_hand_amplitude_up", "robot_hand_center_up"):
        assert kept in actions, kept


def test_the_osr2_controls_declare_the_buttons_this_app_answers(qtbot):
    _panel, motion = _controls(qtbot)

    hud = osr2_controls_hud(motion, Osr2Situation(control=OSR2_DRIVING))

    assert hud.main_hud_model.rows == ()
    assert [[b.command for b in row if b.command] for row in hud.main_hud_model.osr2_rows] == [
        ["robot_hand_park", FUNSCRIPTS_ON_OFF, "robot_hand_learned_on", "robot_hand_cycle_shape",
         "robot_hand_off"],
    ]
    assert [b.command for b in hud.main_hud_model.osr2_controls] == [BROKER_PRESS]


@pytest.mark.parametrize("running", [True, False])
def test_the_broker_button_is_lit_while_the_broker_runs_and_red_while_it_does_not(
        qtbot, monkeypatch, running):
    _a_broker(monkeypatch, _said(Osr2Mode.OFF) if running else None)
    controls, _motion = _controls(qtbot)

    controls.drawing()

    (broker,) = [b for _rect, b in controls._painter.buttons if b.command == BROKER_PRESS]
    assert (broker.lit, broker.warn) == (running, not running)


def test_a_press_on_the_broker_button_presses_the_broker(qtbot, monkeypatch):
    presses = []
    monkeypatch.setattr("origenerator.osr2.press_the_broker", lambda: presses.append(True))
    controls, _motion = _controls(qtbot)
    controls.drawing()

    _press(controls, BROKER_PRESS)

    assert presses == [True]


def test_the_osr2_controls_are_told_the_genau_mode():
    main_hud = osr2_controls_hud(FakeMotion()).main_hud_model

    assert main_hud.main_mode is MainMode.GENAU, (
        "this app's motion is made by the app itself over what is on screen, with no "
        "video's funscript under it to follow, so the OSR2 controls are told the Genau mode")


def test_a_room_paused_while_the_motion_has_the_device_sends_the_dot_home(qtbot):
    _panel, motion = _controls(qtbot)
    motion.parked_by_the_pause = True

    assert osr2_controls_hud(motion, Osr2Situation(control=OSR2_DRIVING)).main_hud_model.paused


def test_the_readouts_speed_amp_and_center_buttons_take_presses_while_the_room_is_paused(qtbot):
    motion = FakeMotion()
    motion.active = True
    motion.state.state.amplitude = 60
    motion.parked_by_the_pause = True
    painter = Osr2PartPainter()
    painter.rgba(osr2_controls_hud(motion, Osr2Situation(control=OSR2_DRIVING)))
    left, top = hud_xy()

    taken = [button.command for (x, y, w, h), button in painter.buttons
             if button.command.startswith(("robot_hand_speed", "robot_hand_amplitude", "robot_hand_center"))
             and painter.press_at(left + x + w // 2, top + y + h // 2) == button.command]

    assert len(taken) == 6


def test_every_button_the_osr2_controls_declare_does_something_here(qtbot, monkeypatch):
    broker_presses = []
    monkeypatch.setattr("origenerator.osr2.press_the_broker", lambda: broker_presses.append(True))
    control = FakeControl()
    controls, motion = _controls(qtbot, control=control)
    motion.active = True
    controls.drawing()
    main_hud = osr2_controls_hud(motion, Osr2Situation(control=control.state())).main_hud_model
    declared = [b.command for row in (*main_hud.rows, *main_hud.osr2_rows, main_hud.osr2_controls)
                for b in row if b.command]

    for command in declared:
        before = len(motion.calls) + len(control.asked) + len(broker_presses)
        _press(controls, command)
        assert len(motion.calls) + len(control.asked) + len(broker_presses) > before, command


def test_the_motion_buttons_reach_the_driver(qtbot):
    controls, motion = _controls(qtbot)
    motion.active = True
    motion.state.state.amplitude = 40
    controls.drawing()
    for action in ("robot_hand_speed_up", "robot_hand_amplitude_down", "robot_hand_center_up",
                   "robot_hand_learned_on", "robot_hand_cycle_shape", "robot_hand_off"):
        _press(controls, action)
    assert motion.calls == [("speed", 5), ("amp", -10), ("center", 5),
                            ("learned", True), "shape", "robot_hand_off"]


def test_the_x_lights_once_the_robot_hand_is_off_and_waveform_takes_the_motion_back(qtbot):
    controls, motion = _controls(qtbot)
    controls.drawing()
    _press(controls, "robot_hand_off")
    controls.drawing()

    assert next(b for _r, b in controls._painter.buttons if b.command == "robot_hand_off").lit
    _press(controls, "robot_hand_learned_off")
    assert motion.calls[-1] == ("learned", False)


def test_each_press_on_the_waveform_button_changes_the_face_it_wears(qtbot):
    controls, _motion = _controls(qtbot)
    faces = []
    for _waveform in motion_engine.WaveformShape:
        controls.drawing()
        faces.append(next(b.icon for _r, b in controls._painter.buttons
                          if b.command == "robot_hand_cycle_shape"))
        _press(controls, "robot_hand_cycle_shape")

    assert len(set(faces)) == len(motion_engine.WaveformShape)


class FakeControl(QObject):
    changed = Signal()
    settled = Signal()

    def __init__(self, state=OSR2_DRIVING, script=None):
        super().__init__()
        self._state = state
        self.script = script
        self.asked = []
        self.max_intensities = []
        self.funscripts_on = True

    def source(self):
        if self.script is not None and self.script.active:
            return "funscript"
        return "robot_hand"

    def state(self):
        return self._state

    def set_state(self, state):
        self._state = state
        self.asked.append(state)

    def set_max_intensity(self, level):
        self.max_intensities.append(level)

    def set_funscripts_on(self, on):
        self.funscripts_on = on
        self.asked.append(("funscripts_on", on))


def test_the_osr2_line_carries_the_max_intensity_the_motion_is_held_to(qtbot):
    motion = FakeMotion()
    motion.set_max_intensity(35)

    assert osr2_controls_hud(motion).main_hud_model.max_intensity == 35


def test_the_readout_carries_the_max_intensity_the_motion_is_held_to(qtbot):
    motion = FakeMotion()
    motion.set_max_intensity(40)

    assert drive_hud(motion.state, True).max_intensity == 40


def test_the_readout_under_a_funscript_carries_the_max_intensity_too(qtbot):
    script = FakeScript()
    control = FakeControl(script=script)
    _panel, motion = _controls(qtbot, control=control)
    motion.set_max_intensity(40)

    drive = osr2_controls_hud(motion, Osr2Situation(
        control=control.state(), script=script,
        readout=FakeReadout(driven=DRIVEN_BY_FUNSCRIPT))).drive

    assert (drive.driven, drive.max_intensity) == (DRIVEN_BY_FUNSCRIPT, 40)


def test_the_speed_plus_dims_where_the_max_intensity_stops_the_speed(qtbot):
    controls, motion = _controls(qtbot)
    motion.active = True
    motion.set_max_intensity(40)
    motion_engine.set_speed(motion.state.state, motion_engine.MAX_SPEED)
    controls.drawing()

    plus, minus = (next(b for _r, b in controls._painter.buttons if b.command == command)
                   for command in ("robot_hand_speed_up", "robot_hand_speed_down"))
    assert plus.dim
    assert not minus.dim


def test_the_max_intensity_slider_asks_the_apps_one_switch_for_the_level(qtbot):
    control = FakeControl()
    controls, motion = _controls(qtbot, control=control)
    controls.drawing()

    _slide(controls, 1.0)

    assert control.max_intensities == [100]
    assert motion.calls == []


def test_a_panel_with_no_switch_hands_the_max_intensity_to_the_motion(qtbot):
    controls, motion = _controls(qtbot)
    controls.drawing()

    _slide(controls, 0.0)

    assert motion.calls == [("max_intensity", 0)]


def test_a_new_max_intensity_says_the_level_it_holds_the_osr2_to(qtbot):
    said = []
    controls = Osr2Controls(FakeMotion(), say=said.append)
    qtbot.addWidget(controls)
    controls.drawing()

    _slide(controls, 0.0)

    assert said == ["Max intensity 0%"], "as Fun Time says it"


def test_the_osr2_controls_switch_is_the_apps_one_switch(qtbot):
    control = FakeControl()
    controls, _motion = _controls(qtbot, control=control)

    controls.drawing()
    _press(controls, OSR2_CONTROL_BUTTONS[OSR2_PARKED])
    controls.drawing()
    _press(controls, OSR2_CONTROL_BUTTONS[OSR2_DRIVING])

    assert control.asked == [OSR2_PARKED, OSR2_DRIVING], (
        "which press asks for which state is read off funestra's own mapping, so a press cannot "
        "drift from the button that lights")


def test_the_group_lights_the_state_the_switch_is_in(qtbot):
    control = FakeControl(OSR2_PARKED)
    controls, motion = _controls(qtbot, control=control)

    hud = osr2_controls_hud(motion, Osr2Situation(control=control.state()))

    assert hud.main_hud_model.osr2_control == OSR2_PARKED
    assert controls.drawing()[0]


def test_controls_handed_no_switch_draw_no_off_button(qtbot):
    controls, _motion = _controls(qtbot)

    controls.drawing()

    drawn = [button.command for _rect, button in controls._painter.buttons]
    assert OSR2_CONTROL_BUTTONS[OSR2_PARKED] not in drawn, (
        "with no switch handed over an off button is a switch nothing would hear")


def test_a_panel_with_no_switch_still_holds_the_motion(qtbot):
    controls, motion = _controls(qtbot)
    controls.drawing()

    _press(controls, OSR2_CONTROL_BUTTONS[OSR2_DRIVING])

    assert motion.calls == ["release"]


class FakeScript:
    parked_by_the_pause = False

    def __init__(self, active=True):
        self.active = active


class FakeReadout:
    def __init__(self, **worked_out):
        self._worked_out = worked_out
        self.handed = []

    def __call__(self, hand):
        self.handed.append(hand)
        return replace(hand, **self._worked_out)


def test_a_script_with_the_device_draws_its_own_line_in_green(qtbot):
    script = FakeScript()
    control = FakeControl(script=script)
    _panel, motion = _controls(qtbot, control=control)
    readout = FakeReadout(driven=DRIVEN_BY_FUNSCRIPT, position=1234, waveform=(0.1, 0.9))

    hud = osr2_controls_hud(
        motion, Osr2Situation(control=control.state(), script=script, readout=readout))

    assert hud.drive == readout(readout.handed[0])
    assert hud.main_hud_model.osr2 is Osr2State.FUNSCRIPT


def test_a_script_with_the_device_is_told_where_the_robot_hand_let_go_of_it(qtbot):
    motion, readout = FakeMotion(), FakeReadout()

    osr2_controls_hud(motion, Osr2Situation(script=FakeScript(), readout=readout))
    motion.active = True
    osr2_controls_hud(motion, Osr2Situation(readout=readout))

    scripted, driving = readout.handed
    assert scripted.let_go == scripted.position / POSITION_MAX
    assert driving.let_go is None
    assert scripted.driven == driving.driven == DRIVEN_BY_ROBOT_HAND


def test_a_parked_device_asks_the_funestra_for_no_readout(qtbot):
    readout = FakeReadout(driven=DRIVEN_BY_FUNSCRIPT)

    hud = osr2_controls_hud(FakeMotion(), Osr2Situation(control=OSR2_PARKED, readout=readout))

    assert (readout.handed, hud.drive.driven) == ([], DRIVEN_BY_NOTHING)


def test_the_motion_is_drawn_again_once_the_script_is_done(qtbot):
    script = FakeScript(active=False)
    control = FakeControl(script=script)
    _panel, motion = _controls(qtbot, control=control)
    motion.active = True

    hud = osr2_controls_hud(motion, Osr2Situation(control=control.state(), script=script))

    assert hud.drive.driven == "robot_hand"
    assert hud.main_hud_model.osr2 is Osr2State.ROBOT_HAND


def test_with_their_switch_off_the_osr2_controls_say_parked_over_a_device_that_is_on(qtbot):
    hud = osr2_controls_hud(FakeMotion(), Osr2Situation(device=Osr2Mode.CONTROLLED, control=OSR2_PARKED))
    model = hud.main_hud_model

    assert state_for(model.osr2, model.osr2_control, paused=model.paused) == OSR2_PARKED


def test_a_device_that_is_not_answering_is_driven_by_nobody(qtbot):
    script = FakeScript()
    control = FakeControl(script=script)
    _panel, motion = _controls(qtbot, control=control)

    hud = osr2_controls_hud(motion, Osr2Situation(device=Osr2Mode.OFF, control=control.state(),
                      script=script))

    assert hud.main_hud_model.osr2 is Osr2State.OFF


def test_a_parked_device_offers_none_of_the_motions_marks(qtbot):
    controls, _motion = _controls(qtbot, control=FakeControl(state=OSR2_PARKED))
    controls.drawing()
    marks = [b for _r, b in controls._painter.buttons
             if b.command.startswith(("robot_hand_speed", "robot_hand_amplitude", "robot_hand_center"))]
    assert marks
    assert all(b.dim for b in marks)


def test_dragging_a_band_sets_the_level_under_the_pointer(qtbot):
    controls, motion = _controls(qtbot)
    motion.active = True
    controls.drawing()
    speed = next(t for t in controls._painter.tracks if t.axis == "speed")
    x, y, w, _h = speed.rect
    QTest.mousePress(controls, Qt.MouseButton.LeftButton, pos=QPoint(x + w - 1, y))
    assert motion.calls == [("set_speed", 100)]


def test_the_readout_is_the_motion_only_while_it_runs(qtbot):
    motion = FakeMotion()
    assert drive_hud(motion.state, False).driven == DRIVEN_BY_NOTHING
    assert drive_hud(motion.state, True).driven == DRIVEN_BY_ROBOT_HAND


def test_a_running_motion_with_the_robot_hand_off_reads_as_parked_at_home(qtbot):
    motion = FakeMotion()
    motion.turn_the_robot_hand_off()

    drive = drive_hud(motion.state, True)

    assert drive.driven == DRIVEN_BY_PARKED
    assert set(drive.waveform) == {0.0}


def test_off_is_said_only_of_a_device_that_is_switched_off(qtbot):
    motion = FakeMotion()
    for running in (False, True):
        motion.active = running
        assert osr2_controls_hud(motion).main_hud_model.osr2 is Osr2State.ROBOT_HAND, running


def test_a_motion_with_the_osr2_switched_off_says_off_and_drives_nothing(qtbot):
    motion = FakeMotion()
    motion.active = True

    hud = osr2_controls_hud(motion, Osr2Situation(device=Osr2Mode.OFF))

    assert hud.main_hud_model.osr2 is Osr2State.OFF
    assert hud.drive.driven == DRIVEN_BY_NOTHING
    assert not hud.drive.live


@pytest.mark.parametrize(("trouble", "said"), [(Osr2Trouble.NOT_FOUND, Osr2State.UNPLUGGED),
                                               (Osr2Trouble.NOT_ANSWERING, Osr2State.NO_ANSWER)])
def test_an_osr2_the_broker_cannot_hear_says_why_and_drives_nothing(qtbot, trouble, said):
    motion = FakeMotion()
    motion.active = True

    hud = osr2_controls_hud(motion, Osr2Situation(device=Osr2Mode.OFF, trouble=trouble))

    assert hud.main_hud_model.osr2 is said
    assert hud.drive.driven == DRIVEN_BY_NOTHING
    assert not hud.drive.live


def test_the_panel_redraws_once_the_broker_says_the_device_switched(qtbot, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls, _motion = _controls(qtbot, control=FakeControl(state=OSR2_PARKED))
    controls.show()

    broker.says(_said(Osr2Mode.CONTROLLED))

    assert controls.situation().device is Osr2Mode.CONTROLLED


def test_the_panel_redraws_once_the_broker_stops(qtbot, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls, _motion = _controls(qtbot, control=FakeControl(state=OSR2_PARKED))
    controls.show()

    broker.says(None)

    assert controls.situation().broker_running is False


def test_the_panel_redraws_once_the_broker_says_why_it_cannot_hear_the_osr2(qtbot, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls, _motion = _controls(qtbot, control=FakeControl(state=OSR2_PARKED))
    controls.show()

    broker.says(_said(Osr2Mode.OFF, trouble=Osr2Trouble.NOT_FOUND))

    assert controls.situation().trouble is Osr2Trouble.NOT_FOUND


def test_the_panel_listens_to_the_broker_for_as_long_as_it_is_shown(qtbot, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls, _motion = _controls(qtbot, control=FakeControl(state=OSR2_PARKED))

    controls.show()
    assert broker.listening
    controls.hide()
    assert not broker.listening


def _first_named_button(controls) -> tuple[int, int, int, int]:
    controls.grab()
    return next(rect for rect, button in controls._painter.buttons if button.tooltip)


def _ground_lightness(controls, rect) -> int:
    x, y, _w, h = rect
    return controls.grab().toImage().pixelColor(x + 2, y + h // 2).lightness()


def _move_onto(controls, rect) -> None:
    x, y, w, h = rect
    at = QPointF(x + w // 2, y + h // 2)
    QApplication.sendEvent(controls, QMouseEvent(
        QEvent.Type.MouseMove, at, QPointF(controls.mapToGlobal(at.toPoint())),
        Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))


def test_the_panel_hears_the_pointer_move_with_no_button_held(qtbot):
    controls, _motion = _controls(qtbot)

    assert controls.hasMouseTracking()


def test_the_button_under_the_pointer_lights_up(qtbot):
    controls, _motion = _controls(qtbot)
    button = _first_named_button(controls)
    at_rest = _ground_lightness(controls, button)

    _move_onto(controls, button)

    assert _ground_lightness(controls, button) > at_rest


def test_the_button_goes_back_once_the_pointer_leaves(qtbot):
    controls, _motion = _controls(qtbot)
    button = _first_named_button(controls)
    at_rest = _ground_lightness(controls, button)
    _move_onto(controls, button)

    QApplication.sendEvent(controls, QEvent(QEvent.Type.Leave))

    assert _ground_lightness(controls, button) == at_rest


def test_the_pointer_repaints_the_panel_only_where_the_panel_would_look_different(
        qtbot, monkeypatch):
    controls, _motion = _controls(qtbot)
    controls.grab()
    repaints = []
    monkeypatch.setattr(controls, "update", lambda: repaints.append("repaint"))

    _move_onto(controls, (0, 0, 1, 1))
    _move_onto(controls, (1, 1, 1, 1))

    assert repaints == []


def test_no_tooltip_of_the_panels_own_comes_up_over_a_buttons_name(qtbot):
    controls, _motion = _controls(qtbot)

    assert controls.toolTip() == ""


def test_the_panel_actually_paints(qtbot):
    controls, motion = _controls(qtbot)

    assert not controls.grab().isNull()

    motion.active = True
    motion.state.learned.active = True

    assert not controls.grab().isNull()


def test_the_osr2_controls_keep_the_room_they_take_at_their_widest(qtbot):
    controls, motion = _controls(qtbot)
    controls.show()
    controls.grab()

    assert (controls.width(), controls.height()) == osr2_controls_room(motion), (
        "painted as they stand the controls are narrower than at their widest, and the room they "
        "keep must not follow the paint")


def test_no_state_draws_the_osr2_controls_outside_the_room_kept_for_them():
    motion = FakeMotion()
    room_width, room_height = osr2_controls_room(motion)

    for control, active, device, script in itertools.product(
            (*OSR2_CONTROL_BUTTONS, OSR2_CONTROL_UNANSWERED), (False, True), Osr2Mode,
            (None, FakeScript())):
        motion.active = active
        _raw, (width, height) = Osr2PartPainter().rgba(
            osr2_controls_hud(motion, Osr2Situation(device=device, control=control, script=script)))

        fit = (control, active, device)
        assert width <= room_width, fit
        assert height <= room_height, fit


def _running_a_wave(live):
    motion_engine.set_amplitude(live.state, 40)
    motion_engine.set_center(live.state, 60)
    motion_engine.cycle_shape(live.state)
    motion_engine.advance(live, 0.37)


def _running_a_learned_phrase(live):
    phrase = Phrase(tuple((500, 80 if i % 2 == 0 else 20) for i in range(16)))
    live.learned.model = LearnedModel(phrases={classify(phrase): [phrase]},
                                      seen={classify(phrase): 1})
    live.learned.rng = random.Random(1)
    motion_engine.enable_learned_motion(live)
    motion_engine.tick_learned_motion(live, 1000.0)


@pytest.mark.parametrize("set_going", [_running_a_wave, _running_a_learned_phrase])
def test_the_readouts_trace_is_what_the_device_is_sent(qtbot, set_going):
    live = FakeMotion().state
    live.state.playing = True
    set_going(live)

    hud = drive_hud(live, active=True)

    knot_s = hud.trace_seconds / (len(hud.waveform) - 1)
    sent = [motion_engine.position_ahead(live, (knot - hud.slide) * knot_s) / 100
            for knot in range(len(hud.waveform))]
    assert hud.waveform == pytest.approx(sent), (
        "the trace draws the samples the device is being sent, so the readout is the motion "
        "rather than a drawing of it")


def test_the_readout_holds_the_waves_drawing_still_between_knots(qtbot):
    motion = FakeMotion()
    live = motion.state
    live.state.playing = True
    motion_engine.advance(live, 0.05)
    before = drive_hud(live, active=True)

    motion_engine.advance(live, 0.05)
    after = drive_hud(live, active=True)

    assert after.waveform == before.waveform
    assert after.slide > before.slide


def test_the_readouts_drawing_slides_on_through_the_end_of_a_cycle(qtbot):
    motion = FakeMotion()
    live = motion.state
    live.state.playing = True
    slides, phases = [], []
    while len(phases) < 2 or phases[-1] > phases[-2]:
        assert len(phases) < 2000, "the wave never came round"
        motion_engine.advance(live, 0.02)
        phases.append(live.phase)
        slides.append(drive_hud(live, active=True).slide)

    assert slides[-1] > slides[-2], (
        "the drawing is anchored to the phase counted up without wrapping, so its knots stay "
        "put from one cycle to the next")


def test_the_readout_holds_the_learned_motions_drawing_still_between_knots(qtbot):
    live = FakeMotion().state
    live.state.playing = True
    _running_a_learned_phrase(live)
    before = drive_hud(live, active=True)
    motion_engine.tick_learned_motion(live, 1000.02)

    after = drive_hud(live, active=True)

    assert after.waveform == before.waveform
    assert after.slide > before.slide
    assert after.edge == before.edge


def test_with_the_osr2_running_its_own_auto_mode_the_line_says_auto(qtbot):
    motion = FakeMotion()
    motion.active = True

    assert osr2_controls_hud(motion, Osr2Situation(device=Osr2Mode.AUTO)).main_hud_model.osr2 is Osr2State.AUTO


def test_the_panel_redraws_once_the_osr2_goes_into_its_own_auto_mode(qtbot, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.CONTROLLED))
    controls, _motion = _controls(qtbot, control=FakeControl(state=OSR2_DRIVING))
    controls.show()

    broker.says(_said(Osr2Mode.AUTO))

    assert controls.situation().device is Osr2Mode.AUTO


def test_post_device_action_answers_true_for_a_consoles_verb_so_a_hud_can_route_the_rest():
    motion = FakeMotion()

    assert post_device_action("robot_hand_speed_up", motion=motion)
    assert post_device_action("robot_hand_cycle_shape", motion=motion)
    assert motion.calls[0] == ("speed", 5)


@pytest.mark.parametrize("verb", ["", "skip_ahead", "robot_hand_unheard_of"])
def test_post_device_action_answers_false_and_touches_nothing_for_a_verb_that_is_not_the_consoles(verb):
    motion = FakeMotion()

    assert not post_device_action(verb, motion=motion)
    assert motion.calls == []


def test_the_panel_follows_the_device_again_once_the_app_has_finished_re_aiming_it(qtbot):
    control = FakeControl(state=OSR2_DRIVING)
    controls, _motion = _controls(qtbot, control=control)
    controls.show()
    controls._repaint.stop()

    control.settled.emit()

    assert controls._repaint.isActive()


def test_repaints_draw_the_device_the_broker_last_said_without_asking_again(qtbot, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls, _motion = _controls(qtbot)

    for _ in range(5):
        controls.drawing()

    assert broker.asked == 1


def test_the_funscript_button_lights_while_funscripts_are_on():
    def lit(on):
        hud = osr2_controls_hud(FakeMotion(), Osr2Situation(funscripts_on=on))
        return next(b for row in hud.main_hud_model.osr2_rows for b in row
                    if b.command == FUNSCRIPTS_ON_OFF).lit

    assert (lit(True), lit(False)) == (True, False)


def test_a_press_on_the_funscript_button_turns_funscripts_off_and_on(qapp):
    control = Osr2Control(FakeMotion())

    assert post_device_action(FUNSCRIPTS_ON_OFF, motion=FakeMotion(), control=control)
    assert control.funscripts_on is False
    post_device_action(FUNSCRIPTS_ON_OFF, motion=FakeMotion(), control=control)
    assert control.funscripts_on is True
