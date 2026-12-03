from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QToolButton
from shared_ui.spacing import BUTTON_GAP, BUTTON_ICON_INSET, BUTTON_ROW_GAP, BUTTON_SIZE_HUD

from origenerator import ui_scale
from origenerator.gui.gallery_pane_buttons import (
    Button,
    ButtonHandlers,
    ButtonStates,
    GalleryPaneButtons,
    populate_elsewhere_tip,
)
from origenerator.gui.stylesheet import build_stylesheet


def _handlers(**overrides) -> ButtonHandlers:
    fields = {name: (lambda *a: None) for name in ButtonHandlers._fields}
    fields.update(overrides)
    return ButtonHandlers(**fields)


def _state(**overrides) -> ButtonStates:
    fields = {name: Button(tip=name) for name in ButtonStates._fields
              if name != "populate_tip"}
    fields["populate_tip"] = ""
    fields.update(overrides)
    return ButtonStates(**fields)


@pytest.fixture
def buttons(qtbot):
    def build(handlers=None, *, hosted=False):
        made = GalleryPaneButtons(handlers or _handlers(), hosted=hosted)
        qtbot.addWidget(made)
        return made
    return build


def test_the_row_holds_no_osr2_switch_at_all(buttons):
    assert not hasattr(buttons(), "drive")


def test_a_bank_taken_into_a_session_stands_as_a_hosted_one_is_built(buttons):
    taken = buttons()
    built_hosted = buttons(hosted=True)

    taken.become_hosted()

    def shown(made):
        return sorted(button.toolTip() for button in made.findChildren(QToolButton)
                      if not button.isHidden())

    assert shown(taken) == shown(built_hosted)


def test_the_bank_opens_with_its_optional_buttons_away(buttons):
    made = buttons()

    assert made.slideshow.isHidden()
    assert made.group.isHidden()
    assert not made.populate.isHidden(), (
        "never hidden: Populate runs until it is stopped, and a switch that went away with its "
        "folder would leave it running with nothing on screen to say so")


def test_one_state_writes_every_button(buttons):
    made = buttons()

    made.apply(_state(
        back=Button(enabled=False, tip="Back"),
        undo=Button(tip="Undo: delete of 2 items"),
        delete=Button(enabled=False, tip="Nothing to delete"),
        slideshow=Button(visible=True, tip="Play Latest as a slideshow"),
    ))

    assert made.back.isEnabled() is False
    assert made.undo.toolTip() == "Undo: delete of 2 items"
    assert made.delete.isEnabled() is False
    assert made.delete.toolTip() == "Nothing to delete"
    assert made.slideshow.toolTip() == "Play Latest as a slideshow"


def test_a_switch_put_where_the_app_already_is_does_not_re_run_the_press(buttons):
    pressed = []
    made = buttons(_handlers(toggle_populate=pressed.append))

    made.apply(_state(populate=Button(checked=True, tip="running here")))

    assert made.populate.isChecked() is True
    assert pressed == []


def test_a_state_that_says_nothing_about_a_switch_leaves_it_as_the_user_set_it(buttons):
    made = buttons()
    made.populate.setChecked(True)

    made.apply(_state())

    assert made.populate.isChecked() is True


def test_populate_running_elsewhere_shows_the_clickable_tip_and_no_tooltip(buttons):
    made = buttons()

    made.apply(_state(populate=Button(tip=""), populate_tip=populate_elsewhere_tip(1)))

    assert made.populate.toolTip() == ""
    assert "Go to Populating" in made.populate_tip._html, (
        "naming the folder is no use when its name is a short code, so the tip offers to go "
        "there instead")


def test_the_tip_s_link_leads_wherever_populate_is_now(buttons):
    followed = []
    made = buttons(_handlers(go_to_populating_folder=followed.append))

    made.populate_tip.link_activated.emit("populate")

    assert followed == ["populate"]


def _laid_out(made: GalleryPaneButtons) -> GalleryPaneButtons:
    made.layout().setGeometry(QRect(0, 0, 2000, 200))
    return made


def test_a_group_with_nothing_showing_wears_no_gap(buttons):
    made = buttons()

    made.apply(_state(group=Button(visible=False)))
    _laid_out(made)

    assert made.favorite.x() - (made.redo.x() + made.redo.width()) == made.layout().group_spacing()


def test_the_first_group_that_shows_is_the_one_left_unindented(buttons):
    made = buttons()

    made.apply(_state(back=Button(visible=False), forward=Button(visible=False)))
    _laid_out(made)

    assert made.undo.x() == 0


def test_the_buttons_stand_in_groups_by_what_they_are_about(buttons):
    made = buttons()

    assert list(made._groups) == [
        (made.back, made.forward),
        (made.undo, made.redo),
        (made.group,),
        (made.favorite, made.enhance, made.delete),
        (made.slideshow, made.populate),
    ], ("an icon-only row reads by its groups, a button's neighbors saying as much about it as "
        "its glyph: where you are, what you did, the picked folders, what is in front, and what "
        "the gallery is doing")


def test_space_alone_sets_the_groups_apart(buttons):
    layout = buttons().layout()

    assert all(isinstance(layout.itemAt(index).widget(), QToolButton)
               for index in range(layout.count())), (
        "space alone sets the groups apart: in a row that wraps, a rule would land at the end "
        "of one row or the start of the next, marking nothing")


def test_wrapped_rows_stand_the_familys_wider_gap_apart(buttons):
    layout = buttons(hosted=True).layout()

    assert (layout.spacing(), layout.row_spacing()) == (BUTTON_GAP, BUTTON_ROW_GAP), (
        "along a row the family's gap, and between wrapped rows its wider one, so a row that "
        "wraps does not have its two rows all but touching")


