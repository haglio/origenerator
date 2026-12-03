from __future__ import annotations

import logging
from collections.abc import Callable, Sequence

from app_support.win32 import Win32Windows, watch_the_foreground
from app_support.window_family import (
    WindowFamily,
    Windows,
    bring_forward_with,
    keep_out_of_alt_tab,
    let_back_into_alt_tab,
    others_among,
)
from PySide6.QtCore import QObject, QTimer, Signal

KEEP_OUT_OF_ALT_TAB_EVERY_MS = 1000

logger = logging.getLogger(__name__)


class WindowsTogether(QObject):
    _picked = Signal(int)

    def __init__(self, core: Callable[[], int], slideshow_windows: Callable[[], Sequence[int]], *,
                 windows: Windows | None = None, watch=None, parent=None) -> None:
        super().__init__(parent)
        self._family = WindowFamily(everyone=lambda: [core(), *slideshow_windows()], entry=core)
        self._windows = windows
        self._watch_with = watch
        self._watch = None
        self._picked.connect(self._bring_forward)
        self._keeping = QTimer(self)
        self._keeping.setInterval(KEEP_OUT_OF_ALT_TAB_EVERY_MS)
        self._keeping.timeout.connect(self._keep_out)

    def _the_windows(self) -> Windows:
        if self._windows is None:
            self._windows = Win32Windows()
        return self._windows

    def start(self) -> None:
        if self._watch is not None:
            return
        self._watch = (self._watch_with or watch_the_foreground)(self._picked.emit)
        self._watch.start()
        self._keeping.start()
        self._keep_out()

    def stop(self) -> None:
        if self._watch is None:
            return
        self._watch.stop()
        self._watch = None
        self._keeping.stop()
        let_back_into_alt_tab(self._family, self._the_windows())

    def core_came_to_the_front(self) -> None:
        if self._watch is None:
            return
        if not others_among(self._family, self._the_windows()):
            logger.info("Origenerator Core came to the front with no other program's window among "
                        "Origenerator's, so nothing else moves")
            return
        self._bring_forward(self._family.entry())

    def _keep_out(self) -> None:
        keep_out_of_alt_tab(self._family, self._the_windows())

    def _bring_forward(self, foreground: int) -> None:
        what_became = bring_forward_with(self._family, self._the_windows(), foreground)
        if what_became is None:
            slideshow = self._family.present()[1:]
            logger.info("Another program's window came to the front: window %d; Origenerator Core "
                        "is window %d, and %s", foreground, self._family.entry(),
                        f"the slideshow is window {slideshow[0]}" if slideshow
                        else "no slideshow window is counted")
            return
        logger.info("You picked %s; %s", self._name(self._the_windows().root_of(foreground)),
                    "; ".join(f"{self._name(hwnd)} was {what}" for hwnd, what in what_became)
                    or "no slideshow is up")

    def _name(self, hwnd: int) -> str:
        return "Origenerator Core" if hwnd == self._family.entry() else "the slideshow"
