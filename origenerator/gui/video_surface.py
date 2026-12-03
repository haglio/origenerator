from __future__ import annotations

from functools import cache

from app_support.black_margins import Picture
from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QSize, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
from PySide6.QtQml import QQmlEngine
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import QApplication
from shared_ui.colors import BLACK


def stop_and_let_go_of_the_file(player: QMediaPlayer) -> None:
    player.stop()
    player.setSource(QUrl())


def release_media_player(player: QMediaPlayer) -> None:
    # Qt Multimedia: a stop alone leaves the backend winding down into a surface a closing widget takes down.
    stop_and_let_go_of_the_file(player)
    player.setVideoOutput(None)


def zoomed_onto(picture: Picture, frame: QSize, view: QSize) -> tuple[float, float, float]:
    if frame.isEmpty() or view.isEmpty():
        return 1.0, 0.0, 0.0
    frame_fit = min(view.width() / frame.width(), view.height() / frame.height())
    picture_fit = min(view.width() / picture.width, view.height() / picture.height)
    off_center_x = picture.left + picture.width / 2 - frame.width() / 2
    off_center_y = picture.upper + picture.height / 2 - frame.height() / 2
    return picture_fit / frame_fit, -off_center_x * picture_fit, -off_center_y * picture_fit


@cache
def _one_engine_for_every_surface() -> QQmlEngine:
    return QQmlEngine(QApplication.instance())


class _RedrawsFromTheTopLeft(QObject):
    # A Qt Quick child makes its window reach the screen through the graphics card, and Qt 6.12 uploads only the bounding box of what was redrawn, in logical coordinates unscaled when the ratio is below 1 (scaledDirtyRegion in qbackingstoredefaultcompositor.cpp), so in Fun Time it lands short of what changed; a redrawn pixel at the top left stretches that box over all of it.
    _TOP_LEFT = QRect(0, 0, 1, 1)

    def eventFilter(self, window, event) -> bool:
        if event.type() == QEvent.Type.UpdateRequest and window.devicePixelRatioF() < 1:
            window.update(self._TOP_LEFT)
        return False


class VideoSurface(QQuickWidget):
    def __init__(self, parent=None):
        super().__init__(_one_engine_for_every_surface(), parent)
        self.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self.setClearColor(BLACK)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.loadFromModule("QtMultimedia", "VideoOutput")
        self._sink: QVideoSink = self.rootObject().property("videoSink")
        self._shown_part: tuple[Picture, QSize] | None = None

    def show_only(self, picture: Picture | None, frame: QSize | None) -> None:
        self._shown_part = None if picture is None or frame is None else (picture, frame)
        self._fit_the_shown_part()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_the_shown_part()

    def _fit_the_shown_part(self) -> None:
        scale, x, y = (1.0, 0.0, 0.0) if self._shown_part is None else zoomed_onto(*self._shown_part, self.size())
        root = self.rootObject()
        root.setScale(scale)
        root.setPosition(QPointF(x, y))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        window = self.window()
        if window.findChild(_RedrawsFromTheTopLeft, options=Qt.FindChildOption.FindDirectChildrenOnly) is None:
            window.installEventFilter(_RedrawsFromTheTopLeft(window))

    def video_sink(self) -> QVideoSink:
        return self._sink

    def current_frame(self) -> QImage:
        frame = self._sink.videoFrame()
        return frame.toImage() if frame.isValid() else QImage()
