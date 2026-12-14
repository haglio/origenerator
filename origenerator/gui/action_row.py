from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget
from shared_ui.flow_layout import FlowLayout
from shared_ui.spacing import GAP_MEDIUM
from shared_ui.tick_control import TickControl

from origenerator.action_setter_tool import THE_SETTER_TOOL
from origenerator.action_vocabulary import checkboxes_for, vocabulary
from origenerator.content import as_sentence, item_words
from origenerator.gallery import media_type_of_row
from origenerator.gallery.non_ai import started_from_no_image
from origenerator.gallery.output import item_type_of
from origenerator.gallery.source_image import image_actions_row, inherits_image_actions
from origenerator.gui.eliding import ElidingLabel
from origenerator.gui.errand import Errand
from origenerator.gui.label_cells import LabelCell, LabelForm
from origenerator.gui.off_thread import run_off_thread
from origenerator.gui.pills import PillRow
from origenerator.gui.square_buttons import drawn_in_fun_time
from origenerator.gui.warning_mark import WarningMark
from origenerator.item_actions import ItemActions, actions_of
from origenerator.media import ItemType, MediaType
from origenerator.own_window import show_or_say, still_open

ACTION_LABEL = "Action"
ACTIONS_LABEL = "Actions"
ADD = "Add with setter tool…"
EDIT = "Edit with setter tool…"


def actions_label(item_type: str) -> str:
    return f"{as_sentence(item_words(item_type)[0])} actions"


SIDE_LABELS = {side: actions_label(side) for side in MediaType}



def setter_tip(item_type: str) -> str:
    one = item_words(item_type)[0]
    return f"Set this {one}'s actions, then every {one} that has none, one press apiece"


def setter_button(side: str) -> str:
    return f"action.{side}.setter"


def action_pills(side: str) -> str:
    return f"action.{side}.pills"


def adding_button(side: str) -> str:
    return f"action.{side}.add"


def action_checkbox(side: str, name: str) -> str:
    return f"action.{side}.checkbox.{name}"


class _Side(QWidget):
    def __init__(self, side: str, actions: tuple[str, ...], checkboxes: tuple[str, ...], opened,
                 changed, *, on_one_line: bool):
        super().__init__()
        self._side = side
        self._held: dict[str, ItemActions] = {}
        self._changed = changed
        self._editable = True
        self._boxes: dict[str, TickControl] = {}
        for name in checkboxes:
            box = TickControl(name)
            box.setObjectName(action_checkbox(side, name))
            box.clicked.connect(lambda _checked=False: self._save())
            self._boxes[name] = box
        self._pills = PillRow(actions, adder_name=adding_button(side),
                              asks_for_one_line=on_one_line)
        self._pills.setObjectName(action_pills(side))
        self._pills.changed.connect(self._pills_changed)
        self._setter = QPushButton(ADD, objectName=setter_button(side))
        self._setter.setToolTip(setter_tip(side))
        self._setter.clicked.connect(lambda: opened(side, next(iter(self._held), "")))
        if on_one_line:
            self._flow_onto_one_line()
        else:
            self._stack_the_setter_under()
        self.draw_at_the_huds_scale_again()

    def _flow_onto_one_line(self) -> None:
        line = FlowLayout(self, spacing=GAP_MEDIUM, least_row_height=self._pills.line_height)
        for part in (*self._boxes.values(), self._pills, self._setter):
            line.addWidget(part)

    def _stack_the_setter_under(self) -> None:
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(GAP_MEDIUM)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(GAP_MEDIUM)
        column.addLayout(row)
        for box in self._boxes.values():
            row.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self._pills, 1)
        column.addWidget(self._setter, 0, Qt.AlignmentFlag.AlignLeft)

    def draw_at_the_huds_scale_again(self) -> None:
        for box in self._boxes.values():
            box.setFixedHeight(self._pills.line_height())
        self._pills.updateGeometry()
        self._offer_the_setter()

    def _offer_the_setter(self) -> None:
        self._setter.setVisible(self._editable and not drawn_in_fun_time())

    def show_actions(self, held: dict[str, ItemActions], *, editable: bool = True) -> None:
        self._held = dict(held)
        self._editable = editable
        self._offer_the_setter()
        self._draw()

    def hear(self, actions_by_id: dict[str, ItemActions | None]) -> None:
        reached = {prompt_id: item_actions or ItemActions()
                   for prompt_id, item_actions in actions_by_id.items() if prompt_id in self._held}
        if reached:
            self._held.update(reached)
            self._draw()

    def _draw(self) -> None:
        held = list(self._held.values())
        self._pills.show_names(_in_any(each.actions for each in held), editable=self._editable,
                               partial=_in_some(each.actions for each in held))
        self._name_the_setter()
        for name, box in self._boxes.items():
            box.setCheckState(_tick(sum(name in each.checked for each in held), len(held)))

    def is_for(self, item_type: str) -> None:
        self._setter.setToolTip(setter_tip(item_type))
        offered = checkboxes_for(item_type, tuple(self._boxes))
        for name, box in self._boxes.items():
            box.setHidden(name not in offered)

    def _name_the_setter(self) -> None:
        self._setter.setText(EDIT if self._pills.names() else ADD)

    def _pills_changed(self, _names: tuple[str, ...]) -> None:
        self._name_the_setter()
        self._save()

    def _save(self) -> None:
        self._held = {prompt_id: self._as_shown(own) for prompt_id, own in self._held.items()}
        self._changed(self._side, dict(self._held))

    def _as_shown(self, own: ItemActions) -> ItemActions:
        partial = self._pills.partial()
        return ItemActions(
            tuple(name for name in self._pills.names() if name not in partial or name in own.actions),
            tuple(name for name, box in self._boxes.items()
                  if box.checkState() == Qt.CheckState.Checked
                  or (box.checkState() == Qt.CheckState.PartiallyChecked and name in own.checked)))


