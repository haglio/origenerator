from __future__ import annotations

import logging
from collections.abc import Callable

from app_support.win32 import TaskbarApp
from PySide6.QtWidgets import QApplication, QWidget
from shared_ui.app_wide_events import when_a_window_shows

logger = logging.getLogger(__name__)


class TaskbarIdentity:
    def __init__(self, app: QApplication, own: str, own_app: TaskbarApp | None, *,
                 dress: Callable[[int, str, TaskbarApp | None], None],
                 described: Callable[[str], TaskbarApp | None]) -> None:
        self._own = self._wearing = (own, own_app)
        self._dress = dress
        self._described = described
        when_a_window_shows(self._dress_the_window, app)

    @property
    def wearing(self) -> tuple[str, TaskbarApp | None]:
        return self._wearing

    @property
    def own_app(self) -> TaskbarApp | None:
        return self._own[1]

    def join(self, app_id: str) -> None:
        self._wearing = (app_id, self._described(app_id))

    def leave(self) -> None:
        self._wearing = self._own

    def _dress_the_window(self, window: QWidget) -> None:
        try:
            self._dress(int(window.winId()), *self._wearing)
        except OSError as refusal:
            logger.info("The taskbar keeps its own idea of %r: %s", window.windowTitle(), refusal)
