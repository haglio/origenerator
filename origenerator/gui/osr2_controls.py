from __future__ import annotations

from app_support import broker_state
from funestra.main_hud import OSR2_CONTROL_UNANSWERED
from funestra.osr2_controls_host import Osr2ControlsHost
from funestra.osr2_part_painter import Osr2PartPainter
from PySide6.QtCore import QTimer, Signal
from shared_ui.pressable_drawing import PressableDrawing

from origenerator import osr2
from origenerator.gui.osr2_controls_state import (
    REPAINT_MS,
    USUAL_SITUATION,
    Osr2Situation,
    osr2_controls_hud,
    osr2_controls_room,
    post_device_action,
)
from origenerator.osr2_controls_commands import max_intensity_asked_for, max_intensity_said


class Osr2Controls(PressableDrawing):
    _the_broker_spoke = Signal()

    def __init__(self, motion, parent=None, control=None, say=None,
                 readout=USUAL_SITUATION.readout):
        painter = Osr2PartPainter()
        super().__init__(Osr2ControlsHost(post=self._post, painter=painter), parent)
        self._painter = painter
        self._motion = motion
        self._control = control
        self._say = say
        self._readout = readout
        if control is not None:
            control.changed.connect(self.refresh)
            control.settled.connect(self.refresh)
        self._drawn_device = None
        self._hearing = None
        self.setFixedSize(*osr2_controls_room(motion))
        self._repaint = QTimer(self)
        self._repaint.setInterval(REPAINT_MS)
        self._repaint.timeout.connect(self.update)
        self._the_broker_spoke.connect(self._redraw_if_the_device_switched)
        signal = getattr(motion, "active_changed", None)
        if signal is not None:
            signal.connect(self._on_active_changed)

    def _on_active_changed(self, _active: bool) -> None:
        self._sync_repaint()
        self.update()

    def what_the_pointer_shows(self) -> object:
        return self._painter.what_the_pointer_shows()

    def refresh(self) -> None:
        self._sync_repaint()
        self.update()

    def _sync_repaint(self) -> None:
        if self.isVisible() and self._driving():
            self._repaint.start()
        else:
            self._repaint.stop()

    def _driving(self) -> bool:
        if self._control is not None:
            return self._control.source() is not None
        return bool(getattr(self._motion, "active", False))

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
        post_device_action(action, motion=self._motion, control=self._control)
        level = max_intensity_asked_for(action)
        if level is not None and self._say is not None:
            self._say(max_intensity_said(level))
        self.update()

    def _script(self):
        return self._control.script if self._control is not None else None

    def _osr2_control(self) -> str:
        return (OSR2_CONTROL_UNANSWERED if self._control is None
                else self._control.state())

    def drawing(self) -> tuple[bytes, tuple[int, int]]:
        if self._drawn_device is None:
            self._drawn_device = self._device()
        return self._painter.rgba(osr2_controls_hud(self._motion, self.situation()))

    def situation(self) -> Osr2Situation:
        device, trouble, broker_running = self._drawn_device or self._device()
        return Osr2Situation(device=device, trouble=trouble, control=self._osr2_control(),
                             script=self._script(), broker_running=broker_running,
                             funscripts_on=self._control is None or self._control.funscripts_on,
                             readout=self._readout)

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

