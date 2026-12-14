from __future__ import annotations

import json

import pytest
from app_support.local_time import when_words
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFormLayout, QLabel, QPushButton, QToolTip, QWidget
from shared_ui.colors import TEXT_MUTED

import origenerator.gui.metadata_section as metadata_section_module
from origenerator import config
from origenerator.gui.collapsible_section import CollapsibleSection
from origenerator.gui.eliding import ElidingLabel
from origenerator.gui.metadata_section import MetadataSection
from origenerator.provenance import BASIS, WORKFLOW, WORKFLOW_VERSION
from tests import gestures
from tests.places_support import places_in

_LEAD_VIDEO = {"filename": "lead.mp4", "subfolder": "video"}


def _row(**overrides):
    row = {
        "status": "completed",
        "source": "generated",
        "created_at": "2026-07-01",
        "workflow_name": "wan22_i2v",
        "params_json": json.dumps({"seed": 7, "positive_prompt": "hi"}),
        "output_files": json.dumps([{"filename": "out.mp4", "subfolder": "video"}]),
    }
    row.update(overrides)
    if row["workflow_name"] == "wan22_i2v":
        row["output_files"] = json.dumps([_LEAD_VIDEO, *json.loads(row["output_files"])])
    return row


@pytest.fixture
def block(qtbot):
    b = MetadataSection()
    qtbot.addWidget(b)
    return b


def _texts(block):
    return [lbl.text().replace("\u200b", "") for lbl in block.findChildren(QLabel)]


def test_a_folded_block_stays_folded_for_the_next_item_shown(qtbot, block):
    block.show_row(_row())
    block.resize(400, 300)
    with qtbot.waitExposed(block):
        block.show()
    header = block.findChild(CollapsibleSection)._header
    gestures.click(header, header.rect().center())

    block.show_row(_row(created_at="2026-07-02"))

    assert block.findChild(CollapsibleSection).is_collapsed()


def test_a_fold_put_back_after_a_restart_folds_the_block_shown_and_the_next(block):
    block.show_row(_row())

    block.set_folded(True)
    folded_now = block.findChild(CollapsibleSection).is_collapsed()
    block.show_row(_row(created_at="2026-07-02"))

    assert (folded_now, block.findChild(CollapsibleSection).is_collapsed()) == (True, True)


def test_shows_file_and_created(block):
    block.show_row(_row())
    texts = _texts(block)
    assert "video/out.mp4" in texts
    assert when_words("2026-07-01") in texts
    assert "completed" not in texts
    assert "generated" not in texts


def test_a_long_unbroken_value_is_given_places_to_wrap(block):
    block.show_row(_row(output_files=json.dumps(
        [{"filename": "wan22_i2v_00042_.mp4", "subfolder": "video/loops"}])))

    raw = [text for text in (lbl.text() for lbl in block.findChildren(QLabel))
           if "wan22" in text]

    zwsp = "\u200b"
    assert raw == [f"video/{zwsp}loops/{zwsp}wan22_{zwsp}i2v_{zwsp}00042_{zwsp}.{zwsp}mp4"]


def test_the_name_lines_copy_button_copies_the_items_name(block):
    block.show_row(_row(), name="AB12CD34 007")
    name_copy, *_rest = [b for b in block.findChildren(QPushButton)
                         if b.objectName() == "copyButton"]

    name_copy.click()

    assert ("AB12CD34 007" in _texts(block),
            QApplication.clipboard().text()) == (True, "AB12CD34 007")


def test_the_name_it_already_shows_leaves_the_block_alone(block):
    block.show_row(_row(), name="AB12CD34 007")
    section = block.findChild(CollapsibleSection)
    labels = block.findChildren(QLabel)

    block.show_name("AB12CD34 007")

    assert block.findChild(CollapsibleSection) is section
    assert block.findChildren(QLabel) == labels, (
        "the name is asked again after every redraw of the gallery, while it may be text the user "
        "is selecting")


