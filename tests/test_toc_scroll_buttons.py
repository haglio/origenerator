from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtWidgets import QAbstractItemView, QApplication, QFrame, QLabel
from shared_ui.icons import qt_icon
from shared_ui.spacing import (
    BUTTON_GAP,
    BUTTON_ICON_INSET,
    BUTTON_SIZE,
    BUTTON_SIZE_HUD,
    GAP_MEDIUM,
)

from origenerator import ui_scale
from origenerator.gallery.orientations import BOTH, LANDSCAPE, PORTRAIT, SEPARATE, TOGETHER
from origenerator.gui.gallery_tree import GROUP_ROLE
from origenerator.gui.split_folder_tree import SplitFolderTree
from tests.test_folder_tree import _folder_row


def _toc_too_long_for_its_height(qtbot, width=400):
    toc = SplitFolderTree(GROUP_ROLE)
    qtbot.addWidget(toc)
    rows = {}
    for orientation in (PORTRAIT, LANDSCAPE):
        rows[orientation] = [_folder_row(f"folder {n}", f"{orientation}/{n}") for n in range(60)]
        toc.root_for(orientation).addChildren(rows[orientation])
    toc.resize(width, 400)
    toc.show()
    QApplication.processEvents()
    return toc, rows


def _drawn(icon) -> bytes:
    image = icon.pixmap(QSize(48, 48)).toImage()
    return bytes(image.constBits())


def _right_edge(toc, button) -> int:
    return button.mapTo(toc, QPoint()).x() + button.width()


def _top(toc, widget) -> int:
    return widget.mapTo(toc, QPoint()).y()


def test_the_row_over_the_toc_ends_with_a_reticle_and_then_an_up_arrow(qtbot):
    toc, _rows = _toc_too_long_for_its_height(qtbot)
    reticle, up_arrow = toc.over_the_lists.reticle, toc.over_the_lists.up_arrow

    assert _drawn(reticle.icon()) == _drawn(qt_icon("reticle"))
    assert _drawn(up_arrow.icon()) == _drawn(qt_icon("arrow_up"))
    assert (reticle.toolTip(), up_arrow.toolTip()) == (
        "Scroll the current folder into view", "Scroll to the top")
    assert _right_edge(toc, toc.together_button.parent()) < reticle.mapTo(toc, QPoint()).x()
    assert _right_edge(toc, reticle) < up_arrow.mapTo(toc, QPoint()).x()
    assert _right_edge(toc, up_arrow) == toc.width()
    assert {button.mapTo(toc, QPoint()).y() for button in (
        toc.separate_button, reticle, up_arrow)} == {0}


def test_a_column_too_narrow_for_one_row_keeps_the_two_right_above_portrait_at_its_right_edge(qtbot):
    toc, _rows = _toc_too_long_for_its_height(qtbot, width=150)

    assert _right_edge(toc, toc.over_the_lists.up_arrow) == toc.width()
    assert _top(toc, toc.together_button) > _top(toc, toc.separate_button)
    assert {_top(toc, button) for button in (
        toc.over_the_lists.reticle, toc.over_the_lists.up_arrow)} == {_top(toc, toc.together_button)}


def _pairs(toc):
    return {PORTRAIT: toc.over_the_lists, LANDSCAPE: toc.over_landscape}


def test_landscape_has_a_reticle_and_an_up_arrow_of_its_own_at_the_right_of_its_heading(qtbot):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    pair, over = toc.over_landscape, toc.over_the_lists
    tree = rows[LANDSCAPE][0].treeWidget()

    assert _drawn(pair.reticle.icon()) == _drawn(over.reticle.icon())
    assert _drawn(pair.up_arrow.icon()) == _drawn(over.up_arrow.icon())
    assert (pair.reticle.toolTip(), pair.up_arrow.toolTip()) == (
        over.reticle.toolTip(), over.up_arrow.toolTip())
    for button, above in ((pair.reticle, over.reticle), (pair.up_arrow, over.up_arrow)):
        assert _right_edge(toc, button) == _right_edge(toc, above)
        assert _top(toc, button) >= _top(toc, tree.parentWidget())
        assert _top(toc, button) + button.height() <= _top(toc, tree)


