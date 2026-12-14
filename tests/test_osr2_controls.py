from __future__ import annotations

import itertools
import os
from dataclasses import replace

import pytest
from app_support.broker_state import BrokerState
from app_support.osr2_device import Osr2Mode, Osr2Trouble
from funestra import drive_layout
from funestra.genau_controls import LEARNED_OFF
from funestra.hud_osr2 import state_for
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
    DRIVEN_BY_ROBOT_HAND,
)
from funestra.robot_hand import FULL_INTENSITY, MAX_SPEED, WaveformShape
from funestra.robot_hand_presses import genau_line
from funestra.robot_hand_settings import RobotHandSettings
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from origenerator.gui.funestra_program import genau_beside
from origenerator.gui.osr2_control import Osr2Control
from origenerator.gui.osr2_controls import Osr2Controls
from origenerator.gui.osr2_controls_state import (
    Osr2Situation,
    osr2_controls_hud,
    osr2_controls_room,
    post_device_action,
    resting_drive,
)
from origenerator.gui.robot_hand_on_genau import RobotHandOnGenau


class _Genau:
    def __init__(self, folder):
        self.launch = genau_beside(folder)
        self.robot_hand = RobotHandOnGenau()
        self.robot_hand.follow(self.launch)
        self.forget()

    def told(self) -> list[str]:
        path = self.launch.command
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def forget(self) -> None:
        self.launch.command.unlink(missing_ok=True)


class FakeControl(QObject):
    changed = Signal()
    settled = Signal()

    def __init__(self, state=OSR2_DRIVING, source=None):
        super().__init__()
        self._state = state
        self.driven_by = source
        self.asked = []
        self.max_intensity = FULL_INTENSITY
        self.max_intensities = []
        self.funscripts_on = True

    def source(self):
        return self.driven_by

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


@pytest.fixture
def genau(tmp_path):
    return _Genau(tmp_path)


def _controls(qtbot, genau, control=None, say=None):
    controls = Osr2Controls(genau.robot_hand, control=control, say=say)
    qtbot.addWidget(controls)
    return controls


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


def test_the_osr2_controls_carry_no_filter_switches_of_their_own(qtbot, genau):
    controls = _controls(qtbot, genau)
    controls.drawing()
    for action in ("main_favorites", "main_enhanced"):
        assert action not in [b.command for _r, b in controls._painter.buttons]


def test_the_osr2_controls_repaint_only_while_something_drives_the_osr2(qtbot, genau):
    control = FakeControl()
    controls = _controls(qtbot, genau, control=control)
    controls.show()

    assert controls.isVisible()
    assert not controls._repaint.isActive()

    control.driven_by = DRIVEN_BY_ROBOT_HAND
    controls.refresh()

    assert controls.isVisible()
    assert controls._repaint.isActive()


def test_the_drawing_is_the_one_funestras_console_painter_paints(qtbot, genau):
    controls = _controls(qtbot, genau)
    raw, size = controls.drawing()
    expected = Osr2PartPainter().rgba(osr2_controls_hud(genau.robot_hand.settings, None,
                                                        controls.situation()))
    assert (raw, size) == expected


def test_cores_osr2_controls_are_the_consoles_osr2_section_alone(qtbot, genau):
    controls = _controls(qtbot, genau)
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


def test_the_osr2_controls_declare_the_buttons_this_app_answers():
    hud = osr2_controls_hud(situation=Osr2Situation(control=OSR2_DRIVING))

    assert hud.main_hud_model.rows == ()
    assert [[b.command for b in row if b.command] for row in hud.main_hud_model.osr2_rows] == [
        ["robot_hand_park", FUNSCRIPTS_ON_OFF, "robot_hand_learned_on", "robot_hand_cycle_shape",
         "robot_hand_off"],
    ]
    assert [b.command for b in hud.main_hud_model.osr2_controls] == [BROKER_PRESS]


@pytest.mark.parametrize("running", [True, False])
def test_the_broker_button_is_lit_while_the_broker_runs_and_red_while_it_does_not(
        qtbot, genau, monkeypatch, running):
    _a_broker(monkeypatch, _said(Osr2Mode.OFF) if running else None)
    controls = _controls(qtbot, genau)

    controls.drawing()

    (broker,) = [b for _rect, b in controls._painter.buttons if b.command == BROKER_PRESS]
    assert (broker.lit, broker.warn) == (running, not running)


