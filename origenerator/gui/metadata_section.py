from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shared_ui.colors import TEXT_MUTED
from shared_ui.spacing import BUTTON_PAD_H_TIGHT, BUTTON_PAD_V, GAP_MEDIUM

from origenerator.generation_metadata import (
    METADATA_TITLE,
    MetadataFacts,
    MetadataItem,
    metadata_facts,
)
from origenerator.gui.collapsible_section import CollapsibleSection
from origenerator.gui.copy_button import CopyButton, shown_while_hovered
from origenerator.gui.eliding import ElidingButton, ElidingLabel
from origenerator.gui.label_cells import LabelCell, LabelForm
from origenerator.gui.link_tip import link
from origenerator.gui.text_color import color_text
from origenerator.gui.warning_mark import WarningMark
from origenerator.reveal import show_in_explorer

_SELECTABLE = Qt.TextInteractionFlag.TextSelectableByMouse


def _h(color) -> str:
    return color.name()


class MetadataSection(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._shown: tuple[dict, Path | None, str] | None = None
        self._section: MetadataFacts | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._block = CollapsibleSection(METADATA_TITLE)
        outer.addWidget(self._block)
        self._fact_rows = 0
        self._rows_of_lines: dict[QWidget, QWidget] = {}

    def form(self) -> LabelForm:
        return self._block.content_form()

    def add_line(self, label: str, field: QLabel) -> None:
        form = self.form()
        label_cell = LabelCell(WarningMark(), ElidingLabel(label), form.label_column)
        form.addRow(label_cell, _value_with(field, [CopyButton(field.text)], label_cell))
        self._rows_of_lines[field] = label_cell
        form.setRowVisible(label_cell, False)

    def add_note(self, note: QWidget) -> None:
        self.form().addRow(note)
        self.form().setRowVisible(note, False)

    def show_line(self, field: QWidget, shown: bool) -> None:
        self.form().setRowVisible(self._rows_of_lines.get(field, field), shown)

    def show_row(self, row: dict, upscale=None, name: str = "") -> bool:
        self._shown = (row, upscale, name)
        self._section = metadata_facts(row, upscale, name=name)
        self._show_facts(self._section.items if self._section is not None else [])
        return self.has_content()

    def show_name(self, name: str) -> bool:
        if self._shown is not None and self._shown[2] != name:
            row, upscale, _old = self._shown
            self.show_row(row, upscale, name)
        return self.has_content()

    def clear_facts(self) -> None:
        self._shown = None
        self._section = None
        self._show_facts([])

    def has_content(self) -> bool:
        form = self.form()
        return any(form.isRowVisible(row) for row in range(form.rowCount()))

    def _show_facts(self, items: list[MetadataItem]) -> None:
        form = self.form()
        for _ in range(self._fact_rows):
            form.removeRow(0)
        for line, item in enumerate(items):
            _label, value, *buttons = metadata_cells(item)
            label = ElidingLabel(item.label)
            label.setToolTip(item.tooltip)
            label_cell = LabelCell(WarningMark(), label, form.label_column)
            form.insertRow(line, label_cell, _value_with(value, buttons, label_cell))
        self._fact_rows = len(items)

    def is_folded(self) -> bool:
        return self._block.is_collapsed()

    def set_folded(self, folded: bool) -> None:
        self._block.set_collapsed(folded)


def _value_with(value: QWidget, buttons: list, label_cell: QWidget) -> QWidget:
    cell = QWidget()
    row = QHBoxLayout(cell)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(GAP_MEDIUM)
    row.addWidget(value, 1, Qt.AlignmentFlag.AlignVCenter)
    for button in buttons:
        if button is not None:
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        if isinstance(button, CopyButton):
            shown_while_hovered(button, cell, label_cell)
    return cell


def label_column_width(items: list[MetadataItem]) -> int:
    metrics = QFontMetrics(QApplication.font())
    return max((metrics.horizontalAdvance(item.label) for item in items if item.label), default=0)


def metadata_cells(item: MetadataItem, label_width: int = 0) -> tuple:
    label, value = _label_widget(item.label, label_width), _value_widget(item)
    for widget in (label, value):
        widget.setToolTip(item.tooltip or widget.toolTip())
    return label, value, CopyButton(item.copy if item.copy is not None else item.value)


def _dressed(btn: QPushButton, name: str) -> QPushButton:
    btn.setObjectName(name)
    btn.setStyleSheet(f"padding: {BUTTON_PAD_V}px {BUTTON_PAD_H_TIGHT}px;")
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def reveal_button() -> QPushButton:
    return _dressed(ElidingButton("Show in Explorer"), "revealButton")


def _label_widget(text: str, width: int) -> QLabel:
    label = ElidingLabel(text, preferred_width=width)
    label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
    return label


def _value_widget(item: MetadataItem) -> QLabel:
    value = QLabel(wrappable(item.value))
    value.setTextInteractionFlags(_SELECTABLE)
    if item.reveal is not None:
        _link_to_the_file(value, Path(item.reveal))
    if item.note:
        _followed_by(value, item.note)
    value.setWordWrap(True)
    color_text(value, TEXT_MUTED)
    return value


def _link_to_the_file(value: QLabel, target: Path) -> None:
    if not target.exists():
        value.setToolTip("File not found on disk")
        return
    value.setTextFormat(Qt.TextFormat.RichText)
    value.setTextInteractionFlags(_SELECTABLE | Qt.TextInteractionFlag.LinksAccessibleByMouse)
    value.setText(link("file", html.escape(value.text())))
    value.setToolTip("Show this file in Explorer")
    value.linkActivated.connect(lambda _href: show_in_explorer(target))


def _followed_by(value: QLabel, note: str) -> None:
    shown = value.text() if value.textFormat() == Qt.TextFormat.RichText else html.escape(value.text())
    value.setTextFormat(Qt.TextFormat.RichText)
    value.setText(f'{shown} <span style="color: {_h(TEXT_MUTED)};">{html.escape(note)}</span>')


_BREAK_AFTER = "\\/_-."


def wrappable(text: str) -> str:
    return "".join(ch + "\u200b" if ch in _BREAK_AFTER else ch for ch in text)
