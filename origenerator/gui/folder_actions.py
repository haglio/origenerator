from __future__ import annotations

from PySide6.QtCore import QSize, Signal
from PySide6.QtWidgets import QWidget

from origenerator import gallery
from origenerator.action_setter_tool import THE_SETTER_TOOL
from origenerator.gui.action_row import ActionRow
from origenerator.gui.label_cells import LabelForm
from origenerator.gui.widget_size import size_on_fewest_rows
from origenerator.published_actions import set_many_actions


class FolderActions(QWidget):
    saved = Signal(str, object)

    def __init__(self, db, *, checkboxes=None, actions=None, open_setter=THE_SETTER_TOOL,
                 parent=None):
        super().__init__(parent)
        self._db = db
        form = LabelForm(self)
        form.setContentsMargins(0, 0, 0, 0)
        self._row = ActionRow(form, checkboxes=checkboxes, actions=actions, open_setter=open_setter,
                              on_one_line=True)
        self._row.keep_names_whole()
        self._row.changed.connect(self._save)
        self._row.told.connect(self.saved)
        self.hide()

    def sizeHint(self) -> QSize:
        return size_on_fewest_rows(self)

    def show_folder(self, group) -> None:
        rows = self._finished_items_of(group)
        if not rows:
            self.hide()
            return
        self._row.show_folder(rows)
        self.show()

    def _finished_items_of(self, group) -> list[dict]:
        if not isinstance(group, gallery.SettingsGroup):
            return []
        fresh = self._db.get_generations(listed["prompt_id"] for listed in group.rows)
        return [row for listed in group.rows
                if (row := fresh.get(listed["prompt_id"])) is not None
                and gallery.produced_output(row)]

    def hear(self, side: str, actions_by_id: dict) -> None:
        self._row.hear(side, actions_by_id)

    def set_setter_host(self, host) -> None:
        self._row.set_setter_host(host)

    def _save(self, side: str, actions_by_id: dict) -> None:
        self.saved.emit(side, set_many_actions(self._db, side, actions_by_id).after)