def test_a_press_on_the_broker_button_presses_the_broker(qtbot, genau, monkeypatch):
    presses = []
    monkeypatch.setattr("origenerator.osr2.press_the_broker", lambda: presses.append(True))
    controls = _controls(qtbot, genau)
    controls.drawing()

    _press(controls, BROKER_PRESS)

    assert presses == [True]


def test_the_osr2_controls_are_told_the_genau_mode():
    main_hud = osr2_controls_hud().main_hud_model

    assert main_hud.main_mode is MainMode.GENAU, (
        "the Robot Hand these controls set is Genau's, so the OSR2 controls are told the Genau "
        "mode")


def test_a_paused_room_sends_the_dot_home():
    situation = Osr2Situation(control=OSR2_DRIVING, paused=True)

    assert osr2_controls_hud(situation=situation).main_hud_model.paused


def test_the_readouts_speed_amp_and_center_buttons_take_presses_while_the_room_is_paused():
    painter = Osr2PartPainter()
    painter.rgba(osr2_controls_hud(RobotHandSettings(amplitude=60), None,
                                   Osr2Situation(control=OSR2_DRIVING, paused=True)))
    left, top = hud_xy()

    taken = [button.command for (x, y, w, h), button in painter.buttons
             if button.command.startswith(("robot_hand_speed", "robot_hand_amplitude",
                                           "robot_hand_center"))
             and painter.press_at(left + x + w // 2, top + y + h // 2) == button.command]

    assert len(taken) == 6


def test_every_button_the_osr2_controls_declare_does_something_here(qtbot, genau, monkeypatch):
    broker_presses = []
    monkeypatch.setattr("origenerator.osr2.press_the_broker", lambda: broker_presses.append(True))
    control = FakeControl(source=DRIVEN_BY_ROBOT_HAND)
    controls = _controls(qtbot, genau, control=control)
    controls.drawing()
    main_hud = osr2_controls_hud(situation=Osr2Situation(control=control.state())).main_hud_model
    declared = [b.command for row in (*main_hud.rows, *main_hud.osr2_rows, main_hud.osr2_controls)
                for b in row if b.command]

    for command in declared:
        before = len(genau.told()) + len(control.asked) + len(broker_presses)
        _press(controls, command)
        assert len(genau.told()) + len(control.asked) + len(broker_presses) > before, command


def test_the_robot_hand_buttons_are_told_to_genau(qtbot, genau):
    genau.robot_hand.settings = RobotHandSettings(amplitude=40)
    controls = _controls(qtbot, genau, control=FakeControl(source=DRIVEN_BY_ROBOT_HAND))
    controls.drawing()
    pressed = ("robot_hand_speed_up", "robot_hand_amplitude_down", "robot_hand_center_up",
               "robot_hand_learned_on", "robot_hand_cycle_shape", "robot_hand_off")

    for action in pressed:
        _press(controls, action)

    assert genau.told() == [genau_line(action) for action in pressed]


def test_the_x_is_lit_while_genau_says_the_robot_hand_is_off():
    hud = osr2_controls_hud(RobotHandSettings(off=True), None,
                            Osr2Situation(control=OSR2_DRIVING))
    painter = Osr2PartPainter()
    painter.rgba(hud)

    assert next(b for _r, b in painter.buttons if b.command == "robot_hand_off").lit


def test_waveform_takes_the_motion_back_from_an_x(qtbot, genau):
    genau.robot_hand.settings = RobotHandSettings(off=True)
    controls = _controls(qtbot, genau)
    controls.drawing()

    _press(controls, "robot_hand_learned_off")

    assert genau.told() == [LEARNED_OFF]


def test_each_waveform_wears_a_face_of_its_own():
    faces = []
    for waveform in WaveformShape:
        painter = Osr2PartPainter()
        painter.rgba(osr2_controls_hud(RobotHandSettings(waveform=waveform.value), None,
                                       Osr2Situation(control=OSR2_DRIVING)))
        faces.append(next(b.icon for _r, b in painter.buttons
                          if b.command == "robot_hand_cycle_shape"))

    assert len(set(faces)) == len(WaveformShape)


def test_the_osr2_line_carries_the_max_intensity_the_osr2_is_held_to():
    situation = Osr2Situation(max_intensity=35)

    assert osr2_controls_hud(situation=situation).main_hud_model.max_intensity == 35


def test_the_resting_readout_carries_the_max_intensity_the_osr2_is_held_to():
    assert resting_drive(RobotHandSettings(), 40).max_intensity == 40


def test_the_speed_plus_dims_where_the_max_intensity_stops_the_speed(qtbot, genau):
    control = FakeControl()
    control.max_intensity = 40
    genau.robot_hand.settings = RobotHandSettings(speed=MAX_SPEED)
    controls = _controls(qtbot, genau, control=control)
    controls.drawing()

    plus, minus = (next(b for _r, b in controls._painter.buttons if b.command == command)
                   for command in ("robot_hand_speed_up", "robot_hand_speed_down"))
    assert plus.dim
    assert not minus.dim


def test_the_max_intensity_slider_asks_the_apps_one_switch_for_the_level(qtbot, genau):
    control = FakeControl()
    controls = _controls(qtbot, genau, control=control)
    controls.drawing()

    _slide(controls, 1.0)

    assert control.max_intensities == [100]
    assert genau.told() == []


def test_a_new_max_intensity_says_the_level_it_holds_the_osr2_to(qtbot, genau):
    said = []
    controls = _controls(qtbot, genau, control=FakeControl(), say=said.append)
    controls.drawing()

    _slide(controls, 0.0)

    assert said == ["Max intensity 0%"], "as Fun Time says it"


def test_the_osr2_controls_switch_is_the_apps_one_switch(qtbot, genau):
    control = FakeControl()
    controls = _controls(qtbot, genau, control=control)

    controls.drawing()
    _press(controls, OSR2_CONTROL_BUTTONS[OSR2_PARKED])
    controls.drawing()
    _press(controls, OSR2_CONTROL_BUTTONS[OSR2_DRIVING])

    assert control.asked == [OSR2_PARKED, OSR2_DRIVING], (
        "which press asks for which state is read off funestra's own mapping, so a press cannot "
        "drift from the button that lights")


def test_the_group_lights_the_state_the_switch_is_in(qtbot, genau):
    control = FakeControl(OSR2_PARKED)
    controls = _controls(qtbot, genau, control=control)

    hud = osr2_controls_hud(situation=Osr2Situation(control=control.state()))

    assert hud.main_hud_model.osr2_control == OSR2_PARKED
    assert controls.drawing()[0]


def test_controls_handed_no_switch_draw_no_off_button(qtbot, genau):
    controls = _controls(qtbot, genau)

    controls.drawing()

    drawn = [button.command for _rect, button in controls._painter.buttons]
    assert OSR2_CONTROL_BUTTONS[OSR2_PARKED] not in drawn, (
        "with no switch handed over an off button is a switch nothing would hear")


def test_a_funscript_with_the_device_is_drawn_as_the_slideshow_draws_it():
    drawn = replace(resting_drive(RobotHandSettings(), FULL_INTENSITY), driven=DRIVEN_BY_FUNSCRIPT,
                    position=250)

    hud = osr2_controls_hud(RobotHandSettings(), drawn,
                            Osr2Situation(control=OSR2_DRIVING, source=DRIVEN_BY_FUNSCRIPT))

    assert hud.drive is drawn
    assert hud.main_hud_model.osr2 is Osr2State.FUNSCRIPT


def test_the_robot_hand_is_named_again_once_the_funscript_lets_go():
    hud = osr2_controls_hud(situation=Osr2Situation(control=OSR2_DRIVING,
                                                    source=DRIVEN_BY_ROBOT_HAND))

    assert hud.main_hud_model.osr2 is Osr2State.ROBOT_HAND


def test_with_their_switch_off_the_osr2_controls_say_parked_over_a_device_that_is_on():
    hud = osr2_controls_hud(situation=Osr2Situation(device=Osr2Mode.CONTROLLED,
                                                    control=OSR2_PARKED))
    model = hud.main_hud_model

    assert state_for(model.osr2, model.osr2_control, paused=model.paused) == OSR2_PARKED


def test_a_device_that_is_not_answering_is_driven_by_nobody():
    hud = osr2_controls_hud(situation=Osr2Situation(device=Osr2Mode.OFF, control=OSR2_DRIVING,
                                                    source=DRIVEN_BY_FUNSCRIPT))

    assert hud.main_hud_model.osr2 is Osr2State.OFF


def test_a_parked_device_offers_none_of_the_robot_hands_marks(qtbot, genau):
    controls = _controls(qtbot, genau, control=FakeControl(state=OSR2_PARKED))
    controls.drawing()
    marks = [b for _r, b in controls._painter.buttons
             if b.command.startswith(("robot_hand_speed", "robot_hand_amplitude",
                                      "robot_hand_center"))]
    assert marks
    assert all(b.dim for b in marks)


def test_dragging_a_band_tells_genau_the_level_under_the_pointer(qtbot, genau):
    controls = _controls(qtbot, genau, control=FakeControl(source=DRIVEN_BY_ROBOT_HAND))
    controls.drawing()
    speed = next(t for t in controls._painter.tracks if t.axis == drive_layout.SPEED)
    x, y, w, _h = speed.rect

    QTest.mousePress(controls, Qt.MouseButton.LeftButton, pos=QPoint(x + w - 1, y))

    assert genau.told() == [genau_line(f"robot_hand_{drive_layout.SPEED}_100")]


def test_with_no_readout_from_the_slideshow_the_drawing_rests():
    assert osr2_controls_hud().drive.driven == DRIVEN_BY_NOTHING


def test_off_is_said_only_of_a_device_that_is_switched_off():
    for source in (None, DRIVEN_BY_ROBOT_HAND):
        situation = Osr2Situation(source=source)
        assert osr2_controls_hud(situation=situation).main_hud_model.osr2 is Osr2State.ROBOT_HAND


def test_an_osr2_switched_off_says_off_and_drives_nothing():
    hud = osr2_controls_hud(situation=Osr2Situation(device=Osr2Mode.OFF,
                                                    source=DRIVEN_BY_ROBOT_HAND))

    assert hud.main_hud_model.osr2 is Osr2State.OFF
    assert hud.drive.driven == DRIVEN_BY_NOTHING
    assert not hud.drive.live


@pytest.mark.parametrize(("trouble", "said"), [(Osr2Trouble.NOT_FOUND, Osr2State.UNPLUGGED),
                                               (Osr2Trouble.NOT_ANSWERING, Osr2State.NO_ANSWER)])
def test_an_osr2_the_broker_cannot_hear_says_why_and_drives_nothing(trouble, said):
    hud = osr2_controls_hud(situation=Osr2Situation(device=Osr2Mode.OFF, trouble=trouble,
                                                    source=DRIVEN_BY_ROBOT_HAND))

    assert hud.main_hud_model.osr2 is said
    assert hud.drive.driven == DRIVEN_BY_NOTHING
    assert not hud.drive.live


def test_the_panel_redraws_once_the_broker_says_the_device_switched(qtbot, genau, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls = _controls(qtbot, genau, control=FakeControl(state=OSR2_PARKED))
    controls.show()

    broker.says(_said(Osr2Mode.CONTROLLED))

    assert controls.situation().device is Osr2Mode.CONTROLLED


def test_the_panel_redraws_once_the_broker_stops(qtbot, genau, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls = _controls(qtbot, genau, control=FakeControl(state=OSR2_PARKED))
    controls.show()

    broker.says(None)

    assert controls.situation().broker_running is False


def test_the_panel_redraws_once_the_broker_says_why_it_cannot_hear_the_osr2(
        qtbot, genau, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls = _controls(qtbot, genau, control=FakeControl(state=OSR2_PARKED))
    controls.show()

    broker.says(_said(Osr2Mode.OFF, trouble=Osr2Trouble.NOT_FOUND))

    assert controls.situation().trouble is Osr2Trouble.NOT_FOUND


def test_the_panel_listens_to_the_broker_for_as_long_as_it_is_shown(qtbot, genau, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls = _controls(qtbot, genau, control=FakeControl(state=OSR2_PARKED))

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


def test_the_panel_hears_the_pointer_move_with_no_button_held(qtbot, genau):
    controls = _controls(qtbot, genau)

    assert controls.hasMouseTracking()


def test_the_button_under_the_pointer_lights_up(qtbot, genau):
    controls = _controls(qtbot, genau)
    button = _first_named_button(controls)
    at_rest = _ground_lightness(controls, button)

    _move_onto(controls, button)

    assert _ground_lightness(controls, button) > at_rest


def test_the_button_goes_back_once_the_pointer_leaves(qtbot, genau):
    controls = _controls(qtbot, genau)
    button = _first_named_button(controls)
    at_rest = _ground_lightness(controls, button)
    _move_onto(controls, button)

    QApplication.sendEvent(controls, QEvent(QEvent.Type.Leave))

    assert _ground_lightness(controls, button) == at_rest


def test_the_pointer_repaints_the_panel_only_where_the_panel_would_look_different(
        qtbot, genau, monkeypatch):
    controls = _controls(qtbot, genau)
    controls.grab()
    repaints = []
    monkeypatch.setattr(controls, "update", lambda: repaints.append("repaint"))

    _move_onto(controls, (0, 0, 1, 1))
    _move_onto(controls, (1, 1, 1, 1))

    assert repaints == []


def test_no_tooltip_of_the_panels_own_comes_up_over_a_buttons_name(qtbot, genau):
    controls = _controls(qtbot, genau)

    assert controls.toolTip() == ""


def test_the_panel_actually_paints(qtbot, genau):
    controls = _controls(qtbot, genau)

    assert not controls.grab().isNull()

    genau.robot_hand.settings = RobotHandSettings(learned=True)

    assert not controls.grab().isNull()


def test_the_osr2_controls_keep_the_room_they_take_at_their_widest(qtbot, genau):
    controls = _controls(qtbot, genau)
    controls.show()
    controls.grab()

    assert (controls.width(), controls.height()) == osr2_controls_room(), (
        "painted as they stand the controls are narrower than at their widest, and the room they "
        "keep must not follow the paint")


def test_no_state_draws_the_osr2_controls_outside_the_room_kept_for_them():
    room_width, room_height = osr2_controls_room()

    for control, source, device, paused in itertools.product(
            (*OSR2_CONTROL_BUTTONS, OSR2_CONTROL_UNANSWERED),
            (None, DRIVEN_BY_ROBOT_HAND, DRIVEN_BY_FUNSCRIPT), Osr2Mode, (False, True)):
        situation = Osr2Situation(device=device, control=control, source=source, paused=paused)
        _raw, (width, height) = Osr2PartPainter().rgba(osr2_controls_hud(situation=situation))

        fit = (control, source, device, paused)
        assert width <= room_width, fit
        assert height <= room_height, fit


def test_with_the_osr2_running_its_own_auto_mode_the_line_says_auto():
    situation = Osr2Situation(device=Osr2Mode.AUTO, source=DRIVEN_BY_ROBOT_HAND)

    assert osr2_controls_hud(situation=situation).main_hud_model.osr2 is Osr2State.AUTO


def test_the_panel_redraws_once_the_osr2_goes_into_its_own_auto_mode(qtbot, genau, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.CONTROLLED))
    controls = _controls(qtbot, genau, control=FakeControl(state=OSR2_DRIVING))
    controls.show()

    broker.says(_said(Osr2Mode.AUTO))

    assert controls.situation().device is Osr2Mode.AUTO


def test_post_device_action_answers_true_for_a_consoles_verb_so_a_hud_can_route_the_rest(genau):
    assert post_device_action("robot_hand_speed_up", robot_hand=genau.robot_hand)
    assert post_device_action("robot_hand_cycle_shape", robot_hand=genau.robot_hand)
    assert genau.told() == [genau_line("robot_hand_speed_up"),
                            genau_line("robot_hand_cycle_shape")]


@pytest.mark.parametrize("verb", ["", "skip_ahead", "robot_hand_unheard_of"])
def test_post_device_action_answers_false_and_tells_genau_nothing_for_another_verb(genau, verb):
    assert not post_device_action(verb, robot_hand=genau.robot_hand)
    assert genau.told() == []


def test_the_panel_follows_the_device_again_once_the_app_has_finished_re_aiming_it(qtbot, genau):
    control = FakeControl(state=OSR2_DRIVING, source=DRIVEN_BY_ROBOT_HAND)
    controls = _controls(qtbot, genau, control=control)
    controls.show()
    controls._repaint.stop()

    control.settled.emit()

    assert controls._repaint.isActive()


def test_repaints_draw_the_device_the_broker_last_said_without_asking_again(
        qtbot, genau, monkeypatch):
    broker = _a_broker(monkeypatch, _said(Osr2Mode.OFF))
    controls = _controls(qtbot, genau)

    for _ in range(5):
        controls.drawing()

    assert broker.asked == 1


def test_the_funscript_button_lights_while_funscripts_are_on():
    def lit(on):
        hud = osr2_controls_hud(situation=Osr2Situation(funscripts_on=on))
        return next(b for row in hud.main_hud_model.osr2_rows for b in row
                    if b.command == FUNSCRIPTS_ON_OFF).lit

    assert (lit(True), lit(False)) == (True, False)


def test_a_press_on_the_funscript_button_turns_funscripts_off_and_on(qapp, genau):
    control = Osr2Control()

    assert post_device_action(FUNSCRIPTS_ON_OFF, robot_hand=genau.robot_hand, control=control)
    assert control.funscripts_on is False
    post_device_action(FUNSCRIPTS_ON_OFF, robot_hand=genau.robot_hand, control=control)
    assert (control.funscripts_on, genau.told()) == (True, [])
