from __future__ import annotations

import time
from dataclasses import fields, replace
from io import BytesIO

import pytest
from app_support.threading_utils import wait_until
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QIcon, QMovie
from PySide6.QtWidgets import QApplication, QWidget
from shared_ui.colors import BLUE, TEXT_PRIMARY
from shared_ui.spacing import GAP_SMALL
from shared_ui.testing import appending_to

from origenerator.gui import corner_buttons, drag_thumbnail, icons, omnipause
from origenerator.gui.corner_buttons import RestoreOffer, corner_inset
from origenerator.gui.gallery_pane import REROLL_IMAGE, REROLL_VIDEO
from origenerator.gui.inflight import RunReading
from origenerator.gui.item_tile import CornerButton, ItemTile, TileAppearance
from origenerator.gui.item_type_icon import ItemTypeIcon, VideoLength
from origenerator.media import ItemType, MediaType
from tests.heard_drags import HeardDrags
from tests.tile_drawing import drawn_under_the_app_stylesheet


def _corners(tile):
    return tile._controls.buttons()


def _corner_button_specs():
    return [
        CornerButton(REROLL_VIDEO, icons.reroll_seed_icon(MediaType.VIDEO),
                     "Randomize video seed"),
        CornerButton(REROLL_IMAGE, icons.reroll_seed_icon(MediaType.IMAGE),
                     "Randomize image seed"),
    ]


