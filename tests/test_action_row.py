from __future__ import annotations

import json

import pytest
import shiboken6
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QLabel,
    QPushButton,
    QToolButton,
    QWidget,
)
from shared_ui.colors import TEXT_SECONDARY
from shared_ui.tick_control import TickControl

from origenerator.action_setter_tool import SetterTool
from origenerator.generation_state import GenerationSource
from origenerator.gui import action_row, square_buttons
from origenerator.gui.action_row import (
    ADD,
    EDIT,
    ActionRow,
    action_checkbox,
    action_pills,
    adding_button,
    setter_button,
)
from origenerator.gui.label_cells import LabelForm
from origenerator.gui.pills import Pill, pill_look
from origenerator.gui.stylesheet import build_stylesheet
from origenerator.item_actions import ItemActions, stored
from origenerator.media import ItemType, MediaType
from origenerator.workflows.non_ai import non_ai_workflow
from tests.alert_windows import messages
from tests.laid_out import with_every_layout_applied

_BOXES = {MediaType.IMAGE: ("first box", "second box"), MediaType.VIDEO: ("third box",)}
_ACTIONS = {MediaType.IMAGE: ("alpha", "beta", "gamma"), MediaType.VIDEO: ("alpha", "delta")}


def _row(prompt_id="img", *, filename="scene_00001_.png", image=None, video=None,
         source=GenerationSource.GENERATED):
    image_actions, image_checked = stored(image) if image is not None else (None, None)
    video_actions, video_checked = stored(video) if video is not None else (None, None)
    return {"prompt_id": prompt_id, "workflow_name": "sdxl_t2i", "source": source,
            "output_files": json.dumps([{"filename": filename}]),
            "image_actions": image_actions, "image_checked": image_checked,
            "video_actions": video_actions, "video_checked": video_checked}


def _video(prompt_id="vid", **kwargs):
    return _row(prompt_id, filename="scene_00001_.mp4", **kwargs)


@pytest.fixture
def opened():
    return []


@pytest.fixture
def action(qtbot, opened):
    parent = QWidget()
    qtbot.addWidget(parent)

    def window(_read, heard=None, host=None):
        made = QWidget()
        qtbot.addWidget(made)
        made.heard = heard
        made.host = host
        return made

    return ActionRow(LabelForm(parent), checkboxes=_BOXES, actions=_ACTIONS,
                     open_setter=SetterTool(lambda side, opened_on="": opened.append((side, opened_on)),
                                            window))


@pytest.fixture
def held(monkeypatch):
    waiting = []
    monkeypatch.setattr(action_row, "run_off_thread",
                        lambda work, done, *, owner: waiting.append((work, done)))
    return waiting


def _rows(action):
    return action.form().parentWidget()


def _pill_row(action, side) -> QWidget:
    return _rows(action).findChild(QWidget, action_pills(side))


def _pills(action, side) -> list[Pill]:
    return _pill_row(action, side).findChildren(Pill, options=Qt.FindChildOption.FindDirectChildrenOnly)


def _listed(action, side) -> tuple[str, ...]:
    return tuple(pill.text() for pill in _pills(action, side))


def _partial(pill: Pill) -> bool:
    return pill.text() in pill.parentWidget().partial()


def _has_an_x(pill: Pill) -> bool:
    return pill.findChild(QToolButton) is not None


def _adder(action, side) -> QAbstractButton:
    return _rows(action).findChild(QAbstractButton, adding_button(side))


def _setter(action, side) -> QPushButton:
    return _rows(action).findChild(QPushButton, setter_button(side))


def _box(action, side, name) -> TickControl:
    return _rows(action).findChild(TickControl, action_checkbox(side, name))


def _named(action, side) -> str:
    part = _setter(action, side).parentWidget()
    cell = action.form().labelForField(part)
    return next(label.text() for label in cell.findChildren(QLabel) if label.text())


def test_an_image_lists_the_actions_it_was_set_with_and_no_dropdown(action):
    action.show_row(_row(image=ItemActions(("alpha", "beta"))))

    assert (_listed(action, MediaType.IMAGE), action.findChildren(QComboBox)) == (("alpha", "beta"), [])



