from __future__ import annotations

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from origenerator.gui.gallery_view import GalleryView
from origenerator.gui.thin_divider import ThinDivider
from tests.gallery_view_support import _image, database_of


def _laid_out(qtbot, rows, width: int = 1600):
    view = GalleryView(database_of(rows))
    qtbot.addWidget(view)
    view.resize(width, 1000)
    view.refresh()
    view._tree.setCurrentItem(view.toc.leaf_by_id[rows[0]["prompt_id"]])
    _settle(view)
    return view


def _settle(view) -> None:
    view.show()
    for _ in range(3):
        QApplication.processEvents()
        view.layout().activate()


def _span(view, widget) -> tuple[int, int]:
    top = widget.mapTo(view, QPoint()).y()
    return top, top + widget.height()


def _layout_order(widget) -> list:
    layout = widget.parentWidget().layout()
    return [layout.itemAt(index).widget() for index in range(layout.count())]


def test_the_path_heads_the_area_over_one_row_of_the_buttons_sort_by_and_actions(qtbot):
    view = _laid_out(qtbot, [_image("i1", "a cat", 50, 1), _image("i2", "a cat", 50, 2)], 3000)
    parts = [view._buttons, view.sort_by, view._folder_actions]
    centers = [sum(_span(view, part)) // 2 for part in parts]

    assert _span(view, view._folder_path)[1] < min(_span(view, part)[0] for part in parts)
    assert max(centers) - min(centers) <= 1
    assert [part.mapTo(view, QPoint()).x() for part in parts] == sorted(
        part.mapTo(view, QPoint()).x() for part in parts)


def test_the_average_time_sits_at_the_right_end_of_the_paths_row(qtbot):
    view = _laid_out(qtbot, [_image("i1", "a cat", 50, 1)], 3000)
    view._avg_label.setText("Average time: ~12 min (across 3 runs)")
    _settle(view)
    average = view._avg_label
    path_top, path_bottom = _span(view, view._folder_path)
    average_top, average_bottom = _span(view, average)
    gallery_right = view._scroll.mapTo(view, QPoint()).x() + view._scroll.width()

    assert path_top <= average_top
    assert average_bottom <= path_bottom
    assert average.mapTo(view, QPoint()).x() + average.width() == gallery_right
    assert average.width() == average.sizeHint().width()


def test_the_sort_dropdown_is_never_narrower_than_its_longest_choice(qtbot):
    view = _laid_out(qtbot, [_image("i1", "a cat", 50, 1)])
    view.resize(500, 1000)
    _settle(view)
    dropdown = view.sort_by.dropdown

    assert dropdown.width() >= dropdown.sizeHint().width()


def test_the_actions_name_keeps_its_whole_width_in_a_narrow_gallery(qtbot):
    view = _laid_out(qtbot, [_image("i1", "a cat", 50, 1)])
    view.resize(500, 1000)
    _settle(view)

    assert view._folder_actions.width() >= view._folder_actions.minimumSizeHint().width()


def test_a_thin_divider_parts_the_search_from_the_toc(qtbot):
    view = _laid_out(qtbot, [_image("i1", "a cat", 50, 1)])
    order = _layout_order(view._tree)
    at = order.index(view._tree)

    assert isinstance(order[at - 1], ThinDivider)


def test_a_thin_divider_parts_the_header_from_the_gallery(qtbot):
    view = _laid_out(qtbot, [_image("i1", "a cat", 50, 1)])
    order = _layout_order(view._scroll)
    at = order.index(view._scroll)

    assert isinstance(order[at - 1], ThinDivider)


def test_the_gallery_starts_below_every_row_of_the_header_in_a_narrow_window(qtbot):
    view = _laid_out(qtbot, [_image("i1", "a cat", 50, 1)])
    view.resize(500, 1000)
    _settle(view)
    lowest = max(_span(view, part)[1] for part in
                 (view._buttons, view._folder_path, view.sort_by, view._folder_actions)
                 if not part.isHidden())

    assert _span(view, view._scroll)[0] >= lowest
