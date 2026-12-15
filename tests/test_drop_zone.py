from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDropEvent,
    QEnterEvent,
    QMovie,
    QTextDocument,
)
from PySide6.QtWidgets import QApplication, QMenu, QToolTip
from shared_ui.colors import TEXT_PRIMARY, hovered
from shared_ui.icons import icon_pixmap
from shared_ui.spacing import GAP_SMALL
from shared_ui.testing import appending_to, ground, hover

from origenerator.gui import drop_zone
from origenerator.gui.change_tip import Compared
from origenerator.gui.corner_buttons import corner_inset
from origenerator.gui.drags import under_way
from origenerator.gui.drop_style import AIMED, EDGE, LIT
from origenerator.gui.drop_zone import DropZone, DropZones, ZoneLookups
from origenerator.gui.generation_drag import generation_mime
from origenerator.gui.item_type_icon import ItemTypeIcon, VideoLength
from origenerator.gui.stylesheet import build_stylesheet
from tests.drop_style_seen import worn

_NO_LOOKUPS = ZoneLookups(lent_by=lambda pid: pid, preview=lambda pid: (None, None))


def _zone(qtbot, kind="image", grayscale=False, lookups=_NO_LOOKUPS):
    zone = DropZone(kind=kind, lookups=lookups, grayscale=grayscale)
    qtbot.addWidget(zone)
    return zone


def _images_only(pid):
    return pid if pid.startswith("img") else None


def _drop(zone, pid):
    # The event stores only a C++ pointer to the QMimeData: keep it alive in a local.
    mime = generation_mime(pid)
    ev = QDropEvent(QPointF(1, 1), Qt.DropAction.CopyAction, mime,
                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    zone.dropEvent(ev)
    return ev


def _drag_enter(zone, pid):
    mime = generation_mime(pid)
    ev = QDragEnterEvent(QPointF(1, 1), Qt.DropAction.CopyAction, mime,
                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    zone.dragEnterEvent(ev)
    return ev


def _write_looping_webp(path, size=(64, 48)):
    frames = [Image.new("RGB", size, c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(path, format="WEBP", save_all=True,
                   append_images=frames[1:], duration=100, loop=0)
    return str(path)


def test_dropping_an_allowed_id_fills_the_zone_and_notifies(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by=_images_only))
    seen = []
    zone.changed.connect(lambda: seen.append(zone.current_id()))

    ev = _drop(zone, "img1")

    assert zone.current_id() == "img1"
    assert ev.isAccepted()
    assert seen == ["img1"]


def test_a_dropped_item_is_held_as_what_it_lends_the_zone(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by={"vid1": "img1"}.get))

    ev = _drop(zone, "vid1")

    assert zone.current_id() == "img1"
    assert ev.isAccepted()


def test_dropping_a_disallowed_id_is_ignored(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by=_images_only))

    _drop(zone, "vid9")

    assert zone.current_id() is None


def test_drag_enter_accepts_only_allowed_ids(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by=_images_only))

    assert _drag_enter(zone, "img1").isAccepted()
    assert not _drag_enter(zone, "vid1").isAccepted()


def test_clear_empties_the_zone_and_notifies(qtbot):
    zone = _zone(qtbot)
    _drop(zone, "img1")
    seen = []
    zone.changed.connect(lambda: seen.append(zone.current_id()))

    zone.clear()

    assert zone.current_id() is None
    assert seen == [None]


def test_clear_on_an_empty_zone_does_not_notify(qtbot):
    zone = _zone(qtbot)
    seen = []
    zone.changed.connect(lambda: seen.append(1))

    zone.clear()

    assert seen == []


def test_a_filled_zone_names_its_item_under_its_image(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, name_of=lambda held: f"Example Folder {held}"))

    _drop(zone, "img1")
    named = zone._caption.text()
    zone.clear()

    assert (named, zone._caption.text()) == ("Example Folder img1", "")


def test_a_held_items_name_sits_as_close_under_its_image_as_under_a_source_thumbnail(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, name_of=lambda held: f"Example Folder {held}"))
    _drop(zone, "img1")
    zone.resize(240, 240)
    zone.show()
    zone.layout().activate()
    image, name = zone._label, zone._caption

    assert name.y() - (image.y() + image.height()) == GAP_SMALL