def test_an_items_pills_show_in_alphabetical_order_whatever_order_they_were_added_in(action, qtbot):
    action.show_row(_row(image=ItemActions(("gamma", "Beta", "alpha"))))
    _rows(action).show()
    shown_on_coming_back = _listed(action, MediaType.IMAGE)
    action.show_row(_row(image=ItemActions(("gamma",))))
    _adder(action, MediaType.IMAGE).click()
    qtbot.mouseClick(next(pill for pill in _offered(action, MediaType.IMAGE) if pill.text() == "alpha"),
                     Qt.MouseButton.LeftButton)

    assert (shown_on_coming_back, _listed(action, MediaType.IMAGE)) == (
        ("alpha", "Beta", "gamma"), ("gamma", "alpha"))

def test_an_image_with_no_actions_shows_no_pills_and_offers_to_add_them(action):
    action.show_row(_row())

    assert (_listed(action, MediaType.IMAGE), _setter(action, MediaType.IMAGE).text()) == ((), ADD)
    assert ADD == "Add with setter tool…"


def test_an_image_with_actions_offers_to_edit_them(action):
    action.show_row(_row(image=ItemActions(("alpha",))))

    assert _setter(action, MediaType.IMAGE).text() == EDIT == "Edit with setter tool…"


def test_in_fun_time_neither_side_offers_the_setter_tool(action):
    square_buttons.draw_in_fun_time(True)

    action.show_row(_video(image=ItemActions(("alpha",)), video=ItemActions(("delta",))))

    assert [_setter(action, side).isHidden() for side in (MediaType.IMAGE, MediaType.VIDEO)] == [
        True, True], "the action setter tool is Standalone's alone"


def test_a_window_handed_back_from_fun_time_offers_the_setter_tool_again(action):
    square_buttons.draw_in_fun_time(True)
    action.show_row(_row())

    square_buttons.draw_in_fun_time(False)
    for side in action_row.sides_under(_rows(action)):
        side.draw_at_the_huds_scale_again()

    assert not _setter(action, MediaType.IMAGE).isHidden()


def test_a_window_fun_time_takes_hides_the_setter_tool_it_offered(action):
    action.show_row(_row())

    square_buttons.draw_in_fun_time(True)
    for side in action_row.sides_under(_rows(action)):
        side.draw_at_the_huds_scale_again()

    assert _setter(action, MediaType.IMAGE).isHidden()


def _top_left(widget: QWidget, within: QWidget) -> QPoint:
    return widget.mapTo(within, QPoint())


def test_an_image_shows_its_checkboxes_as_it_saved_them_before_its_pills_on_one_line(action, qtbot):
    action.show_row(_row(image=ItemActions(("alpha",), ("second box",))))
    host = _rows(action)
    host.resize(900, 200)
    with qtbot.waitExposed(host):
        host.show()
    pills = _pill_row(action, MediaType.IMAGE)
    boxes = [_box(action, MediaType.IMAGE, name) for name in _BOXES[MediaType.IMAGE]]

    assert [box.isChecked() for box in boxes] == [False, True]
    assert all(_top_left(box, host).x() + box.width() <= _top_left(pills, host).x()
               and _top_left(box, host).y() < _top_left(pills, host).y() + pills.height()
               for box in boxes)


def test_a_videos_checkbox_stands_before_its_pills_too(action, qtbot):
    action.show_row(_video("vid", video=ItemActions(("delta",), ("third box",))))
    host = _rows(action)
    host.resize(900, 300)
    with qtbot.waitExposed(host):
        host.show()
    box = _box(action, MediaType.VIDEO, "third box")
    pills = _pill_row(action, MediaType.VIDEO)

    assert box.isChecked()
    assert _top_left(box, host).x() + box.width() <= _top_left(pills, host).x()


