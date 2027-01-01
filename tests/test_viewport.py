from __future__ import annotations

import gc
from io import BytesIO
from unittest.mock import MagicMock, call

import numpy as np
import pytest
from app_support.black_margins import ShownPart
from funestra.osr2_beat import FlickShowing
from PIL import Image
from PySide6.QtCore import SIGNAL, QEvent, QPoint, QPointF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QHideEvent, QImage, QMouseEvent, QMovie, QResizeEvent, QShowEvent
from PySide6.QtMultimedia import QMediaMetaData, QMediaPlayer, QVideoFrame
from PySide6.QtWidgets import QApplication, QWidget

from origenerator.fun_time_mode import FunestraChannel
from origenerator.gui import (
    corner_buttons,
    drag_thumbnail,
    flick_frames,
    icons,
    inline_gallery,
    omnipause,
    viewport,
)
from origenerator.gui.combination import Combination
from origenerator.gui.drag_thumbnail import THUMBNAIL_MAX
from origenerator.gui.frame_files import FrameFiles
from origenerator.gui.funestra_playhead import FunestraPlayhead
from origenerator.gui.funestra_slideshow import FunestraSlideshow, Playing, Seat
from origenerator.gui.generation_drag import GENERATION_MIME
from origenerator.gui.viewport import Viewport
from origenerator.media import MediaType, ShownFile
from tests.drawn_on_the_graphics_card import drawn_on_the_graphics_card
from tests.funscript_files import script_a_video
from tests.heard_drags import HeardDrags
from tests.library_items import item_place
from tests.media_files import write_mp4
from tests.moving_previews import moving_frame
from tests.slideshow_support import stop_the_poll_to_tick_by_hand


def _scripted_video(tmp_path, name="clip.mp4"):
    video = item_place(tmp_path, "originals", name)
    script_a_video(video)
    return video


def _make_png(path):
    Image.new("RGB", (32, 24), (10, 120, 200)).save(path, "PNG")
    return path


def _make_tall_png(path):
    Image.new("RGB", (24, 60), (10, 120, 200)).save(path, "PNG")
    return path


def _animated_webp(path):
    frames = [Image.new("RGB", (32, 24), c) for c in ((255, 0, 0), (0, 255, 0))]
    frames[0].save(path, format="WEBP", save_all=True,
                   append_images=frames[1:], duration=100, loop=0)
    return path