def _write_looping_webp(path, size=(64, 48)):
    frames = [Image.new("RGB", size, c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(path, format="WEBP", save_all=True,
                   append_images=frames[1:], duration=100, loop=0)
    return path


def test_video_thumbnail_plays_a_looping_movie(qtbot, tmp_path):
    webp = _write_looping_webp(tmp_path / "v1_anim.webp")
    tw = ItemTile("v1", None, "label", TileAppearance(movie_path=str(webp)))
    qtbot.addWidget(tw)
    movies = tw.findChildren(QMovie)
    assert len(movies) == 1
    assert movies[0].state() == QMovie.MovieState.Running


def test_thumbnail_without_a_movie_path_stays_a_still(qtbot, tmp_path):
    still = tmp_path / "i1.jpg"
    Image.new("RGB", (64, 48), (0, 0, 255)).save(still)
    tw = ItemTile("i1", str(still), "label")
    qtbot.addWidget(tw)
    assert tw.findChildren(QMovie) == []
    assert tw._image_label.pixmap() is not None
    assert not tw._image_label.pixmap().isNull()


def test_missing_movie_file_falls_back_to_the_still(qtbot, tmp_path):
    still = tmp_path / "i1.jpg"
    Image.new("RGB", (64, 48), (0, 0, 255)).save(still)
    tw = ItemTile("v1", str(still), "label", TileAppearance(movie_path=str(tmp_path / "gone.webp")))
    qtbot.addWidget(tw)
    assert tw.findChildren(QMovie) == []
    assert not tw._image_label.pixmap().isNull()


class _RecordingDrag:
    last = None

    def __init__(self, source):
        self.pixmap = None
        _RecordingDrag.last = self

    def setMimeData(self, mime):
        self.mime = mime

    def setPixmap(self, pixmap):
        self.pixmap = pixmap

    def exec(self, _action):
        return None


def _drag_out(qtbot, tw):
    qtbot.mousePress(tw, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    qtbot.mouseMove(tw, QPoint(120, 120))


def test_a_dragged_still_trails_its_thumbnail(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(drag_thumbnail, "QDrag", _RecordingDrag)
    _RecordingDrag.last = None
    still = tmp_path / "i1.jpg"
    Image.new("RGB", (64, 48), (0, 0, 255)).save(still)
    tw = ItemTile("i1", str(still), "label")
    qtbot.addWidget(tw)

    _drag_out(qtbot, tw)

    assert _RecordingDrag.last.pixmap is not None
    assert not _RecordingDrag.last.pixmap.isNull()


def test_a_dragged_video_trails_the_frame_it_is_playing(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(drag_thumbnail, "QDrag", _RecordingDrag)
    _RecordingDrag.last = None
    webp = _write_looping_webp(tmp_path / "v1_anim.webp")
    tw = ItemTile("v1", None, "label", TileAppearance(movie_path=str(webp)))
    qtbot.addWidget(tw)

    _drag_out(qtbot, tw)

    assert _RecordingDrag.last.pixmap is not None
    assert not _RecordingDrag.last.pixmap.isNull()


def test_a_dragged_tile_with_no_preview_trails_nothing(qtbot, monkeypatch):
    monkeypatch.setattr(drag_thumbnail, "QDrag", _RecordingDrag)
    _RecordingDrag.last = None
    tw = ItemTile("p1", None, "label")
    qtbot.addWidget(tw)
    heard = HeardDrags()

    _drag_out(qtbot, tw)

    assert heard.generations() == ["p1"]
    assert _RecordingDrag.last.pixmap is None


def test_a_left_click_picks_and_opens_the_image_and_a_right_click_does_neither(qtbot):
    tw = ItemTile("p1", None, "label")
    qtbot.addWidget(tw)
    picked, opened = [], []
    tw.pressed.connect(lambda prompt_id, _keys: picked.append(prompt_id))
    tw.clicked.connect(appending_to(opened))

    qtbot.mouseClick(tw, Qt.MouseButton.RightButton)
    assert picked == opened == []

    qtbot.mouseClick(tw, Qt.MouseButton.LeftButton)
    assert picked == opened == ["p1"]


def test_a_press_reports_the_keys_held_during_it(qtbot):
    tw = ItemTile("p1", None, "label")
    qtbot.addWidget(tw)
    held = []
    tw.pressed.connect(lambda prompt_id, modifiers: held.append(modifiers))

    qtbot.mouseClick(tw, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)

    assert held == [Qt.KeyboardModifier.ControlModifier]


def test_double_click_emits_double_clicked_for_left_button_only(qtbot):
    tw = ItemTile("p1", None, "label")
    qtbot.addWidget(tw)
    dbl = []
    tw.double_clicked.connect(appending_to(dbl))

    qtbot.mouseDClick(tw, Qt.MouseButton.RightButton)
    assert dbl == []

    qtbot.mouseDClick(tw, Qt.MouseButton.LeftButton)
    assert dbl == ["p1"]


def test_right_click_requests_a_context_menu_for_this_thumbnail(qtbot):
    tw = ItemTile("p1", None, "label")
    qtbot.addWidget(tw)
    received = []
    tw.context_requested.connect(lambda pid, pos: received.append(pid))

    tw.customContextMenuRequested.emit(QPoint(5, 5))

    assert received == ["p1"]


def test_item_type_icon_appears_only_when_a_type_is_given(qtbot):
    plain = ItemTile("p1", None, "label")
    qtbot.addWidget(plain)
    assert plain.findChildren(ItemTypeIcon) == []
    typed = ItemTile("p2", None, "label", TileAppearance(item_type=MediaType.VIDEO))
    qtbot.addWidget(typed)
    assert len(typed.findChildren(ItemTypeIcon)) == 1


def _video_tile(qtbot, **appearance):
    tile = ItemTile("p1", None, "label", TileAppearance(
        item_type=MediaType.VIDEO, favorite=True, enhance=icons.ENHANCE_OPEN, **appearance))
    qtbot.addWidget(tile)
    with qtbot.waitExposed(tile):
        tile.show()
    return tile


def _type_icon_at(tile):
    (mark,) = tile.findChildren(ItemTypeIcon)
    return mark.geometry()


def test_the_item_type_icon_keeps_clear_of_the_star_the_trash_can_and_the_plus(qtbot):
    tile = _video_tile(qtbot)
    at = _type_icon_at(tile)

    on_its_corner = (at.center().x() < tile.width() // 2, at.center().y() < tile.height() // 2)
    under_a_control = any(at.intersects(corner.geometry()) for corner in _corners(tile))
    assert (on_its_corner, under_a_control) == ((True, True), False), (
        "the star, the trash can and the plus own the other three corners, so the mark sits top-left")


def test_the_item_type_icon_stands_in_one_place_whatever_else_the_tile_wears(qtbot):
    plain = _type_icon_at(_video_tile(qtbot))
    beside_a_collections_own_buttons = _type_icon_at(
        _video_tile(qtbot, corner_buttons=_corner_button_specs()))

    assert beside_a_collections_own_buttons == plain, (
        "a mark that only reports stays where it has always been, or it moves depending on which "
        "collection is open")


def test_a_video_tile_shows_how_long_the_video_runs_just_right_of_its_video_mark(qtbot):
    tile = _video_tile(qtbot, video_seconds=65.4)
    (length,) = tile.findChildren(VideoLength)
    mark = _type_icon_at(tile)
    at = length.geometry()

    beside_the_mark = (at.left() > mark.right(), at.left() - mark.right() <= GAP_SMALL + 1,
                       at.center().y() == mark.center().y())
    under_a_control = any(at.intersects(corner.geometry()) for corner in _corners(tile))
    assert (length.text(), beside_the_mark, under_a_control, length.isVisibleTo(tile)) == (
        "1:05", (True, True, True), False, True)


def test_a_flick_s_tile_shows_how_many_frames_its_file_holds_where_a_video_s_shows_its_time(qtbot):
    said = []
    for item_type in (ItemType.FLICK, ItemType.VIDEO):
        tile = ItemTile("p1", None, "label", TileAppearance(
            item_type=item_type, video_seconds=1.76, video_frames=197))
        qtbot.addWidget(tile)
        said.append([length.text() for length in tile.findChildren(VideoLength)])

    assert said == [["197 frames"], ["0:02"]]


def test_a_flick_of_one_frame_says_frame_and_one_whose_frames_were_never_counted_says_nothing(qtbot):
    said = []
    for frames in (1, None):
        tile = ItemTile("p1", None, "label", TileAppearance(
            item_type=ItemType.FLICK, video_seconds=1.76, video_frames=frames))
        qtbot.addWidget(tile)
        said.append([length.text() for length in tile.findChildren(VideoLength)])

    assert said == [["1 frame"], []]


def test_a_tile_with_no_known_length_shows_none(qtbot):
    unmeasured = _video_tile(qtbot)
    image = ItemTile("p2", None, "label", TileAppearance(item_type=MediaType.IMAGE,
                                                         video_seconds=3.0))
    qtbot.addWidget(image)

    assert (unmeasured.findChildren(VideoLength), image.findChildren(VideoLength)) == ([], [])


def test_no_corner_buttons_by_default(qtbot):
    tw = ItemTile("p1", None, "label")
    qtbot.addWidget(tw)
    assert tw._corner_buttons == []


def test_corner_buttons_build_hidden_buttons_with_tooltips(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(corner_buttons=_corner_button_specs()))
    qtbot.addWidget(tw)
    assert [b.toolTip() for b in tw._corner_buttons] == [
        "Randomize video seed", "Randomize image seed",
    ]
    assert all(b.isHidden() for b in tw._corner_buttons)


def test_corner_buttons_reveal_on_hover_and_hide_when_the_cursor_leaves(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(corner_buttons=_corner_button_specs()))
    qtbot.addWidget(tw)
    pos = QPointF(1, 1)

    tw.enterEvent(QEnterEvent(pos, pos, pos))
    assert all(not b.isHidden() for b in tw._corner_buttons)

    tw._cursor_over_tile = lambda: False
    tw.leaveEvent(QEvent(QEvent.Type.Leave))
    assert all(b.isHidden() for b in tw._corner_buttons)


def test_corner_buttons_stay_up_while_the_cursor_is_on_a_button(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(corner_buttons=_corner_button_specs()))
    qtbot.addWidget(tw)
    pos = QPointF(1, 1)
    tw.enterEvent(QEnterEvent(pos, pos, pos))

    tw._cursor_over_tile = lambda: True
    tw.leaveEvent(QEvent(QEvent.Type.Leave))
    assert all(not b.isHidden() for b in tw._corner_buttons)


def test_corner_action_click_emits_the_prompt_id_and_action_id(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(corner_buttons=_corner_button_specs()))
    qtbot.addWidget(tw)
    fired = []
    tw.corner_button_triggered.connect(lambda pid, aid: fired.append((pid, aid)))

    tw._corner_buttons[1].click()

    assert fired == [("p1", REROLL_IMAGE)]


def test_every_corner_of_a_tile_is_up_at_rest(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_OPEN))
    qtbot.addWidget(tw)
    assert all(not b.isHidden() for b in _corners(tw)), (
        "the corners are not revealed on hover: each reacts to the cursor on itself, and a "
        "control that only appears once the tile is swept is one the user has to go looking for")


def test_a_tiles_image_or_video_icon_stands_in_from_its_images_corner_like_its_star(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(item_type="video", video_seconds=7))
    qtbot.addWidget(tw)
    image, star = tw._image_label.geometry(), _corners(tw)[0].geometry()
    (icon,) = tw.findChildren(ItemTypeIcon)
    (length,) = tw.findChildren(VideoLength)

    assert (icon.x() - image.left(), icon.y() - image.top()) == (
        image.right() - star.right(), star.top() - image.top())
    assert (length.y(), length.x() > icon.geometry().right()) == (icon.y(), True)


def test_a_favorite_tile_shows_it_in_the_favorite(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(favorite=True))
    qtbot.addWidget(tw)
    star, trash, _plus = _corners(tw)
    assert tw._favorite is True
    assert not star.isHidden()
    assert not trash.isHidden()


def test_an_enhanced_tile_keeps_its_plus_up_and_says_it_is_spent(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_HELD))
    qtbot.addWidget(tw)
    _star, _trash, plus = _corners(tw)
    assert not plus.isHidden()
    assert not plus.isEnabled()


def test_an_enhanced_tile_that_could_take_another_offers_one(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_MORE))
    qtbot.addWidget(tw)
    _star, _trash, plus = _corners(tw)
    assert not plus.isHidden()
    assert plus.isEnabled()


def test_a_video_tile_grows_no_plus_at_all(qtbot):
    tw = ItemTile("v1", None, "label", TileAppearance(enhance=None))
    qtbot.addWidget(tw)
    _star, _trash, plus = _corners(tw)
    assert plus.isHidden()


def test_the_corners_ignore_the_cursor_crossing_the_tile(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_OPEN))
    qtbot.addWidget(tw)
    pos = QPointF(1, 1)
    tw.enterEvent(QEnterEvent(pos, pos, pos))
    assert all(not b.isHidden() for b in _corners(tw))

    tw._cursor_over_tile = lambda: False
    tw.leaveEvent(QEvent(QEvent.Type.Leave))

    assert all(not b.isHidden() for b in _corners(tw))


def test_set_enhance_re_reads_the_plus_without_a_rebuild(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_HELD))
    qtbot.addWidget(tw)
    plus = _corners(tw)[2]
    assert not plus.isEnabled()

    tw.set_enhance(icons.ENHANCE_MORE)

    assert tw.enhance_state() == icons.ENHANCE_MORE
    assert plus.isEnabled(), (
        "a turn of the Enhance pane's settings does this to every item on screen at once")


def test_a_corner_control_click_names_the_tile_and_the_act(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_OPEN))
    qtbot.addWidget(tw)
    fired = []
    tw.control_triggered.connect(lambda pid, action: fired.append((pid, action)))

    for button in _corners(tw):
        button.click()

    assert fired == [("p1", corner_buttons.STAR), ("p1", corner_buttons.TRASH),
                     ("p1", corner_buttons.ENHANCE)]


