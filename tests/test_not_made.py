import pytest
from PySide6.QtCore import QRect, QSize
from shared_ui.colors import TEXT_MUTED, TEXT_PRIMARY

from origenerator.gui.not_made import not_made_pixmap


@pytest.mark.parametrize("size", [QSize(192, 96), QSize(96, 192), QSize(120, 120)])
def test_the_not_made_stand_in_wears_the_question_mark_in_the_middle_of_a_gray_box(qtbot, size):
    drawn = not_made_pixmap(size).toImage()

    marked = [(x, y) for x in range(size.width()) for y in range(size.height())
              if drawn.pixelColor(x, y) == TEXT_PRIMARY]
    xs, ys = [x for x, _ in marked], [y for _, y in marked]
    mark = QRect(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
    short_side = min(size.width(), size.height())

    assert drawn.pixelColor(0, 0) == TEXT_MUTED
    assert (mark.center() - drawn.rect().center()).manhattanLength() <= 3
    assert mark.height() == pytest.approx(short_side * 0.576, abs=3)