def test_each_word_and_button_over_a_list_is_the_same_distance_from_the_line_under_it(qtbot):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    sections = {orientation: rows[orientation][0].treeWidget().parentWidget()
                for orientation in (PORTRAIT, LANDSCAPE)}

    def clear_under(widget, orientation):
        line = sections[orientation].findChild(QFrame, "treeSectionRule")
        return _top(toc, line) - _top(toc, widget) - widget.height()

    words = {orientation: section.findChild(QLabel, "treeSectionName")
             for orientation, section in sections.items()}
    assert clear_under(words[PORTRAIT], PORTRAIT) == clear_under(words[LANDSCAPE], LANDSCAPE)
    assert clear_under(toc.over_landscape.up_arrow, LANDSCAPE) == GAP_MEDIUM


def test_together_shows_no_landscape_pair(qtbot):
    toc, _rows = _toc_too_long_for_its_height(qtbot)
    assert toc.over_landscape.reticle.isVisible()

    toc.choose_orientations(TOGETHER)

    assert not toc.over_landscape.reticle.isVisible()
    assert toc.over_the_lists.reticle.isVisible()


def _live_reticles(toc):
    return {orientation for orientation, pair in _pairs(toc).items() if pair.reticle.isEnabled()}


def test_only_the_reticle_of_the_list_with_the_current_folder_is_live(qtbot):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    none_selected = _live_reticles(toc)

    toc.setCurrentItem(rows[PORTRAIT][5])
    in_portrait = _live_reticles(toc)
    toc.setCurrentItem(rows[LANDSCAPE][5])

    assert (none_selected, in_portrait, _live_reticles(toc)) == (set(), {PORTRAIT}, {LANDSCAPE})


def test_the_reticles_follow_a_current_folder_set_while_the_toc_is_redrawn(qtbot):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    toc.setCurrentItem(rows[PORTRAIT][5])

    toc.blockSignals(True)
    toc.clear()
    emptied = _live_reticles(toc)
    folders = [_folder_row(f"folder {n}", f"{LANDSCAPE}/{n}") for n in range(60)]
    toc.root_for(LANDSCAPE).addChildren(folders)
    toc.setCurrentItem(folders[30])
    toc.blockSignals(False)

    assert (emptied, _live_reticles(toc)) == (set(), {LANDSCAPE})


def test_a_reticle_is_gray_while_its_current_folder_is_where_a_press_would_put_it(qtbot):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    reticle = toc.over_the_lists.reticle
    toc.setCurrentItem(rows[PORTRAIT][5])

    reticle.click()
    pressed = reticle.isEnabled()
    rows[PORTRAIT][0].treeWidget().verticalScrollBar().setValue(1)

    assert (pressed, reticle.isEnabled()) == (False, True)


def test_a_reticle_is_live_while_its_current_folder_is_inside_a_closed_folder(qtbot):
    toc = SplitFolderTree(GROUP_ROLE)
    qtbot.addWidget(toc)
    outer = _folder_row("outer", f"{PORTRAIT}/0")
    inner = _folder_row("inner", f"{PORTRAIT}/0/0")
    outer.addChild(inner)
    toc.root_for(PORTRAIT).addChild(outer)
    toc.show()
    outer.setExpanded(True)
    toc.setCurrentItem(inner)
    opened = toc.over_the_lists.reticle.isEnabled()

    outer.setExpanded(False)

    assert (opened, toc.over_the_lists.reticle.isEnabled()) == (False, True)


