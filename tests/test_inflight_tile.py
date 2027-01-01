from __future__ import annotations

import io
import time

from app_support.threading_utils import wait_until
from PIL import Image
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QMovie
from PySide6.QtWidgets import QApplication

from origenerator.gui.inflight import InFlightItem, RunReading, cancel_tooltip
from origenerator.gui.inflight_tile import InFlightTile
from origenerator.gui.item_type_icon import ItemTypeIcon
from origenerator.gui.looping_preview import what_plays_in
from origenerator.gui.tile_rules import SELECTED
from tests.foreign_jobs import job_names, said_by
from tests.moving_previews import moving_frame


def _png_bytes(color=(200, 50, 50)):
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, format="PNG")
    return buf.getvalue()


_READING_KEYS = ("status", "frame", "progress", "pass_progress", "stage", "started_at", "typical_seconds")


def _item(**kw):
    reading = {"status": "queued"} | {k: kw.pop(k) for k in list(kw) if k in _READING_KEYS}
    base = {"key": "p1", "caption": "SDXL \u203a a cat", "reveal": lambda: None}
    base.update(kw)
    return InFlightItem(reading=RunReading(**reading), **base)


def test_tile_says_queued_over_the_frame(qtbot):
    tile = InFlightTile(_item(status="queued"))
    qtbot.addWidget(tile)
    assert tile._run.scrim.text() == "Queued…"
    assert tile._caption.text() == "SDXL \u203a a cat"


def test_tile_says_the_lines_are_being_spoken_before_the_job_is_sent(qtbot):
    tile = InFlightTile(_item(status="speaking"))
    qtbot.addWidget(tile)
    assert tile._run.scrim.text() == "Speaking her lines…"


def test_tile_says_generating_when_running(qtbot):
    tile = InFlightTile(_item(status="running"))
    qtbot.addWidget(tile)
    assert tile._run.scrim.text() == "Generating…"


def test_tile_shows_the_live_frame_when_one_is_present(qtbot):
    tile = InFlightTile(_item(status="running", frame=_png_bytes()))
    qtbot.addWidget(tile)
    assert not tile._image.pixmap().isNull()


def test_a_poll_that_brings_the_same_frame_draws_the_tile_no_image_again(qtbot, monkeypatch):
    frame = _png_bytes()
    tile = InFlightTile(_item(status="running", frame=frame))
    qtbot.addWidget(tile)
    drawn = []
    monkeypatch.setattr(tile._image, "setPixmap", drawn.append)

    tile.update_item(_item(status="running", frame=bytes(frame), progress=(3, 20)))
    assert drawn == [], (
        "the Job Queue is read every 1.5 s and a frame changes only when ComfyUI sends one")

    tile.update_item(_item(status="running", frame=_png_bytes((20, 200, 40))))
    assert len(drawn) == 1


def test_the_stage_message_reads_over_the_frame_rather_than_replacing_it(qtbot):
    tile = InFlightTile(_item(status="running", frame=_png_bytes()))
    qtbot.addWidget(tile)

    assert not tile._image.pixmap().isNull(), (
        "a stage written in place of the frame hid the frame the user came to watch")
    assert tile._run.scrim.text() == "Generating…"
    assert tile._run.scrim.geometry().intersects(tile._image.geometry())


def test_item_type_icon_shows_only_when_the_item_names_a_type(qtbot):
    plain = InFlightTile(_item())
    qtbot.addWidget(plain)
    assert plain.findChildren(ItemTypeIcon) == []
    typed = InFlightTile(_item(item_type="video"))
    qtbot.addWidget(typed)
    assert len(typed.findChildren(ItemTypeIcon)) == 1


def test_clicking_the_tile_emits_its_key(qtbot):
    tile = InFlightTile(_item(key="job-7"))
    qtbot.addWidget(tile)
    with qtbot.waitSignal(tile.clicked) as sig:
        qtbot.mouseClick(tile, Qt.MouseButton.LeftButton)
    assert sig.args == ["job-7"]


