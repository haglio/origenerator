from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)
from shared_ui.icons import draw_icon
from shared_ui.spacing import GAP_MEDIUM, GAP_SMALL, MARGIN_DIALOG

from origenerator.gui.eliding import ElidingButton
from origenerator.gui.label_cells import LabelForm
from origenerator.gui.warning_mark import WarningMark

FOLD = {False: "chevron_down", True: "chevron_right"}
_MARK_GAP = GAP_SMALL


class FoldHeader(ElidingButton):
    def __init__(self, *, warns: bool = True):
        super().__init__()
        self._mark: QPixmap | None = None
        self.fold = FOLD[False]
        self.warning = WarningMark(self) if warns else None

    def set_fold(self, fold: str) -> None:
        self.fold = fold
        self.update()

    def set_mark(self, mark: QPixmap | None, tip: str) -> None:
        if (mark, tip) == (self._mark, self.toolTip()):
            return
        self._mark = mark
        self.setToolTip(tip)
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        return self._with_room_for_the_marks(super().sizeHint())

    def minimumSizeHint(self):
        return self._with_room_for_the_marks(super().minimumSizeHint())

    def _with_room_for_the_marks(self, hint: QSize) -> QSize:
        hint.setWidth(hint.width() + self._warning_room() + self._fold_room() + self._mark_room())
        return hint

    def _warning_room(self) -> int:
        return 0 if self.warning is None else self.warning.sizeHint().width() + _MARK_GAP

    def _fold_side(self) -> int:
        return self.fontMetrics().height()

    def _fold_room(self) -> int:
        return self._fold_side() + _MARK_GAP

    def _mark_room(self) -> int:
        return 0 if self._mark is None else _MARK_GAP + self._mark_size().width()

    def _mark_size(self) -> QSize:
        return self._mark.deviceIndependentSize().toSize()

    def _text_room(self, opt: QStyleOptionButton) -> int:
        return (super()._text_room(opt) - self._warning_room() - self._fold_room()
                - self._mark_room())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.warning is None:
            return
        size = self.warning.sizeHint()
        self.warning.setGeometry(QRect(QPoint(0, (self.height() - size.height()) // 2), size))

    def paintEvent(self, event):
        painter = QStylePainter(self)
        opt = self._elided_option()
        painter.drawControl(QStyle.ControlElement.CE_PushButtonBevel, opt)
        opt.rect = self._title_rect(opt)
        painter.drawControl(QStyle.ControlElement.CE_PushButtonLabel, opt)
        fold = self.fold_rect()
        draw_icon(painter, self.fold, self.palette().buttonText().color(),
                  size=fold.width(), x=fold.left(), y=fold.top())
        if self._mark is not None:
            painter.drawPixmap(self._mark_rect(), self._mark)

    def _title_rect(self, opt: QStyleOptionButton) -> QRect:
        contents = self.style().subElementRect(
            QStyle.SubElement.SE_PushButtonContents, opt, self)
        return contents.adjusted(self._warning_room() + self._fold_room(), 0, 0, 0)

    def fold_rect(self) -> QRect:
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        title_rect = self._title_rect(opt)
        side = self._fold_side()
        return QRect(title_rect.left() - self._fold_room(),
                     title_rect.top() + (title_rect.height() - side) // 2, side, side)

    def _mark_rect(self) -> QRect:
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        title_rect = self._title_rect(opt)
        title = self.display_text(self._text_room(opt))
        size = self._mark_size()
        return QRect(
            QPoint(title_rect.left() + self.fontMetrics().horizontalAdvance(title) + _MARK_GAP,
                   title_rect.top() + (title_rect.height() - size.height()) // 2),
            size)


class CollapsibleSection(QWidget):
    toggled = Signal()

    def __init__(self, title: str, collapsed: bool = False, parent=None):
        super().__init__(parent)
        self._title = title
        self._collapsed = collapsed

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(GAP_SMALL)

        self._header = FoldHeader()
        self._header.setObjectName("foldingSectionHeader")
        self._header.setFlat(True)
        self._header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._header.clicked.connect(self._toggle)
        self.warning = self._header.warning
        outer.addWidget(self._header)

        self._content = QWidget()
        self._form = LabelForm(self._content)
        self._form.setContentsMargins(MARGIN_DIALOG, GAP_SMALL, 0, GAP_SMALL)
        self._form.setSpacing(GAP_MEDIUM)
        self._form.setLabelAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop
        )
        outer.addWidget(self._content)

        self._apply_state()

    def title(self) -> str:
        return self._title

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool):
        self._collapsed = collapsed
        self._apply_state()

    def _toggle(self):
        self.fold_as_if_pressed(not self._collapsed)

    def fold_as_if_pressed(self, collapsed: bool) -> None:
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        self._apply_state()
        self.toggled.emit()

    def _apply_state(self):
        self._content.setVisible(not self._collapsed)
        self._header.set_fold(FOLD[self._collapsed])
        self._header.setText(self._title)

    def set_mark(self, mark: QPixmap | None, tip: str) -> None:
        self._header.set_mark(mark, tip)

    def content(self) -> QWidget:
        return self._content

    def content_form(self) -> LabelForm:
        return self._form


def line_up_the_labels(within: QWidget) -> None:
    columns = [section.content_form().label_column
               for section in within.findChildren(CollapsibleSection)
               if section.isVisibleTo(within)]
    widest = max((column.natural_width() for column in columns), default=0)
    for column in columns:
        column.widen_to(widest)