def test_clicking_a_filled_zone_goes_to_its_item_and_keeps_it(qtbot):
    zone = _zone(qtbot)
    _drop(zone, "img1")
    went = []
    zone.activated.connect(appending_to(went))

    qtbot.mouseClick(zone, Qt.MouseButton.LeftButton)

    assert went == ["img1"]
    assert zone.current_id() == "img1"


def test_a_click_goes_to_the_gallery_item_the_held_file_belongs_to(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, leads_to={"image/scene_00001_.png [output]": "gen-pic"}.get))
    went = []
    zone.activated.connect(appending_to(went))
    zone.set_item("image/scene_00001_.png [output]")

    qtbot.mouseClick(zone, Qt.MouseButton.LeftButton)

    assert went == ["gen-pic"]
    assert zone.cursor().shape() == Qt.CursorShape.PointingHandCursor


@pytest.mark.parametrize(("name", "tip"), [("scene one.png", "scene one.png"), ("", "")])
def test_a_held_file_from_outside_the_gallery_offers_no_way_there(qtbot, name, tip):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, leads_to=lambda held: None, name_of=lambda held: name))
    went = []
    zone.activated.connect(appending_to(went))
    zone.set_item("C:/elsewhere/scene one.png")

    qtbot.mouseClick(zone, Qt.MouseButton.LeftButton)

    assert went == []
    assert zone.cursor().shape() == Qt.CursorShape.ArrowCursor
    assert zone.toolTip() == tip


def test_a_video_preview_animates(qtbot, tmp_path):
    webp = _write_looping_webp(tmp_path / "v1_anim.webp")
    zone = _zone(qtbot, kind="video", lookups=replace(_NO_LOOKUPS, preview=lambda pid: (None, webp)))

    _drop(zone, "vid1")

    movie = zone._label.movie()
    assert isinstance(movie, QMovie)
    assert movie.state() == QMovie.MovieState.Running


def test_emptying_a_zone_lets_go_of_the_file_it_was_looping(qtbot, tmp_path):
    webp = _write_looping_webp(tmp_path / "v1_anim.webp")
    zone = _zone(qtbot, kind="video", lookups=replace(_NO_LOOKUPS, preview=lambda pid: (None, webp)))
    _drop(zone, "vid1")

    zone.clear()

    Path(webp).rename(tmp_path / "moved.webp")


def test_emptying_a_zone_stops_the_clip_it_was_looping(qtbot, tmp_path):
    webp = _write_looping_webp(tmp_path / "v1_anim.webp")
    zone = _zone(qtbot, kind="video", lookups=replace(_NO_LOOKUPS, preview=lambda pid: (None, webp)))
    _drop(zone, "vid1")
    looping = zone._movie

    zone.clear()

    assert looping.state() == QMovie.MovieState.NotRunning
    assert zone._label.movie() is None


def test_a_grayscale_zone_drains_the_clip_it_holds(qtbot, tmp_path):
    webp = _write_looping_webp(tmp_path / "v1_anim.webp")
    zone = _zone(qtbot, kind="video", grayscale=True, lookups=replace(_NO_LOOKUPS, preview=lambda pid: (None, webp)))

    _drop(zone, "vid1")

    assert zone._label.movie() is None
    color = zone._label.pixmap().toImage().pixelColor(2, 2)
    assert color.red() == color.green() == color.blue()
    assert zone._movie.state() == QMovie.MovieState.Running


def test_a_grayscale_zone_drains_a_still_too(qtbot, tmp_path):
    still = tmp_path / "thumb.png"
    Image.new("RGB", (40, 30), (200, 30, 30)).save(still)
    zone = _zone(qtbot, kind="video", grayscale=True, lookups=replace(_NO_LOOKUPS, preview=lambda pid: (str(still), None)))

    _drop(zone, "vid1")

    color = zone._label.pixmap().toImage().pixelColor(2, 2)
    assert color.red() == color.green() == color.blue()


def test_an_ordinary_zone_keeps_its_color(qtbot, tmp_path):
    still = tmp_path / "thumb.png"
    Image.new("RGB", (40, 30), (200, 30, 30)).save(still)
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, preview=lambda pid: (str(still), None)))

    _drop(zone, "img1")

    assert zone._label.pixmap().toImage().pixelColor(2, 2).red() > 150