def test_the_corners_sit_one_to_a_corner_of_the_thumbnail(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(favorite=True,
                         enhance=icons.ENHANCE_HELD, item_type=MediaType.IMAGE))
    qtbot.addWidget(tw)
    star, trash, plus = (b.geometry() for b in _corners(tw))
    area = tw._image_label.geometry()
    for corner in (star, trash, plus):
        assert area.contains(corner)
    assert star.left() > area.center().x()
    assert star.top() < area.center().y()
    assert trash.left() < area.center().x()
    assert trash.top() > area.center().y()
    assert plus.left() > area.center().x()
    assert plus.top() > area.center().y()
    (icon,) = tw.findChildren(ItemTypeIcon)
    assert icon.x() < tw.width() // 2
    assert icon.y() < tw.height() // 2
    for corner in (star, trash, plus):
        assert icon.geometry().intersected(corner).isEmpty()


def test_an_enhancing_tile_keeps_its_star_trash_and_plus(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(favorite=True,
                         enhance=icons.ENHANCE_OPEN, enhancing=_run()))
    qtbot.addWidget(tw)

    assert all(not b.isHidden() and b.isEnabled() for b in _corners(tw))


def test_a_collections_own_actions_keep_the_top_left_edge_to_themselves(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_OPEN,
                         corner_buttons=_corner_button_specs()))
    qtbot.addWidget(tw)
    assert tw._corner_buttons[0].x() == tw._image_label.x() + corner_inset()
    for button in tw._corner_buttons:
        for corner in _corners(tw):
            assert corner.geometry().intersected(button.geometry()).isEmpty()


