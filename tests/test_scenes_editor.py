from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QPushButton

from origenerator.gui import diff_text, tracked_prompt
from origenerator.gui.prompt_marks import RESOLVE_IN_BOTH_PROMPTS, problem_to_resolve
from origenerator.gui.scenes_editor import ScenesEditor
from origenerator.gui.stylesheet import build_stylesheet
from origenerator.prompt_tokens import CUT_OFF, READ_IN_PIECES
from origenerator.workflows.base import ParamDef, story_of
from tests.text_readers import word_reading


def _editor(qtbot, scenes=3):
    frames_def = ParamDef("scene_frames", "Scenes", "scenes", [81], min_val=5, max_val=961,
                          step=4, options=[1, 5, 10, 15, 30, 60], unit="s", shown_in_seconds_at=16.0)
    editor = ScenesEditor(frames_def, lambda dropdown: None, {})
    qtbot.addWidget(editor)
    for _ in range(scenes - 1):
        editor.add_scene()
    return editor


def test_the_story_as_left_tidies_only_the_scene_being_typed_in(qtbot):
    editor = _editor(qtbot, scenes=2)
    editor.set_story("positive_prompt", "red  cat\n---\nblue dog")
    with qtbot.waitExposed(editor):
        editor.show()
    typed_in = editor.fields("positive_prompt")[1]
    typed_in.setFocus()
    typed_in.moveCursor(QTextCursor.MoveOperation.End)
    qtbot.keyClicks(typed_in, ",  ")

    assert editor.story_as_left("positive_prompt") == "red  cat\n---\nblue dog"
    assert typed_in.toPlainText() == "blue dog,  "


def test_a_scene_is_refused_over_a_thing_in_both_of_its_own_prompts(qtbot):
    editor = _editor(qtbot, scenes=2)
    editor.set_story("positive_prompt", "red cat\n---\nblue dog")

    editor.fields("negative_prompt")[1].setPlainText("blue dog")

    assert problem_to_resolve(editor.text_fields()) == RESOLVE_IN_BOTH_PROMPTS


def test_a_thing_in_one_scenes_positive_and_anothers_negative_is_no_problem(qtbot):
    editor = _editor(qtbot, scenes=2)
    editor.set_story("positive_prompt", "red cat\n---\nblue dog")

    editor.fields("negative_prompt")[1].setPlainText("red cat")

    assert problem_to_resolve(editor.text_fields()) is None


def test_a_scene_with_a_line_of_hers_reads_no_prompts_so_nothing_is_in_both(qtbot):
    editor = _editor(qtbot, scenes=1)
    editor.set_story("positive_prompt", "red cat")
    editor.fields("negative_prompt")[0].setPlainText("red cat")

    editor.fields("scene_lines")[0].setPlainText("made up words")

    assert problem_to_resolve(editor.text_fields()) is None


def test_a_story_reads_each_scene_as_the_prompt_it_would_generate_while_a_change_is_up(qtbot):
    editor = _editor(qtbot, scenes=2)
    for field in editor.text_fields():
        field.setPlainText("a cat dog on a couch")
        diff_text.hold_value(field, "a dog on a couch")

    read = (editor.story("positive_prompt"), editor.story("negative_prompt"), editor.lines())

    held = story_of(["a dog on a couch"] * 2)
    assert read == (held, held, ["a dog on a couch"] * 2), (
        "nothing reads a field's own text while a change is up: every reader takes the live "
        "text, the prompt that would generate")


def test_a_letter_typed_in_a_scene_is_one_change_however_often_its_marks_are_redrawn(qtbot):
    editor = _editor(qtbot, scenes=2)
    editor.set_story("positive_prompt", "red cat, blue dog\n---\ngreen bird")
    typed_in = editor.fields("positive_prompt")[0]
    tracked_prompt.track(typed_in, "tall red cat, dog")
    changes = []
    editor.changed.connect(lambda: changes.append(editor.story("positive_prompt")))

    typed_in.moveCursor(QTextCursor.MoveOperation.End)
    qtbot.keyClick(typed_in, Qt.Key.Key_Backspace)
    QApplication.processEvents()
    tracked_prompt.track(typed_in, "tall red cat, dog")

    assert changes == ["red cat, blue do\n---\ngreen bird"]


