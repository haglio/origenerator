from __future__ import annotations

from PySide6.QtCore import QPoint, QSize
from PySide6.QtWidgets import QApplication, QScrollArea, QVBoxLayout, QWidget

from origenerator.gui.header_parts import HeadingOverParts
from origenerator.gui.stylesheet import build_stylesheet
from origenerator.gui.thin_divider import THIN_DIVIDER_COLOR
from tests.laid_out import at_width


class _Part(QWidget):
    def __init__(self, width: int, height: int):
        super().__init__()
        self._size = QSize(width, height)

    def sizeHint(self):
        return QSize(self._size)

    def minimumSizeHint(self):
        return QSize(self._size)


_HEADING_HEIGHT = 28


def _laid_out(qtbot, width: int, *sizes: tuple[int, int]):
    parts = [_Part(*size) for size in sizes]
    row = _under_a_heading(qtbot, _Part(50, _HEADING_HEIGHT), parts, width)
    return row, parts


def _under_a_heading(qtbot, heading, parts, width: int):
    row = HeadingOverParts(heading, *parts)
    qtbot.addWidget(row)
    at_width(row, width)
    return row


def _top_in(row, part) -> int:
    return part.mapTo(row, QPoint()).y()


def _bottom_in(row, part) -> int:
    return _top_in(row, part) + part.height()


def _upright(row) -> list:
    return [line for line in row.line_rects() if line.width() == 1]


def _across(row) -> list:
    return [line for line in row.line_rects() if line.height() == 1]


def test_the_heading_takes_a_whole_row_over_the_parts(qtbot):
    heading = _Part(50, _HEADING_HEIGHT)
    parts = [_Part(100, 20), _Part(200, 40)]
    row = _under_a_heading(qtbot, heading, parts, 1000)

    assert (heading.x(), heading.y(), heading.width(), heading.height()) == (
        0, 0, 1000, _HEADING_HEIGHT)
    assert min(_top_in(row, part) for part in parts) > _HEADING_HEIGHT


def test_parts_that_fit_share_one_row_each_at_its_own_width_and_centered_on_it(qtbot):
    row, parts = _laid_out(qtbot, 1000, (100, 20), (200, 40), (150, 30))

    assert [part.width() for part in parts] == [100, 200, 150]
    assert parts[0].x() < parts[1].x() < parts[2].x()
    assert len({part.geometry().center().y() for part in parts}) == 1
    assert row.heightForWidth(1000) == _bottom_in(row, parts[1])


def test_a_column_gives_the_row_only_the_height_its_rows_take_at_its_width(qtbot):
    parts = [_Part(100, 20), _Part(200, 40), _Part(150, 30)]
    column = QWidget()
    qtbot.addWidget(column)
    stacked = QVBoxLayout(column)
    stacked.setContentsMargins(0, 0, 0, 0)
    row = HeadingOverParts(_Part(50, _HEADING_HEIGHT), *parts)
    stacked.addWidget(row)
    stacked.addWidget(QScrollArea(), 1)
    column.resize(1000, 600)
    column.show()
    for _ in range(3):
        QApplication.processEvents()
        stacked.activate()

    assert row.height() == _bottom_in(row, parts[1])
    assert row.height() < _HEADING_HEIGHT + 40 + 20


def test_a_part_that_does_not_fit_moves_down_a_row_whole_rather_than_shrinking(qtbot):
    _, parts = _laid_out(qtbot, 330, (100, 20), (200, 40), (150, 30))

    assert parts[2].width() == 150
    assert parts[2].x() == 0
    assert parts[2].y() > parts[1].y() + parts[1].height()


def test_a_thin_line_parts_two_neighbors_on_a_row_and_none_starts_a_row(qtbot):
    row, parts = _laid_out(qtbot, 330, (100, 20), (200, 40), (150, 30))
    (between,) = _upright(row)

    assert parts[0].x() + parts[0].width() < between.x() < parts[1].x()
    assert (between.y(), between.height()) == (_top_in(row, parts[1]), 40)


def test_a_thin_line_runs_between_the_heading_and_the_first_row(qtbot):
    row, parts = _laid_out(qtbot, 1000, (100, 20), (200, 40))
    (under_the_heading,) = _across(row)

    assert _HEADING_HEIGHT < under_the_heading.y() < _top_in(row, parts[1])
    assert under_the_heading.width() == 1000


def test_a_thin_line_runs_between_two_rows(qtbot):
    row, parts = _laid_out(qtbot, 330, (100, 20), (200, 40), (150, 30))
    _under_the_heading, between_the_rows = _across(row)

    assert _bottom_in(row, parts[1]) < between_the_rows.y() < _top_in(row, parts[2])
    assert between_the_rows.width() == 330


def test_a_hidden_part_takes_no_room_and_no_line(qtbot):
    row, parts = _laid_out(qtbot, 1000, (100, 20), (200, 40), (150, 30))
    parts[1].hide()
    at_width(row, 1000)

    assert parts[2].x() < 200
    assert len(_upright(row)) == 1


def test_every_line_shows_in_the_thin_dividers_gray_under_the_apps_style_sheet(qtbot):
    dressed = QWidget()
    qtbot.addWidget(dressed)
    dressed.setStyleSheet(build_stylesheet())
    row = HeadingOverParts(_Part(50, _HEADING_HEIGHT), _Part(100, 20), _Part(200, 40),
                           _Part(150, 30))
    row.setParent(dressed)
    at_width(row, 330)
    drawn = row.grab().toImage()

    assert len(row.line_rects()) == 3
    assert [drawn.pixelColor(line.center()).name() for line in row.line_rects()] == [
        THIN_DIVIDER_COLOR.name()] * 3