def test_a_tiles_own_buttons_sit_in_one_row_with_its_star(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(
        favorite=True, enhance=icons.ENHANCE_OPEN, corner_buttons=_corner_button_specs()))
    qtbot.addWidget(tw)
    star = _corners(tw)[0].geometry()

    assert [(b.geometry().size(), b.geometry().top()) for b in tw._corner_buttons] == [
        (star.size(), star.top())] * 2, (
        "a tile's buttons (its Randomize seed buttons, or an experiment's Keep and Reject) take "
        "its star's size and sit level with it, so the star reads as one row with them")


def test_thumbnail_starts_unselected(qtbot):
    tw = ItemTile("p1", None, "label")
    qtbot.addWidget(tw)
    assert tw._selected is False


def _tile_drawn_under_the_app_stylesheet(qtbot, *picks):
    def build():
        tw = ItemTile("p1", None, "caption")
        tw.resize(180, 200)
        for selected in picks:
            tw.set_selected(selected)
        return tw, tw

    return drawn_under_the_app_stylesheet(qtbot, build)


def test_a_tile_sets_no_style_sheet_of_its_own_as_it_is_built(qtbot, monkeypatch):
    set_on = []
    monkeypatch.setattr(QWidget, "setStyleSheet",
                        lambda widget, _sheet: set_on.append(type(widget).__name__))
    seeds = [CornerButton("reroll_video", QIcon(), "Randomize video seed")]

    tile = ItemTile("p1", None, "caption", TileAppearance(corner_buttons=seeds))
    qtbot.addWidget(tile)

    assert set_on == [], (
        "a page draws fifty tiles at a time, and each style sheet set on a widget is parsed "
        "and polished; the tiles' look is in the app's style sheet once")