class _CountedReading:
    past_it, weighted, reads_well = CUT_OFF, False, 76

    def __init__(self):
        self.read = []

    def tokens(self, text):
        self.read.append(text)
        return len(text.split())

    def past_limit_at(self, text):
        return None


def test_a_letter_typed_in_a_scene_has_only_the_prompt_it_is_in_counted_again(qtbot):
    editor = _editor(qtbot, scenes=3)
    reading = _CountedReading()
    readings = dict.fromkeys(("positive_prompt", "negative_prompt"), reading)
    editor.show_readings(readings)
    editor.changed.connect(editor.reflect_use)
    editor.changed.connect(lambda: editor.show_readings(readings))
    reading.read.clear()

    qtbot.keyClick(editor.fields("positive_prompt")[1], "a")

    assert reading.read == ["a"]


def test_a_list_of_lengths_short_of_the_scenes_leaves_the_rest_as_they_are(qtbot):
    editor = _editor(qtbot)

    editor.set_scene_frames([161])

    assert editor.scene_frames() == [161, 81, 81]


def test_a_list_of_lengths_past_the_scenes_is_cut_to_fit(qtbot):
    editor = _editor(qtbot, scenes=2)

    editor.set_scene_frames([161, 41, 241])

    assert editor.scene_frames() == [161, 41]


def test_removing_emphasis_reaches_each_scene_the_model_reads_as_plain_text(qtbot):
    editor = _editor(qtbot, scenes=2)
    editor.show_readings({"positive_prompt": word_reading(76, CUT_OFF)})
    first, second = editor.fields("positive_prompt")
    first.setPlainText("(a:1.2), b")
    second.setPlainText("((c))")

    editor.remove_unread_emphasis()

    assert (first.toPlainText(), second.toPlainText()) == ("a, b", "c")


def test_removing_emphasis_leaves_a_scene_whose_model_reads_it(qtbot):
    editor = _editor(qtbot, scenes=1)
    editor.show_readings({"positive_prompt": word_reading(76, READ_IN_PIECES)})
    (field,) = editor.fields("positive_prompt")
    field.setPlainText("(a:1.2), b")

    editor.remove_unread_emphasis()

    assert field.toPlainText() == "(a:1.2), b"


def test_removing_emphasis_from_a_scene_can_be_undone(qtbot):
    editor = _editor(qtbot, scenes=1)
    editor.show_readings({"positive_prompt": word_reading(76, CUT_OFF)})
    (field,) = editor.fields("positive_prompt")
    field.setPlainText("(a:1.2), b")

    editor.remove_unread_emphasis()
    qtbot.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)

    assert field.toPlainText() == "(a:1.2), b"


def test_a_long_scene_title_gives_way_rather_than_widening_the_scene(qtbot):
    editor = _editor(qtbot, scenes=1)
    editor.show()
    scene = editor._scenes[0]
    floor = scene.minimumSizeHint().width()

    scene.title.setText("Scene " + "with a very long name " * 6)
    QApplication.processEvents()

    assert scene.minimumSizeHint().width() == floor, (
        "a scene's header sits beside the form's label column, so a title that held its "
        "width would push the pane's floor past its cap: the title gives way first")


def test_a_scenes_remove_mark_is_under_half_a_dressed_buttons_width(qtbot):
    editor = _editor(qtbot, scenes=1)
    editor.setStyleSheet(build_stylesheet())
    scene = editor._scenes[0]
    dressed = QPushButton()
    qtbot.addWidget(dressed)
    dressed.setStyleSheet(build_stylesheet())
    dressed.setIcon(scene.remove.icon())

    assert scene.remove.sizeHint().width() * 2 < dressed.sizeHint().width(), (
        "the header is kept narrow, so its remove press is the tabs' flat mark "
        "rather than a dressed button")


def test_a_scene_counted_in_frames_shows_and_keeps_frames(qtbot):
    frames_def = ParamDef("scene_frames", "Scenes", "scenes", [21], min_val=5, max_val=961,
                          step=4, options=[5, 9, 13], unit="frames")
    editor = ScenesEditor(frames_def, lambda dropdown: None, {})
    qtbot.addWidget(editor)

    editor.set_scene_frames([17])

    assert editor._scenes[0].length.currentText() == "17 frames"
    assert editor.scene_frames() == [17]