@pytest.mark.parametrize("thumbnail", ["gone", "unreadable"])
def test_an_item_whose_image_cannot_be_shown_shows_the_broken_image_icon(qtbot, tmp_path, thumbnail):
    path = tmp_path / "thumb.png"
    if thumbnail == "unreadable":
        path.write_bytes(b"not an image")
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, preview=lambda pid: (str(path), None)))

    _drop(zone, "img1")

    shown = zone._label.pixmap()
    drawn = icon_pixmap("broken_image", shown.width(), TEXT_PRIMARY)
    assert shown.toImage() == drawn.toImage()


def test_a_zone_lights_while_a_drag_it_would_take_is_under_way(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by=_images_only))
    image, video = generation_mime("img1"), generation_mime("vid1")

    under_way.started.emit(image, None)
    assert zone._label.property("dragActive") is True
    under_way.ended.emit()
    assert zone._label.property("dragActive") is False

    under_way.started.emit(video, None)
    assert zone._label.property("dragActive") is False
    under_way.ended.emit()


def test_a_turned_off_zone_neither_lights_for_a_drag_nor_takes_a_drop_meant_for_its_section(qtbot):
    zone = _zone(qtbot)
    around = DropZones([zone])
    qtbot.addWidget(around)
    zone.setParent(around)
    around.show()
    zone.setEnabled(False)

    under_way.started.emit(generation_mime("img1"), None)
    lit = zone._label.property("dragActive")
    under_way.ended.emit()

    assert (lit, around.catches()) == (False, ())


def test_a_drag_over_the_zone_lights_it_as_where_the_drop_lands(qtbot):
    zone = _zone(qtbot)

    _drag_enter(zone, "img1")
    assert zone._label.property("dropTarget") is True

    zone.dragLeaveEvent(QDragLeaveEvent())
    assert zone._label.property("dropTarget") is False


def test_a_drag_the_zone_would_turn_away_does_not_light_it(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by=_images_only))

    _drag_enter(zone, "vid1")

    assert zone._label.property("dropTarget") is False


def test_a_drag_carrying_no_gallery_item_is_turned_away(qtbot):
    zone = _zone(qtbot)
    mime = QMimeData()
    mime.setText("elsewhere.png")
    event = QDragEnterEvent(QPointF(1, 1), Qt.DropAction.CopyAction, mime,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)

    zone.dragEnterEvent(event)

    assert not event.isAccepted()
    assert zone._label.property("dropTarget") is False


def test_letting_go_over_the_zone_puts_it_out(qtbot):
    zone = _zone(qtbot)
    _drag_enter(zone, "img1")

    _drop(zone, "img1")

    assert zone._label.property("dropTarget") is False


def _shown_in_the_app(qtbot, zone):
    zone.setStyleSheet(build_stylesheet())
    with qtbot.waitExposed(zone):
        zone.show()
    return zone


def _style_worn(zone):
    return worn(zone._label.grab().toImage(), zone._label.rect())


def test_a_zone_a_drag_would_land_in_wears_the_drop_style(qtbot):
    zone = _shown_in_the_app(qtbot, _zone(qtbot))
    assert _style_worn(zone) is None

    under_way.started.emit(generation_mime("img1"), None)

    assert _style_worn(zone) == LIT


def test_the_zone_under_the_drag_sits_one_step_lighter_than_one_only_lit_for_it(qtbot):
    zone = _shown_in_the_app(qtbot, _zone(qtbot))
    under_way.started.emit(generation_mime("img1"), None)
    lit = ground(zone._label)

    _drag_enter(zone, "img1")

    assert ground(zone._label) == hovered(QColor(lit)).name()
    assert _style_worn(zone) == AIMED


def test_accepts_delegates_to_the_predicate(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by=_images_only))

    assert zone.accepts("img1") is True
    assert zone.accepts("vid1") is False


@pytest.mark.parametrize("kind", ["image", "video"])
def test_the_item_type_icon_appears_only_once_filled(qtbot, kind):
    zone = _zone(qtbot, kind=kind)
    icon = zone.findChild(ItemTypeIcon)
    assert icon.item_type == kind
    # Qt's isVisible is False for every widget whose window was never shown; isHidden answers for the widget alone.
    assert icon.isHidden()

    _drop(zone, "x1")
    assert not icon.isHidden()

    zone.clear()
    assert icon.isHidden()


def _actions(zone) -> dict:
    return {action.text(): action for action in zone.menu().actions()}