def test_update_item_refreshes_caption_frame_and_stage_in_place(qtbot):
    tile = InFlightTile(_item(status="queued"))
    qtbot.addWidget(tile)
    assert tile._run.scrim.text() == "Queued…"

    tile.update_item(_item(caption="new caption", status="running", frame=_png_bytes()))
    assert tile._caption.text() == "new caption"
    assert tile._run.scrim.text() == "Generating…"
    assert not tile._image.pixmap().isNull()


def test_tile_names_another_apps_hold_instead_of_a_bare_queued(qtbot):
    tile = InFlightTile(_item(status="queued", foreign_ahead=job_names(2)))
    qtbot.addWidget(tile)
    assert tile.toolTip() == "job 0\njob 1"
    assert said_by(tile._run.scrim) == "Waiting on 2 jobs from another app", (
        "a bare Queued is the mystery: queued after what? Another app's jobs are the part nothing "
        "else in this app explains")


CLEAR_OF_A_ROLLOVER = 0.5


def test_a_video_waiting_out_the_minute_after_an_image_counts_down_to_its_start(qtbot):
    tile = InFlightTile(_item(status="queued", starts_at=time.monotonic() + 42 + CLEAR_OF_A_ROLLOVER))
    qtbot.addWidget(tile)
    assert tile._run.scrim.text() == "Starts in 0:43"


def test_the_countdown_advances_between_polls(qtbot):
    tile = InFlightTile(_item(status="queued", starts_at=time.monotonic() + 42 + CLEAR_OF_A_ROLLOVER))
    qtbot.addWidget(tile)

    tile._run.item.starts_at -= 3
    tile._run.tick.timeout.emit()
    assert tile._run.scrim.text() == "Starts in 0:40"
    assert tile._run.tick.isActive()


def test_a_queue_of_the_users_own_jobs_says_nothing_extra(qtbot):
    tile = InFlightTile(_item(status="queued", foreign_ahead=()))
    qtbot.addWidget(tile)
    assert tile._run.scrim.text() == "Queued…", (
        "a wait on the user's own queue is no mystery")


def test_the_bar_carries_the_percentage_and_the_clock(qtbot):
    tile = InFlightTile(_item(status="running", progress=(10, 20),
                              started_at=time.time() - 90.5, typical_seconds=725.0))
    qtbot.addWidget(tile)
    assert tile._run.bar.caption().startswith("50% · "), (
        "a percentage that lived only in the Job Queue left the tile and the queue each telling half "
        "of one story")
    assert tile._run.bar.caption() == "50% · ~6:02 left", (
        "a tile takes the compact reading, how far along and how much longer, as the Job Queue "
        "does")
    assert (tile._run.bar.value(), tile._run.bar.maximum()) == (10, 20)


def test_a_job_comfyui_has_not_started_leaves_the_bar_blank_and_sweeping(qtbot):
    tile = InFlightTile(_item(status="queued", started_at=None, typical_seconds=724.0))
    qtbot.addWidget(tile)
    assert tile._run.bar.caption() == "", (
        "an unstarted job's wait is the Job Queue's to explain, not a zero counting up over a bar that "
        "has not moved")
    assert tile._run.bar.maximum() == 0
    assert not tile._run.tick.isActive(), (
        "ticking a clock that cannot change would only redraw the same line")


def test_the_clock_advances_between_polls(qtbot):
    tile = InFlightTile(_item(status="running", started_at=time.time() - 5.5,
                              typical_seconds=100.0))
    qtbot.addWidget(tile)
    assert tile._run.bar.caption() == "~1:34 left"

    tile._run.item.reading.started_at -= 3
    tile._run.tick.timeout.emit()
    assert tile._run.bar.caption() == "~1:31 left"


def test_the_bar_sits_on_the_frame_between_its_bottom_corners(qtbot):
    tile = InFlightTile(_item(status="running", job_kind="Image"))
    qtbot.addWidget(tile)
    frame, bar = tile._image.geometry(), tile._run.bar.geometry()

    assert frame.contains(bar), (
        "the bar rides over the frame, taking no row of its own, so the thumbnail keeps the height a "
        "finished tile's has")
    assert bar.top() > frame.center().y()
    for icon in (tile._controls._trash, tile._controls._enhance_button):
        assert not icon.geometry().intersects(bar), (
            "the trash and the enhance button keep the frame's lower corners, as on an enhancing image")