def test_a_lines_copy_button_shows_only_while_the_pointer_is_over_that_line(block):
    block.show_row(_row(), name="AB12CD34 007")
    name_copy, file_copy, *_rest = _copy_buttons(block)
    assert (name_copy.isHidden(), file_copy.isHidden()) == (True, True)

    QApplication.sendEvent(name_copy.parentWidget(), QEvent(QEvent.Type.Enter))

    assert (name_copy.isHidden(), file_copy.isHidden()) == (False, True)


def _copy_buttons(block):
    return [b for b in block.findChildren(QPushButton) if b.objectName() == "copyButton"]


def test_the_file_lines_copy_button_copies_just_the_filename(block):
    block.show_row(_row(output_files=json.dumps([{"filename": "out.mp4", "subfolder": "video"}])))
    (file_value,) = [label for label in block.findChildren(QLabel)
                     if "out.mp4" in label.text().replace("\u200b", "")]

    file_value.parentWidget().findChild(QPushButton, "copyButton").click()

    assert QApplication.clipboard().text() == "out.mp4"


def test_every_line_has_a_copy_button_that_copies_the_words_it_shows(block):
    block.show_row(_row(
        workflow_name="sdxl_t2i",
        output_files=json.dumps([{"filename": "out.png", "subfolder": "image"}]),
        provenance=json.dumps({WORKFLOW: "sdxl_t2i", WORKFLOW_VERSION: "v004",
                               "app_commit": None, "app_dirty": None,
                               BASIS: "recorded"})))
    (version_value,) = [label for label in block.findChildren(QLabel)
                        if label.text().replace("\u200b", "") == "v004"]

    version_value.parentWidget().findChild(QPushButton, "copyButton").click()

    assert QApplication.clipboard().text() == "v004"


def test_a_line_added_by_the_tab_has_a_copy_button_too(block):
    estimate = QLabel("about 2 minutes")
    block.add_line("Typical time", estimate)

    estimate.parentWidget().findChild(QPushButton, "copyButton").click()

    assert QApplication.clipboard().text() == "about 2 minutes"


def _file_value(block, name):
    (value,) = [label for label in block.findChildren(QLabel)
                if name in label.text().replace("\u200b", "")]
    return value


