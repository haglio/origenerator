from __future__ import annotations

from PySide6.QtWidgets import QToolButton
from shared_ui.palette import BLUE, as_hex
from shared_ui.spacing import BUTTON_RADIUS


def lit(color: str) -> str:
    return f"QToolButton:checked {{ background-color: {color}; border-radius: {BUTTON_RADIUS}px; }}"


LIT = lit(as_hex(BLUE))


def tool_button(icon, tooltip: str, handler, *, checkable=False,
                kind=QToolButton) -> QToolButton:
    btn = kind()
    btn.setIcon(icon)
    btn.setToolTip(tooltip)
    btn.setCheckable(checkable)
    (btn.toggled if checkable else btn.clicked).connect(handler)
    return btn


def lit_switch(icon, tooltip: str, handler) -> QToolButton:
    switch = tool_button(icon, tooltip, handler, checkable=True)
    switch.setStyleSheet(LIT)
    return switch


class LitOnlyByWhatItShows(QToolButton):
    def nextCheckState(self) -> None:
        pass


def lit_by_what_it_shows(icon, tooltip: str, handler, *,
                         kind=LitOnlyByWhatItShows) -> QToolButton:
    button = tool_button(icon, tooltip, handler, kind=kind)
    button.setCheckable(True)
    button.setStyleSheet(LIT)
    return button