def test_the_bar_reads_cancel_while_the_cursor_is_over_it(qtbot):
    tile = InFlightTile(_item(status="running", progress=(10, 20), cancel=lambda: None))
    qtbot.addWidget(tile)
    progress = tile._run.bar.text()

    QApplication.sendEvent(tile._run.bar, QEnterEvent(QPointF(), QPointF(), QPointF()))
    assert tile._run.bar.text() == "Cancel"
    assert (tile._run.bar.value(), tile._run.bar.maximum()) == (10, 20), (
        "only the words change; the blue bar goes on showing the run")

    QApplication.sendEvent(tile._run.bar, QEvent(QEvent.Type.Leave))
    assert tile._run.bar.text() == progress != "Cancel"


def test_a_click_on_the_bar_cancels_the_item(qtbot):
    canceled = []
    tile = InFlightTile(_item(status="queued", cancel=lambda: canceled.append(True)))
    qtbot.addWidget(tile)
    opened = []
    tile.clicked.connect(opened.append)

    qtbot.mouseClick(tile._run.bar, Qt.MouseButton.LeftButton)

    wait_until(lambda: canceled == [True], pump=QApplication.processEvents)
    assert opened == [], "the press cancels and does not also open the item"


def test_a_run_that_cannot_be_canceled_keeps_its_progress_text_under_the_cursor(qtbot):
    tile = InFlightTile(_item(status="running", progress=(10, 20)))
    qtbot.addWidget(tile)
    progress = tile._run.bar.text()

    QApplication.sendEvent(tile._run.bar, QEnterEvent(QPointF(), QPointF(), QPointF()))
    assert tile._run.bar.text() == progress != "Cancel"


def test_an_image_on_its_way_offers_its_favorite_trash_and_enhance_icons(qtbot):
    tile = InFlightTile(_item(key="p9", job_kind="Image", enhanceable=True))
    qtbot.addWidget(tile)
    pressed = []
    tile.control_triggered.connect(lambda key, action: pressed.append((key, action)))

    for icon in tile._controls.buttons():
        assert not icon.isHidden()
        icon.click()

    assert pressed == [("p9", "star"), ("p9", "trash"), ("p9", "enhance")]


def test_a_favorited_item_on_its_way_wears_a_full_star(qtbot):
    tile = InFlightTile(_item(job_kind="Video"))
    qtbot.addWidget(tile)
    tile.update_item(_item(job_kind="Video", favorite=True))
    assert tile._controls._star.toolTip() == "Unfavorite this item"
    assert tile._controls._enhance_button.isHidden()


def test_an_image_on_its_way_with_an_enhancement_asked_for_blinks_its_plus(qtbot):
    tile = InFlightTile(_item(job_kind="Image", enhanceable=True, enhance_queued=True))
    qtbot.addWidget(tile)
    assert tile._controls._blink.isActive()


def test_an_enhancement_on_its_way_offers_no_corner_icons(qtbot):
    tile = InFlightTile(_item(job_kind="Enhance"))
    qtbot.addWidget(tile)
    assert all(icon.isHidden() for icon in tile._controls.buttons()), (
        "an enhancement is no item of its own, so there is nothing to favorite or trash")





def _source_file(tmp_path):
    path = tmp_path / "asked_of.png"
    Image.new("RGB", (32, 24), (40, 160, 80)).save(path)
    return str(path)


def test_a_queued_run_stands_what_it_came_from_behind_the_wait(qtbot, tmp_path):
    tile = InFlightTile(_item(status="queued", source_file=_source_file(tmp_path)))
    qtbot.addWidget(tile)

    assert not tile._image.pixmap().isNull(), (
        "a line of queued runs is otherwise a line of identical blank plates")


