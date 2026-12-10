from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QLabel,
    QLayout,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)
from shared_ui.colors import RED, YELLOW
from shared_ui.fonts import SIZE_BODY, make_font
from shared_ui.spacing import GAP_SMALL

from origenerator.box_breaks import (
    BOX_BREAK,
    baselines_for,
    cut_into_boxes,
    prompt_boxes,
    unboxed,
    with_the_commas_boxes_end_on,
    without_the_commas_boxes_end_on,
)
from origenerator.gui import diff_text, tracked_prompt
from origenerator.gui.copy_button import CopyButton, shown_while_hovered
from origenerator.gui.param_help import MORE_THAN_ONE_BOX
from origenerator.gui.prompt_marks import (
    PromptProblems,
    has_unread_emphasis,
    mark_past_the_limit,
    mark_problems,
)
from origenerator.gui.style_property import set_style_property
from origenerator.gui.text_color import color_text
from origenerator.prompt_checks import (
    bad_weights,
    duplicate_things,
    things_in_both,
    tidied,
    unpaired_parentheses,
    unread_emphasis,
    without_emphasis,
)
from origenerator.prompt_tokens import CUT_OFF, READ_IN_PIECES, PromptReading

COUNTING_DOWN_FROM = 15


class Countdown(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(make_font(size=SIZE_BODY))
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.hide()

    def show_left(self, left: int | None) -> None:
        if left is None or left > COUNTING_DOWN_FROM:
            self.hide()
            return
        self.setText(f"{left} left" if left >= 0 else f"{-left} over")
        color_text(self, YELLOW if left >= 0 else RED)
        self.show()


def count_down(countdown: Countdown, field: QPlainTextEdit, reading: PromptReading | None,
               *, in_use: bool = True, kept: str | None = None) -> None:
    text = diff_text.live_text(field) if kept is None else kept
    countdown.show_left(None if reading is None or not in_use
                        else reading.reads_well - reading.tokens(text))
    mark_past_the_limit(field, None if reading is None or not in_use
                        else reading.past_limit_at(text),
                        unread=reading is not None and reading.past_it == CUT_OFF)


def _in_this_box(spans, start: int, end: int) -> tuple[tuple[int, int], ...]:
    return tuple((max(first, start) - start, min(last, end) - start)
                 for first, last in spans if first < end and last > start)


def mark_problems_in(fields: list[QPlainTextEdit], reading: PromptReading | None,
                     *, in_use: bool, opposing: str = "", kept: list[str] | None = None) -> None:
    if not in_use:
        for field in fields:
            mark_problems(field, PromptProblems())
        return
    texts = [diff_text.live_text(field) for field in fields] if kept is None else kept
    whole = " ".join(texts)
    duplicates, in_both_prompts = duplicate_things(whole), things_in_both(whole, opposing)
    start = 0
    for field, text in zip(fields, texts, strict=True):
        end = start + len(text)
        mark_problems(field, PromptProblems(
            tuple((at, at + 1) for at in unpaired_parentheses(text)),
            bad_weights(text),
            () if reading is None or reading.weighted else unread_emphasis(text),
            _in_this_box(duplicates, start, end),
            _in_this_box(in_both_prompts, start, end)))
        start = end + 1


def reads_numbers(reading: PromptReading | None) -> bool:
    return reading is not None and reading.weighted


class TidiesOnLeaving(QObject):
    _STILL_BEING_TYPED_IN = (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason)

    def __init__(self, field: QPlainTextEdit, on_left: Callable[[bool], None]):
        super().__init__(field)
        self._field = field
        self._on_left = on_left
        self._on_entering = diff_text.live_text(field)
        field.installEventFilter(self)

    def typed_in_since_entering(self) -> bool:
        return diff_text.live_text(self._field) != self._on_entering

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.FocusIn:
            self._on_entering = diff_text.live_text(watched)
        elif (event.type() == QEvent.Type.FocusOut
              and event.reason() not in self._STILL_BEING_TYPED_IN):
            self._on_left(self.typed_in_since_entering())
        return False


class PromptBoxes(QWidget):
    textChanged = Signal()
    boxes_changed = Signal()

    def __init__(self, make_box: Callable[[], QPlainTextEdit], parent=None):
        super().__init__(parent)
        self._make_box = make_box
        self._reading: PromptReading | None = None
        self._texts: list[str] = []
        self._as_made = True
        self._cut_from: str | None = None
        self._baseline: str | None = None
        self._shares: list[str | None] = []
        self._in_use = True
        self._opposite: PromptBoxes | None = None
        self._tip = ""
        self._writing = False
        self._flow_from: int | None = None
        self._boxes: list[QPlainTextEdit] = []
        self._holders: list[QWidget] = []
        self._countdowns: list[Countdown] = []
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(GAP_SMALL)
        self._column.addStretch()
        self._history = tracked_prompt.UndoHistory(self, self.value, self._restore)
        self._burst = QTimer(self)
        self._burst.setSingleShot(True)
        self._burst.setInterval(tracked_prompt.SETTLE_MS)
        self._reflow = QTimer(self)
        self._reflow.setSingleShot(True)
        self._reflow.timeout.connect(self._flow_the_edit)
        self._show([""])
        self.setFocusProxy(self._boxes[0])

    def boxes(self) -> list[QPlainTextEdit]:
        return list(self._boxes)

    def value(self) -> str:
        return self._cut_from if self._cut_from is not None else BOX_BREAK.join(self._texts)

    def set_value(self, value: str) -> None:
        self._take(value, as_made=True)

    def carry(self, value: str) -> None:
        self._take(value, as_made=False)

    def rewrite(self, change: Callable[[str], str]) -> None:
        self.edit(change(BOX_BREAK.join(self._texts)))

    def remove_unread_emphasis(self) -> None:
        if any(has_unread_emphasis(box) for box in self._boxes):
            self.rewrite(without_emphasis)

    def edit(self, value: str) -> None:
        self._history.took(self.value())
        self._burst.stop()
        self._as_made = False
        self._show_value(value)
        self.textChanged.emit()

    def set_reading(self, reading: PromptReading | None) -> None:
        if reading != self._reading:
            self._reading = reading
            if not self._reflow.isActive():
                self._show_value(self.value())

    def _take(self, value: str, *, as_made: bool) -> None:
        if self._baseline is None:
            self._history.clear()
        else:
            self._history.took(self.value())
        self._as_made = as_made
        self._show_value(value)
        self.textChanged.emit()

    def _show_value(self, value: str) -> None:
        if self._as_made:
            self._show_stored(value)
            return
        self._reflow.stop()
        self._flow_from = None
        self._cut_from = None
        self._show(prompt_boxes(value) if self._reading is None
                   else self._reading.boxes_of(value))

    def track(self, baseline: str) -> None:
        if self._baseline is None:
            self._history.clear()
        self._baseline = baseline
        self._show(self._texts)

    def untrack(self) -> None:
        self._baseline = None
        self._show(self._texts)

    def set_in_use(self, in_use: bool, tip: str) -> None:
        self._in_use, self._tip = in_use, tip
        self.setToolTip(tip)
        self._mark_boxes_in_use()
        self._count_down()
        if self._opposite is not None:
            self._opposite.mark_problems()

    def opposes(self, other: PromptBoxes) -> None:
        self._opposite, other._opposite = other, self
        self.textChanged.connect(other.mark_problems)
        other.textChanged.connect(self.mark_problems)
        self.mark_problems()
        other.mark_problems()

    def words_it_reads(self) -> str:
        return " ".join(self._texts) if self._in_use else ""

    def mark_problems(self) -> None:
        opposing = self._opposite.words_it_reads() if self._opposite is not None else ""
        mark_problems_in(self._boxes, self._reading, in_use=self._in_use, opposing=opposing,
                         kept=self._texts)

    def _mark_boxes_in_use(self) -> None:
        tip = self._tip
        if self._in_use and len(self._boxes) > 1:
            tip = "\n\n".join(filter(None, [tip, MORE_THAN_ONE_BOX]))
        for box in self._boxes:
            mark_in_use(box, self._in_use, tip)

    def _flows(self) -> bool:
        return self._reading is not None and self._reading.past_it == READ_IN_PIECES

    def _one_box(self) -> bool:
        return self._reading is not None and self._reading.past_it != READ_IN_PIECES

    def _show_stored(self, value: str) -> None:
        self._reflow.stop()
        self._flow_from = None
        texts, self._cut_from = prompt_boxes(value), None
        if self._one_box():
            texts = [unboxed(value)]
        elif self._flows() and len(texts) == 1:
            starts = [start for start, _tokens in self._reading.pieces(value)]
            if len(starts) > 1:
                texts, self._cut_from = cut_into_boxes(value, starts), value
        self._show(texts)

    def _show(self, texts: list[str]) -> None:
        count = len(self._boxes)
        self._writing = True
        try:
            while len(self._boxes) < len(texts):
                self._add_box()
            while len(self._boxes) > len(texts):
                self._remove_last_box()
            shares = (without_the_commas_boxes_end_on(
                baselines_for(self._baseline, texts, self._cut_from))
                if self._baseline is not None else [None] * len(texts))
            as_typed = with_the_commas_boxes_end_on(
                [diff_text.live_text(box) for box in self._boxes], texts)
            shown = without_the_commas_boxes_end_on(texts)
            for index, (box, text, share) in enumerate(zip(self._boxes, texts, shares, strict=True)):
                if (as_typed[index], self._shares[index]) != (text, share):
                    _put(box, diff_text.live_text(box) if as_typed[index] == text else shown[index],
                         share)
                    self._shares[index] = share
        finally:
            self._writing = False
        self._texts = list(texts)
        self._count_down()
        if len(self._boxes) != count:
            self._mark_boxes_in_use()
            self.boxes_changed.emit()

    def _add_box(self) -> None:
        box = self._make_box()
        box.setUndoRedoEnabled(False)
        self._history.watch(box)
        TidiesOnLeaving(box, self._left_a_box)
        box.textChanged.connect(lambda box=box: self._edited(box))
        countdown = Countdown()
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(0)
        grid.addWidget(box, 0, 0)
        copy = CopyButton(lambda: unboxed(self.value()))
        grid.addWidget(copy, 0, 1, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(countdown, 1, 0)
        shown_while_hovered(copy, holder)
        self._column.insertWidget(self._column.count() - 1, holder, 1)
        box.show()
        self._boxes.append(box)
        self._holders.append(holder)
        self._countdowns.append(countdown)
        self._shares.append(None)

    def _remove_last_box(self) -> None:
        box, holder = self._boxes.pop(), self._holders.pop()
        self._countdowns.pop()
        self._shares.pop()
        tracked_prompt.untrack(box)
        self._history.unwatch(box)
        self._column.removeWidget(holder)
        holder.setParent(None)
        holder.deleteLater()

    def _edited(self, box: QPlainTextEdit) -> None:
        if self._writing or box not in self._boxes:
            return
        texts = with_the_commas_boxes_end_on(
            [diff_text.live_text(each) for each in self._boxes], self._texts)
        if texts == self._texts:
            return
        if not self._burst.isActive():
            self._history.took(self.value())
        self._burst.start()
        self._as_made, self._cut_from = False, None
        self._texts = texts
        self._count_down()
        if self._flows() or any(BOX_BREAK in text for text in texts):
            index = self._boxes.index(box)
            self._flow_from = index if self._flow_from is None else min(self._flow_from, index)
            self._reflow.start()
        self.textChanged.emit()

    def _flow_the_edit(self) -> None:
        start, self._flow_from = self._flow_from or 0, None
        focused = next((index for index, box in enumerate(self._boxes) if box.hasFocus()), None)
        at = start if focused is None else focused
        texts, caret = self._split_at_pasted_breaks(
            (at, tracked_prompt.caret_in_prompt(self._boxes[at])))
        if self._flows():
            texts, caret = self._reading.flow(texts, start=start, caret=caret)
        if texts == self._texts:
            return
        self._show(texts)
        if caret is not None:
            target = self._boxes[caret[0]]
            if focused is not None:
                target.setFocus()
            tracked_prompt.put_caret_in_prompt(target, caret[1])
        self.textChanged.emit()

    def _split_at_pasted_breaks(self, caret: tuple[int, int]
                                ) -> tuple[list[str], tuple[int, int]]:
        if self._one_box():
            return [unboxed(text) for text in self._texts], caret
        texts, at = [], caret
        for index, text in enumerate(self._texts):
            parts = prompt_boxes(text)
            if index == caret[0]:
                offset = caret[1]
                for part_index, part in enumerate(parts):
                    if offset <= len(part) or part_index == len(parts) - 1:
                        at = (len(texts) + part_index, min(offset, len(part)))
                        break
                    offset -= len(part) + 1
            texts.extend(parts)
        return texts, at

    def _restore(self, value: str) -> None:
        self._burst.stop()
        focused = next((index for index, box in enumerate(self._boxes) if box.hasFocus()), None)
        self._as_made = True
        self._show_stored(value)
        if focused is not None:
            target = self._boxes[min(focused, len(self._boxes) - 1)]
            target.setFocus()
            tracked_prompt.put_caret_in_prompt(target, len(diff_text.live_text(target)))
        self.textChanged.emit()

    def value_as_left(self) -> str:
        if self._as_made:
            return self.value()
        return tidied(BOX_BREAK.join(self._texts), reads_numbers=reads_numbers(self._reading))

    def _left_a_box(self, _changed: bool) -> None:
        if QApplication.focusWidget() in self._boxes:
            return
        tidy = self.value_as_left()
        if tidy != self.value():
            self.edit(tidy)

    def _count_down(self) -> None:
        self.mark_problems()
        if self._cut_from is not None:
            for countdown, (_start, tokens) in zip(self._countdowns,
                                                   self._reading.pieces(self._cut_from), strict=True):
                countdown.show_left(self._reading.reads_well - tokens if self._in_use else None)
            return
        for box, countdown, kept in zip(self._boxes, self._countdowns, self._texts, strict=True):
            count_down(countdown, box, self._reading, in_use=self._in_use, kept=kept)


def _put(box: QPlainTextEdit, text: str, share: str | None) -> None:
    if diff_text.live_text(box) != text:
        tracked_prompt.untrack(box)
        box.setPlainText(text)
    if share is None:
        tracked_prompt.untrack(box)
    else:
        tracked_prompt.track(box, share, undo=False)
    box.setUndoRedoEnabled(False)


def set_in_use(field: QPlainTextEdit | PromptBoxes, label: QLabel, unused_because: str | None,
               help_text: str) -> None:
    in_use, tip = not unused_because, unused_because or help_text
    mark_in_use(label, in_use, tip)
    if isinstance(field, PromptBoxes):
        field.set_in_use(in_use, tip)
    else:
        mark_in_use(field, in_use, tip)


def mark_in_use(widget: QWidget, in_use: bool, tip: str) -> None:
    set_style_property(widget, "inert", not in_use)
    widget.setToolTip(tip)
    if isinstance(widget, QPlainTextEdit):
        widget.setReadOnly(not in_use)
        font = widget.font()
        font.setStrikeOut(not in_use)
        widget.setFont(font)
