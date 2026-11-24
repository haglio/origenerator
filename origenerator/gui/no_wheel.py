from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QPalette, QStandardItem
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionComboBox,
    QStyleOptionSpinBox,
    QStylePainter,
)
from shared_ui.spacing import MARGIN_STANDARD


class _RowsUnderHeadings(QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.flags() & Qt.ItemFlag.ItemIsSelectable:
            option.rect.adjust(MARGIN_STANDARD, 0, 0, 0)
        else:
            option.font.setBold(True)


def _shrinks_to_its_floor(widget) -> None:
    # Qt gives a dropdown and a spinner QSizePolicy::Minimum, so a layout takes their size hint as a floor.
    policy = widget.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Preferred)
    widget.setSizePolicy(policy)


class NoWheelDropdown(QComboBox):
    floor_chars = 8

    def __init__(self, parent=None):
        super().__init__(parent)
        _shrinks_to_its_floor(self)

    def wheelEvent(self, event):
        event.ignore()

    def add_heading(self, text: str) -> None:
        heading = QStandardItem(text)
        heading.setFlags(Qt.ItemFlag.NoItemFlags)
        self.model().appendRow(heading)
        if not isinstance(self.itemDelegate(), _RowsUnderHeadings):
            self.setItemDelegate(_RowsUnderHeadings(self))

    def minimumSizeHint(self):
        """:attr:`floor_chars` wide, whatever the items or the placeholder say (Qt widens its hints to hold both)."""
        hint = super().minimumSizeHint()
        hint.setWidth(min(hint.width(), self._floor_width()))
        return hint

    def _floor_width(self) -> int:
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        fm = self.fontMetrics()
        text = QSize(fm.horizontalAdvance("X") * self.floor_chars, fm.height())
        return self.style().sizeFromContents(
            QStyle.ContentsType.CT_ComboBox, opt, text, self
        ).width()

    def display_text(self, width: int) -> str:
        shown = self.currentText() if self.currentIndex() >= 0 else self.placeholderText()
        return self.fontMetrics().elidedText(shown, Qt.TextElideMode.ElideRight, width)

    def paintEvent(self, event):
        painter = QStylePainter(self)
        painter.setPen(self.palette().color(QPalette.ColorRole.Text))
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, opt)
        field = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, opt,
            QStyle.SubControl.SC_ComboBoxEditField, self,
        )
        # The style insets the text a pixel each side (QCommonStyle, CE_ComboBoxLabel).
        opt.currentText = self.display_text(max(0, field.width() - 2))
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, opt)


_WIDE = 1000
_TEXT_ROOM = 6


class _SpinnerFloor:
    def __init__(self, parent=None):
        super().__init__(parent)
        _shrinks_to_its_floor(self)

    def wheelEvent(self, event):
        event.ignore()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(min(hint.width(), self._room_for_the_longest_value(hint.height())))
        return hint

    def _room_for_the_longest_value(self, height: int) -> int:
        opt = QStyleOptionSpinBox()
        self.initStyleOption(opt)
        opt.rect = QRect(0, 0, _WIDE, height)
        style = self.style()
        field = style.subControlRect(QStyle.ComplexControl.CC_SpinBox, opt,
                                     QStyle.SubControl.SC_SpinBoxEditField, self)
        arrows = style.subControlRect(QStyle.ComplexControl.CC_SpinBox, opt,
                                      QStyle.SubControl.SC_SpinBoxUp, self)
        fm = self.fontMetrics()
        shown = [self.specialValueText(), *(f"{self.prefix()}{self.textFromValue(value)}{self.suffix()}"
                                           for value in (self.minimum(), self.maximum()))]
        longest = max(fm.horizontalAdvance(text) for text in shown)
        return field.left() + 2 * _TEXT_ROOM + longest + (_WIDE - arrows.left())


class NoWheelSpinBox(_SpinnerFloor, QSpinBox):
    pass


class NoWheelDoubleSpinBox(_SpinnerFloor, QDoubleSpinBox):
    pass