def test_a_tile_picked_and_unpicked_draws_as_one_never_picked(qtbot):
    _tile, never = _tile_drawn_under_the_app_stylesheet(qtbot)
    _tile, unpicked = _tile_drawn_under_the_app_stylesheet(qtbot, True, False)

    assert unpicked == never
    assert never.pixelColor(8, 8) != BLUE


def test_selecting_fills_the_whole_tile_with_the_familys_blue(qtbot):
    _tile, img = _tile_drawn_under_the_app_stylesheet(qtbot, True)

    assert img.pixelColor(8, 8) == BLUE
    assert img.pixelColor(8, 182) == BLUE


def test_a_picked_tiles_thumbnail_wears_a_white_frame(qtbot):
    tile, img = _tile_drawn_under_the_app_stylesheet(qtbot, True)
    area = tile._image_label.geometry()

    assert img.pixelColor(area.left(), area.center().y()) == TEXT_PRIMARY


def test_a_looping_tile_can_be_held_still(qtbot, tmp_path):
    webp = tmp_path / "loop.webp"
    Image.new("RGB", (40, 30)).save(webp)
    tile = ItemTile("p1", None, "a clip", TileAppearance(movie_path=str(webp)))
    qtbot.addWidget(tile)
    movie = tile._image_label.movie()
    assert movie is not None

    omnipause.freeze(True)
    assert movie.state() == QMovie.MovieState.Paused

    later = ItemTile("p3", None, "a clip", TileAppearance(movie_path=str(webp)))
    qtbot.addWidget(later)
    assert later._image_label.movie().state() == QMovie.MovieState.Paused, (
        "held app-wide, not tile by tile: a paused room with the gallery in it must not be a wall "
        "of videos still playing, the ones started since included")

    omnipause.freeze(False)
    assert movie.state() == QMovie.MovieState.Running
    assert later._image_label.movie().state() == QMovie.MovieState.Running