def test_every_button_presses_its_own_handler(buttons):
    pressed = []
    made = buttons(_handlers(
        go_back=lambda: pressed.append("back"),
        undo=lambda: pressed.append("undo"),
        favorite=lambda: pressed.append("favorite"),
        delete=lambda: pressed.append("delete"),
    ))

    made.back.click()
    made.undo.click()
    made.favorite.click()
    made.delete.click()

    assert pressed == ["back", "undo", "favorite", "delete"], (
        "handlers are handed over by object rather than by attribute name: a renamed handler "
        "spelled as a string breaks a button silently, with no import error, no type error and "
        "no lint warning")


def _every_button_showing_as_the_app_styles_it(buttons) -> GalleryPaneButtons:
    made = buttons()
    made.setStyleSheet(build_stylesheet())
    made.apply(_state())
    made.show()
    made.layout().activate()
    return made


def _where_the_mark_lands(button: QToolButton) -> QRect:
    worn = button.grab().toImage()
    icon = button.icon()
    button.setIcon(QIcon())
    bare = button.grab().toImage()
    button.setIcon(icon)
    inked = [(x, y) for y in range(worn.height()) for x in range(worn.width())
             if worn.pixel(x, y) != bare.pixel(x, y)]
    xs, ys = [x for x, _ in inked], [y for _, y in inked]
    return QRect(QPoint(min(xs), min(ys)), QPoint(max(xs), max(ys)))


def test_every_button_on_a_standalone_row_is_the_huds_square(buttons):
    made = _every_button_showing_as_the_app_styles_it(buttons)

    for button in made.findChildren(QToolButton):
        assert button.size() == QSize(BUTTON_SIZE_HUD, BUTTON_SIZE_HUD), button.toolTip()


def test_a_hosted_banks_buttons_land_on_screen_the_size_a_standalone_rows_do(buttons):
    hosted = buttons(hosted=True)

    for button in hosted.findChildren(QToolButton):
        drawn = QSize(round(button.width() * ui_scale.HOSTED_SCALE),
                      round(button.height() * ui_scale.HOSTED_SCALE))
        assert drawn == QSize(BUTTON_SIZE_HUD, BUTTON_SIZE_HUD), button.toolTip()


def _gaps(made: GalleryPaneButtons) -> tuple[int, int, int]:
    layout = made.layout()
    return layout.spacing(), layout.row_spacing(), layout.group_spacing()


def test_a_standalone_banks_gaps_land_on_screen_the_size_a_hosted_rows_do(buttons):
    standalone, hosted = buttons(), buttons(hosted=True)

    assert _gaps(standalone) == tuple(
        round(gap * ui_scale.HOSTED_SCALE) for gap in _gaps(hosted))


def test_a_bank_taken_into_a_session_wears_the_squares_a_hosted_one_is_built_with(buttons):
    taken = buttons()
    built_hosted = buttons(hosted=True)

    taken.become_hosted()

    assert {button.size() for button in taken.findChildren(QToolButton)} == {
        button.size() for button in built_hosted.findChildren(QToolButton)}
    assert _gaps(taken) == _gaps(built_hosted)


def test_a_bank_handed_back_from_a_session_wears_the_huds_square_again(buttons):
    taken = buttons()
    taken.become_hosted()

    taken.become_standalone()

    assert {button.size() for button in taken.findChildren(QToolButton)} == {
        QSize(BUTTON_SIZE_HUD, BUTTON_SIZE_HUD)}
    assert _gaps(taken) == _gaps(buttons())


def test_every_mark_on_the_row_spans_more_than_half_its_button(buttons):
    made = _every_button_showing_as_the_app_styles_it(buttons)

    for button in made.findChildren(QToolButton):
        mark = _where_the_mark_lands(button)
        assert max(mark.width(), mark.height()) > button.height() / 2, button.toolTip()


def test_every_mark_on_the_row_stays_inside_the_familys_inset(buttons):
    made = _every_button_showing_as_the_app_styles_it(buttons)

    for button in made.findChildren(QToolButton):
        room = button.rect().adjusted(BUTTON_ICON_INSET, BUTTON_ICON_INSET,
                                      -BUTTON_ICON_INSET, -BUTTON_ICON_INSET)
        assert room.contains(_where_the_mark_lands(button)), button.toolTip()


def test_the_group_button_offers_a_collection_of_his_own(buttons):
    made = buttons()
    assert made.group.toolTip() == "Group the selected folders into a collection of your own", (
        "a folder the user gathers is a custom collection, the user's own word for it, so the "
        "button that makes one says collection")


def test_a_squeezed_bank_wraps_between_groups_never_inside_one(buttons):
    made = _every_button_showing_as_the_app_styles_it(buttons)
    widest_group = BUTTON_SIZE_HUD * 3 + BUTTON_GAP * 2
    for width in range(widest_group, 1200, 7):
        made.layout().setGeometry(QRect(0, 0, width, made.layout().heightForWidth(width)))

        for group in made._groups:
            shown = [button for button in group if not button.isHidden()]
            assert len({button.y() for button in shown}) == 1, (width, [b.toolTip() for b in shown])


def test_the_buttons_ask_for_the_width_that_holds_every_one_in_a_single_row(buttons):
    row = buttons()
    wide = row.sizeHint().width()

    assert row.heightForWidth(wide) == row.heightForWidth(wide * 4)
    assert row.heightForWidth(wide - 1) > row.heightForWidth(wide)
