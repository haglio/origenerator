from __future__ import annotations

from app_support import broker_state
from funestra.main_hud import OSR2_CONTROL_UNANSWERED
from funestra.osr2_controls_host import Osr2ControlsHost
from funestra.osr2_part_painter import Osr2PartPainter
from funestra.robot_hand import FULL_INTENSITY, max_intensity_said
from PySide6.QtCore import QTimer, Signal
from shared_ui.pressable_drawing import PressableDrawing

from origenerator import osr2
from origenerator.gui import omnipause
from origenerator.gui.osr2_controls_state import (
    REPAINT_MS,
    Osr2Situation,
    osr2_controls_hud,
    osr2_controls_room,
    post_device_action,
)
from origenerator.osr2_controls_commands import max_intensity_asked_for


class Osr2Controls(PressableDrawing):
    _the_broker_spoke = Signal()

    def __init__(self, robot_hand, parent=None, control=None, say=None):
        painter = Osr2PartPainter()
        super().__init__(Osr2ControlsHost(post=self._post, painter=painter), parent)
        self._painter = painter
        self._robot_hand = robot_hand
        self._control = control
        self._say = say
        if control is not None:
            control.changed.connect(self.refresh)
            control.settled.connect(self.refresh)
        self._drawn_device = None
        self._hearing = None
        self.setFixedSize(*osr2_controls_room())
        self._repaint = QTimer(self)
        self._repaint.setInterval(REPAINT_MS)
        self._repaint.timeout.connect(self.update)
        self._the_broker_spoke.connect(self._redraw_if_the_device_switched)

    def what_the_pointer_shows(self) -> object:
        return self._painter.what_the_pointer_shows()

    def refresh(self) -> None:
        self._sync_repaint()
        self.update()

    def _sync_repaint(self) -> None:
        if self.isVisible() and self._source() is not None:
            self._repaint.start()
        else:
            self._repaint.stop()

    def _source(self) -> str | None:
        return None if self._control is None else self._control.source()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_repaint()
        if self._hearing is None:
            self._hearing = osr2.listen_to_the_broker(self._the_broker_spoke.emit)
            self._redraw_if_the_device_switched()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._repaint.stop()
        if self._hearing is not None:
            self._hearing.close()
            self._hearing = None

    def _post(self, action: str) -> None:
        post_device_action(action, robot_hand=self._robot_hand, control=self._control)
        level = max_intensity_asked_for(action)
        if level is not None and self._say is not None:
            self._say(max_intensity_said(level))
        self.update()

    def drawing(self) -> tuple[bytes, tuple[int, int]]:
        if self._drawn_device is None:
            self._drawn_device = self._device()
        drawn = self._robot_hand.drawn()
        return self._painter.rgba(osr2_controls_hud(self._robot_hand.settings, drawn,
                                                    self.situation()))

    def situation(self) -> Osr2Situation:
        device, trouble, broker_running = self._drawn_device or self._device()
        control = self._control
        return Osr2Situation(
            device=device, trouble=trouble, broker_running=broker_running,
            control=OSR2_CONTROL_UNANSWERED if control is None else control.state(),
            source=self._source(), paused=omnipause.frozen(),
            max_intensity=FULL_INTENSITY if control is None else control.max_intensity,
            funscripts_on=control is None or control.funscripts_on)

    def _redraw_if_the_device_switched(self) -> bool:
        found = self._device()
        if found == self._drawn_device:
            return False
        self._drawn_device = found
        self.update()
        return True

    def _device(self):
        said = (self._hearing.latest if self._hearing is not None
                else osr2.what_the_broker_says()) or broker_state.NO_BROKER
        return said.mode, said.trouble, said.running
