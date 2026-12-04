from __future__ import annotations

import json

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QAbstractButton, QPushButton, QToolButton, QWidget

from origenerator import gallery
from origenerator.action_setter_tool import SetterTool
from origenerator.db import Database, NewGeneration
from origenerator.gui.action_row import (
    ACTIONS_LABEL,
    action_checkbox,
    action_pills,
    adding_button,
    setter_button,
)
from origenerator.gui.eliding import ElidingLabel
from origenerator.gui.folder_actions import FolderActions
from origenerator.gui.pills import Pill
from origenerator.item_actions import ItemActions, actions_of
from origenerator.media import MediaType
from tests.laid_out import at_width

_BOXES = {MediaType.IMAGE: ("first box",), MediaType.VIDEO: ("third box",)}
_ACTIONS = {MediaType.IMAGE: ("alpha", "beta"), MediaType.VIDEO: ("delta",)}


def _image(db, prompt_id: str, seed: int, actions: ItemActions | None = None) -> dict:
    db.insert_generation(NewGeneration(prompt_id=prompt_id, workflow_name="sdxl_t2i",
                                       workflow_version="v1", seed=seed, workflow_json="{}",
                                       params_json=json.dumps({"positive_prompt": "a red kite",
                                                               "seed": seed})))
    db.update_generation(prompt_id, status="completed",
                         output_files=json.dumps([{"filename": f"{prompt_id}.png", "subfolder": ""}]))
    if actions is not None:
        db.set_actions(prompt_id, MediaType.IMAGE, actions)
    return db.get_generation(prompt_id)


@pytest.fixture
def library(tmp_path):
    return Database(tmp_path / "gallery.db")


@pytest.fixture
def folder_actions(qtbot, library):
    made = FolderActions(library, checkboxes=_BOXES, actions=_ACTIONS,
                         open_setter=SetterTool(lambda *_args: None, lambda *_args, **_kwargs: QWidget()))
    qtbot.addWidget(made)
    return made


def _pills(made) -> list[Pill]:
    return made.findChild(QWidget, action_pills(MediaType.IMAGE)).findChildren(Pill)


def _partial(pill: Pill) -> bool:
    return pill.text() in pill.parentWidget().partial()


def test_a_leaf_folder_shows_the_actions_of_every_item_in_it(folder_actions, library):
    rows = [_image(library, "one", 1, ItemActions(("alpha",))), _image(library, "two", 2)]

    folder_actions.show_folder(gallery.SettingsGroup("k", "S", rows))

    assert (folder_actions.isHidden(),
            [(pill.text(), _partial(pill)) for pill in _pills(folder_actions)]) == (
        False, [("alpha", True)])


def test_a_leaf_folder_reads_its_items_in_one_go(folder_actions, library, monkeypatch):
    rows = [_image(library, f"item{n}", n) for n in range(5)]
    read_alone = []
    monkeypatch.setattr(library, "get_generation", read_alone.append)

    folder_actions.show_folder(gallery.SettingsGroup("k", "S", rows))

    assert (read_alone, folder_actions.isHidden()) == ([], False)


def test_a_folder_that_is_no_leaf_folder_shows_none(folder_actions, library):
    rows = [_image(library, "one", 1)]
    folder_actions.show_folder(gallery.SettingsGroup("k", "S", rows))

    folder_actions.show_folder(None)

    assert folder_actions.isHidden()


def test_actions_set_on_the_folder_are_saved_on_every_item_and_announced(folder_actions, library, qtbot):
    rows = [_image(library, "one", 1, ItemActions(("alpha",))),
            _image(library, "two", 2, ItemActions(("alpha", "beta")))]
    folder_actions.show_folder(gallery.SettingsGroup("k", "S", rows))
    alpha = _pills(folder_actions)[0]

    with qtbot.waitSignal(folder_actions.saved) as caught:
        alpha.findChild(QToolButton).click()

    assert [actions_of(library.get_generation(prompt_id), MediaType.IMAGE).actions
            for prompt_id in ("one", "two")] == [(), ("beta",)]
    assert caught.args[0] == MediaType.IMAGE


def test_squeezing_the_header_never_elides_the_actions_name(folder_actions, library):
    rows = [_image(library, "one", 1)]
    folder_actions.show_folder(gallery.SettingsGroup("k", "S", rows))
    name = next(label for label in folder_actions.findChildren(ElidingLabel)
                if label.text() == ACTIONS_LABEL)

    folder_actions.resize(1, folder_actions.height())
    folder_actions.layout().activate()

    assert name.width() >= name.fontMetrics().horizontalAdvance(ACTIONS_LABEL)


def _on_its_line(made) -> list[QWidget]:
    side = MediaType.IMAGE
    return [made.findChild(QWidget, action_checkbox(side, "first box")),
            made.findChild(QAbstractButton, adding_button(side)), *_pills(made),
            made.findChild(QPushButton, setter_button(side))]


def _left_and_middle(made, widget: QWidget) -> tuple[int, int]:
    at = widget.mapTo(made, QPoint())
    return at.x(), at.y() + widget.height() // 2


def test_at_the_width_it_asks_for_the_checkboxes_actions_and_setter_button_share_one_line(
        folder_actions, library):
    rows = [_image(library, "one", 1, ItemActions(("alpha", "beta")))]
    folder_actions.show_folder(gallery.SettingsGroup("k", "S", rows))

    at_width(folder_actions, folder_actions.sizeHint().width())
    placed = [_left_and_middle(folder_actions, widget) for widget in _on_its_line(folder_actions)]

    assert [left for left, _middle in placed] == sorted(left for left, _middle in placed)
    assert max(middle for _left, middle in placed) - min(middle for _left, middle in placed) <= 1


def test_the_actions_name_starts_at_the_parts_left_edge_with_no_room_kept_before_it(
        folder_actions, library):
    rows = [_image(library, "one", 1)]
    folder_actions.show_folder(gallery.SettingsGroup("k", "S", rows))
    name = next(label for label in folder_actions.findChildren(ElidingLabel)
                if label.text() == ACTIONS_LABEL)

    at_width(folder_actions, folder_actions.sizeHint().width())

    assert name.mapTo(folder_actions, QPoint()).x() == 0
    assert name.width() == name.sizeHint().width()


def test_one_pixel_short_of_that_width_the_setter_button_moves_under_the_checkboxes(
        folder_actions, library):
    rows = [_image(library, "one", 1, ItemActions(("alpha", "beta")))]
    folder_actions.show_folder(gallery.SettingsGroup("k", "S", rows))
    box, *_between, setter = _on_its_line(folder_actions)

    at_width(folder_actions, folder_actions.sizeHint().width() - 1)
    box_at, setter_at = (widget.mapTo(folder_actions, QPoint()) for widget in (box, setter))

    assert setter_at.y() >= box_at.y() + box.height()
    assert setter_at.x() == box_at.x()