def test_the_menu_pastes_the_item_the_clipboard_names_by_its_name(qtbot):
    QApplication.clipboard().setText(" AB12CD34 007 ")
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by=_images_only, named={"AB12CD34 007": "img7"}.get))
    assert list(_actions(zone)) == ["Paste “AB12CD34 007”"]

    _actions(zone)["Paste “AB12CD34 007”"].trigger()

    assert zone.current_id() == "img7"


@pytest.mark.parametrize("on_the_clipboard", ["", "a sentence copied elsewhere", "AB12CD34 007"])
def test_the_menu_is_empty_while_the_clipboard_names_nothing_the_zone_takes(qtbot, on_the_clipboard):
    QApplication.clipboard().setText(on_the_clipboard)
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by=_images_only, browse=lambda: None,
                                        named={"AB12CD34 007": "vid7"}.get))

    assert zone.menu().isEmpty()


def test_a_right_click_shows_no_menu_while_it_would_be_empty(qtbot, monkeypatch):
    QApplication.clipboard().setText("")
    zone = _zone(qtbot)
    shown = []

    class Watched(QMenu):
        def exec(self, *args):
            shown.append(self)

    monkeypatch.setattr(drop_zone, "QMenu", Watched)

    zone.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(1, 1)))

    assert shown == []


def test_a_held_item_is_named_in_the_zones_tooltip(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, name_of={"img1": "AB12CD34 001"}.get))

    _drop(zone, "img1")

    assert zone.toolTip() == "AB12CD34 001"


def _pointer_over(zone):
    zone.enterEvent(QEnterEvent(QPointF(1, 1), QPointF(1, 1), QPointF(1, 1)))


def _pointer_off(zone):
    zone.leaveEvent(QEvent(QEvent.Type.Leave))


def _browsing(qtbot, browsed=None):
    asked = browsed if browsed is not None else []
    return _zone(qtbot, lookups=replace(_NO_LOOKUPS, browse=lambda: asked.append("asked")))


def test_an_empty_zone_offers_to_browse_while_the_pointer_is_over_it(qtbot):
    zone = _browsing(qtbot)

    _pointer_over(zone)
    over = zone._label.text()
    _pointer_off(zone)

    assert (over, zone._label.text()) == ("Browse...", "Drop an image")


def test_a_turned_off_zone_does_not_answer_the_pointer(qtbot):
    zone = _browsing(qtbot)
    zone.setEnabled(False)

    _pointer_over(zone)

    assert (zone._label.text(), zone._label.property("offersBrowse")) == ("", False)
    assert zone.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_a_turned_off_empty_zone_says_nothing_and_says_drop_again_once_turned_on(qtbot):
    zone = _zone(qtbot)

    zone.setEnabled(False)
    off = zone._label.text()
    zone.setEnabled(True)

    assert (off, zone._label.text()) == ("", "Drop an image")


def test_a_click_on_an_empty_zone_opens_the_file_picker(qtbot):
    browsed = []
    zone = _browsing(qtbot, browsed)

    qtbot.mouseClick(zone, Qt.MouseButton.LeftButton)

    assert browsed == ["asked"]


def _edge_of(zone) -> str:
    image, rect = zone._label.grab().toImage(), zone._label.rect()
    return image.pixelColor(rect.center().x(), rect.top()).name()


def test_an_empty_zone_offering_to_browse_wears_the_drop_edge_and_a_pointing_hand(qtbot):
    zone = _shown_in_the_app(qtbot, _browsing(qtbot))
    _pointer_off(zone)
    resting = _edge_of(zone)

    _pointer_over(zone)

    assert (resting != EDGE.name(), _edge_of(zone)) == (True, EDGE.name())
    assert zone.cursor().shape() == Qt.CursorShape.PointingHandCursor


def test_a_zone_emptied_under_the_pointer_offers_to_browse_at_once(qtbot):
    zone = _browsing(qtbot)
    zone.set_item("img1")
    _pointer_over(zone)

    zone.clear()

    assert zone._label.text() == "Browse..."


def _remove(zone):
    return zone._remove


def test_a_zone_holding_an_item_shows_its_remove_button_only_while_the_pointer_is_over_it(qtbot):
    zone = _browsing(qtbot)
    zone.set_item("img1")

    _pointer_over(zone)
    over = _remove(zone).isHidden()
    _pointer_off(zone)

    assert (over, _remove(zone).isHidden()) == (False, True)