def _run(**kw):
    base = {"status": "running", "frame": None}
    base.update(kw)
    return RunReading(**base)


def _png_bytes(color=(30, 90, 160)):
    buf = BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, "PNG")
    return buf.getvalue()


def test_a_resting_tile_wears_neither_overlay(qtbot):
    tw = ItemTile("p1", None, "label")
    qtbot.addWidget(tw)
    assert tw._enhancing is None
    assert tw._status_scrim.isHidden()
    assert tw._enhancing_bar.isHidden()


def test_an_enhancing_tile_says_so_over_the_thumbnail_and_on_a_bar(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run(
        progress=(10, 20), started_at=time.time() - 90.5, typical_seconds=725.0)))
    qtbot.addWidget(tw)

    assert tw._enhancing is not None
    assert tw._status_scrim.text() == "Enhancing…"
    assert tw._enhancing_bar.caption() == "50% · ~6:02 left", (
        "the compact reading, since a tile is a third of the Job Queue's width")
    assert (tw._enhancing_bar.value(), tw._enhancing_bar.maximum()) == (10, 20)


def test_an_enhancing_bar_reads_cancel_under_the_pointer_and_a_click_cancels_it(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run(progress=(10, 20))))
    qtbot.addWidget(tw)
    asked = []
    tw.control_triggered.connect(lambda prompt_id, action: asked.append((prompt_id, action)))

    QApplication.sendEvent(tw._enhancing_bar, QEnterEvent(QPointF(), QPointF(), QPointF()))
    assert tw._enhancing_bar.text() == "Cancel", (
        "every bar on a tile turns into Cancel under the pointer, an enhancement's included")
    qtbot.mouseClick(tw._enhancing_bar, Qt.MouseButton.LeftButton)

    wait_until(lambda: asked, pump=QApplication.processEvents)
    assert asked == [("p1", corner_buttons.CANCEL_ENHANCE)]


def test_the_fix_being_applied_gets_the_band_under_the_run_s_own_reading(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run(
        progress=(45, 60), pass_progress=(5, 20))))
    qtbot.addWidget(tw)

    assert (tw._enhancing_bar.value(), tw._enhancing_bar.maximum()) == (45, 60)
    assert tw._enhancing_bar.pass_progress() == (5, 20), (
        "an enhancement with fixes is several passes; the bar is the whole of it, and the substep "
        "progress bar along its foot is the fix in hand, the reading that starts over")


def test_an_enhance_still_queued_draws_no_band(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run(
        status="queued", progress=(45, 60), pass_progress=(5, 20))))
    qtbot.addWidget(tw)

    assert tw._enhancing_bar.pass_progress() is None


def test_the_bar_sits_along_the_foot_of_the_thumbnail(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run()))
    qtbot.addWidget(tw)
    area, bar = tw._image_label.geometry(), tw._enhancing_bar.geometry()

    assert area.contains(bar)
    assert bar.top() > area.center().y()
    plain = ItemTile("p2", None, "label")
    qtbot.addWidget(plain)
    assert tw.size() == plain.size()


def test_an_enhancing_tiles_bar_leaves_its_lower_corners_clear(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_OPEN,
                         enhancing=_run()))
    qtbot.addWidget(tw)
    _star, trash, plus = _corners(tw)
    bar = tw._enhancing_bar.geometry()

    assert bar.intersected(trash.geometry()).isEmpty()
    assert bar.intersected(plus.geometry()).isEmpty()


def test_an_image_whose_enhancement_waits_in_the_queue_blinks_its_plus(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_OPEN))
    qtbot.addWidget(tw)

    tw.set_enhancing(_run(status="queued"))
    assert tw._controls._blink.isActive()

    tw.set_enhancing(_run())
    assert not tw._controls._blink.isActive(), "once the enhancement runs, the bar says so"