def test_the_pair_over_the_lists_answers_for_the_list_shown_under_it(qtbot):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    toc.setCurrentItem(rows[PORTRAIT][5])
    rows[PORTRAIT][0].treeWidget().scrollToBottom()

    toc.choose_orientations(TOGETHER)
    together = toc.over_the_lists.reticle.isEnabled(), toc.over_the_lists.up_arrow.isEnabled()
    toc.choose_orientations(SEPARATE)

    assert together == (False, False)
    assert toc.over_the_lists.reticle.isEnabled()
    assert toc.over_the_lists.up_arrow.isEnabled()


@pytest.mark.parametrize(("orientation", "other"), [(PORTRAIT, LANDSCAPE), (LANDSCAPE, PORTRAIT)])
def test_a_lists_up_arrow_is_live_only_while_that_list_is_below_its_top(qtbot, orientation, other):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    up_arrow = _pairs(toc)[orientation].up_arrow
    at_the_top = up_arrow.isEnabled()

    rows[orientation][0].treeWidget().verticalScrollBar().setValue(1)
    scrolled = up_arrow.isEnabled(), _pairs(toc)[other].up_arrow.isEnabled()
    up_arrow.click()

    assert (at_the_top, scrolled, up_arrow.isEnabled()) == (False, (True, False), False)


def test_a_press_that_grays_its_own_button_leaves_the_keyboard_where_it_was(qtbot):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    tree = rows[PORTRAIT][0].treeWidget()
    toc.activateWindow()
    tree.setFocus()
    tree.scrollToBottom()

    qtbot.mouseClick(toc.over_the_lists.up_arrow, Qt.MouseButton.LeftButton)

    assert toc.focusWidget() is tree


def _in_view(tree, row) -> bool:
    place = tree.visualItemRect(row)
    return place.isValid() and tree.viewport().rect().contains(place)


def _scrolled_away_from(current, rows):
    tree = current.treeWidget()
    tree.scrollToItem(rows[55], QAbstractItemView.ScrollHint.PositionAtTop)
    assert not _in_view(tree, current)
    return tree


@pytest.mark.parametrize("orientation", [PORTRAIT, LANDSCAPE])
def test_a_lists_reticle_scrolls_its_current_folder_into_view(qtbot, orientation):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    current = rows[orientation][5]
    toc.setCurrentItem(current)
    tree = _scrolled_away_from(current, rows[orientation])

    _pairs(toc)[orientation].reticle.click()

    assert _in_view(tree, current)
    assert current not in tree.frozen_rows()


@pytest.mark.parametrize(("orientation", "other"), [(PORTRAIT, LANDSCAPE), (LANDSCAPE, PORTRAIT)])
def test_a_lists_reticle_leaves_the_other_list_where_it_is(qtbot, orientation, other):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    toc.setCurrentItem(rows[orientation][5])
    for each in (PORTRAIT, LANDSCAPE):
        rows[each][0].treeWidget().scrollToBottom()
    before = toc.scroll_places()

    _pairs(toc)[orientation].reticle.click()

    after = toc.scroll_places()
    assert after[orientation] < before[orientation]
    assert after[other] == before[other]


@pytest.mark.parametrize(("orientation", "other"), [(PORTRAIT, LANDSCAPE), (LANDSCAPE, PORTRAIT)])
def test_a_lists_up_arrow_scrolls_that_list_alone_to_its_top(qtbot, orientation, other):
    toc, rows = _toc_too_long_for_its_height(qtbot)
    for each in (PORTRAIT, LANDSCAPE):
        rows[each][0].treeWidget().scrollToBottom()
    before = toc.scroll_places()

    _pairs(toc)[orientation].up_arrow.click()

    assert toc.scroll_places() == {**before, orientation: 0}
    assert before[other] > 0