def test_a_run_that_came_from_nothing_keeps_its_plain_plate(qtbot):
    tile = InFlightTile(_item(status="queued", source_file=None))
    qtbot.addWidget(tile)

    assert tile._image.pixmap().isNull(), (
        "no stand-in thumbnail would be a true one: a queued image with nothing behind it does look "
        "like every other")


def test_the_run_s_own_frame_replaces_what_it_came_from(qtbot, tmp_path):
    backdrop = InFlightTile(_item(status="queued", source_file=_source_file(tmp_path)))
    qtbot.addWidget(backdrop)
    standing_in = backdrop._image.pixmap().toImage()

    backdrop.update_item(_item(status="running", frame=_png_bytes(),
                               source_file=_source_file(tmp_path)))

    assert backdrop._image.pixmap().toImage() != standing_in


def test_right_click_requests_a_menu_for_this_tile(qtbot):
    tile = InFlightTile(_item(status="running"))
    qtbot.addWidget(tile)
    received = []
    tile.context_requested.connect(lambda key, pos: received.append(key))
    assert tile.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu, (
        "only under this policy is the signal emitted below what a right-click on the tile raises")

    tile.customContextMenuRequested.emit(QPoint(5, 5))

    assert received == ["p1"], (
        "the tile is the one thing in a collection standing for its run, so the run's menu opens from it")


def test_the_bar_is_drawn_over_the_scrim_it_sits_on(qtbot):
    tile = InFlightTile(_item(status="running", frame=_png_bytes()))
    qtbot.addWidget(tile)

    order = tile._run.bar.parentWidget().children()
    assert order.index(tile._run.bar) > order.index(tile._run.scrim), (
        "the scrim raises itself over everything each time it covers the frame, the bar included")


def test_a_tile_brought_up_to_date_still_wears_one_item_type_icon(qtbot):
    tile = InFlightTile(_item(item_type="video"))
    qtbot.addWidget(tile)

    tile.update_item(_item(item_type="video", status="running"))

    assert len(tile.findChildren(ItemTypeIcon)) == 1, (
        "a job's kind is fixed, so the icon is placed once when the tile is made")


def test_a_picked_tile_wears_the_look_of_a_picked_item(qtbot):
    tile = InFlightTile(_item(status="running"))
    qtbot.addWidget(tile)

    tile.set_selected(True)
    assert tile.property(SELECTED) is True
    tile.set_selected(False)
    assert tile.property(SELECTED) is False


def test_the_bar_offers_the_next_seed_on_a_populating_folders_tile(qtbot):
    tile = InFlightTile(_item(status="running", populating=True, cancel=lambda: None))
    qtbot.addWidget(tile)

    assert tile._run.bar.toolTip() == cancel_tooltip(True)


def test_the_log_says_where_each_image_on_a_tile_came_from(qtbot, tmp_path, caplog):
    source = _source_file(tmp_path)
    caplog.set_level("INFO", logger="origenerator.gui.run_over_thumbnail")

    tile = InFlightTile(_item(key="run-a", status="queued", source_file=source))
    qtbot.addWidget(tile)
    tile.update_item(_item(key="run-a", status="running", frame=_png_bytes(), source_file=source))

    assert [record.getMessage() for record in caplog.records] == [
        f"Tile of run-a shows a blurred {source}",
        "Tile of run-a shows its own preview frame",
    ]


def test_a_video_being_made_plays_as_a_loop_on_its_tile(qtbot):
    tile = InFlightTile(_item(status="running", frame=moving_frame([(220, 20, 20), (20, 20, 220)])))
    qtbot.addWidget(tile)

    assert what_plays_in(tile._image).state() == QMovie.MovieState.Running


def test_a_tile_whose_frame_goes_stops_the_loop_it_was_playing(qtbot, tmp_path):
    Image.new("RGB", (8, 8), (30, 90, 30)).save(tmp_path / "source.png")
    tile = InFlightTile(_item(status="running", frame=moving_frame([(220, 20, 20), (20, 20, 220)])))
    qtbot.addWidget(tile)

    tile.update_item(_item(status="queued", source_file=str(tmp_path / "source.png")))

    assert what_plays_in(tile._image) is None
    assert not tile._image.pixmap().isNull()