def test_an_enhancing_tiles_corners_are_drawn_over_its_scrim(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhance=icons.ENHANCE_OPEN,
                         enhancing=_run()))
    qtbot.addWidget(tw)

    tw.set_enhancing(_run(frame=_png_bytes()))

    order = tw.children()
    for corner in _corners(tw):
        assert order.index(corner) > order.index(tw._status_scrim)


def test_an_enhancing_tiles_bar_is_drawn_over_its_scrim_and_its_item_type_icon(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(item_type="image", enhancing=_run()))
    qtbot.addWidget(tw)

    tw.set_enhancing(_run(frame=_png_bytes()))

    order = tw.children()
    under = [tw._status_scrim, *tw.findChildren(ItemTypeIcon)]
    assert all(order.index(tw._enhancing_bar) > order.index(child) for child in under), (
        "the bar goes over the scrim just raised, and over the item type icon")


def test_an_enhance_still_queued_leaves_the_bar_sweeping(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run(status="queued", progress=(0, 0))))
    qtbot.addWidget(tw)

    assert tw._enhancing_bar.caption() == ""
    assert tw._enhancing_bar.maximum() == 0
    assert not tw._enhancing_tick.isActive(), (
        "ticking a queued run would only redraw a line that cannot change")


def test_a_fresh_run_updates_the_overlays_in_place(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run(status="queued")))
    qtbot.addWidget(tw)

    tw.set_enhancing(_run(progress=(5, 20), started_at=time.time() - 30.5,
                          typical_seconds=100.0))

    assert tw._enhancing_bar.caption().startswith("25% · ")
    assert tw._enhancing_tick.isActive()


def test_the_clock_advances_between_polls(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run(started_at=time.time() - 5.5,
                                        typical_seconds=100.0)))
    qtbot.addWidget(tw)
    assert tw._enhancing_bar.caption() == "~1:34 left"

    tw._enhancing.started_at -= 3
    tw._enhancing_tick.timeout.emit()
    assert tw._enhancing_bar.caption() == "~1:31 left"


def test_a_streamed_frame_paints_the_thumbnail_under_the_overlays(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run()))
    qtbot.addWidget(tw)

    tw.set_enhancing(_run(frame=_png_bytes()))

    assert not tw._image_label.pixmap().isNull(), (
        "the scrim dims the thumbnail rather than replacing it: the base render is out and "
        "worth looking at, which is the point of generating it first")
    assert tw._status_scrim.text() == "Enhancing…"
    assert not tw._enhancing_bar.isHidden()


def test_the_run_ending_puts_the_tiles_own_thumbnail_back(qtbot, tmp_path):
    thumbnail = tmp_path / "i1.png"
    thumbnail.write_bytes(_png_bytes(color=(200, 40, 40)))
    tw = ItemTile("p1", str(thumbnail), "label")
    qtbot.addWidget(tw)
    resting = tw._image_label.pixmap().toImage()
    tw.set_enhancing(_run(frame=_png_bytes()))
    assert tw._image_label.pixmap().toImage() != resting

    tw.set_enhancing(None)

    assert tw._image_label.pixmap().toImage() == resting, (
        "the frames streamed onto the tile were a partial render of a file that does not exist "
        "yet, so the tile shows its own thumbnail again once the run ends")


def test_the_run_ending_takes_both_overlays_away(qtbot):
    tw = ItemTile("p1", None, "label", TileAppearance(enhancing=_run(frame=_png_bytes())))
    qtbot.addWidget(tw)

    tw.set_enhancing(None)

    assert tw._enhancing is None
    assert tw._status_scrim.isHidden()
    assert tw._enhancing_bar.isHidden()
    assert not tw._enhancing_tick.isActive()


def test_a_tile_told_the_selection_it_already_has_is_not_styled_again(qtbot):
    tw = ItemTile("p1", None, "label")
    qtbot.addWidget(tw)
    tw.set_selected(True)
    styled = []
    tw._apply_styles = lambda: styled.append("styled")

    tw.set_selected(True)

    assert styled == [], "a click that did not move the selection restyles no thumbnail"