def _png_bytes():
    buf = BytesIO()
    Image.new("RGB", (32, 24), (10, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


def _make_animated_gif(path):
    frames = [Image.new("RGB", (16, 12), (i * 60, 0, 0)) for i in range(3)]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=80, loop=0)
    return path


@pytest.fixture
def make_preview(qtbot):
    # The real Qt Multimedia backend deadlocks at session shutdown once a player has started
    def _make(**kwargs):
        w = Viewport(player=MagicMock(), make_player=lambda _parent: MagicMock(), **kwargs)
        qtbot.addWidget(w)
        return w

    return _make


def test_preview_starts_with_placeholder(make_preview):
    w = make_preview()
    assert w.is_showing_video() is False
    assert w._image_label.pixmap().isNull()


def test_player_accessor_exposes_the_media_player(make_preview):
    w = make_preview()
    assert w.player() is w._player


def test_show_image_displays_scaled_pixmap(make_preview, tmp_path):
    w = make_preview()
    w._image_label.resize(200, 150)
    w.show_image(_make_png(tmp_path / "p.png"))
    pm = w._image_label.pixmap()
    assert not pm.isNull()
    assert pm.width() <= 200
    assert pm.height() <= 150
    assert w.is_showing_video() is False


def test_show_image_fits_the_pane_without_clipping(qtbot, tmp_path):
    w = Viewport(player=MagicMock())
    qtbot.addWidget(w)
    w._image_label.resize(400, 300)
    w.show_image(_make_tall_png(tmp_path / "tall.png"))
    pm = w._image_label.pixmap()
    assert pm.width() <= 400
    assert pm.height() <= 300
    assert pm.width() == 400 or pm.height() == 300
    assert (pm.width(), pm.height()) == (120, 300), (
        "a tall image whose aspect ratio does not match a wide pane: a correct fit touches the "
        "short edges and leaves the long ones letterboxed")


def test_image_refits_when_the_pane_grows(qtbot, tmp_path):
    w = Viewport(player=MagicMock())
    qtbot.addWidget(w)
    w._image_label.resize(80, 240)
    w.show_image(_make_tall_png(tmp_path / "tall.png"))
    old = w._image_label.size()
    w._image_label.resize(600, 500)
    QApplication.sendEvent(w._image_label, QResizeEvent(QSize(600, 500), old))
    pm = w._image_label.pixmap()
    assert pm.width() <= 600
    assert pm.height() <= 500
    assert pm.width() == 600 or pm.height() == 500


def test_show_image_stops_any_playing_video(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w._player.stop.assert_called()


def test_show_video_sets_source_and_plays(make_preview, tmp_path):
    w = make_preview()
    vid = tmp_path / "clip.mp4"
    w.show_video(vid)
    assert w.is_showing_video() is True
    w._player.setSource.assert_called_once_with(QUrl.fromLocalFile(str(vid)))
    w._player.play.assert_called_once()


def test_clear_resets_to_placeholder(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w.clear()
    assert w.is_showing_video() is False
    assert w._image_label.pixmap().isNull()
    w._player.stop.assert_called()


def test_moving_off_a_clip_releases_it_so_its_next_showing_reads_it_afresh(make_preview, tmp_path):
    w = make_preview()
    w.show_video(tmp_path / "broken.mp4")

    w.show_image(_make_png(tmp_path / "next.png"))

    w._player.setSource.assert_called_with(QUrl())


def test_clear_releases_the_video_file(make_preview, tmp_path):
    w = make_preview()
    w.show_video(tmp_path / "clip.mp4")
    w.clear()
    w._player.setSource.assert_called_with(QUrl())


def test_release_media_drops_the_file_it_is_showing(make_preview, tmp_path):
    w = make_preview()
    video = tmp_path / "clip.mp4"
    w.show_video(video)

    w.release_media([video])

    assert not w.is_showing_any([video])
    w._player.setSource.assert_called_with(QUrl())


def test_release_media_leaves_a_pane_showing_something_else_alone(make_preview, tmp_path):
    w = make_preview()
    kept = tmp_path / "kept.mp4"
    w.show_video(kept)

    w.release_media([tmp_path / "doomed.mp4"])

    assert w.is_showing_any([kept])


def test_release_media_matches_the_same_file_spelled_differently(make_preview, tmp_path):
    w = make_preview()
    video = tmp_path / "clip.mp4"
    w.show_video(video)

    w.release_media([tmp_path / "sub" / ".." / "clip.mp4"])

    assert not w.is_showing_any([video])


def test_release_media_reaches_a_fullscreen_view_of_the_file(make_preview, tmp_path):
    w = make_preview()
    video = tmp_path / "clip.mp4"
    w.show_video(video)
    w._fullscreen = MagicMock()

    w.release_media([video])

    w._fullscreen.release_media.assert_called_once_with([video])


def test_release_media_lets_go_of_an_animated_image_before_it_returns(make_preview, tmp_path):
    w = make_preview()
    animation = _animated_webp(tmp_path / "loop.webp")
    w.show_image(animation)

    w.release_media([animation])

    animation.rename(tmp_path / "moved.webp")


def test_a_video_plays_with_no_sound_output_at_all(make_preview, tmp_path):
    w = make_preview()

    w.show_video(tmp_path / "clip.mp4")
    w.release_player()

    assert [c for c in w._player.method_calls if c[0] == "setAudioOutput"] == []




def test_show_media_routes_to_video(make_preview, tmp_path):
    w = make_preview()
    w.show_media(tmp_path / "c.mp4", "video")
    assert w.is_showing_video() is True
    w._player.play.assert_called_once()


def test_show_media_routes_to_image(make_preview, tmp_path):
    w = make_preview()
    w.show_media(_make_png(tmp_path / "p.png"), "image")
    assert w.is_showing_video() is False
    w._player.play.assert_not_called()


def test_show_image_animates_animated_file(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_animated_gif(tmp_path / "loop.gif"))
    assert w._image_label.movie() is not None
    assert w.is_showing_video() is False


def test_an_animated_preview_is_fitted_into_the_pane_without_being_stretched(
        make_preview, tmp_path):
    w = make_preview()
    w._image_label.resize(200, 200)

    w.show_image(_make_animated_gif(tmp_path / "loop.gif"))

    assert w._image_label.movie().scaledSize() == QSize(200, 150)


def test_the_media_size_is_the_items_own_not_the_size_it_is_drawn_at(make_preview, tmp_path):
    w = make_preview()
    w._image_label.resize(200, 200)

    w.show_image(_make_png(tmp_path / "p.png"))

    assert w.media_size() == (32, 24), (
        "a caller lays out around the item, so its size is read off the unscaled image, "
        "never off the pane it is fitted into")


def test_a_video_or_animation_shown_into_a_frozen_room_opens_held(make_preview, tmp_path):
    w = make_preview()
    omnipause.freeze(True)

    w.show_video(tmp_path / "video.mp4")
    assert _told_last(w._player) == "pause", (
        "every new video starts playing, so each one shown in a frozen room asks the room and "
        "is held")
    w.show_image(_make_animated_gif(tmp_path / "loop.gif"))
    assert w._image_label.movie().state() == QMovie.MovieState.Paused, (
        "every new animation starts playing, so each one shown in a frozen room asks the room "
        "and is held")


def _told_last(player):
    return [name for name, *_ in player.method_calls if name in ("play", "pause")][-1]


def test_a_video_or_animation_already_showing_is_held_when_the_room_freezes(make_preview, tmp_path):
    playing_a_video = make_preview()
    playing_a_video.show_video(tmp_path / "video.mp4")
    playing_an_animation = make_preview()
    playing_an_animation.show_image(_make_animated_gif(tmp_path / "loop.gif"))

    omnipause.freeze(True)

    assert _told_last(playing_a_video._player) == "pause", (
        "the pane joins the room as it is built, so a video it is already playing is held "
        "when the room freezes")
    assert playing_an_animation._image_label.movie().state() == QMovie.MovieState.Paused, (
        "the pane joins the room as it is built, so an animation it is already playing is "
        "held when the room freezes")


def test_show_static_image_uses_no_movie(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    assert w._image_label.movie() is None
    assert not w._image_label.pixmap().isNull()


def test_switching_from_animation_to_static_stops_movie(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_animated_gif(tmp_path / "loop.gif"))
    movie = w._image_label.movie()
    w.show_image(_make_png(tmp_path / "p.png"))
    assert w._image_label.movie() is None
    assert movie.state().name == "NotRunning"


def test_clear_stops_animation(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_animated_gif(tmp_path / "loop.gif"))
    w.clear()
    assert w._image_label.movie() is None


def test_show_frame_displays_image_from_bytes(make_preview):
    w = make_preview()
    w._image_label.resize(200, 150)
    w.show_frame(_png_bytes())
    assert not w._image_label.pixmap().isNull()
    assert w.is_showing_video() is False


def test_show_frame_stops_any_playing_video(make_preview, tmp_path):
    w = make_preview()
    w.show_video(tmp_path / "clip.mp4")
    w.show_frame(_png_bytes())
    assert w.is_showing_video() is False
    w._player.stop.assert_called()


def test_the_frames_that_follow_a_live_frame_leave_the_player_alone(make_preview, tmp_path):
    w = make_preview()
    w.show_video(tmp_path / "clip.mp4")
    w.show_frame(_png_bytes())
    w._player.reset_mock()

    w.show_frame(_png_bytes())

    assert w._player.method_calls == [], (
        "the first live frame stopped the player and let go of its file; the frames after it, "
        "several a second, find it stopped")


def test_show_frame_ignores_undecodable_bytes(make_preview):
    w = make_preview()
    w.show_frame(b"not an image")
    assert w._image_label.pixmap().isNull()


def test_a_truncated_frame_leaves_what_is_on_screen_as_it_was(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w.set_message("modified")
    shown = w._image_label.pixmap().cacheKey()

    w.show_frame(b"not an image")

    assert w._image_label.pixmap().cacheKey() == shown
    assert w._message.text() == "modified"
    assert not w._message.isHidden(), (
        "a frame is decoded before the pane is put down, so one that does not decode leaves "
        "the screen as it was")


def test_the_video_on_screen_is_named_by_the_run_it_came_from(make_preview, tmp_path):
    w = make_preview()
    w.show_video(tmp_path / "clip.mp4", "alpha-1")
    assert w.video_on_screen() == "alpha-1"


def test_an_image_or_the_frames_of_a_run_still_going_are_no_video_on_screen(
        make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"), "alpha-1")
    assert w.video_on_screen() is None

    w.show_video(tmp_path / "clip.mp4", "alpha-1")
    w.show_frame(_png_bytes())
    assert w.video_on_screen() is None


def test_a_video_loops(make_preview):
    w = make_preview()
    w._player.setLoops.assert_called_with(QMediaPlayer.Loops.Infinite)














def _arm(preview):
    built = []

    def make(media, generation):
        slideshow = _FakeSlideshow(media, generation=generation)
        built.append(slideshow)
        return slideshow

    preview.set_fullscreen_factory(make)
    return built


def test_double_click_opens_fullscreen_on_the_shown_generation(make_preview, tmp_path):
    w = make_preview()
    built = _arm(w)
    png = _make_png(tmp_path / "p.png")
    w.show_image(png, "gen1")

    _double_click(w)

    assert (built[0].media, built[0].generation) == ((png, "image"), "gen1")
    assert w._fullscreen is built[0]


def test_a_pane_with_nothing_wired_opens_nothing(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    assert w.open_fullscreen() is None


def test_open_fullscreen_is_a_no_op_without_media(make_preview):
    w = make_preview()
    _arm(w)
    assert w.open_fullscreen() is None


def test_a_plain_message_opens_nothing(make_preview):
    w = make_preview()
    _arm(w)
    w.show_message("Nothing to show")
    assert w.open_fullscreen() is None










class _FakeSlideshow:
    def __init__(self, media, *, generation=None):
        self.media = media
        self.generation = generation
        self._showing = True

    def is_showing(self):
        return self._showing

    def close(self):
        self._showing = False


@pytest.fixture
def live_preview(make_preview):
    preview = make_preview()
    _arm(preview)
    return preview


def test_a_live_frame_opens_fullscreen_over_the_generation(live_preview):
    live_preview.show_frame(_png_bytes())

    win = live_preview.open_fullscreen()

    assert win is not None
    assert win.media is None


def test_fullscreen_opens_over_the_wait_before_the_first_frame(live_preview):
    live_preview.show_message("Waiting for preview…", live=True)
    win = live_preview.open_fullscreen()
    assert win is not None
    assert win.media is None


def _slideshow_on_a_sessions_funestra(tmp_path):
    channel = FunestraChannel(
        playlist=tmp_path / "landscape.tsv",
        command_file=tmp_path / "landscape_cmd.txt",
        status_file=tmp_path / "landscape_status.txt",
        hud_file=tmp_path / "origenerator_landscape_hud.json")
    slideshow = FunestraSlideshow(
        Playing([(str(tmp_path / "a.png"), "image", "id-a")]),
        Seat("landscape", channel, FrameFiles(tmp_path / "frames")))
    stop_the_poll_to_tick_by_hand(slideshow)
    return slideshow


def test_a_pane_whose_item_went_to_a_sessions_funestra_goes_on_taking_runs_and_files(
        make_preview, tmp_path):
    slideshow = _slideshow_on_a_sessions_funestra(tmp_path)
    preview = make_preview()
    preview.set_fullscreen_factory(lambda media, generation: slideshow)
    preview.show_image(_make_png(tmp_path / "a.png"))
    assert preview.open_fullscreen() is slideshow
    handed_over = slideshow.channel.command_file.read_text(encoding="utf-8")

    preview.show_frame(_png_bytes())
    preview.show_image(_make_png(tmp_path / "landed.png"))

    assert not preview._image_label.pixmap().isNull()
    assert slideshow.channel.command_file.read_text(encoding="utf-8") == handed_over


def _scrubber_preview(qtbot):
    player = MagicMock()
    player.position.return_value = 0
    w = Viewport(player=player, show_scrubber=True)
    qtbot.addWidget(w)
    return w


def test_no_timeline_unless_opted_in(make_preview, tmp_path):
    w = make_preview()
    assert w._scrubber is None
    w.show_video(_scripted_video(tmp_path))


def test_a_scripted_video_fills_its_timeline_with_the_motion(qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    w.show_video(_scripted_video(tmp_path))
    assert w._scrubber._actions
    assert not w._scrubber.isHidden()


def test_the_corners_keep_off_the_timeline_while_a_videos_size_is_unknown(qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    w.resize(320, 480)
    w.show()
    w.show_video(_scripted_video(tmp_path))
    w.set_actions("gen-1")
    w.layout().activate()
    scrubber_top = w._scrubber.geometry().top()
    assert not w._scrubber.isHidden()
    assert scrubber_top > 0
    assert w.media_rect().bottomLeft().y() < scrubber_top
    assert all(b.geometry().bottomLeft().y() < scrubber_top
               for b in w._controls.buttons())


def test_the_cursor_follows_playback_position(qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    w.show_video(_scripted_video(tmp_path))
    follow = w._player.positionChanged.connect.call_args.args[0]
    follow(1500)
    assert w._scrubber._position == 1500
    w._player.position.return_value = 0
    w.show_video(_scripted_video(tmp_path, name="next.mp4"))
    assert w._scrubber._position == 0


def test_the_timeline_takes_the_videos_length_from_the_player(qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    w.show_video(_scripted_video(tmp_path))
    length = w._player.durationChanged.connect.call_args.args[0]
    length(4000)
    assert w._scrubber._duration == 4000


def test_the_timeline_keeps_the_length_of_a_video_shown_again_which_the_player_says_only_once(
        qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    video = _scripted_video(tmp_path)
    w.show_video(video)
    w._player.durationChanged.connect.call_args.args[0](4000)

    w.show_video(video)

    assert w._scrubber._duration == 4000


def test_the_cursor_stays_where_a_paused_video_is_when_the_tab_shows_it_again(qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    video = _scripted_video(tmp_path)
    w.show_video(video)
    w._player.durationChanged.connect.call_args.args[0](4000)
    w._player.positionChanged.connect.call_args.args[0](1500)
    w._player.position.return_value = 1500

    w.show_video(video)

    assert (w._scrubber._duration, w._scrubber._position) == (4000, 1500)


def test_a_click_on_the_timeline_jumps_the_video_to_that_moment(qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    w.resize(320, 480)
    w.show()
    w.show_video(_scripted_video(tmp_path))
    w.layout().activate()
    w._player.durationChanged.connect.call_args.args[0](4000)
    scrubber = w._scrubber

    qtbot.mousePress(scrubber, Qt.MouseButton.LeftButton,
                     pos=QPoint(scrubber.width() // 2, scrubber.height() // 2))

    assert w._player.setPosition.call_args_list == [call(2000)]


@pytest.mark.parametrize("playing", [True, False])
def test_a_drag_on_the_timeline_holds_the_video_and_letting_go_puts_it_back_as_it_was(
        qtbot, tmp_path, playing):
    w = _scrubber_preview(qtbot)
    w.show_video(_scripted_video(tmp_path))
    w._player.isPlaying.return_value = playing
    w._player.reset_mock(return_value=False)

    w._scrubber.held.emit(True)
    held = _pauses_and_plays(w._player)
    w._scrubber.held.emit(False)

    assert held == [call.pause()]
    assert _pauses_and_plays(w._player) == [call.pause()] + ([call.play()] if playing else [])


def _pauses_and_plays(player):
    return [made for made in player.method_calls if made in (call.pause(), call.play())]


def test_the_corners_follow_the_item_when_the_timeline_takes_its_room(qtbot, tmp_path):
    player = MagicMock()
    player.metaData.return_value.value.side_effect = (
        lambda key: QSize(480, 864) if key == QMediaMetaData.Key.Resolution else None)
    w = Viewport(player=player, show_scrubber=True)
    qtbot.addWidget(w)
    w.resize(320, 480)
    w.show()
    w.layout().activate()
    w.show_video(_scripted_video(tmp_path))
    w.set_actions("gen-1")
    w.layout().activate()
    scrubber_top = w._scrubber.geometry().top()
    assert not w._scrubber.isHidden()
    assert scrubber_top > 0
    assert w.media_rect().bottomLeft().y() < scrubber_top
    assert all(b.geometry().bottomLeft().y() < scrubber_top
               for b in w._controls.buttons())


def test_the_corners_move_to_the_item_once_a_videos_resolution_arrives(qtbot, tmp_path):
    known = {}
    player = MagicMock()
    player.metaData.return_value.value.side_effect = known.get
    w = Viewport(player=player, show_scrubber=True)
    qtbot.addWidget(w)
    w.resize(480, 320)
    w.show()
    w.layout().activate()
    w.show_video(_scripted_video(tmp_path))
    w.set_actions("gen-1")
    w.layout().activate()
    over_the_whole_pane = [b.geometry() for b in w._controls.buttons()]
    the_resolution_arrived = player.metaDataChanged.connect.call_args.args[0]

    known[QMediaMetaData.Key.Resolution] = QSize(480, 864)
    the_resolution_arrived()

    assert w.media_rect().width() < w.width()
    assert [b.geometry() for b in w._controls.buttons()] != over_the_whole_pane, (
        "until a video's resolution arrives the item can only be taken for the whole pane, so "
        "the corners are placed again when it does")
    assert all(w.media_rect().contains(b.geometry()) for b in w._controls.buttons()
               if not b.isHidden())


def test_a_video_says_its_geometry_once_its_resolution_arrives(qtbot, tmp_path):
    known = {}
    player = MagicMock()
    player.metaData.return_value.value.side_effect = known.get
    w = Viewport(player=player, show_scrubber=True)
    qtbot.addWidget(w)
    w.show_video(_scripted_video(tmp_path))
    the_resolution_arrived = player.metaDataChanged.connect.call_args.args[0]
    told = []
    w.media_resized.connect(lambda: told.append(w.media_size()))

    known[QMediaMetaData.Key.Resolution] = QSize(480, 864)
    the_resolution_arrived()

    assert told == [(480, 864)], (
        "a Generate tab in Fun Time stands a portrait item beside its settings, so a video has "
        "to say what geometry it is")


def test_a_video_without_a_funscript_still_gets_its_timeline(qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    w.show_video(tmp_path / "unscripted.mp4")
    assert not w._scrubber._actions
    assert not w._scrubber.isHidden()


def test_showing_an_image_takes_the_timeline_away(qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    w.show_video(_scripted_video(tmp_path))
    w.show_image(_make_png(tmp_path / "p.png"))
    assert w._scrubber.isHidden()


def test_clearing_takes_the_timeline_away(qtbot, tmp_path):
    w = _scrubber_preview(qtbot)
    w.show_video(_scripted_video(tmp_path))
    w.clear()
    assert w._scrubber.isHidden()


@pytest.fixture
def drags(monkeypatch):
    started = []

    class _Drag:
        def __init__(self, _source):
            self.mime = None
            self.pixmap = None
            started.append(self)

        def setMimeData(self, mime):
            self.mime = mime

        def setPixmap(self, pixmap):
            self.pixmap = pixmap

        def exec(self, *args, **kwargs):
            return None

    monkeypatch.setattr(drag_thumbnail, "QDrag", _Drag)
    return started


def _press(w, x=0, y=0, button=Qt.MouseButton.LeftButton):
    w.mousePressEvent(QMouseEvent(
        QEvent.Type.MouseButtonPress, QPointF(x, y), QPointF(x, y),
        button, button, Qt.KeyboardModifier.NoModifier,
    ))


def _double_click(w):
    w.mouseDoubleClickEvent(QMouseEvent(
        QEvent.Type.MouseButtonDblClick, QPointF(0, 0), QPointF(0, 0),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    ))


def _move(w, x, y, button=Qt.MouseButton.LeftButton):
    w.mouseMoveEvent(QMouseEvent(
        QEvent.Type.MouseMove, QPointF(x, y), QPointF(x, y),
        Qt.MouseButton.NoButton, button, Qt.KeyboardModifier.NoModifier,
    ))


def _drag_out(w):
    _press(w, 0, 0)
    _move(w, 200, 200)


@pytest.mark.parametrize("transient", [
    lambda w: w.show_frame(_png_bytes()),
    lambda w: w.show_message("Waiting…"),
    lambda w: w.clear(),
    lambda w: w.show_combination(Combination()),
])
def test_a_transient_view_disarms_the_drag(make_preview, transient, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"), "gen1")
    transient(w)
    assert w._generation is None


def test_dragging_the_armed_preview_carries_its_generation(make_preview, tmp_path, drags):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"), "gen1")
    heard = HeardDrags()

    _drag_out(w)

    assert heard.generations() == ["gen1"], (
        "a drag needs only something to carry, so it is armed without the row the corners act on")
    assert heard.ended == 1
    (drag,) = drags
    assert bytes(drag.mime.data(GENERATION_MIME)).decode() == "gen1"


def test_a_dragged_still_trails_a_thumbnail_not_the_whole_pane(
        qtbot, make_preview, tmp_path, drags):
    w = make_preview()
    w.show()
    w.resize(600, 480)
    qtbot.waitUntil(lambda: w._image_label.width() > THUMBNAIL_MAX)
    w.show_image(_make_png(tmp_path / "p.png"), "gen1")

    shown = w._image_label.pixmap()
    assert max(shown.width(), shown.height()) > THUMBNAIL_MAX

    _drag_out(w)

    (drag,) = drags
    assert max(drag.pixmap.width(), drag.pixmap.height()) == THUMBNAIL_MAX


def test_a_dragged_animation_trails_the_frame_it_is_on(make_preview, tmp_path, drags):
    w = make_preview()
    w.show_image(_animated_webp(tmp_path / "a.webp"), "gen1")

    _drag_out(w)

    (drag,) = drags
    assert w._image_label.pixmap().isNull()
    assert not drag.pixmap.isNull()


def test_a_dragged_video_trails_the_frame_on_screen(make_preview, tmp_path, drags):
    w = make_preview()
    w.show_video(tmp_path / "clip.mp4", "gen1")
    frame = QImage(160, 120, QImage.Format.Format_RGB32)
    frame.fill(0x2288FF)
    w._video.video_sink().setVideoFrame(QVideoFrame(frame))

    _drag_out(w)

    (drag,) = drags
    assert drag.pixmap is not None
    assert not drag.pixmap.isNull()
    assert max(drag.pixmap.width(), drag.pixmap.height()) == THUMBNAIL_MAX


def test_a_video_with_no_frame_yet_drags_bare(make_preview, tmp_path, drags):
    w = make_preview()
    w.show_video(tmp_path / "clip.mp4", "gen1")
    heard = HeardDrags()

    _drag_out(w)

    (drag,) = drags
    assert heard.generations() == ["gen1"]
    assert drag.pixmap is None


def test_a_press_held_while_the_preview_is_disarmed_drags_once_it_is_armed_again(
        make_preview, tmp_path, drags):
    w = make_preview()
    image = _make_png(tmp_path / "p.png")
    w.show_image(image, "gen1")
    _press(w, 0, 0)
    w.show_frame(_png_bytes())
    _move(w, 200, 200)

    w.show_image(image, "gen1")
    _move(w, 210, 210)

    assert len(drags) == 1, (
        "a caller refuses for its own reason before asking the gesture, since the gesture "
        "forgets a press it says yes to, so the press is still waiting if the reason goes away")


def test_an_unarmed_preview_does_not_drag(make_preview, tmp_path, drags):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    heard = HeardDrags()

    _drag_out(w)

    assert heard.started == []
    assert drags == []


def test_a_small_move_is_a_click_not_a_drag(make_preview, tmp_path, drags):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"), "gen1")

    _press(w, 0, 0)
    _move(w, 2, 2)

    assert drags == []


def test_a_playing_video_is_drawn_in_the_preview_itself(tmp_path):
    assert drawn_on_the_graphics_card("the_middle_of_a_playing_video", tmp_path) == QColor("red")


def test_a_message_leaves_the_video_under_it_as_it_was(tmp_path):
    assert drawn_on_the_graphics_card(
        "the_middle_of_a_video_under_a_message", tmp_path) == QColor("red")


def test_a_message_leaves_the_image_under_it_as_it_was(make_preview, tmp_path):
    w = make_preview()
    w.resize(320, 240)
    path = tmp_path / "red.png"
    Image.new("RGB", (64, 36), (255, 0, 0)).save(path, "PNG")
    w.show_image(path)

    w.set_message("(not yet generated with modifications)")

    shot = w._media_host.grab().toImage()
    assert shot.pixelColor(shot.width() // 2, shot.height() // 2) == QColor("red")


def test_a_preview_starts_with_no_message(make_preview):
    w = make_preview()
    assert w._message.isHidden()


def test_a_message_says_its_piece(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))

    w.set_message("(not yet generated with modifications)")

    assert not w._message.isHidden()
    assert w._message.text() == "(not yet generated with modifications)"


def test_a_message_already_up_is_not_raised_again(make_preview, tmp_path, monkeypatch):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w.set_message("modified")
    raised = []
    monkeypatch.setattr(w, "_raise_message", lambda: raised.append("again"))

    w.set_message("modified")

    assert raised == [], "already saying exactly this: it is not raised again mid-typing"


def test_the_plate_sits_in_the_top_left_corner_clear_of_both_edges(make_preview, tmp_path):
    w = make_preview()
    w._media_host.resize(300, 200)
    w.show_image(_make_png(tmp_path / "p.png"))

    w.set_message("modified")

    assert 0 < w._message.x() < w._media_host.width() // 2
    assert 0 < w._message.y() < w._media_host.height() // 2
    assert w._message.width() <= w._media_host.width()


def test_clearing_the_message_takes_it_away(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w.set_message("modified")

    w.set_message(None)

    assert w._message.isHidden()


@pytest.mark.parametrize("show", [
    lambda w, tmp: w.show_image(_make_png(tmp / "q.png")),
    lambda w, tmp: w.show_video(tmp / "clip.mp4"),
    lambda w, tmp: w.show_frame(_png_bytes()),
    lambda w, tmp: w.show_message("Waiting for preview…"),
    lambda w, tmp: w.clear(),
    lambda w, tmp: w.show_combination(Combination(_make_png(tmp / "c.png"))),
])
def test_a_new_view_drops_the_message_about_the_last_one(make_preview, tmp_path, show):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w.set_message("modified")

    show(w, tmp_path)

    assert w._message.isHidden()


def test_frames_of_the_item_itself_leave_the_message_up(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w.set_message("modified")

    w.show_frame(_png_bytes(), enhancing=True)

    assert not w._message.isHidden()
    assert w._message.text() == "modified"


def test_a_kept_message_rides_over_the_frame_that_lands_under_it(make_preview, tmp_path):
    w = make_preview()
    # A QStackedLayout does nothing when told to show the page it is already showing.
    w.show_video(tmp_path / "clip.mp4")
    w.set_message("modified")

    w.show_frame(_png_bytes(), enhancing=True)

    order = w._media_host.children()
    assert order.index(w._message) > order.index(w._image_label)


def test_narrowing_the_pane_wraps_the_plate_to_fit_inside_it(make_preview, tmp_path):
    w = make_preview()
    w._media_host.resize(600, 200)
    w.show_image(_make_png(tmp_path / "p.png"))
    w.set_message("(not yet generated with modifications)")
    old = w._image_label.size()

    w._media_host.resize(120, 200)
    w._image_label.resize(120, 200)
    QApplication.sendEvent(w._image_label, QResizeEvent(QSize(120, 200), old))

    assert w._message.x() + w._message.width() <= w._media_host.width()



def test_a_combination_shows_the_pair_instead_of_the_placeholder(make_preview, tmp_path):
    w = make_preview()
    frame = _make_png(tmp_path / "frame.png")
    video = _animated_webp(tmp_path / "source.webp")

    w.show_combination(Combination(frame, video))

    assert w._stack.currentWidget() is w._combination
    assert not w._combination.image_label.pixmap().isNull()
    assert not w._combination.plus_label.isHidden()


def test_the_source_video_half_of_a_combination_loops_in_gray(make_preview, tmp_path):
    w = make_preview()
    w.show()
    w.resize(400, 200)

    w.show_combination(Combination(_make_png(tmp_path / "frame.png"),
                                   _animated_webp(tmp_path / "source.webp")))

    color = w._combination.video_label.pixmap().toImage().pixelColor(1, 1)
    assert color.red() == color.green() == color.blue()


def test_a_combination_with_no_source_video_shows_the_frame_alone(make_preview, tmp_path):
    w = make_preview()

    w.show_combination(Combination(_make_png(tmp_path / "frame.png")))

    assert w._stack.currentWidget() is w._combination
    assert w._combination.plus_label.isHidden()
    assert w._combination.video_label.isHidden()


@pytest.mark.parametrize("edited", [False, True])
def test_the_clip_stands_in_parentheses_once_its_prompt_was_edited(make_preview, tmp_path,
                                                                   edited):
    w = make_preview()

    w.show_combination(Combination(_make_png(tmp_path / "frame.png"),
                                   _animated_webp(tmp_path / "source.webp"), edited))

    parens = (w._combination.open_paren_label, w._combination.close_paren_label)
    assert [label.isHidden() for label in parens] == [not edited, not edited]


@pytest.mark.parametrize("edited", [False, True])
def test_the_pair_asks_for_no_more_width_than_its_pane_has(qtbot, tmp_path, edited):
    host = QWidget()
    qtbot.addWidget(host)
    host.setFixedSize(440, 320)
    w = Viewport(player=MagicMock(), parent=host)
    w.setGeometry(0, 0, 440, 320)
    host.show()

    w.show_combination(Combination(_make_png(tmp_path / "frame.png"),
                                   _animated_webp(tmp_path / "source.webp"), edited))
    view = w._combination
    view.layout().activate()

    assert view.layout().minimumSize().width() <= view.width()


def test_a_frame_with_no_clip_beside_it_has_nothing_to_enclose(make_preview, tmp_path):
    w = make_preview()

    w.show_combination(Combination(_make_png(tmp_path / "frame.png"), None, True))

    assert w._combination.open_paren_label.isHidden()
    assert w._combination.close_paren_label.isHidden()


def test_an_edit_marked_on_the_pair_on_screen_encloses_its_clip_without_restarting_it(
        make_preview, tmp_path):
    w = make_preview()
    w.show_combination(Combination(_make_png(tmp_path / "frame.png"),
                                   _animated_webp(tmp_path / "source.webp")))
    looping = w._combination._movie

    w.mark_prompt_edited(True)

    assert not w._combination.open_paren_label.isHidden()
    assert not w._combination.close_paren_label.isHidden()
    assert w._combination._movie is looping


def test_showing_anything_else_puts_the_combination_down(make_preview, tmp_path):
    w = make_preview()
    w.show_combination(Combination(_make_png(tmp_path / "frame.png"),
                                   _animated_webp(tmp_path / "source.webp")))

    w.show_image(_make_png(tmp_path / "later.png"))

    assert w._stack.currentWidget() is w._image_label
    assert w._combination._movie is None

def _corners(w):
    return w._controls.buttons()


def test_an_armed_preview_wears_the_same_corners_a_thumbnail_does(make_preview,
                                                                  tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))

    w.set_actions("p1", favorite=True, enhance=icons.ENHANCE_HELD)

    assert all(not b.isHidden() for b in _corners(w)), (
        "the corners need only a row to act on, so they are armed without anything to drag")


def test_a_new_item_takes_the_last_one_s_corners_away(make_preview, tmp_path):
    w = make_preview()
    w.set_actions("p1", favorite=True, enhance=None)

    w.show_image(_make_png(tmp_path / "other.png"))

    assert w._actions_id is None
    assert all(b.isHidden() for b in _corners(w))


def test_a_running_generation_has_no_corners_to_press(make_preview):
    w = make_preview()
    w.set_actions("p1", favorite=False, enhance=None)

    w.show_frame(_png_bytes())

    assert w._actions_id is None
    assert all(b.isHidden() for b in _corners(w))


def test_a_corner_of_the_preview_names_the_generation_it_is_about(make_preview,
                                                                  tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w.set_actions("p1", favorite=False, enhance=None)
    fired = []
    w.action_triggered.connect(lambda pid, action: fired.append((pid, action)))

    _corners(w)[0].click()

    assert fired == [("p1", corner_buttons.STAR)]


def test_right_clicking_the_item_asks_for_its_menu(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w.set_actions("p1", favorite=False, enhance=None)
    asked = []
    w.context_requested.connect(lambda pid, pos: asked.append(pid))

    w.customContextMenuRequested.emit(QPoint(5, 5))

    assert asked == ["p1"], (
        "the right-click menu needs only a row to act on, so it is armed without anything to drag")


def test_right_clicking_an_unarmed_preview_asks_for_nothing(make_preview):
    w = make_preview()
    asked = []
    w.context_requested.connect(lambda pid, pos: asked.append(pid))

    w.customContextMenuRequested.emit(QPoint(5, 5))

    assert asked == []


def test_the_corners_follow_the_item_rather_than_the_pane(make_preview, tmp_path):
    w = make_preview()
    w.resize(400, 300)
    w._image_label.resize(400, 300)
    w.show_image(_make_tall_png(tmp_path / "tall.png"))
    w.set_actions("p1", favorite=True, enhance=None)

    area = w.media_rect()
    assert area.width() < w.width()
    assert area.contains(_corners(w)[0].geometry())



def _pane_holding_everything(w, tmp_path):
    w.show_image(_animated_webp(tmp_path / "held.webp"), "held")
    w.set_message("no longer what these settings would make")
    w.set_actions("held", favorite=True, enhance=None)
    w._player.reset_mock()
    return w


def test_showing_an_image_puts_down_all_the_pane_was_holding(make_preview, tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)

    path = _make_png(tmp_path / "next.png")
    w.show_image(path)

    assert w._player.stop.called
    assert w._message.isHidden()
    assert w._actions_id is None
    assert w._media == (path, "image")
    assert w._live is False
    assert w._movie is None
    assert w._generation is None


def test_showing_a_video_puts_down_all_the_pane_was_holding(make_preview, tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)

    path = tmp_path / "clip.mp4"
    w.show_video(path)

    assert not w._player.stop.called
    assert w._message.isHidden()
    assert w._actions_id is None
    assert w._media == (path, "video")
    assert w._live is False
    assert w._movie is None
    assert w._generation is None


def test_showing_a_live_frame_puts_down_all_the_pane_was_holding(make_preview,
                                                                 tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)

    data = _png_bytes()
    w.show_frame(data)

    assert w._player.stop.called
    assert w._message.isHidden()
    assert w._actions_id is None
    assert w._media is None
    assert w._live is True
    assert w._movie is None
    assert w._generation is None


def test_showing_a_combination_puts_down_all_the_pane_was_holding(make_preview,
                                                                  tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)

    w.show_combination(Combination(_make_png(tmp_path / "frame.png")))

    assert w._player.stop.called
    assert w._message.isHidden()
    assert w._actions_id is None
    assert w._media is None
    assert w._live is False
    assert w._movie is None
    assert w._generation is None


def test_showing_a_message_puts_down_all_the_pane_was_holding(make_preview,
                                                              tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)

    w.show_message("Waiting for preview…")

    assert w._player.stop.called
    assert w._message.isHidden()
    assert w._actions_id is None
    assert w._media is None
    assert w._live is False
    assert w._movie is None
    assert w._generation is None


def test_a_message_marked_live_leaves_the_pane_following_the_run(make_preview,
                                                                 tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)

    w.show_message("Generating…", live=True)

    assert w._live is True


def test_frames_of_the_item_itself_keep_the_message_they_are_about(make_preview,
                                                                  tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)

    w.show_frame(_png_bytes(), enhancing=True)

    assert not w._message.isHidden(), (
        "frames of an enhancement of the item on screen are the coming state of that item, so "
        "its message is as true of them and stays; cleared by each frame and put back by each "
        "keystroke, it would flicker at the rate the run streams while the form is typed in")


def test_frames_of_the_item_itself_keep_its_corners(make_preview, tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)
    star, trash, _plus = _corners(w)

    w.show_frame(_png_bytes(), enhancing=True)

    assert w.actions_id() == "held", (
        "frames of an enhancement of the item on screen are the coming state of that item, so "
        "its corners are as true of them and stay")
    assert not star.isHidden()
    assert not trash.isHidden()


def test_showing_a_folder_puts_down_all_the_pane_was_holding(make_preview,
                                                             tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)

    w.show_folder([ShownFile(str(_make_png(tmp_path / "wall.png")), MediaType.IMAGE)])

    assert w._player.stop.called
    assert w._message.isHidden()
    assert w._actions_id is None
    assert w._media is None
    assert w._live is False
    assert w._movie is None
    assert w._generation is None


def test_the_corners_over_a_folder_have_no_generation_to_fire_at(make_preview,
                                                                 tmp_path):
    w = _pane_holding_everything(make_preview(), tmp_path)
    fired = []
    w.action_triggered.connect(lambda pid, action: fired.append((pid, action)))

    w.show_folder([ShownFile(str(_make_png(tmp_path / "wall.png")), MediaType.IMAGE)])
    w._on_control("trash")

    assert fired == []
    assert all(b.isHidden() for b in _corners(w))


def test_the_player_is_torn_down_before_the_surface_it_renders_to(qapp):
    # Qt destroys a widget's children in the order they were parented; the real player must be parented before the video surface it renders to

    w = Viewport()
    assert w._player.parent() is w, (
        "only a player the pane makes itself is its child, so a handed-in one says nothing "
        "about the order the pane's children are taken down in")
    order = []
    w._player.destroyed.connect(lambda *_: order.append("player"))
    w._video.destroyed.connect(lambda *_: order.append("surface"))

    del w
    gc.collect()

    assert order == ["player", "surface"]


def test_only_a_player_the_pane_made_itself_is_released_as_the_app_quits(qapp, qtbot):
    gc.collect()
    before = qapp.receivers(SIGNAL("aboutToQuit()"))
    qtbot.addWidget(Viewport(player=MagicMock()))
    with_a_handed_in_player = qapp.receivers(SIGNAL("aboutToQuit()"))
    own = Viewport()
    with_its_own_too = qapp.receivers(SIGNAL("aboutToQuit()"))
    del own
    gc.collect()

    assert (with_a_handed_in_player - before, with_its_own_too - with_a_handed_in_player) == (0, 1), (
        "a handed-in player never touches Windows Media Foundation, so only the pane's own "
        "player is released as the app quits")


def test_releasing_the_player_detaches_it_from_the_pane(make_preview):
    w = make_preview()
    p = w._player

    w.release_player()

    assert p.method_calls[-3:] == [
        call.stop(),
        call.setSource(QUrl()),
        call.setVideoOutput(None),
    ]


def test_a_folder_shown_fills_the_inline_gallery(make_preview, tmp_path, monkeypatch):
    read_later = []
    monkeypatch.setattr(inline_gallery, "run_off_thread",
                        lambda work, done, *, owner: read_later.append((work, done)))
    w = make_preview()

    w.show_folder([ShownFile(str(_make_png(tmp_path / "wall.png")), MediaType.IMAGE)])
    _finish(read_later)

    assert w._inline_gallery.count() == 1, (
        "the pane is put down before the inline gallery is laid out, because putting it down "
        "clears the inline gallery")


def test_a_video_behind_another_tab_is_held_and_plays_again_once_in_front(make_preview, tmp_path):
    w = make_preview()
    w.show_video(tmp_path / "video.mp4")

    w.set_behind(True)
    assert _told_last(w._player) == "pause", (
        "a video nobody can see is decoded for nothing, beside the Funestras' own")
    w.set_behind(False)
    assert _told_last(w._player) == "play"


def test_a_video_shown_or_let_go_by_the_room_while_behind_stays_held(make_preview, tmp_path):
    w = make_preview()
    w.set_behind(True)

    w.show_video(tmp_path / "video.mp4")
    assert _told_last(w._player) == "pause"
    omnipause.freeze(True)
    omnipause.freeze(False)
    assert _told_last(w._player) == "pause"


def test_a_video_in_a_frozen_room_stays_held_when_its_tab_comes_to_the_front(make_preview, tmp_path):
    w = make_preview()
    w.show_video(tmp_path / "video.mp4")
    w.set_behind(True)
    omnipause.freeze(True)

    w.set_behind(False)

    assert _told_last(w._player) == "pause"


def test_an_image_behind_another_tab_asks_the_player_nothing(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_png(tmp_path / "p.png"))
    w._player.reset_mock()

    w.set_behind(True)
    w.set_behind(False)

    assert _pauses_and_plays(w._player) == []


@pytest.fixture
def decodes_held(monkeypatch):
    held = []
    monkeypatch.setattr(viewport, "run_off_thread",
                        lambda work, done, *, owner: held.append((work, done)))
    return held


def _finish(held, *, last_asked_first=False):
    for work, done in reversed(held) if last_asked_first else list(held):
        done(work())
    held.clear()


def test_an_image_is_decoded_off_the_window_thread_and_shown_once_it_is_ready(
        make_preview, tmp_path, decodes_held):
    w = make_preview()
    w._image_label.resize(200, 200)

    w.show_image(_make_png(tmp_path / "p.png"))
    assert len(decodes_held) == 1, (
        "a full-size image takes a tenth of a second and more to decode, which the window "
        "would spend frozen")
    assert w._image_label.pixmap().isNull()
    assert w.media_size() == (32, 24), "its size is read off the file's header at once"

    _finish(decodes_held)
    assert w._image_label.pixmap().size() == QSize(200, 150)


def test_an_image_stepped_past_before_it_was_decoded_never_shows(make_preview, tmp_path,
                                                                 decodes_held):
    w = make_preview()
    w._image_label.resize(200, 200)
    w.show_image(_make_tall_png(tmp_path / "passed.png"))

    w.show_image(_make_png(tmp_path / "landed.png"))
    _finish(decodes_held, last_asked_first=True)

    assert w._image_label.pixmap().size() == QSize(200, 150)


def test_a_video_stepped_off_stays_on_screen_until_the_image_after_it_is_decoded(
        make_preview, tmp_path, decodes_held):
    w = make_preview()
    w._image_label.resize(200, 200)
    w.show_video(tmp_path / "clip.mp4", "gen1")
    frame = QImage(160, 120, QImage.Format.Format_RGB32)
    frame.fill(QColor(0, 200, 0))
    w._video.video_sink().setVideoFrame(QVideoFrame(frame))

    w.show_image(_make_png(tmp_path / "p.png"))

    still = w._image_label.pixmap().toImage()
    assert still.pixelColor(still.width() // 2, still.height() // 2) == QColor(0, 200, 0), (
        "the window used to stand still on the video's last frame while the image decoded, "
        "so a blank pane in its place would be new")
    _finish(decodes_held)
    shown = w._image_label.pixmap().toImage()
    assert shown.pixelColor(shown.width() // 2, shown.height() // 2) == QColor(10, 120, 200)


def test_a_hidden_window_holds_its_video_and_plays_it_on_when_shown_again(qtbot, tmp_path):
    window = QWidget()
    qtbot.addWidget(window)
    player = MagicMock()
    w = Viewport(window, player=player)
    window.show()
    w.show_video(tmp_path / "clip.mp4")

    QApplication.sendEvent(window, QHideEvent())
    assert _told_last(player) == "pause", (
        "a video nobody can see is decoded for nothing, beside the Funestras' own; Core is "
        "hidden while a Fun Time session shows the Random Faves Browser")
    QApplication.sendEvent(window, QShowEvent())
    assert _told_last(player) == "play"


def test_whatever_the_pane_shows_next_lets_go_of_the_videos_of_the_folder_it_showed(
        make_preview, tmp_path):
    w = make_preview()
    w.show_folder([ShownFile(str(write_mp4(tmp_path / "one.mp4")), MediaType.VIDEO)])

    w.show_message("Every video already has its actions.")

    assert w._inline_gallery.count() == 0


def test_letting_go_of_the_player_at_quitting_lets_go_of_the_folders_videos_too(
        make_preview, tmp_path):
    w = make_preview()
    w.show_folder([ShownFile(str(write_mp4(tmp_path / "one.mp4")), MediaType.VIDEO)])

    w.release_player()

    assert w._inline_gallery.count() == 0


def test_a_redrawn_image_shows_at_once_without_its_file_being_read(make_preview, tmp_path,
                                                                    decodes_held):
    w = make_preview()
    w._image_label.resize(200, 200)
    not_written_yet = tmp_path / "enhanced.png"

    w.show_redrawn(not_written_yet, QImage(32, 24, QImage.Format.Format_RGB888))

    assert decodes_held == [], (
        "a switched fix is on the screen before its file is written, so there is no file to read")
    assert w._image_label.pixmap().size() == QSize(200, 150)
    assert w.media_size() == (32, 24)
    assert w.is_showing_any([not_written_yet])


class _KnownMargins:
    def __init__(self, shown_parts=None):
        self.shown_parts = dict(shown_parts or {})
        self.asked_to_measure = []

    def shown_part(self, video):
        return self.shown_parts.get(video)

    def measure_later(self, video, then=None):
        self.asked_to_measure.append((video, then))


def _landscape_preview(qtbot, zoom):
    player = MagicMock()
    player.metaData.return_value.value.side_effect = (
        lambda key: QSize(640, 480) if key == QMediaMetaData.Key.Resolution else None)
    w = Viewport(player=player, zoom=zoom)
    qtbot.addWidget(w)
    w.resize(400, 400)
    w.show()
    w.layout().activate()
    return w


def test_a_video_no_model_made_is_shown_zoomed_past_the_black_margins_drawn_into_it(qtbot, tmp_path):
    video = tmp_path / "video one.mp4"
    w = _landscape_preview(qtbot, _KnownMargins({video: ShownPart(480, 480, 80, 0)}))

    w.show_video(video, past_black_margins=True)

    drawn = w.media_rect()
    assert drawn.width() == drawn.height(), (
        "the square image inside a 4:3 frame with black at its sides fills the square pane")
    assert w._video.rootObject().scale() == pytest.approx(4 / 3)
    assert w.media_size() == (480, 480), "a Generate tab places an item by the shape it shows"


def test_a_video_a_model_made_is_neither_zoomed_nor_measured(qtbot, tmp_path):
    video = tmp_path / "video one.mp4"
    zoom = _KnownMargins({video: ShownPart(480, 480, 80, 0)})
    w = _landscape_preview(qtbot, zoom)

    w.show_video(video)

    assert w._video.rootObject().scale() == 1
    assert zoom.asked_to_measure == []


def test_a_video_no_model_made_whose_margins_are_unknown_is_measured_for_next_time_and_never_zoomed_while_it_plays(
        qtbot, tmp_path):
    video = tmp_path / "video one.mp4"
    zoom = _KnownMargins()
    w = _landscape_preview(qtbot, zoom)

    w.show_video(video, past_black_margins=True)

    assert zoom.asked_to_measure == [(video, None)], "nothing waits on the measurement to zoom partway through"
    assert w._video.rootObject().scale() == 1


def test_an_image_shown_after_a_zoomed_video_leaves_the_video_unzoomed(qtbot, tmp_path):
    video = tmp_path / "video one.mp4"
    w = _landscape_preview(qtbot, _KnownMargins({video: ShownPart(480, 480, 80, 0)}))
    w.show_video(video, past_black_margins=True)

    w.show_image(_make_png(tmp_path / "p.png"))

    assert w._video.rootObject().scale() == 1


def _paused_by_clicks(w):
    asked = []
    w.set_pause_or_play(lambda: asked.append("pause or play"))
    return asked


def test_a_click_on_a_shown_item_pauses_or_plays_like_a_click_on_a_slideshow(make_preview, tmp_path):
    w = make_preview()
    asked = _paused_by_clicks(w)
    w.show_image(_make_png(tmp_path / "p.png"), "gen1")

    _press(w)

    assert asked == ["pause or play"]


def test_a_right_click_opens_the_menu_without_pausing(make_preview, tmp_path):
    w = make_preview()
    asked = _paused_by_clicks(w)
    w.show_image(_make_png(tmp_path / "p.png"), "gen1")

    _press(w, button=Qt.MouseButton.RightButton)

    assert asked == []


def test_a_double_click_opens_the_slideshow_and_leaves_the_pause_as_it_was(make_preview, tmp_path):
    w = make_preview()
    built = _arm(w)
    asked = _paused_by_clicks(w)
    w.show_image(_make_png(tmp_path / "p.png"), "gen1")

    _press(w)
    _double_click(w)

    assert asked == ["pause or play", "pause or play"]
    assert w._fullscreen is built[0]


def test_dragging_an_item_out_leaves_the_pause_as_it_was(make_preview, tmp_path, drags):
    w = make_preview()
    asked = _paused_by_clicks(w)
    w.show_image(_make_png(tmp_path / "p.png"), "gen1")

    _drag_out(w)

    assert asked == ["pause or play", "pause or play"]


class _ASlideshow:
    genau = None

    def __init__(self, *, position_ms: int = 1_700, paused: bool = False) -> None:
        self.playhead = FunestraPlayhead(lambda: 100.0)
        self.says(position_ms=position_ms, paused=paused)
        self.scrubs: list = []

    def says(self, *, position_ms: int, paused: bool = False) -> None:
        self.playhead.heard({"position_ms": str(position_ms), "read_at": "100.0",
                             "paused": str(int(paused)), "speed": "1.0"})

    def scrub_to_ms(self, ms: int) -> None:
        self.scrubs.append(ms)

    def scrub_done(self) -> None:
        self.scrubs.append("done")


def _viewport_beside(qtbot, tmp_path, slideshow, *, shows="id-a", duration=5_000):
    w = _scrubber_preview(qtbot)
    w._player.duration.return_value = duration
    w._player.playbackRate.return_value = 1.0
    w.follow(lambda prompt_id: slideshow if prompt_id == "id-a" else None)
    w.show_video(_scripted_video(tmp_path), shows)
    return w


def test_a_video_shown_while_a_slideshow_plays_it_goes_where_the_slideshow_has_it(qtbot, tmp_path):
    w = _viewport_beside(qtbot, tmp_path, _ASlideshow())

    w._player.setPosition.assert_called_once_with(1_700)


def test_a_video_no_slideshow_plays_plays_by_itself(qtbot, tmp_path):
    w = _viewport_beside(qtbot, tmp_path, _ASlideshow(), shows="id-b")

    w._player.setPosition.assert_not_called()


def test_a_video_opening_beside_a_slideshow_goes_where_it_is_once_it_is_open(qtbot, tmp_path):
    w = _viewport_beside(qtbot, tmp_path, _ASlideshow(), duration=0)
    before_it_opened = w._player.setPosition.call_count

    w._player.duration.return_value = 5_000
    for heard in w._player.durationChanged.connect.call_args_list:
        heard.args[0](5_000)

    assert before_it_opened == 0
    w._player.setPosition.assert_called_once_with(1_700)


def test_a_video_is_kept_where_the_slideshow_has_it_while_it_shows(qtbot, tmp_path):
    slideshow = _ASlideshow()
    w = _viewport_beside(qtbot, tmp_path, slideshow)
    w._player.reset_mock()
    w._player.position.return_value = 1_700

    slideshow.says(position_ms=4_000)
    w._step._timer.timeout.emit()

    w._player.setPosition.assert_called_once_with(4_000)


def test_a_video_pauses_and_plays_with_the_slideshow(qtbot, tmp_path):
    slideshow = _ASlideshow()
    w = _viewport_beside(qtbot, tmp_path, slideshow)
    w._player.reset_mock()

    slideshow.says(position_ms=1_700, paused=True)
    w._step.keep()
    w._step.keep()
    paused = _pauses_and_plays(w._player)
    slideshow.says(position_ms=1_700)
    w._step.keep()

    assert paused == [call.pause()]
    assert _pauses_and_plays(w._player) == [call.pause(), call.play()]


def test_a_viewport_behind_another_tab_asks_no_slideshow(qtbot, tmp_path):
    w = _viewport_beside(qtbot, tmp_path, _ASlideshow())
    w.set_behind(True)
    w._player.reset_mock()

    w._step.keep()

    assert w._player.method_calls == []


def test_a_drag_on_the_timeline_moves_the_slideshows_video_too(qtbot, tmp_path):
    slideshow = _ASlideshow()
    w = _viewport_beside(qtbot, tmp_path, slideshow)

    w._scrubber.held.emit(True)
    w._scrubber.scrubbed.emit(900)
    w._player.reset_mock()
    w._step.keep()
    while_held = list(w._player.method_calls)
    w._scrubber.held.emit(False)

    assert (slideshow.scrubs, while_held) == ([900, "done"], [])


def test_a_drag_cut_short_by_another_item_lets_the_slideshows_video_go(qtbot, tmp_path):
    slideshow = _ASlideshow()
    w = _viewport_beside(qtbot, tmp_path, slideshow)
    w._scrubber.held.emit(True)
    w._scrubber.scrubbed.emit(900)

    w.show_image(_make_png(tmp_path / "p.png"))

    assert slideshow.scrubs == [900, "done"]


class _GenauWithAFlick:
    playhead = None

    def __init__(self) -> None:
        self.frame = 2
        self.scrubs: list = []

    @property
    def genau(self):
        return self

    def showing(self) -> FlickShowing:
        return FlickShowing("C:/flicks/flick one.mp4", self.frame, 8, 4.0, False)

    def scrub_to_ms(self, ms: int) -> None:
        self.scrubs.append(ms)

    def scrub_done(self) -> None:
        self.scrubs.append("done")


@pytest.fixture
def beside_genau(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(flick_frames, "load_flick_frames", lambda _flick, *, longest_side: [
        np.full((4, 6, 3), 10 * index, dtype=np.uint8) for index in range(8)])

    def build(genau):
        w = _viewport_beside(qtbot, tmp_path, genau)
        w._step.keep()
        return w
    return build


def _frame_drawn(w) -> int:
    return w._video.current_frame().pixelColor(2, 2).red() // 10


def test_a_flick_genau_plays_is_drawn_frame_for_frame_with_the_player_paused(beside_genau):
    genau = _GenauWithAFlick()
    w = beside_genau(genau)
    at_first, paused = _frame_drawn(w), _pauses_and_plays(w._player)[-1]

    genau.frame = 5
    w._step._frames.draw_what_genau_shows()

    assert (at_first, _frame_drawn(w), paused) == (2, 5, call.pause())


def test_the_cursor_is_at_the_frame_of_the_flick_genau_shows(beside_genau):
    w = beside_genau(_GenauWithAFlick())

    assert w._scrubber._position == 500


def test_a_drag_on_the_timeline_of_a_flick_moves_genau_and_leaves_the_player_alone(beside_genau):
    genau = _GenauWithAFlick()
    w = beside_genau(genau)
    w._player.reset_mock()

    w._scrubber.held.emit(True)
    w._scrubber.scrubbed.emit(1_500)
    drawn = _frame_drawn(w)
    w._scrubber.held.emit(False)

    assert (genau.scrubs, drawn) == ([1_500, "done"], 6)
    w._player.setPosition.assert_not_called()


def test_a_flick_genau_leaves_plays_on_by_itself_from_the_frame_it_had(beside_genau):
    w = beside_genau(_GenauWithAFlick())
    w._player.reset_mock()

    w.follow(lambda _prompt_id: None)
    w._step.keep()

    w._player.setPosition.assert_called_once_with(500)
    assert _pauses_and_plays(w._player)[-1] == call.play()


def test_a_viewport_letting_go_of_its_player_stops_following_genau(beside_genau):
    genau = _GenauWithAFlick()
    w = beside_genau(genau)

    w.release_player()

    assert (w._step._frames.in_step, w._step._timer.isActive()) == (False, False)


def test_a_video_being_made_plays_as_a_loop_that_goes_on_from_step_to_step(make_preview):
    w = make_preview()
    w._image_label.resize(200, 150)
    w.show_frame(moving_frame([(220, 20, 20), (20, 200, 20), (20, 20, 220)], size=(40, 30)))
    assert w._image_label.movie().scaledSize() == QSize(200, 150)
    w._image_label.movie().jumpToNextFrame()

    w.show_frame(moving_frame([(20, 20, 220), (20, 200, 20), (220, 20, 20)], size=(40, 30)))

    assert w._image_label.movie().currentFrameNumber() == 1
    assert w._image_label.movie().state() == QMovie.MovieState.Running


def test_a_preview_begun_after_another_videos_starts_at_its_beginning(make_preview, tmp_path):
    w = make_preview()
    w.show_image(_make_animated_gif(tmp_path / "loop.gif"))
    w._image_label.movie().jumpToNextFrame()

    w.show_frame(moving_frame([(20, 20, 220), (20, 200, 20), (220, 20, 20)]))

    assert w._image_label.movie().currentFrameNumber() == 0
