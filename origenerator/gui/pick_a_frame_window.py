from __future__ import annotations

from funestra.playhead import clock_text
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
)

from origenerator.gui import square_buttons
from origenerator.gui.fix_prompts_parts import window_column
from origenerator.gui.icons import back_icon, forward_icon
from origenerator.gui.scrubber import Scrubber

_SHOWN_AT_MOST = 720
_MS_PER_SECOND = 1000


class PickAFrameWindow(QDialog):
    def __init__(self, frames, name: str, *, at: int = 0, parent=None):
        super().__init__(parent)
        self._frames = frames
        self._fps = frames.fps or 1.0
        self.setWindowTitle(f"Pick a frame of {name}")
        layout = window_column(self)
        self._frame = QLabel()
        self._frame.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._frame.setMinimumSize(_SHOWN_AT_MOST // 2, _SHOWN_AT_MOST // 2)
        layout.addWidget(self._frame, 1)
        self.bar = Scrubber(heatmap=lambda _actions, _buckets: [])
        self.bar.set_duration(self._ms_at(frames.count))
        self.bar.scrubbed.connect(lambda ms: self._go_to(round(ms * self._fps / _MS_PER_SECOND)))
        layout.addWidget(self.bar)
        self.back = square_buttons.square(QPushButton())
        self.back.setIcon(back_icon())
        self.back.setToolTip("Back one frame (Left)")
        self.forward = square_buttons.square(QPushButton())
        self.forward.setIcon(forward_icon())
        self.forward.setToolTip("Forward one frame (Right)")
        for button, step in ((self.back, -1), (self.forward, 1)):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _checked=False, step=step: self._go_to(self.index + step))
        self.time_line = QLabel()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.use = buttons.addButton("Use this frame", QDialogButtonBox.ButtonRole.AcceptRole)
        self.use.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        row = QHBoxLayout()
        for widget in (self.back, self.forward, self.time_line):
            row.addWidget(widget)
        row.addStretch(1)
        row.addWidget(buttons)
        layout.addLayout(row)
        self.index = -1
        self._shown: QPixmap | None = None
        self._go_to(at)

    def keyPressEvent(self, event) -> None:
        steps = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}
        if event.key() in steps:
            self._go_to(self.index + steps[event.key()])
            return
        super().keyPressEvent(event)

    def _go_to(self, index: int) -> None:
        index = max(0, min(index, self._frames.count - 1))
        if index == self.index:
            return
        self.index = index
        self._show(self._frames.frame_at(index))
        moment, length = self._ms_at(index), self._ms_at(self._frames.count)
        self.bar.set_position(moment)
        self.time_line.setText(f"{_clock(moment, length)} / {_clock(length, length)}"
                               f"   frame {index + 1} of {self._frames.count}")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _show(self, frame: Image.Image | None) -> None:
        self._shown = None
        if frame is not None:
            frame = frame.convert("RGB")
            self._shown = QPixmap.fromImage(QImage(
                frame.tobytes(), frame.width, frame.height, 3 * frame.width,
                QImage.Format.Format_RGB888).copy())
        self._fit()

    def _fit(self) -> None:
        if self._shown is None:
            self._frame.clear()
            return
        self._frame.setPixmap(self._shown.scaled(
            self._frame.size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    def _ms_at(self, index: int) -> int:
        return round(index * _MS_PER_SECOND / self._fps)


def _clock(ms: int, length: int) -> str:
    return f"{clock_text(ms, length)}.{ms % _MS_PER_SECOND // 10:02d}"