def test_on_a_generate_tab_the_setter_button_stays_under_the_checkboxes_however_wide(
        action, qtbot):
    action.show_row(_row(image=ItemActions(("alpha",))))
    host = _rows(action)
    host.resize(3000, 200)
    with_every_layout_applied(host)
    box = _box(action, MediaType.IMAGE, _BOXES[MediaType.IMAGE][0])
    setter = _setter(action, MediaType.IMAGE)

    assert _top_left(setter, host).y() >= _top_left(box, host).y() + box.height()


def test_clicking_a_checkbox_saves_it_with_the_actions_the_item_already_has(action, qtbot):
    action.show_row(_row(image=ItemActions(("alpha",))))

    with qtbot.waitSignal(action.changed) as caught:
        _box(action, MediaType.IMAGE, "first box").click()

    assert caught.args == [MediaType.IMAGE, {"img": ItemActions(("alpha",), ("first box",))}]


def test_an_image_shows_no_video_part(action):
    action.show_row(_row())

    assert _setter(action, MediaType.VIDEO).parentWidget().isHidden()


def test_a_non_ai_video_shows_no_image_part_since_it_started_from_no_image(action):
    action.show_row(dict(_video(), workflow_name=non_ai_workflow("sample full"),
                         source=GenerationSource.NON_AI))

    assert (_setter(action, MediaType.IMAGE).parentWidget().isHidden(),
            _setter(action, MediaType.VIDEO).parentWidget().isHidden()) == (True, False)


def test_the_button_opens_the_setter_tool_on_the_item_on_the_tab(action, opened):
    action.show_row(_row("img-seven"))

    _setter(action, MediaType.IMAGE).click()

    assert opened == [(MediaType.IMAGE, "img-seven")], (
        "the user asked for the setter tool to start with the item on display")


def test_the_setter_tool_opened_is_given_the_trash_and_the_ears_the_app_handed_the_row(action):
    host = object()
    action.set_setter_host(host)
    action.show_row(_row("img-seven"))

    _setter(action, MediaType.IMAGE).click()

    assert action._windows[MediaType.IMAGE].host is host


def test_pressing_it_again_brings_the_window_it_opened_back_rather_than_a_second(action, opened):
    action.show_row(_row("img-seven"))

    _setter(action, MediaType.IMAGE).click()
    action._windows[MediaType.IMAGE].show()
    _setter(action, MediaType.IMAGE).click()

    assert len(opened) == 1


def test_what_waits_for_the_setter_tool_is_read_off_the_windows_thread(action, opened, held):
    action.show_row(_row("img-seven"))

    _setter(action, MediaType.IMAGE).click()
    read_as_it_was_pressed = list(opened)
    [(work, done)] = held
    work()
    done(None)

    assert (read_as_it_was_pressed, opened, MediaType.IMAGE in action._windows) == (
        [], [(MediaType.IMAGE, "img-seven")], True)


def test_pressing_it_again_while_it_reads_what_waits_starts_no_second_reading(action, held):
    action.show_row(_row("img-seven"))

    _setter(action, MediaType.IMAGE).click()
    _setter(action, MediaType.IMAGE).click()

    assert len(held) == 1


