from __future__ import annotations

import shiboken6
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QLabel

from origenerator.gui.tile_pane import TilePane


class _Tile(QLabel):
    def __init__(self, text):
        super().__init__(text)
        self.setFixedSize(40, 30)
        self.parents_given = 0

    def event(self, event):
        self.parents_given += event.type() == QEvent.Type.ParentChange
        return super().event(event)


def _draw(pane, *texts):
    for text in texts:
        pane.put(("item", text), text, lambda text=text: _Tile(text))
    pane.finish()


def _texts(pane):
    layout = pane.widget.layout()
    return [layout.itemAt(at).widget().text() for at in range(layout.count())]


def _children(pane):
    return {child.text() for child in pane.widget.children() if isinstance(child, _Tile)}


def _shown(qtbot):
    pane = TilePane()
    qtbot.addWidget(pane.widget)
    pane.widget.resize(400, 300)
    pane.widget.show()
    return pane


def test_a_pane_drawn_again_keeps_each_tile_where_it_stands(qtbot):
    pane = _shown(qtbot)
    _draw(pane, "a", "b")
    tiles = [pane.widget.layout().itemAt(at).widget() for at in range(2)]
    given = [tile.parents_given for tile in tiles]

    pane.draw_again()
    _draw(pane, "a", "b")

    assert [pane.widget.layout().itemAt(at).widget() for at in range(2)] == tiles
    assert [tile.parents_given for tile in tiles] == given


def test_a_tile_that_is_not_put_again_leaves_the_pane_when_the_drawing_is_finished(qtbot):
    pane = _shown(qtbot)
    _draw(pane, "a", "b", "c")

    pane.draw_again()
    _draw(pane, "c", "a")

    assert (_texts(pane), _children(pane)) == (["c", "a"], {"a", "c"})


def test_a_tile_whose_look_changed_is_made_again_in_the_old_ones_place(qtbot):
    pane = _shown(qtbot)
    _draw(pane, "a", "b")

    pane.draw_again()
    pane.put(("item", "a"), "another look", lambda: _Tile("a, changed"))
    _draw(pane, "b")

    assert (_texts(pane), _children(pane)) == (["a, changed", "b"], {"a, changed", "b"})


def test_a_tile_added_to_a_pane_on_screen_stands_in_its_place_once_the_drawing_is_finished(qtbot):
    pane = _shown(qtbot)
    _draw(pane, "a", "b")

    pane.draw_again()
    _draw(pane, "new", "a", "b")

    tiles = [pane.widget.layout().itemAt(at).widget() for at in range(3)]
    assert [tile.isVisible() for tile in tiles] == [True] * 3
    assert tiles[0].x() < tiles[1].x() < tiles[2].x()


def test_a_pane_drawn_for_the_first_time_takes_over_the_tiles_of_the_pane_before_it(qtbot):
    before = _shown(qtbot)
    _draw(before, "a", "b")
    tile = before.widget.layout().itemAt(1).widget()

    pane = before.followed_by_another()
    _draw(pane, "b")

    assert pane.widget.layout().itemAt(0).widget() is tile
    assert tile.parentWidget() is pane.widget


def test_a_tile_deleted_with_the_pane_before_it_is_made_again(qtbot):
    before = _shown(qtbot)
    _draw(before, "a")
    pane = before.followed_by_another()
    shiboken6.delete(before.widget)

    _draw(pane, "a")

    assert _texts(pane) == ["a"]


def test_a_heading_put_again_stands_across_its_whole_row(qtbot):
    pane = _shown(qtbot)
    for _ in range(2):
        pane.draw_again()
        pane.put_heading("Today")
        _draw(pane, "a")

    heading, tile = (pane.widget.layout().itemAt(at).widget() for at in range(2))
    assert heading.text() == "Today"
    assert tile.y() >= heading.geometry().bottom()