def test_picking_and_unpicking_a_tile_parses_no_style_sheet(qtbot, monkeypatch):
    tiles = [ItemTile(f"p{n}", None, "label") for n in range(3)]
    for tile in tiles:
        qtbot.addWidget(tile)
    sheets_set = []
    monkeypatch.setattr(QWidget, "setStyleSheet",
                        lambda widget, sheet: sheets_set.append(sheet))

    for selected in (True, False, True):
        for tile in tiles:
            tile.set_selected(selected)

    assert sheets_set == [], (
        "a Shift-click across a big folder changes hundreds of tiles, and a style sheet "
        "set on each one is parsed again and polishes every child of the tile")


_A_CHANGE_TO = {
    "caption": lambda: "another name",
    "item_type": lambda: ItemType.VIDEO,
    "video_seconds": lambda: 5.0,
    "video_frames": lambda: 12,
    "movie_path": lambda: "moving.webp",
    "favorite": lambda: True,
    "enhance": lambda: "2x",
    "enhancing": lambda: RunReading("running"),
    "corner_buttons": lambda: [CornerButton("alpha", QIcon(), "Alpha")],
    "restore": lambda: RestoreOffer("Restore"),
}


def _look(appearance):
    return ItemTile.look_of("i1", "still.png", appearance.caption or "label", appearance)


@pytest.mark.parametrize("field", [field.name for field in fields(TileAppearance)])
def test_a_tiles_look_holds_the_fields_a_built_tile_has_no_setter_for(qtbot, field):
    assert field in _A_CHANGE_TO, (
        f"{field} is a field of TileAppearance with no change listed in _A_CHANGE_TO")
    plain = TileAppearance()
    changed = replace(plain, **{field: _A_CHANGE_TO[field]()})

    kept = _look(changed) == _look(plain)

    assert kept == hasattr(ItemTile, f"set_{field}"), (
        "a redraw keeps a tile whose look is unchanged and sets what changed on it, so a field"
        " goes into the look exactly when a built tile has no setter for it")


def _a_looping_tile_in_a_window(qtbot, tmp_path):
    webp = _write_looping_webp(tmp_path / "v1_anim.webp")
    window = QWidget()
    qtbot.addWidget(window)
    tile = ItemTile("v1", None, "label", TileAppearance(movie_path=str(webp)), parent=window)
    window.show()
    return window, tile, tile._image_label.movie()


def test_a_looping_tile_holds_still_while_the_gallery_is_hidden(qtbot, tmp_path):
    window, _tile, movie = _a_looping_tile_in_a_window(qtbot, tmp_path)

    window.hide()
    hidden = movie.state()
    window.show()

    assert (hidden, movie.state()) == (QMovie.MovieState.Paused, QMovie.MovieState.Running), (
        "Core hidden behind the RFB went on decoding every thumbnail in its gallery")


def test_a_looping_tile_holds_still_while_its_window_is_minimized(qtbot, tmp_path):
    window, _tile, movie = _a_looping_tile_in_a_window(qtbot, tmp_path)

    window.showMinimized()
    wait_until(window.isMinimized, pump=QApplication.processEvents)
    minimized = movie.state()
    window.showNormal()
    wait_until(lambda: not window.isMinimized(), pump=QApplication.processEvents)

    assert (minimized, movie.state()) == (QMovie.MovieState.Paused, QMovie.MovieState.Running)


def test_a_looping_tile_loops_on_past_its_first_pass(qtbot, tmp_path):
    _window, _tile, movie = _a_looping_tile_in_a_window(qtbot, tmp_path)

    for _frame in range(2 * movie.frameCount()):
        movie.jumpToNextFrame()

    assert movie.state() == QMovie.MovieState.Running


def test_a_looping_tile_keeps_its_frames_while_in_sight_and_none_once_out_of_it(qtbot, tmp_path):
    _window, tile, movie = _a_looping_tile_in_a_window(qtbot, tmp_path)
    for _frame in range(movie.frameCount()):
        movie.jumpToNextFrame()

    kept_in_sight = movie.cacheMode()
    tile.set_in_sight(False)

    assert (kept_in_sight, movie.currentFrameNumber()) == (QMovie.CacheMode.CacheAll, -1), (
        "a loop decoded afresh on every pass costs the window a decode per frame, and "
        "frames kept for every tile ever scrolled past fill memory")