def test_the_remove_button_empties_the_zone_and_leaves_it_offering_to_browse(qtbot):
    zone = _browsing(qtbot)
    zone.set_item("img1")
    _pointer_over(zone)

    qtbot.mouseClick(_remove(zone), Qt.MouseButton.LeftButton)

    assert (zone.current_id(), zone._label.text(), _remove(zone).isHidden()) == (None, "Browse...", True)


def test_the_remove_button_sits_in_the_lower_left_corner_of_the_image_as_a_tiles_trash_does(qtbot):
    zone = _browsing(qtbot)
    zone.set_item("img1")
    zone.resize(240, 240)
    zone.show()
    zone.layout().activate()
    image, remove = zone._label.geometry(), _remove(zone).geometry()

    assert (remove.left() - image.left(), image.bottom() - remove.bottom()) == (corner_inset(), corner_inset())


def _length_shown(zone):
    (length,) = zone.findChildren(VideoLength)
    return length.text() if length.isVisibleTo(zone) else None


def test_a_held_video_shows_its_length_just_right_of_its_video_mark(qtbot):
    zone = _zone(qtbot, "video", lookups=replace(_NO_LOOKUPS, length_of={"vid1": "1:05"}.get))

    zone.set_item("vid1")

    (length,), (mark,) = zone.findChildren(VideoLength), zone.findChildren(ItemTypeIcon)
    assert (_length_shown(zone), length.y(), length.x() > mark.geometry().right()) == (
        "1:05", mark.y(), True)


def test_the_length_goes_when_the_zone_is_emptied_or_holds_one_whose_length_is_not_known(qtbot):
    lengths = {"vid1": "1:05", "vid2": ""}
    zone = _zone(qtbot, "video", lookups=replace(_NO_LOOKUPS, length_of=lengths.get))
    shown = [_length_shown(zone)]
    for held in ("vid1", "vid2", "vid1"):
        zone.set_item(held)
        shown.append(_length_shown(zone))
    zone.clear()

    assert [*shown, _length_shown(zone)] == [None, "1:05", None, "1:05", None]


def test_a_zone_keeps_one_size_whether_empty_offering_to_browse_or_holding_an_item(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, browse=lambda: None,
                                        name_of=lambda held: "AB12CD34 001"))
    zone.setStyleSheet(build_stylesheet())
    empty = zone.sizeHint()
    _pointer_over(zone)
    browsing = zone.sizeHint()
    zone.set_item("img1")
    holding = zone.sizeHint()
    _pointer_off(zone)

    assert (browsing, holding, zone.sizeHint()) == (empty, empty, empty)


def _hovered_for_its_tooltip(zone) -> str:
    hover(zone)
    shown = QToolTip.text()
    QToolTip.hideText()
    return shown


def _png(path: Path) -> str:
    Image.new("RGB", (40, 60), "gray").save(path)
    return str(path)


def _words_shown(tip: str) -> list[str]:
    document = QTextDocument()
    document.setHtml(tip)
    return [line for line in document.toPlainText().replace("\ufffc", "").splitlines() if line]


def test_a_compared_zone_says_each_image_s_role_over_it_and_its_name_under_it(qtbot, tmp_path):
    held, made = _png(tmp_path / "held.png"), _png(tmp_path / "made.png")
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, preview=lambda pid: (held, None),
                                        name_of={"img1": "AB12CD34 001"}.get))
    zone.compare_with("Pose", "What a pose does.",
                      lambda held_id: Compared("Image with pose", made, "EF56AB78 002"))
    _drop(zone, "img1")

    tip = _hovered_for_its_tooltip(zone)

    assert (tip.index("Image with pose") < tip.index(held) < tip.index(made)
            < tip.index("AB12CD34 001"))
    assert _words_shown(tip) == ["Pose", "Image with pose", "AB12CD34 001", "EF56AB78 002",
                                 "What a pose does."]


def test_a_compared_zone_shows_a_question_mark_until_something_is_made_with_it(qtbot, tmp_path):
    held = _png(tmp_path / "held.png")
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, preview=lambda pid: (held, None)))
    zone.compare_with("Pose", "", lambda held_id: Compared("Image with pose"))
    _drop(zone, "img1")

    tip = _hovered_for_its_tooltip(zone)

    assert held in tip
    assert "not made" in tip