def test_clicking_a_files_name_shows_the_file_in_explorer(block, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "OUTPUT_PLACES", places_in(tmp_path))
    (tmp_path / "out.mp4").write_bytes(b"x")
    revealed = []
    monkeypatch.setattr(metadata_section_module, "show_in_explorer", revealed.append)
    block.show_row(_row(output_files=json.dumps(
        [{"filename": "out.mp4", "subfolder": ""}])))
    block.resize(400, 300)
    block.show()
    QApplication.processEvents()

    value = _file_value(block, "out.mp4")
    QTest.mouseClick(value, Qt.MouseButton.LeftButton, pos=QPoint(4, value.height() // 2))

    assert (revealed, [b.objectName() for b in block.findChildren(QPushButton)
                       if b.objectName() == "revealButton"]) == ([tmp_path / "out.mp4"], [])


def test_a_deleted_items_trash_note_follows_the_link_in_gray_outside_it(block, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "OUTPUT_PLACES", places_in(tmp_path))
    (tmp_path / "out.mp4").write_bytes(b"x")
    block.show_row(_row(output_files=json.dumps([{"filename": "out.mp4", "subfolder": ""}]),
                        days_in_trash=0, deleted_by="person"))

    text = _file_value(block, "out.mp4").text().replace("\u200b", "")

    link_ends, note = text.index("</a>"), text.index("(deleted today by you)")
    assert (link_ends < note, text.count("(deleted today by you)"),
            TEXT_MUTED.name() in text[link_ends:]) == (True, 1, True), (
        "the note is not part of the link: it stands after it, in gray")


def test_a_file_that_is_gone_is_named_without_a_link(block, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "OUTPUT_PLACES", places_in(tmp_path))
    block.show_row(_row(output_files=json.dumps(
        [{"filename": "gone.mp4", "subfolder": ""}])))

    value = _file_value(block, "gone.mp4")

    assert ("<a " in value.text(), value.toolTip()) == (False, "File not found on disk"), (
        "Explorer handed a file that is gone ignores the selection and opens a default place "
        "instead, so a file that is gone is not a link")


def test_show_row_replaces_the_previous_render(block):
    block.show_row(_row(output_files=json.dumps(
        [{"filename": "first.mp4", "subfolder": ""}])))
    block.show_row(_row(output_files=json.dumps(
        [{"filename": "second.mp4", "subfolder": ""}])))
    texts = _texts(block)
    assert "second.mp4" in texts
    assert "first.mp4" not in texts


def test_an_images_original_file_is_named_in_the_metadata(block):
    shown = block.show_row(_row(workflow_name="sdxl_t2i", output_files=json.dumps(
        [{"filename": "out.png", "subfolder": "image"}])))

    assert (shown, "image/out.png" in _texts(block)) == (True, True)


def test_an_image_with_a_recorded_workflow_version_shows_that_line(block):
    shown = block.show_row(_row(
        workflow_name="sdxl_t2i",
        output_files=json.dumps([{"filename": "out.png", "subfolder": "image"}]),
        provenance=json.dumps({WORKFLOW: "sdxl_t2i", WORKFLOW_VERSION: "v004",
                               "app_commit": None, "app_dirty": None,
                               BASIS: "recorded"})))

    assert (shown, "Workflow version" in _texts(block), "v004" in _texts(block)) == (
        True, True, True)


def test_a_facts_value_is_plain_text_in_the_muted_gray_typical_time_wears(block):
    block.show_row(_row(), name="AB12CD34 007")

    (value,) = [label for label in block.findChildren(QLabel)
                if label.text().replace("\u200b", "") == "AB12CD34 007"]

    assert TEXT_MUTED.name() in value.styleSheet()


def test_both_frame_counts_share_one_tooltip_saying_why_the_model_makes_fewer_frames(block):
    block.show_row(_row(workflow_name="wan22_flf2v_loop",
                        params_json=json.dumps({"frame_count": 17, "frame_rate": 112.0})))
    tips = {lbl.text(): lbl.toolTip() for lbl in block.findChildren(QLabel)}
    tip = tips["Frames from model"]

    assert "16 frames a second" in tip
    assert "filled in" in tip
    assert "would only make the motion last longer" in tip
    assert tips["17"] == tips["Total frames"] == tips["113"] == tip


def _tip_color_shown_from(widget) -> str:
    QToolTip.showText(widget.mapToGlobal(QPoint(1, 1)), "one", widget)
    tip = next(w for w in QApplication.topLevelWidgets()
               if w.metaObject().className() == "QTipLabel")
    tip.ensurePolished()
    color = tip.palette().color(QPalette.ColorRole.WindowText).name()
    QToolTip.hideText()
    return color


def test_a_lines_tooltip_looks_like_every_other_tooltip_in_the_app(block, qtbot):
    block.show_row(_row(workflow_name="wan22_flf2v_loop",
                        params_json=json.dumps({"frame_count": 17, "frame_rate": 112.0})))
    block.show()
    plain = QWidget()
    qtbot.addWidget(plain)
    plain.show()
    labels = {lbl.text(): lbl for lbl in block.findChildren(QLabel)}

    assert _tip_color_shown_from(labels["Total frames"]) == _tip_color_shown_from(plain)
    assert _tip_color_shown_from(labels["113"]) == _tip_color_shown_from(plain)


def test_each_lines_words_stand_level_with_its_label(block):
    block.show_row(_row(), name="AB12CD34 007")
    block.resize(500, 400)
    block.show()
    QApplication.processEvents()

    def words_top(label):
        rect = label.contentsRect()
        off = (0 if label.alignment() & Qt.AlignmentFlag.AlignTop
               else (rect.height() - label.fontMetrics().height()) // 2)
        return label.mapTo(block, rect.topLeft()).y() + off

    form = block.form()
    tops = []
    for row in range(form.rowCount()):
        key = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
        field = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
        if key is not None and field is not None and form.isRowVisible(row):
            (value,) = field.widget().findChildren(QLabel)
            tops.append((words_top(key.widget().findChild(ElidingLabel)), words_top(value)))
    assert tops
    assert all(abs(label - words) <= 1 for label, words in tops), tops