def _in_any(listed) -> tuple[str, ...]:
    return tuple(sorted(dict.fromkeys(name for names in listed for name in names), key=str.casefold))


def _in_some(listed) -> tuple[str, ...]:
    listed = list(listed)
    return tuple(name for name in _in_any(listed) if not all(name in names for names in listed))


def _tick(checked: int, of: int) -> Qt.CheckState:
    if checked and checked == of:
        return Qt.CheckState.Checked
    return Qt.CheckState.PartiallyChecked if checked else Qt.CheckState.Unchecked


def sides_under(root: QWidget) -> list[_Side]:
    return root.findChildren(_Side)


class ActionRow(QWidget):
    changed = Signal(str, object)
    told = Signal(str, object)

    def __init__(self, form: LabelForm, *, checkboxes: dict[str, tuple[str, ...]] | None = None,
                 actions: dict[str, tuple[str, ...]] | None = None, open_setter=THE_SETTER_TOOL,
                 on_one_line: bool = False):
        super().__init__()
        self._open_setter = open_setter
        self._setter_host = None
        self._windows: dict[str, QWidget] = {}
        self._reading: set[str] = set()
        sides = (MediaType.IMAGE, MediaType.VIDEO)
        if checkboxes is None or actions is None:
            words = {side: vocabulary(side) for side in sides}
            checkboxes = checkboxes if checkboxes is not None else {
                side: words[side].checkboxes for side in sides}
            actions = actions if actions is not None else {
                side: words[side].plain_actions for side in sides}
        self._sides = {side: _Side(side, actions.get(side, ()), checkboxes.get(side, ()), self._open,
                                   self.changed.emit, on_one_line=on_one_line)
                       for side in sides}
        self._names = {side: ElidingLabel(SIDE_LABELS[side]) for side in self._sides}
        self._item_types = {side: ItemType(side) for side in self._sides}
        self._form = form
        form.destroyed.connect(self.deleteLater)
        for side, shown in self._sides.items():
            name = self._names[side]
            form.addRow(name if on_one_line else LabelCell(WarningMark(), name, form.label_column),
                        shown)
            form.setRowVisible(shown, False)

    def keep_names_whole(self) -> None:
        for name in self._names.values():
            name.keep_whole()

    def show_row(self, row: dict, start_image: dict | None = None) -> None:
        if media_type_of_row(row) != MediaType.VIDEO or started_from_no_image(row):
            self.show_folder([row])
            return
        holder = image_actions_row(row, start_image)
        inherited = inherits_image_actions(row, start_image)
        self._show_image_actions({holder["prompt_id"]: actions_of(holder, MediaType.IMAGE)},
                                 SIDE_LABELS[MediaType.IMAGE], editable=not inherited)
        self._show_video_actions([row])

    def show_folder(self, rows: list[dict]) -> None:
        kind = media_type_of_row(rows[0]) if rows else None
        if kind == MediaType.IMAGE:
            self._show_image_actions({row["prompt_id"]: actions_of(row, MediaType.IMAGE) for row in rows},
                                     ACTIONS_LABEL, editable=True)
            self._form.setRowVisible(self._sides[MediaType.VIDEO], False)
        elif kind == MediaType.VIDEO:
            self._form.setRowVisible(self._sides[MediaType.IMAGE], False)
            self._show_video_actions(rows)
        else:
            self.clear()

    def _show_image_actions(self, held: dict, name: str, *, editable: bool) -> None:
        image = self._sides[MediaType.IMAGE]
        self._names[MediaType.IMAGE].setText(name)
        image.show_actions(held, editable=editable)
        image.setEnabled(editable)
        self._form.setRowVisible(image, True)

    def _show_video_actions(self, rows: list[dict]) -> None:
        video = self._sides[MediaType.VIDEO]
        item_type = self._item_types[MediaType.VIDEO] = item_type_of(rows[0])
        self._names[MediaType.VIDEO].setText(actions_label(item_type))
        video.is_for(item_type)
        video.show_actions({row["prompt_id"]: actions_of(row, MediaType.VIDEO) for row in rows})
        self._form.setRowVisible(video, True)

    def form(self) -> LabelForm:
        return self._form

    def clear(self) -> None:
        for side in self._sides.values():
            self._form.setRowVisible(side, False)

    def set_setter_host(self, host) -> None:
        self._setter_host = host

    def heard(self, prompt_id: str, side: str, item_actions: ItemActions | None) -> None:
        self.hear(side, {prompt_id: item_actions})
        self.told.emit(side, {prompt_id: item_actions})

    def hear(self, side: str, actions_by_id: dict[str, ItemActions | None]) -> None:
        self._sides[side].hear(actions_by_id)

    def _open(self, side: str, prompt_id: str) -> None:
        item_type = self._item_types[side]
        open_now = self._windows.get(item_type)
        if still_open(open_now):
            open_now.raise_()
            open_now.activateWindow()
            return
        if item_type in self._reading:
            return
        self._reading.add(item_type)
        Errand(lambda: self._open_setter.read(item_type, prompt_id),
               lambda read: self._show_setter(item_type, read)).send(owner=self, run=run_off_thread)

    def _show_setter(self, item_type: str, read: Errand) -> None:
        self._reading.discard(item_type)
        if read.error is not None:
            raise read.error
        built = self._open_setter.window(read.value, heard=self.heard, host=self._setter_host)
        if not show_or_say("Action setter tool", built):
            self._windows[item_type] = built
