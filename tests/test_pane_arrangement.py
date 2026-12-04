from __future__ import annotations

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QWidget

from origenerator.gui.pane_arrangement import PaneArrangement


def _arrangement(qtbot):
    parts = {name: QWidget() for name in ("toc", "gallery_pane", "generate_column", "generate_pane", "queue")}
    parts["queue"].setMinimumHeight(90)
    for widget in parts.values():
        qtbot.addWidget(widget)
    return PaneArrangement(**parts), parts


def _folded(arrangement):
    arrangement.fold_into_the_session_column()
    return arrangement.panes


def _on(root, widget):
    return widget.rect().translated(widget.mapTo(root, QPoint()))


def _taller(qtbot, root, height):
    root.resize(1200, height)
    qtbot.wait(20)


def test_standalone_puts_the_queue_under_the_folders_and_the_generate_column_beside_them(qtbot):
    arrangement, parts = _arrangement(qtbot)
    root = arrangement.panes
    root.show()
    qtbot.addWidget(root)
    _taller(qtbot, root, 700)

    assert arrangement.left_column.widget(0) is arrangement.folder_panes
    assert arrangement.left_column.widget(1) is parts["queue"], (
        "the Generate pane stands beside the whole column at full height: its tabs are where "
        "the user reads and edits a generation, and the Job Queue cutting across their foot "
        "would take that height for a queue already in view beside it")
    assert root.widget(1) is parts["generate_column"]


def test_standalone_queue_keeps_its_height_when_the_window_grows(qtbot):
    arrangement, parts = _arrangement(qtbot)
    root = arrangement.panes
    root.show()
    qtbot.addWidget(root)
    _taller(qtbot, root, 700)
    before = parts["queue"].height()

    _taller(qtbot, root, 1000)

    assert parts["queue"].height() == before, (
        "all the growth goes to the folders above it, so a taller window is more gallery rather than "
        "more Job Queue")


def test_hosted_stacks_generate_then_folders_then_the_queue_across_the_foot(qtbot):
    arrangement, parts = _arrangement(qtbot)
    root = _folded(arrangement)
    root.show()
    qtbot.addWidget(root)
    root.resize(600, 900)
    QApplication.processEvents()
    generate, toc, gallery, queue = (_on(root, parts[name]) for name in (
        "generate_column", "toc", "gallery_pane", "queue"))

    assert generate.bottom() < toc.top()
    assert generate.bottom() < gallery.top()
    assert max(toc.bottom(), gallery.bottom()) < queue.top()
    assert (queue.left(), queue.right()) == (toc.left(), gallery.right()), (
        "hosted, the Job Queue spans the whole foot of the rect, so the corner under the TOC is "
        "the Job Queue rather than more TOC, which is where a standalone window's eye finds "
        "it, and the Generate pane leads because it is what the user is doing: a tall rect that "
        "opens on a folder listing puts the form they came to fill below the fold")


def test_hosted_queue_keeps_its_height_when_the_rect_grows(qtbot):
    arrangement, parts = _arrangement(qtbot)
    root = _folded(arrangement)
    root.show()
    qtbot.addWidget(root)
    root.resize(600, 900)
    qtbot.wait(20)
    before = parts["queue"].height()

    root.resize(600, 1300)
    qtbot.wait(20)

    assert parts["queue"].height() == before


def test_standalone_leaves_the_generate_pane_no_floor_of_its_own(qtbot):
    arrangement, parts = _arrangement(qtbot)

    qtbot.addWidget(arrangement.panes)

    assert parts["generate_pane"].minimumWidth() == 0, (
        "the Generate tab inside it reports what its settings need, and an explicit minimum "
        "here would replace that number rather than join it, pinning the pane narrower than its "
        "contents and putting a horizontal scroll bar back under the form")
    assert parts["generate_column"].minimumWidth() == 0


def _widened(qtbot, root, width):
    root.resize(width, 700)
    qtbot.wait(20)


def test_standalone_the_folder_tree_keeps_its_width_and_the_gallery_pane_takes_the_growth(qtbot):
    arrangement, parts = _arrangement(qtbot)
    root = arrangement.panes
    root.show()
    qtbot.addWidget(root)
    _widened(qtbot, root, 1200)
    tree_before, gallery_before = parts["toc"].width(), parts["gallery_pane"].width()

    _widened(qtbot, root, 1800)

    assert parts["toc"].width() == tree_before
    assert parts["gallery_pane"].width() > gallery_before


def test_standalone_the_folders_gain_more_of_a_wider_window_than_the_generate_column(qtbot):
    arrangement, parts = _arrangement(qtbot)
    root = arrangement.panes
    root.show()
    qtbot.addWidget(root)
    _widened(qtbot, root, 1200)
    folders_before, generate_before = arrangement.left_column.width(), parts["generate_column"].width()

    _widened(qtbot, root, 1800)

    folders_gain = arrangement.left_column.width() - folders_before
    generate_gain = parts["generate_column"].width() - generate_before
    assert generate_gain > 0
    assert folders_gain > generate_gain


def test_hosted_the_folder_tree_sits_beside_the_gallery_pane_and_keeps_its_width(qtbot):
    arrangement, parts = _arrangement(qtbot)
    root = _folded(arrangement)
    root.show()
    qtbot.addWidget(root)
    root.resize(600, 900)
    qtbot.wait(20)
    tree_before = parts["toc"].width()

    root.resize(900, 900)
    qtbot.wait(20)

    toc, gallery = _on(root, parts["toc"]), _on(root, parts["gallery_pane"])
    assert toc.right() < gallery.left()
    assert toc.top() == gallery.top()
    assert parts["toc"].width() == tree_before


def test_hosted_the_folders_row_gains_more_of_a_taller_rect_than_the_generate_tabs(qtbot):
    arrangement, parts = _arrangement(qtbot)
    root = _folded(arrangement)
    root.show()
    qtbot.addWidget(root)
    root.resize(600, 900)
    qtbot.wait(20)
    folders_before, generate_before = arrangement.folder_panes.height(), parts["generate_column"].height()

    root.resize(600, 1500)
    qtbot.wait(20)

    folders_gain = arrangement.folder_panes.height() - folders_before
    generate_gain = parts["generate_column"].height() - generate_before
    assert generate_gain > 0
    assert folders_gain > generate_gain, (
        "the Gallery pane's row takes more than the Generate tabs, so the TOC beside it has room to be read")