def test_a_reading_that_fails_fails_where_it_is_seen_and_the_button_can_try_again(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    tries = []

    def read(side, opened_on=""):
        tries.append(side)
        raise OSError("the library could not be read")

    action = ActionRow(LabelForm(parent), checkboxes=_BOXES,
                       open_setter=SetterTool(read, lambda _read, heard=None, host=None: QWidget()))
    action.show_row(_row())

    with qtbot.captureExceptions() as failed:
        _setter(action, MediaType.IMAGE).click()
        _setter(action, MediaType.IMAGE).click()

    assert ([kind for kind, _error, _trace in failed], tries) == (
        [OSError, OSError], [MediaType.IMAGE, MediaType.IMAGE])


def test_a_setter_tool_with_nothing_to_set_says_so(qtbot, alerts):
    host = QWidget()
    qtbot.addWidget(host)
    action = ActionRow(LabelForm(host), checkboxes=_BOXES,
                       open_setter=SetterTool(lambda side, opened_on="": None,
                                              lambda _read, heard=None, host=None: "nothing waiting"))
    action.show_row(_row())

    _setter(action, MediaType.IMAGE).click()

    assert messages(alerts) == ["nothing waiting"]


def test_an_answer_the_setter_tool_gives_for_the_item_on_the_tab_shows_at_once(action):
    action.show_row(_row("img-seven"))
    _setter(action, MediaType.IMAGE).click()
    heard = action._windows[MediaType.IMAGE].heard

    heard("img-seven", MediaType.IMAGE, ItemActions(("gamma",), ("first box",)))
    heard("another image", MediaType.IMAGE, ItemActions(("alpha",)))

    assert (_listed(action, MediaType.IMAGE), _setter(action, MediaType.IMAGE).text(),
            _box(action, MediaType.IMAGE, "first box").isChecked()) == (("gamma",), EDIT, True)


def test_an_answer_taken_back_in_the_setter_tool_shows_the_item_without_actions_again(action):
    action.show_row(_row("img-seven", image=ItemActions(("alpha",))))
    _setter(action, MediaType.IMAGE).click()

    action._windows[MediaType.IMAGE].heard("img-seven", MediaType.IMAGE, None)

    assert (_listed(action, MediaType.IMAGE), _setter(action, MediaType.IMAGE).text()) == ((), ADD)


def test_a_video_made_from_an_image_shows_that_images_part_grayed_beside_its_own(action):
    image = _row("img", image=ItemActions(("alpha",), ("first box",)))

    action.show_row(_video(video=ItemActions(("delta",), ("third box",))), image)

    image_part = _setter(action, MediaType.IMAGE).parentWidget()
    assert (_listed(action, MediaType.IMAGE), image_part.isEnabled(),
            _box(action, MediaType.IMAGE, "first box").isChecked()) == (("alpha",), False, True)
    assert (_listed(action, MediaType.VIDEO), _setter(action, MediaType.VIDEO).isHidden(),
            _box(action, MediaType.VIDEO, "third box").isChecked()) == (("delta",), False, True)


def test_a_video_made_from_an_image_offers_no_setter_tool_for_that_images_actions(action):
    action.show_row(_video(), _row("img", image=ItemActions(("alpha",))))

    assert _setter(action, MediaType.IMAGE).isHidden()


def test_a_video_made_from_an_image_shows_its_pills_grayed_with_nothing_to_remove_or_add(action):
    action.show_row(_video(), _row("img", image=ItemActions(("alpha",))))

    pills = _pills(action, MediaType.IMAGE)
    assert ([pill.isEnabled() for pill in pills], [_has_an_x(pill) for pill in pills],
            _adder(action, MediaType.IMAGE).isHidden()) == ([False], [False], True)


def test_the_next_image_after_a_video_made_from_one_offers_its_setter_tool_and_pills_again(action):
    action.show_row(_video(), _row("img", image=ItemActions(("alpha",))))
    action.show_row(_row("other", image=ItemActions(("alpha",))))

    assert (_setter(action, MediaType.IMAGE).isHidden(),
            [_has_an_x(pill) for pill in _pills(action, MediaType.IMAGE)],
            _adder(action, MediaType.IMAGE).isHidden()) == (False, [True], False)


def test_a_video_made_from_no_image_shows_its_own_image_part_live(action):
    action.show_row(_video(image=ItemActions(("alpha",))))

    image_part = _setter(action, MediaType.IMAGE).parentWidget()
    assert (_listed(action, MediaType.IMAGE), image_part.isEnabled(),
            _setter(action, MediaType.IMAGE).isHidden()) == (("alpha",), True, False)


def test_its_image_button_opens_the_setter_tool_for_images_on_the_video(action, opened):
    action.show_row(_video("vid-seven"))

    _setter(action, MediaType.IMAGE).click()

    assert opened == [(MediaType.IMAGE, "vid-seven")]


def test_a_video_brought_in_shows_the_image_part_of_the_frame_taken_from_it(action, opened):
    frame = _row("frame", source=GenerationSource.STARTING_FRAME, image=ItemActions(("beta",)))

    action.show_row(_video("theirs", source=GenerationSource.OUTSIDE), frame)
    _setter(action, MediaType.IMAGE).click()

    assert (_listed(action, MediaType.IMAGE), opened) == (("beta",), [(MediaType.IMAGE, "frame")])


def test_a_videos_button_opens_the_setter_tool_for_videos(action, opened):
    action.show_row(_video("vid-seven"))

    _setter(action, MediaType.VIDEO).click()

    assert opened == [(MediaType.VIDEO, "vid-seven")]


def test_a_tab_showing_nothing_shows_no_row(action):
    action.show_row(_video())
    action.clear()

    assert all(_setter(action, side).parentWidget().isHidden()
               for side in (MediaType.IMAGE, MediaType.VIDEO))


def test_an_images_row_is_actions_and_a_videos_rows_are_image_actions_and_video_actions(action):
    action.show_row(_row())
    on_an_image = _named(action, MediaType.IMAGE)
    action.show_row(_video())

    assert (on_an_image, _named(action, MediaType.IMAGE), _named(action, MediaType.VIDEO)) == (
        "Actions", "Image actions", "Video actions")


def test_the_pills_wrap_onto_more_lines_rather_than_being_cut_short(action, qtbot):
    many = tuple(f"made up action number {n}" for n in range(8))
    action.show_row(_row(image=ItemActions(many)))
    host = _rows(action)
    host.resize(10, 400)
    with qtbot.waitExposed(host):
        host.show()
    host.layout().activate()
    row = _pill_row(action, MediaType.IMAGE)

    tops = [pill.mapTo(row, QPoint()).y() for pill in _pills(action, MediaType.IMAGE)]
    assert tops == sorted(tops)
    assert tops[0] < tops[-1]
    assert all(pill.width() >= pill.sizeHint().width() for pill in _pills(action, MediaType.IMAGE))



def _laid_out(action, qtbot) -> None:
    qtbot.waitUntil(lambda: all(pill.isVisible() for pill in _pills(action, MediaType.IMAGE)))
    row = _pill_row(action, MediaType.IMAGE)
    row.layout().setGeometry(row.rect())


def test_the_plus_stands_left_of_the_pills_and_stays_put_as_one_is_added(action, qtbot):
    action.show_row(_row(image=ItemActions(("beta",))))
    host = _rows(action)
    host.resize(900, 400)
    with qtbot.waitExposed(host):
        host.show()
    _laid_out(action, qtbot)
    plus = _adder(action, MediaType.IMAGE)
    before = plus.pos()
    plus.click()
    qtbot.mouseClick(next(pill for pill in _offered(action, MediaType.IMAGE)
                          if pill.text() == "alpha"), Qt.MouseButton.LeftButton)
    _laid_out(action, qtbot)

    pills = _pills(action, MediaType.IMAGE)
    assert (plus.pos(), [pill.text() for pill in pills],
            all(pill.x() > plus.x() and pill.geometry().center().y() == plus.geometry().center().y()
                for pill in pills)) == (
        before, ["beta", "alpha"], True)


def test_the_button_sits_on_a_line_of_its_own_under_the_checkboxes_and_the_actions(action):
    action.show_row(_row(image=ItemActions(("alpha",))))
    _rows(action).resize(600, 300)
    _rows(action).show()
    listed = _pill_row(action, MediaType.IMAGE)
    setter = _setter(action, MediaType.IMAGE)
    part = setter.parentWidget()
    part.layout().activate()
    above = [listed, *(_box(action, MediaType.IMAGE, name) for name in _BOXES[MediaType.IMAGE])]

    assert all(_top_left(setter, part).y() >= _top_left(each, part).y() + each.height()
               for each in above)


def test_each_action_is_a_pill_with_an_x_that_removes_it_and_saves_at_once(action, qtbot):
    action.show_row(_row(image=ItemActions(("alpha", "beta"), ("first box",))))
    alpha = _pills(action, MediaType.IMAGE)[0]

    with qtbot.waitSignal(action.changed) as caught:
        alpha.findChild(QToolButton).click()

    assert caught.args == [MediaType.IMAGE, {"img": ItemActions(("beta",), ("first box",))}]
    assert _listed(action, MediaType.IMAGE) == ("beta",)


def _inked(drawn) -> int:
    shot = drawn.toImage()
    return sum(shot.pixelColor(x, y).lightness() >= TEXT_SECONDARY.lightness() - 40
               and shot.pixelColor(x, y).alpha() > 128
               for x in range(shot.width()) for y in range(shot.height()))


def _drawn_whole(button: QAbstractButton) -> bool:
    icon = button.icon().pixmap(button.iconSize())
    return _inked(button.grab()) >= _inked(icon) * 3 // 4


@pytest.mark.parametrize("in_fun_time", [False, True])
def test_the_plus_sits_on_the_line_of_the_checkboxes_and_the_actions_beside_it(
        qtbot, in_fun_time):
    square_buttons.draw_in_fun_time(in_fun_time)
    form_host = QWidget()
    qtbot.addWidget(form_host)
    action = ActionRow(LabelForm(form_host), checkboxes=_BOXES, actions=_ACTIONS,
                       open_setter=lambda *_a, **_k: None)
    action.show_row(_row(image=ItemActions(("beta",))))
    host = _rows(action)
    host.resize(900, 400)
    host.show()
    _laid_out(action, qtbot)
    plus = _adder(action, MediaType.IMAGE)
    (pill,) = _pills(action, MediaType.IMAGE)
    box = _box(action, MediaType.IMAGE, _BOXES[MediaType.IMAGE][0])

    def middle(widget) -> int:
        return widget.mapTo(host, widget.rect().center()).y()

    assert (middle(plus), middle(box)) == (middle(pill), middle(pill))


def test_each_pills_x_and_the_plus_are_drawn_whole_under_the_apps_own_look(action, qtbot):
    _rows(action).setStyleSheet(build_stylesheet())
    action.show_row(_row(image=ItemActions(("alpha",))))
    with qtbot.waitExposed(_rows(action)):
        _rows(action).show()

    x = _pills(action, MediaType.IMAGE)[0].findChild(QToolButton)

    assert (_drawn_whole(x), _drawn_whole(_adder(action, MediaType.IMAGE))) == (True, True)


def test_removing_the_last_pill_turns_the_button_back_to_add(action):
    action.show_row(_row(image=ItemActions(("alpha",))))

    _pills(action, MediaType.IMAGE)[0].findChild(QToolButton).click()

    assert (_listed(action, MediaType.IMAGE), _setter(action, MediaType.IMAGE).text()) == ((), ADD)


def _offered(action, side) -> list[Pill]:
    return [pill for pill in _rows(action).findChildren(Pill) if pill.isVisible()
            and pill.parentWidget() is not _pill_row(action, side)]


def test_the_plus_offers_the_sides_other_plain_actions_as_pills(action, qtbot):
    action.show_row(_row(image=ItemActions(("beta",))))
    _rows(action).show()

    _adder(action, MediaType.IMAGE).click()

    offered = _offered(action, MediaType.IMAGE)
    assert ([pill.text() for pill in offered], [_has_an_x(pill) for pill in offered]) == (
        ["alpha", "gamma"], [False, False])


def test_picking_an_offered_pill_adds_it_and_saves_at_once(action, qtbot):
    action.show_row(_row(image=ItemActions(("beta",), ("second box",))))
    _rows(action).show()
    _adder(action, MediaType.IMAGE).click()
    gamma = next(pill for pill in _offered(action, MediaType.IMAGE) if pill.text() == "gamma")

    with qtbot.waitSignal(action.changed) as caught:
        qtbot.mouseClick(gamma, Qt.MouseButton.LeftButton)

    assert caught.args == [MediaType.IMAGE, {"img": ItemActions(("beta", "gamma"), ("second box",))}]
    assert (_listed(action, MediaType.IMAGE), _offered(action, MediaType.IMAGE)) == (
        ("beta", "gamma"), [])


def test_the_first_action_picked_turns_the_button_to_edit(action, qtbot):
    action.show_row(_video("vid"))
    _rows(action).show()
    _adder(action, MediaType.VIDEO).click()
    delta = next(pill for pill in _offered(action, MediaType.VIDEO) if pill.text() == "delta")

    qtbot.mouseClick(delta, Qt.MouseButton.LeftButton)

    assert (_listed(action, MediaType.VIDEO), _setter(action, MediaType.VIDEO).text()) == (
        ("delta",), EDIT)


def test_the_plus_is_gone_once_every_action_is_set(action):
    action.show_row(_row(image=ItemActions(("gamma", "alpha", "beta"))))

    assert _adder(action, MediaType.IMAGE).isHidden()


def test_the_row_goes_with_the_form_it_fills(qtbot):
    host = QWidget()
    row = ActionRow(LabelForm(host), checkboxes=_BOXES, actions=_ACTIONS)

    shiboken6.delete(host)

    qtbot.waitUntil(lambda: not shiboken6.isValid(row))


def _a_folder_of_images():
    return [_row("one", image=ItemActions(("alpha", "beta"), ("first box",))),
            _row("two", image=ItemActions(("alpha",), ("first box", "second box")))]


def test_a_folder_shows_every_action_its_items_have_and_draws_those_only_some_have_partial(action):
    action.show_folder(_a_folder_of_images())

    assert ([(pill.text(), _partial(pill)) for pill in _pills(action, MediaType.IMAGE)],
            _named(action, MediaType.IMAGE)) == ([("alpha", False), ("beta", True)], "Actions")


def test_a_folders_checkbox_only_some_of_its_items_have_ticked_is_half_ticked(action):
    action.show_folder(_a_folder_of_images())

    assert [_box(action, MediaType.IMAGE, name).checkState() for name in _BOXES[MediaType.IMAGE]] == [
        Qt.CheckState.Checked, Qt.CheckState.PartiallyChecked]


def test_removing_an_action_in_a_folder_saves_every_item_as_the_folder_shows(action, qtbot):
    action.show_folder(_a_folder_of_images())
    alpha = _pills(action, MediaType.IMAGE)[0]

    with qtbot.waitSignal(action.changed) as caught:
        alpha.findChild(QToolButton).click()

    assert caught.args == [MediaType.IMAGE, {
        "one": ItemActions(("beta",), ("first box",)),
        "two": ItemActions((), ("first box", "second box"))}]


def test_a_half_ticked_box_clicked_in_a_folder_ticks_it_on_every_item(action, qtbot):
    action.show_folder(_a_folder_of_images())

    with qtbot.waitSignal(action.changed) as caught:
        _box(action, MediaType.IMAGE, "second box").click()

    assert caught.args[1] == {"one": ItemActions(("alpha", "beta"), ("first box", "second box")),
                              "two": ItemActions(("alpha",), ("first box", "second box"))}


def test_picking_a_partial_action_from_the_plus_gives_it_to_every_item(action, qtbot):
    action.show_folder(_a_folder_of_images())
    _rows(action).show()
    _adder(action, MediaType.IMAGE).click()
    beta = next(pill for pill in _offered(action, MediaType.IMAGE) if pill.text() == "beta")

    with qtbot.waitSignal(action.changed) as caught:
        qtbot.mouseClick(beta, Qt.MouseButton.LeftButton)

    assert [items.actions for items in caught.args[1].values()] == [("alpha", "beta")] * 2
    assert [_partial(pill) for pill in _pills(action, MediaType.IMAGE)] == [False, False]


def test_clicking_a_partial_pill_gives_its_action_to_every_item(action, qtbot):
    action.show_folder(_a_folder_of_images())
    beta = _pills(action, MediaType.IMAGE)[1]

    with qtbot.waitSignal(action.changed) as caught:
        qtbot.mouseClick(beta, Qt.MouseButton.LeftButton)

    assert [items.actions for items in caught.args[1].values()] == [("alpha", "beta")] * 2
    assert [_partial(pill) for pill in _pills(action, MediaType.IMAGE)] == [False, False]


def test_clicking_a_whole_pill_changes_nothing(action, qtbot):
    action.show_folder(_a_folder_of_images())
    alpha = _pills(action, MediaType.IMAGE)[0]

    with qtbot.assertNotEmitted(action.changed):
        qtbot.mouseClick(alpha, Qt.MouseButton.LeftButton)


def test_a_folders_setter_button_opens_the_setter_tool_on_its_folder(action, opened):
    action.show_folder(_a_folder_of_images())

    _setter(action, MediaType.IMAGE).click()

    assert opened == [(MediaType.IMAGE, "one")]


def test_a_folder_of_videos_shows_only_its_video_actions(action):
    videos = [_video("one", video=ItemActions(("delta",))), _video("two")]

    action.show_folder(videos)

    assert (_setter(action, MediaType.IMAGE).parentWidget().isHidden(),
            _setter(action, MediaType.VIDEO).parentWidget().isHidden(),
            [(pill.text(), _partial(pill)) for pill in _pills(action, MediaType.VIDEO)]) == (
        True, False, [("delta", True)])


def test_an_answer_the_setter_tool_gives_for_an_item_in_the_folder_shows_at_once(action):
    action.show_folder(_a_folder_of_images())

    action.heard("two", MediaType.IMAGE, ItemActions(("alpha", "beta"), ("first box",)))

    assert ([_partial(pill) for pill in _pills(action, MediaType.IMAGE)],
            _box(action, MediaType.IMAGE, "second box").checkState()) == (
        [False, False], Qt.CheckState.Unchecked)


def test_an_answer_the_setter_tool_gives_is_told_on_to_whoever_shows_the_same_item(action, qtbot):
    action.show_row(_row("img-seven"))

    with qtbot.waitSignal(action.told) as caught:
        action.heard("img-seven", MediaType.IMAGE, ItemActions(("gamma",)))

    assert caught.args == [MediaType.IMAGE, {"img-seven": ItemActions(("gamma",))}]


def test_actions_saved_somewhere_else_show_on_every_item_of_the_folder_they_reach(action):
    action.show_folder(_a_folder_of_images())

    action.hear(MediaType.IMAGE, {"one": ItemActions(("alpha",), ("first box",)),
                                  "elsewhere": ItemActions(("gamma",))})

    assert (_listed(action, MediaType.IMAGE),
            [_partial(pill) for pill in _pills(action, MediaType.IMAGE)]) == (("alpha",), [False])


def test_a_partial_pill_is_drawn_faded_with_gray_text_inside_a_dashed_edge():
    whole, partial = (pill_look(enabled=True, partial=partial) for partial in (False, True))

    assert (partial.ground.alpha() == whole.ground.alpha() // 2, partial.ink == TEXT_SECONDARY,
            partial.edge.style(), whole.edge.style()) == (
        True, True, Qt.PenStyle.CustomDashLine, Qt.PenStyle.SolidLine)


def test_a_flick_s_actions_are_named_a_flick_s_and_a_video_s_a_video_s(action):
    shown = []
    for workflow in ("wan22_flf2v_loop", "wan22_i2v"):
        action.show_folder([dict(_video(), workflow_name=workflow)])
        shown.append(action._names[MediaType.VIDEO].text())

    assert shown == ["Flick actions", "Video actions"]


def test_a_flick_s_setter_button_opens_the_tool_for_flicks_and_a_video_s_the_one_for_videos(
        action, opened):
    tips = []
    for workflow in ("wan22_flf2v_loop", "wan22_i2v"):
        action.show_folder([dict(_video(), workflow_name=workflow)])
        tips.append(_setter(action, MediaType.VIDEO).toolTip())
        _setter(action, MediaType.VIDEO).click()

    assert (opened, tips) == (
        [(ItemType.FLICK, "vid"), (ItemType.VIDEO, "vid")],
        ["Set this flick's actions, then every flick that has none, one press apiece",
         "Set this video's actions, then every video that has none, one press apiece"])


def test_a_flick_offers_no_finale_checkbox_and_a_video_does(action):
    hidden = []
    for workflow in ("wan22_flf2v_loop", "wan22_i2v"):
        action.show_folder([dict(_video(), workflow_name=workflow)])
        hidden.append(_box(action, MediaType.VIDEO, "third box").isHidden())

    assert hidden == [True, False]
