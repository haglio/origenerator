from PySide6.QtCore import QSize
from PySide6.QtGui import QImage, QPainter
from shared_ui.colors import TEXT_MUTED, TEXT_PRIMARY
from shared_ui.icons import icon_pixmap

from origenerator.gui.not_made import not_made_pixmap


def test_the_not_made_stand_in_wears_the_shared_question_mark_not_a_font_glyph(qtbot):
    size = QSize(192, 96)
    side = round(96 * 0.7)
    expected = QImage(size, QImage.Format.Format_RGB32)
    expected.fill(TEXT_MUTED)
    painter = QPainter(expected)
    painter.drawPixmap((192 - side) // 2, (96 - side) // 2, icon_pixmap("question", side, TEXT_PRIMARY))
    painter.end()

    drawn = not_made_pixmap(size).toImage().convertToFormat(QImage.Format.Format_RGB32)

    assert drawn == expected