def test_in_together_the_pair_over_the_lists_scrolls_its_one_list(qtbot):
    toc, _rows = _toc_too_long_for_its_height(qtbot)
    mixed = [_folder_row(f"folder {n}", f"{BOTH}/{n}") for n in range(60)]
    toc.root_for(BOTH).addChildren(mixed)
    toc.choose_orientations(TOGETHER)
    QApplication.processEvents()
    toc.setCurrentItem(mixed[5])
    tree = _scrolled_away_from(mixed[5], mixed)

    toc.over_the_lists.reticle.click()
    found = _in_view(tree, mixed[5])
    toc.over_the_lists.up_arrow.click()

    assert found
    assert toc.scroll_places()[BOTH] == 0


def test_in_fun_time_the_row_keeps_all_four_with_the_two_at_its_right_edge(qtbot):
    toc, _rows = _toc_too_long_for_its_height(qtbot)

    toc.draw_at_the_huds_scale(hosted=True)
    QApplication.processEvents()

    assert toc.separate_button.isVisible()
    assert toc.together_button.isVisible()
    assert _right_edge(toc, toc.over_the_lists.up_arrow) == toc.width()
    assert _right_edge(toc, toc.over_the_lists.reticle) < toc.over_the_lists.up_arrow.mapTo(toc, QPoint()).x()


def test_in_fun_time_separate_and_together_show_no_words(qtbot):
    toc, _rows = _toc_too_long_for_its_height(qtbot)
    words = [button.parent().findChild(QLabel)
             for button in (toc.separate_button, toc.together_button)]

    toc.draw_at_the_huds_scale(hosted=True)
    in_fun_time = [word.isVisible() for word in words]
    toc.draw_at_the_huds_scale(hosted=False)

    assert (in_fun_time, [word.isVisible() for word in words]) == ([False, False], [True, True])


def test_in_fun_time_every_button_over_a_list_is_the_size_fun_times_gallery_pane_buttons_are(qtbot):
    toc, _rows = _toc_too_long_for_its_height(qtbot)

    toc.draw_at_the_huds_scale(hosted=True)
    QApplication.processEvents()

    for button in (toc.separate_button, toc.together_button,
                   toc.over_the_lists.reticle, toc.over_the_lists.up_arrow,
                   toc.over_landscape.reticle, toc.over_landscape.up_arrow):
        assert button.size() == QSize(BUTTON_SIZE, BUTTON_SIZE), button.toolTip()
    for pair in _pairs(toc).values():
        gap = pair.up_arrow.mapTo(toc, QPoint()).x() - _right_edge(toc, pair.reticle)
        assert gap == BUTTON_GAP


def test_a_toc_handed_back_from_fun_time_draws_its_buttons_small_again(qtbot):
    toc, _rows = _toc_too_long_for_its_height(qtbot)

    toc.draw_at_the_huds_scale(hosted=True)
    toc.draw_at_the_huds_scale(hosted=False)
    QApplication.processEvents()

    assert toc.separate_button.isVisible()
    assert toc.over_the_lists.up_arrow.size() == QSize(BUTTON_SIZE_HUD, BUTTON_SIZE_HUD)


def test_the_buttons_over_the_toc_are_the_size_of_the_gallery_pane_buttons(qtbot):
    toc, _rows = _toc_too_long_for_its_height(qtbot)
    square = QSize(BUTTON_SIZE_HUD, BUTTON_SIZE_HUD)
    filling = QSize(BUTTON_SIZE_HUD - 2 * BUTTON_ICON_INSET, BUTTON_SIZE_HUD - 2 * BUTTON_ICON_INSET)

    for button in (toc.separate_button, toc.together_button,
                   toc.over_the_lists.reticle, toc.over_the_lists.up_arrow,
                   toc.over_landscape.reticle, toc.over_landscape.up_arrow):
        assert (button.size(), button.iconSize()) == (square, filling), button.toolTip()
    for pair in _pairs(toc).values():
        gap = pair.up_arrow.mapTo(toc, QPoint()).x() - _right_edge(toc, pair.reticle)
        assert gap == ui_scale.landing_at_the_huds_scale(BUTTON_GAP, hosted=False)