def test_a_compared_zone_shows_a_broken_image_for_an_image_it_cannot_show(qtbot, tmp_path):
    zone = _zone(qtbot)
    zone.compare_with("Pose", "", lambda held_id: Compared("Image with pose", _png(tmp_path / "made.png")))
    _drop(zone, "img1")

    tip = _hovered_for_its_tooltip(zone)

    assert tip.index("broken image") < tip.index("made.png")
    assert "not made question" not in tip


def test_a_compared_zone_keeps_each_role_on_one_line_however_wide_the_tooltip_s_letters(qtbot):
    zone = _zone(qtbot)
    zone.compare_with("Pose", "", lambda held_id: Compared("Image with the pose applied to it"))
    _drop(zone, "img1")
    document = QTextDocument()
    document.setDefaultFont(QToolTip.font())
    document.setHtml(_hovered_for_its_tooltip(zone))
    document.setTextWidth(document.idealWidth())
    document.documentLayout().documentSize()

    role = document.find("Image with the pose applied to it").block()

    assert role.layout().lineCount() == 1


def test_a_side_with_no_name_is_explained_right_under_its_image(qtbot):
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, name_of={"img1": "AB12CD34 001"}.get))
    zone.compare_with("Pose", "", lambda held_id: Compared("Image with pose", explanation="How to make one."))
    _drop(zone, "img1")
    document = QTextDocument()
    document.setHtml(_hovered_for_its_tooltip(zone))
    tops = [document.documentLayout().blockBoundingRect(document.find(words).block()).y()
            for words in ("AB12CD34 001", "How to make one.")]

    assert tops[0] == tops[1]


def _picking(qtbot, picked=None):
    asked = []

    def pick_frame(video, held):
        asked.append((video, held))
        return picked

    frames_of = {"vid1": "vid1", "frame of vid1": "vid1"}
    zone = _zone(qtbot, lookups=replace(_NO_LOOKUPS, lent_by=lambda pid: f"frame of {pid}"
                                        if pid.startswith("vid") else pid,
                                        video_of=frames_of.get, pick_frame=pick_frame))
    zone.asked = asked
    return zone


def test_a_zone_holding_a_frame_of_a_video_offers_to_pick_another_while_the_pointer_is_over_it(
        qtbot):
    zone = _picking(qtbot)
    _drop(zone, "vid1")

    _pointer_over(zone)
    over = zone._pick.isHidden()
    _pointer_off(zone)

    assert (zone.current_id(), over, zone._pick.isHidden()) == ("frame of vid1", False, True)


def test_a_zone_holding_an_image_from_no_video_offers_no_frame_to_pick(qtbot):
    zone = _picking(qtbot)
    _drop(zone, "img1")

    _pointer_over(zone)

    assert zone._pick.isHidden()


def test_the_frame_picked_takes_the_place_of_the_frame_held(qtbot):
    zone = _picking(qtbot, picked="frame 40 of vid1")
    _drop(zone, "vid1")
    _pointer_over(zone)

    qtbot.mouseClick(zone._pick, Qt.MouseButton.LeftButton)

    assert zone.asked == [("vid1", "frame of vid1")]
    assert zone.current_id() == "frame 40 of vid1"
    assert not zone._pick.isHidden()


def test_picking_no_frame_leaves_the_frame_held(qtbot):
    zone = _picking(qtbot, picked=None)
    _drop(zone, "vid1")
    _pointer_over(zone)

    qtbot.mouseClick(zone._pick, Qt.MouseButton.LeftButton)

    assert zone.current_id() == "frame of vid1"


def test_a_frame_held_when_the_form_is_filled_in_still_offers_its_videos_frames(qtbot):
    zone = _picking(qtbot)
    zone.set_item("frame of vid1")

    _pointer_over(zone)

    assert not zone._pick.isHidden()


def test_the_pick_button_sits_in_the_upper_right_corner_of_the_image_as_a_tiles_star_does(qtbot):
    zone = _picking(qtbot)
    _drop(zone, "vid1")
    zone.resize(240, 240)
    zone.show()
    zone.layout().activate()
    image, pick = zone._label.geometry(), zone._pick.geometry()

    assert (image.right() - pick.right(), pick.top() - image.top()) == (corner_inset(), corner_inset())
