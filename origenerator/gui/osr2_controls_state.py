from __future__ import annotations

from dataclasses import dataclass, replace

from app_support.osr2_device import Osr2Mode, Osr2Trouble
from funestra.main_hud import (
    BROKER_PRESS,
    FUNSCRIPTS_ON_OFF,
    OSR2_CONTROL_BUTTONS,
    OSR2_CONTROL_UNANSWERED,
    OSR2_DRIVING,
    MainHudModel,
    aim_row,
    osr2_controls,
)
from funestra.main_hud_painter import MainHud
from funestra.modes import MainMode, Osr2State
from funestra.osr2_part_painter import Osr2PartPainter
from funestra.osr2_visualizer import DRIVEN_BY_FUNSCRIPT, DRIVEN_BY_NOTHING, DriveHud, bars_of
from funestra.robot_hand import FULL_INTENSITY, RobotHandState, WaveformShape
from funestra.robot_hand_settings import RobotHandSettings

from origenerator import osr2
from origenerator.osr2_controls_commands import max_intensity_asked_for

OSR2_CONTROL_BY_COMMAND = {verb: state for state, verb in OSR2_CONTROL_BUTTONS.items()}

REPAINT_MS = 100


@dataclass(frozen=True)
class Osr2Situation:
    device: Osr2Mode = Osr2Mode.CONTROLLED
    trouble: Osr2Trouble | None = None
    control: str = OSR2_CONTROL_UNANSWERED
    source: str | None = None
    broker_running: bool = True
    paused: bool = False
    max_intensity: int = FULL_INTENSITY
    funscripts_on: bool = True


USUAL_SITUATION = Osr2Situation()


def resting_drive(settings: RobotHandSettings, max_intensity: int) -> DriveHud:
    hand = RobotHandState(speed=settings.speed, amplitude=settings.amplitude,
                          center=settings.center, shape=WaveformShape(settings.waveform),
                          max_intensity=max_intensity)
    return replace(bars_of(hand), driven=DRIVEN_BY_NOTHING)


AS_GENAU_STARTS = RobotHandSettings()


def osr2_controls_hud(settings: RobotHandSettings = AS_GENAU_STARTS, drawn: DriveHud | None = None,
                      situation: Osr2Situation = USUAL_SITUATION) -> MainHud:
    return MainHud(
        main_hud_model=MainHudModel(
            main_mode=MainMode.GENAU,
            osr2=Osr2State.of(situation.device, trouble=situation.trouble,
                              funscript_driving=situation.source == DRIVEN_BY_FUNSCRIPT),
            osr2_control=situation.control, paused=situation.paused,
            osr2_rows=(aim_row(learned=settings.learned, shape=settings.waveform,
                               control=situation.control, off=settings.off,
                               funscripts=situation.funscripts_on),),
            osr2_controls=osr2_controls(broker_running=situation.broker_running),
            max_intensity=situation.max_intensity,
        ),
        drive=drawn if drawn is not None else resting_drive(settings, situation.max_intensity),
    )


def osr2_controls_room() -> tuple[int, int]:
    return Osr2PartPainter().rgba(osr2_controls_hud(situation=Osr2Situation(control=OSR2_DRIVING)))[1]


def post_device_action(action: str, *, robot_hand, control=None) -> bool:
    if not action:
        return False
    max_intensity = max_intensity_asked_for(action)
    if max_intensity is not None:
        if control is not None:
            control.set_max_intensity(max_intensity)
        return True
    if action in OSR2_CONTROL_BY_COMMAND:
        if control is not None:
            control.set_state(OSR2_CONTROL_BY_COMMAND[action])
        return True
    if action == FUNSCRIPTS_ON_OFF:
        if control is not None:
            control.set_funscripts_on(not control.funscripts_on)
        return True
    if action == BROKER_PRESS:
        osr2.press_the_broker()
        return True
    return robot_hand.press(action)
