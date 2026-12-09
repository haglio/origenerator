from __future__ import annotations

from collections.abc import Callable, Iterable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QMessageBox, QPlainTextEdit, QPushButton

from origenerator.gui.prompt_marks import problem_to_resolve, unread_emphasis_to_resolve_first
from origenerator.gui.style_property import set_style_property

_GUARD_MS = 2500
DEFAULT_CAPTION = "Generate"
RANDOM_SEED_CAPTION = "Generate with random seed"
UNREAD_EMPHASIS_QUESTION = ("This model reads parentheses and numbers as plain text, "
                            "so they add no strength.")
REMOVE_EMPHASIS = "Remove emphasis"


class GenerateButton(QPushButton):
    def __init__(self, parent=None, *, sizes_itself: bool = False):
        super().__init__(DEFAULT_CAPTION, parent)
        self.setObjectName("generateBtn")
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._caption = DEFAULT_CAPTION
        self._sizes_itself = sizes_itself
        self._guard_timer = QTimer(self)
        self._guard_timer.setSingleShot(True)
        self._guard_timer.timeout.connect(self._clear_guard)

    def set_caption(self, text: str):
        self._caption = text
        if not self._guard_timer.isActive():
            self.setText(text)

    def flash_guard(self, message: str):
        self.setText(message)
        self._wear_warning(True)
        self._guard_timer.start(_GUARD_MS)

    def _clear_guard(self):
        self.setText(self._caption)
        self._wear_warning(False)

    def _wear_warning(self, warning: bool) -> None:
        set_style_property(self, "warning", warning)
        if self._sizes_itself:
            self.adjustSize()


def _wants_emphasis_removed(button: GenerateButton) -> bool:
    popup = QMessageBox(QMessageBox.Icon.Question, "Unread emphasis", UNREAD_EMPHASIS_QUESTION,
                        QMessageBox.StandardButton.NoButton, button.window())
    remove = popup.addButton(REMOVE_EMPHASIS, QMessageBox.ButtonRole.AcceptRole)
    popup.addButton(QMessageBox.StandardButton.Cancel)
    popup.setDefaultButton(remove)
    popup.exec()
    return popup.clickedButton() is remove


def refused_over_prompts(button: GenerateButton, fields: Iterable[QPlainTextEdit],
                         remove_emphasis: Callable[[], None]) -> bool:
    fields = list(fields)
    if unread_emphasis_to_resolve_first(fields):
        if _wants_emphasis_removed(button):
            remove_emphasis()
        return True
    problem = problem_to_resolve(fields)
    if problem is not None:
        button.flash_guard(problem)
    return problem is not None
