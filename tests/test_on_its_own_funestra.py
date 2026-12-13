from __future__ import annotations

import threading
from io import BytesIO
from pathlib import Path
from typing import NamedTuple

import pytest
from app_support.funscript import read_actions
from app_support.threading_utils import wait_until
from funestra.drive_layout import TRACE_SAMPLES
from funestra.hud_placement import HudCorner
from funestra.hud_title import LATEST_LABEL
from funestra.messages import MessageWriter
from funestra.modes import MainMode, MessageLevel
from funestra.off_the_loop import AtOnce
from funestra.osr2_visualizer import (
    DRIVEN_BY_FUNSCRIPT,
    DRIVEN_BY_ROBOT_HAND,
    DriveHud,
    drive_text,
)
from funestra.said_to_either_app import SAVE_FLICK
from funestra.satellite_hud import parse_hud
from funestra.session_quit import SESSION_QUIT
from funestra.volume import VolumeHud
from PIL import Image
from PySide6.QtCore import QCoreApplication, QRect, Qt
from PySide6.QtGui import QKeyEvent
from shared_ui.colors import GREEN, RED, TEXT_PRIMARY, YELLOW
from shared_ui.icons import icon_then_text
from shared_ui.message_shape import (
    ERROR,
    FAVORITE,
    HEARD_MARK,
    MESSAGE_TOP_MARGIN,
    WARNING,
    time_to_read_ms,
)
from shared_ui.message_window import MessageWindow
from shared_ui.testing import appending_to

from origenerator import script_on_the_funestra
from origenerator.gui import on_its_own_funestra
from origenerator.gui.funestra_slideshow import Playing
from origenerator.gui.hud_nav_map import NavMapNeighbors, NavMapRow
from origenerator.gui.inflight import InFlightItem, RunReading
from origenerator.gui.on_its_own_funestra import HudWear, PlayerOnItsOwnFunestra
from origenerator.gui.slideshow_clip_seconds import SlideshowClipSeconds
from origenerator.gui.slideshow_wiring import HudFacts, SlideshowActions
from origenerator.script_on_the_funestra import DriveScripts
from origenerator.slideshow import LIVE, Slide, SlideshowFilters, in_order
from tests.funscript_files import back_and_forth_actions, write_funscript
from tests.marked_words import words
from tests.motion_doubles import FakeMotion
from tests.own_funestra_support import VIEWPORT, EachTime
from tests.own_funestra_support import standalone as _standalone
from tests.slideshow_hud_support import (
    button_on_screen,
    speaker_on_screen,
    thumbnail_on_screen,
)
from tests.slideshow_support import (
    ahead,
    deleting_through_the_gallery,
    slides_named,
    stop_the_poll_to_tick_by_hand,
)

_ITEMS = [("a.png", "image"), ("b.mp4", "video"), ("c.png", "image")]


def _png(path):
    Image.new("RGB", (16, 16), (20, 80, 160)).save(path, "PNG")
    return str(path)


def _png_bytes(color=(10, 120, 200)):
    buf = BytesIO()
    Image.new("RGB", (32, 24), color).save(buf, "PNG")
    return buf.getvalue()


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _view(qtbot, items=_ITEMS, **kw):
    kw.setdefault("shuffle", lambda order: None)
    kw.setdefault("clock", _Clock())
    view = _standalone(items, **_wired(kw))
    stop_the_poll_to_tick_by_hand(view.slideshow)
    return view


def _settle(view):
    view.slideshow.tick()
    view.slideshow.tick()


def _engine(view):
    return view.engine if view.funestra is not None else None


def _media_on_screen(view) -> str:
    engine = _engine(view)
    if view.slideshow._frame_on_funestra is not None or engine.idle or engine.on_screen is None:
        return ""
    return str(engine.on_screen)


def _video_up(view) -> bool:
    return view.slideshow._video_on_screen() is not None


def _the_slideshow_follows_the_funestra(view):
    view.tick_the_funestra()
    view.tick_the_funestra()
    _settle(view)


def _runs_out(view):
    _engine(view).run_out()
    _the_slideshow_follows_the_funestra(view)


def _time_passes(view, seconds: float):
    view._clock.now += seconds
    _the_slideshow_follows_the_funestra(view)


def _will_move_on(view) -> bool:
    return not view._paused and not view.slideshow.locked and not view.slideshow._holds()


def _wired(kw: dict) -> dict:
    facts = {k: kw.pop(k) for k in ("order_label", "enhancing")
             if k in kw}
    if facts:
        kw["hud"] = HudFacts(**facts)
    acts = {k[3:]: kw.pop(k) for k in list(kw) if k.startswith("on_")}
    if "library_favorites" in kw:
        acts["is_favorite"] = set(kw.pop("library_favorites")).__contains__
    if "library_enhanced" in kw:
        acts["is_enhanced"] = kw.pop("library_enhanced").__contains__
    if acts:
        kw["actions"] = SlideshowActions(**acts)
    return kw


def _named(tmp_path, *names):
    return [(_png(tmp_path / f"{name}.png"), "image", name, None) for name in names]


def test_the_enhanced_switch_narrows_the_pass_and_keeps_the_slide_showing(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b", "c"), library_enhanced={"b", "c"})
    view.slideshow.slideshow_step(1)
    _settle(view)
    assert view.slideshow._set.playlist.current()[2] == "b"

    assert view.slideshow.set_enhanced_filter(True) is True

    assert view.slideshow.hud_enhanced_filter is True
    assert [item[2] for item in view.slideshow._set.playlist._items] == ["b", "c"]
    assert view.slideshow._set.playlist.current()[2] == "b"

    assert view.slideshow.set_enhanced_filter(False) is True
    assert view.slideshow.hud_enhanced_filter is False
    assert len(view.slideshow._set.playlist) == 3
    assert view.slideshow._set.playlist.current()[2] == "b", (
        "a switch is a narrowing of what the user is looking through, not a new slideshow: "
        "taking the slide away as well would make the switch impossible to try")


def test_a_switch_that_takes_the_slide_away_moves_to_what_is_left(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b", "c"), library_enhanced={"b", "c"})
    assert view.slideshow._set.playlist.current()[2] == "a"

    view.slideshow.set_enhanced_filter(True)
    _settle(view)

    assert view.slideshow._set.playlist.current()[2] == "b"


def test_a_switch_that_would_leave_nothing_is_refused(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b"))

    assert view.slideshow.set_enhanced_filter(True) is False

    assert view.slideshow.hud_enhanced_filter is False
    assert len(view.slideshow._set.playlist) == 2


def test_both_switches_together_keep_what_answers_both_and_enhanced_and_original_lifts_one(
        qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b", "c"),
                 library_favorites={"a", "b"}, library_enhanced={"b", "c"})

    view.slideshow.toggle_favorites_filter()
    _settle(view)
    view.slideshow.set_enhanced_filter(True)
    _settle(view)

    assert [item[2] for item in view.slideshow._set.playlist._items] == ["b"]
    assert view.slideshow.set_enhanced_filter(False) is True
    assert (view.slideshow.hud_favorites_filter, view.slideshow.hud_enhanced_filter) == (True, False)
    assert len(view.slideshow._set.playlist) == 2


def test_a_narrowed_slideshow_takes_in_only_what_passes_its_switches(qtbot, tmp_path):
    library_enhanced = {"a"}
    view = _view(qtbot, _named(tmp_path, "a", "b"), library_enhanced=library_enhanced)
    view.slideshow.set_enhanced_filter(True)
    _settle(view)

    view.slideshow.note_added(Slide(_png(tmp_path / "c.png"), "image", "c", None))
    _settle(view)
    library_enhanced.add("d")
    view.slideshow.note_added(Slide(_png(tmp_path / "d.png"), "image", "d", None))
    _settle(view)

    assert sorted(item[2] for item in view.slideshow._set.playlist._items) == ["a", "d"]
    view.slideshow.set_enhanced_filter(False)
    _settle(view)
    assert sorted(item[2] for item in view.slideshow._set.playlist._items) == ["a", "b", "c", "d"]


def test_an_enhancement_landing_brings_its_item_into_an_enhanced_only_pass(qtbot, tmp_path):
    library_enhanced = {"a"}
    view = _view(qtbot, _named(tmp_path, "a", "b"), library_enhanced=library_enhanced)
    view.slideshow.set_enhanced_filter(True)
    _settle(view)
    assert [item[2] for item in view.slideshow._set.playlist._items] == ["a"]

    library_enhanced.add("b")
    better = _png(tmp_path / "b_enhanced.png")
    view.slideshow.note_enhanced("b", better, "image")
    _settle(view)

    assert sorted(item[2] for item in view.slideshow._set.playlist._items) == ["a", "b"]
    assert next(item for item in view.slideshow._set.playlist._items if item[2] == "b")[0] == better
    view.slideshow.set_enhanced_filter(False)
    _settle(view)
    assert next(item for item in view.slideshow._set.playlist._items if item[2] == "b")[0] == better


def test_a_culled_slide_stays_gone_when_a_switch_comes_off(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b", "c"), library_enhanced={"a", "b"})
    view.slideshow.set_enhanced_filter(True)
    _settle(view)
    assert view.slideshow._set.playlist.current()[2] == "a"

    view.slideshow.cull()
    _settle(view)
    view.slideshow.set_enhanced_filter(False)
    _settle(view)

    assert sorted(item[2] for item in view.slideshow._set.playlist._items) == ["b", "c"]


def test_locking_a_slide_makes_it_a_favorite_the_switch_can_see(qtbot, tmp_path):
    favorite = []
    view = _view(qtbot, _named(tmp_path, "a", "b"), on_favorite=favorite.append,
                 on_is_favorite=favorite.__contains__)
    assert view.slideshow.hud_is_favorite is False

    view.slideshow.slideshow_toggle_lock()
    _settle(view)

    assert favorite == ["a"]
    assert view.slideshow.hud_is_favorite is True
    assert view.slideshow.set_favorites_filter(True) is True
    assert [item[2] for item in view.slideshow._set.playlist._items] == ["a"]


def test_reset_drops_both_switches(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b", "c"),
                 library_favorites={"a"}, library_enhanced={"a"})
    view.slideshow.toggle_favorites_filter()
    _settle(view)
    view.slideshow.set_enhanced_filter(True)
    _settle(view)
    assert len(view.slideshow._set.playlist) == 1

    view.slideshow.reset_in_place()
    _settle(view)

    assert (view.slideshow.hud_favorites_filter, view.slideshow.hud_enhanced_filter) == (False, False)
    assert len(view.slideshow._set.playlist) == 3


def test_a_slideshow_following_a_running_generation_has_no_set_to_narrow(qtbot, tmp_path):
    view = _following(qtbot)

    assert view.slideshow.set_enhanced_filter(True) is False

    assert view.slideshow._set.current_prompt_id() == "id-run"
    assert len(view.slideshow._set.playlist) == 1


_AS_A_FUNESTRA_NAMES_IT = {
    Qt.Key.Key_Up: "up", Qt.Key.Key_Down: "down", Qt.Key.Key_Left: "left",
    Qt.Key.Key_Right: "right", Qt.Key.Key_Escape: "escape", Qt.Key.Key_Return: "return",
    Qt.Key.Key_Enter: "enter", Qt.Key.Key_Home: "home", Qt.Key.Key_Space: "space",
    Qt.Key.Key_Semicolon: ";",
}


def _as_a_funestra_names(key) -> str:
    return _AS_A_FUNESTRA_NAMES_IT.get(key) or chr(int(key)).lower()


def _press(view, key, modifiers=Qt.KeyboardModifier.NoModifier):
    held = [name for name, modifier in (("shift", Qt.KeyboardModifier.ShiftModifier),
                                        ("ctrl", Qt.KeyboardModifier.ControlModifier),
                                        ("alt", Qt.KeyboardModifier.AltModifier))
            if modifiers & modifier]
    view.key(_as_a_funestra_names(key), "+".join(held))


def _shift(view, key):
    _press(view, key, Qt.KeyboardModifier.ShiftModifier)


def _alt(view, key):
    _press(view, key, Qt.KeyboardModifier.AltModifier)


class _Arrows(NamedTuple):
    up: Qt.Key
    left: Qt.Key
    down: Qt.Key
    right: Qt.Key


_ARROW_KEYS_OR_WASD = pytest.mark.parametrize("arrows", [
    _Arrows(up=Qt.Key.Key_Up, left=Qt.Key.Key_Left, down=Qt.Key.Key_Down, right=Qt.Key.Key_Right),
    _Arrows(up=Qt.Key.Key_W, left=Qt.Key.Key_A, down=Qt.Key.Key_S, right=Qt.Key.Key_D),
], ids=["arrow keys", "WASD"])


def _fade(view):
    view._note_timer.stop()
    view._refresh_note()


def test_opens_on_the_first_item(qtbot):
    view = _view(qtbot)
    assert view.slideshow._set.playlist.current() == Slide("a.png", "image")
    assert _video_up(view) is False


@_ARROW_KEYS_OR_WASD
def test_right_and_left_navigate(qtbot, arrows):
    view = _view(qtbot)
    _press(view, arrows.right)
    assert view.slideshow._set.playlist.current() == Slide("b.mp4", "video")
    assert _video_up(view) is True
    _press(view, arrows.left)
    assert view.slideshow._set.playlist.current() == Slide("a.png", "image")


def test_the_main_funestras_m_and_period_step_the_one_funestra_as_in_fun_time(qtbot):
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Period)
    stepped_on = view.slideshow._set.playlist.current()
    _press(view, Qt.Key.Key_M)

    assert (stepped_on, view.slideshow._set.playlist.current()) == (
        Slide("b.mp4", "video"), Slide("a.png", "image"))


@pytest.mark.parametrize("step", [
    lambda view: _press(view, Qt.Key.Key_Right),
    lambda view: view.shown.press("portrait_next", said_at=1.0),
], ids=["the key", "the HUD's button"])
def test_a_step_asked_for_on_a_slide_the_show_has_since_left_by_itself_is_already_done(
        qtbot, step):
    view = _view(qtbot)
    view.slideshow.moved_on_by_itself_since = lambda said_at: True

    step(view)

    assert view.slideshow._set.playlist.current() == Slide("a.png", "image")


def test_a_finished_video_advances_to_the_next(qtbot):
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Right)
    _runs_out(view)
    assert view.slideshow._set.playlist.current() == Slide("c.png", "image")


def test_a_locked_video_replays_instead_of_advancing(qtbot):
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Right)
    _press(view, Qt.Key.Key_Down)
    _runs_out(view)
    assert view.slideshow._set.playlist.current() == Slide("b.mp4", "video"), (
        "a lock is repeat-one, as Fun Time's is")
    assert view.slideshow.locked


@_ARROW_KEYS_OR_WASD
def test_down_toggles_the_lock(qtbot, arrows):
    view = _view(qtbot)
    _press(view, arrows.down)
    assert view.slideshow.locked
    assert _engine(view).loop_file is True
    _press(view, arrows.down)
    assert not view.slideshow.locked
    assert _engine(view).loop_file is False


def test_stepping_away_releases_the_lock(qtbot):
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Down)
    _press(view, Qt.Key.Key_Right)
    assert not view.slideshow.locked, (
        "Right off a locked slide is the way out of the lock, with no second Down needed, "
        "matching Fun Time's next and previous")
    assert view.slideshow._set.playlist.current() == Slide("b.mp4", "video")

    _press(view, Qt.Key.Key_Down)
    _press(view, Qt.Key.Key_Left)
    assert not view.slideshow.locked
    assert view.slideshow._set.playlist.current() == Slide("a.png", "image")


def test_the_osr2_controls_transport_releases_the_lock_too(qtbot):
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Down)
    view.slideshow.slideshow_step(1)
    _settle(view)
    assert not view.slideshow.locked
    assert view.slideshow._set.playlist.current() == Slide("b.mp4", "video")


def test_a_new_set_played_into_an_open_slideshow_starts_it_over_on_that_set(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a")])

    view.slideshow.play(Playing([("b.png", "image", "id-b"), ("c.png", "image", "id-c")],
                                shuffle=in_order))

    assert view.slideshow._set.playlist.current() == Slide("b.png", "image", "id-b")
    assert [slide.path for slide in view.slideshow._set.playlist.in_play_order()] == ["b.png", "c.png"]


def test_a_new_set_played_in_drops_the_switches_the_last_one_left_on(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a")], library_favorites={"id-a"})
    view.slideshow.toggle_favorites_filter()
    _settle(view)
    assert view.slideshow.hud_favorites_filter

    view.slideshow.play(Playing([("b.png", "image", "id-b")], shuffle=in_order))
    _settle(view)

    assert not view.slideshow.hud_favorites_filter, (
        "the favorites filter belonged to the set it was narrowing, and carrying it over would "
        "hide most of a set nobody had narrowed")
    assert not view.slideshow.hud_enhanced_filter


def test_culling_releases_the_lock(qtbot):
    items = [("a.png", "image", "id-a"), ("b.png", "image", "id-b")]
    view = _standalone(items, shuffle=lambda order: None,
                         actions=SlideshowActions(delete=deleting_through_the_gallery(lambda: view.slideshow)))
    _press(view, Qt.Key.Key_Down)
    _press(view, Qt.Key.Key_Up)
    assert not view.slideshow.locked
    assert _will_move_on(view)


def test_space_does_nothing_as_in_fun_time(qtbot):
    motion = FakeMotion()
    asked = []
    view = _view(qtbot, motion=motion, on_omnipause=lambda: asked.append(True))
    before = list(motion.calls)

    _press(view, Qt.Key.Key_Space)

    assert asked == []
    assert motion.calls == before
    assert not view.slideshow.locked


def test_shift_esc_asks_for_the_relief_omnipause_as_fun_time_does(qtbot):
    relieved = []
    view = _view(qtbot, on_relief=lambda: relieved.append(True))

    _shift(view, Qt.Key.Key_Escape)

    assert relieved == [True]


def test_during_omnipause_only_esc_and_shift_esc_answer_as_in_fun_time(qtbot):
    motion = FakeMotion()
    paused = []
    view = _view(qtbot, motion=motion, on_omnipause=lambda: paused.append(True))
    view.slideshow.set_paused(True)
    _press(view, Qt.Key.Key_Right)
    _press(view, Qt.Key.Key_L)
    _press(view, Qt.Key.Key_Down)

    _press(view, Qt.Key.Key_Escape)

    assert (paused, motion.calls, view.slideshow.locked) == ([True], [], False)


def test_esc_leaves_the_slideshow_up(qtbot):
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Escape)
    assert view.is_up()


def test_a_slideshow_up_says_where_its_window_is(qtbot):
    view = _view(qtbot)

    assert view.shown.where_it_shows() == QRect(0, 0, *VIEWPORT)


def test_a_minimized_slideshow_shows_nowhere(qtbot):
    view = _view(qtbot)

    view.program.minimize()

    assert view.shown.where_it_shows() is None


def test_a_closed_slideshow_shows_nowhere(qtbot):
    view = _view(qtbot)

    view.close()

    assert view.shown.where_it_shows() is None


def test_a_request_still_working_says_nothing_once_its_slideshow_closed(qtbot):
    view = _view(qtbot)
    view.close()

    view.request_message("loading the model", working=True)

    assert view._request_notes.staying == ""


def test_closing_the_funestras_own_window_ends_the_slideshow(qtbot):
    view = _view(qtbot)

    view.asked(SESSION_QUIT, 0.0)

    assert not view.is_up()



@_ARROW_KEYS_OR_WASD
def test_up_deletes_the_current_item_and_advances(qtbot, arrows):
    deleted = []
    items = [("a.png", "image", "id-a"), ("b.png", "image", "id-b"),
             ("c.png", "image", "id-c")]
    view = _standalone(items, shuffle=lambda order: None,
                         actions=SlideshowActions(delete=deleting_through_the_gallery(lambda: view.slideshow, deleted)))
    assert view.slideshow._set.playlist.current()[2] == "id-a"

    _press(view, arrows.up)

    assert deleted == ["id-a"]
    assert len(view.slideshow._set.playlist) == 2
    assert view.slideshow._set.playlist.current()[2] == "id-b"


def test_enter_on_the_slideshow_leaves_it_up_and_shows_nothing_in_core(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a"), ("b.png", "image", "id-b")])
    opened = []
    view.slideshow.open_requested.connect(appending_to(opened))
    _settle(view)

    _press(view, Qt.Key.Key_Return)

    assert (opened, view.is_up(), view.slideshow.is_showing()) == ([], True, True)


def test_enter_on_the_slideshow_accepts_what_the_mic_was_not_sure_of_as_in_fun_time(qtbot):
    accepted = []
    view = _view(qtbot, on_accept=lambda: accepted.append(True) or True)
    _settle(view)

    _press(view, Qt.Key.Key_Return)

    assert (accepted, view.is_up()) == ([True], True)


def _collection_view(qtbot):
    items = [("a.png", "image", "id-a"), ("b.png", "image", "id-b")]
    view = _standalone(items, shuffle=lambda order: None)
    _on_screen_wearing_its_hud(qtbot, view)
    opened = []
    view.slideshow.open_requested.connect(appending_to(opened))
    return view, opened


def _leave(qtbot, view):
    view.close()
    qtbot.waitUntil(lambda: not view.is_up())


def test_ending_a_slideshow_on_a_locked_slide_hands_that_slide_over(qtbot):
    view, opened = _collection_view(qtbot)
    _press(view, Qt.Key.Key_Right)
    _press(view, Qt.Key.Key_Down)

    _leave(qtbot, view)

    assert opened == ["id-b"], (
        "however a slideshow is left, the item that was on screen is the one the user wants to "
        "find afterwards, so the gallery picks it rather than going back to where it stood")


def test_ending_a_slideshow_on_an_unlocked_slide_hands_that_slide_over(qtbot):
    view, opened = _collection_view(qtbot)
    on_screen = view.slideshow._set.playlist.current()[2]

    _leave(qtbot, view)

    assert opened == [on_screen]


def test_closing_a_slideshow_twice_hands_over_once(qtbot):
    # Qt sends a close event to an already-closed window too
    view, opened = _collection_view(qtbot)
    _press(view, Qt.Key.Key_Down)

    view.close()
    view.close()

    assert opened == ["id-a"]


def test_culling_the_last_slide_hands_nothing_over(qtbot):
    deleted = []
    view = _standalone([("a.png", "image", "id-a")], shuffle=lambda order: None, actions=SlideshowActions(delete=deleted.append))
    opened = []
    view.slideshow.open_requested.connect(appending_to(opened))
    _press(view, Qt.Key.Key_Down)

    _press(view, Qt.Key.Key_Up)

    assert deleted == ["id-a"]
    assert opened == []


def test_a_generation_that_lands_joins_the_slideshow(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a")])

    view.slideshow.note_added(Slide("new.png", "image", "id-new", None))
    _settle(view)

    assert len(view.slideshow._set.playlist) == 2
    assert view.slideshow._set.playlist.current()[2] == "id-a"
    assert ahead(view.slideshow._set.playlist, 1)[2] == "id-new"


def test_a_generation_already_playing_does_not_join_twice(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a")])

    view.slideshow.note_added(Slide("a.png", "image", "id-a", None))
    _settle(view)

    assert len(view.slideshow._set.playlist) == 1


def test_an_arrival_is_handed_to_the_funestra_to_play_next(qtbot, tmp_path):
    a = _png(tmp_path / "a.png")
    view = _view(qtbot, [(a, "image", "id-a")])
    assert _engine(view).staged_next == Path(a)

    view.slideshow.note_added(Slide("new.mp4", "video", "id-new", _png(tmp_path / "new_thumb.png")))
    _settle(view)

    assert _engine(view).staged_next == Path("new.mp4")


_KEYED = [("a.png", "image", "id-a"), ("b.png", "image", "id-b")]
_MORE_THAN_ONE_ROW = [*_KEYED, ("z.png", "image", "id-z")]


def test_locking_a_slide_asks_for_it_to_be_enhanced(qtbot):
    asked = []
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: asked.append(pid) or True))

    _press(view, Qt.Key.Key_Down)

    assert asked == ["id-a"], (
        "stopping on an image is the gesture that says the user wants it, so it is also the one "
        "that asks for the better version")
    assert view.slideshow.locked
    assert view.slideshow.hud_item_note == "Enhancement queued"


def test_locking_a_slide_whose_enhancement_is_waiting_still_asks_so_it_goes_first(qtbot):
    asked = []
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: asked.append(pid) or False))
    view.slideshow.note_enhancing({"id-a": "queued"})
    _settle(view)

    _press(view, Qt.Key.Key_Down)

    assert asked == ["id-a"]


def test_a_locked_slideshow_names_the_generation_it_is_locked_on(qtbot):
    view = _view(qtbot, _KEYED)
    assert view.slideshow.locked_on is None

    _press(view, Qt.Key.Key_Down)

    assert view.slideshow.locked_on == "id-a"


def test_releasing_the_lock_asks_for_nothing(qtbot):
    asked = []
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: asked.append(pid) or True))
    _press(view, Qt.Key.Key_Down)
    _press(view, Qt.Key.Key_Down)
    assert asked == ["id-a"]


def test_the_gallery_can_refuse_and_nothing_is_claimed(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: False))
    _press(view, Qt.Key.Key_Down)
    assert view.slideshow.hud_item_note == ""


def test_the_loop_key_with_nothing_to_loop_is_the_lock_and_always_enhances(qtbot):
    asked = []
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: asked.append(pid) or True))

    _press(view, Qt.Key.Key_E)
    assert view.slideshow.locked
    assert asked == ["id-a"]
    assert words(view._note) == "Locked"

    _press(view, Qt.Key.Key_Home)
    assert not view.slideshow.locked
    assert words(view._note) == "Unlocked"


def _around(prompt_id):
    if prompt_id != "id-a":
        return NavMapNeighbors()
    other_action = Slide("c.png", "image", "id-c")
    return NavMapNeighbors(seeds=(Slide("b.png", "image", "id-b"),),
                        column=(NavMapRow(other_action, "dawn"),), label="fox",
                        group=(other_action,))


def test_a_cull_that_leaves_one_image_in_the_row_locks_it(qtbot):
    asked, favorited, opened = [], [], []
    view = _view(qtbot, _KEYED,
                 actions=SlideshowActions(neighbors=_around, delete=deleting_through_the_gallery(lambda: view.slideshow),
                                          favorite=favorited.append, lock=opened.append,
                                          enhance=lambda prompt_id: asked.append(prompt_id) or True))
    _press(view, Qt.Key.Key_E)

    view.slideshow.cull()
    _settle(view)

    assert view.slideshow.locked is True
    assert view.slideshow.hud_map().loop == ""
    assert (asked, favorited, opened) == ([], [], [])


def test_an_image_taken_away_leaves_the_map_of_the_row_it_was_playing(qtbot):
    deleted = []
    view = _view(qtbot, _KEYED,
                 actions=SlideshowActions(neighbors=_around, delete=deleting_through_the_gallery(lambda: view.slideshow, deleted)))
    _press(view, Qt.Key.Key_E)

    view.slideshow.cull()
    _settle(view)

    assert deleted == ["id-a"]
    assert "id-a" not in [cell.prompt_id for cell in view.slideshow.hud_map().cells()]


def test_a_loop_button_for_a_row_of_one_image_locks_it_instead(qtbot):
    view = _view(qtbot, _KEYED)

    view.slideshow.slideshow_loop("seed")
    _settle(view)

    assert view.slideshow.locked is True
    assert words(view._note) == "Locked"


def test_the_loop_key_locks_then_loops_the_seed_row_then_the_config_column_then_stops(qtbot):
    view = _view(qtbot, _MORE_THAN_ONE_ROW, actions=SlideshowActions(neighbors=_around))

    _press(view, Qt.Key.Key_E)
    assert (view.slideshow.locked, view.slideshow.hud_map().loop) == (True, "")
    assert words(view._note) == "Locked"

    _press(view, Qt.Key.Key_E)
    assert (view.slideshow.locked, view.slideshow.hud_map().loop) == (False, "seed")
    assert [item[2] for item in view.slideshow._set.playlist._items] == ["id-a", "id-b"]
    assert words(view._note) == "Looping seeds: 2"

    _press(view, Qt.Key.Key_E)
    assert view.slideshow.hud_map().loop == "action"
    assert [item[2] for item in view.slideshow._set.playlist._items] == ["id-a", "id-c"]

    _press(view, Qt.Key.Key_E)
    assert view.slideshow.hud_map().loop == ""
    assert [item[2] for item in view.slideshow._set.playlist._items] == ["id-a", "id-b", "id-z"]
    assert words(view._note) == "Loop off"


def test_the_forward_step_out_of_a_row_down_to_one_image_ends_the_loop(qtbot):
    view = _view(qtbot, _MORE_THAN_ONE_ROW, actions=SlideshowActions(neighbors=_around))
    _press(view, Qt.Key.Key_E)
    _press(view, Qt.Key.Key_E)
    view.slideshow._set.playlist.drop("id-b")
    shown = _put_up(view)

    view.slideshow.slideshow_step(1)
    _settle(view)

    assert view.slideshow.hud_map().loop == "", (
        "the forward step ends the loop and puts up what the set plays next, the way it steps "
        "out of a lock")
    assert shown == ["id-b"]


def test_the_forward_step_in_a_row_with_somewhere_to_go_stays_in_the_loop(qtbot):
    view = _view(qtbot, _MORE_THAN_ONE_ROW,
                 actions=SlideshowActions(neighbors=_around))
    _press(view, Qt.Key.Key_E)
    _press(view, Qt.Key.Key_E)

    view.slideshow.slideshow_step(1)
    _settle(view)

    assert view.slideshow.hud_map().loop == "seed"
    assert view.slideshow._set.current_prompt_id() == "id-b"


def test_the_back_step_in_a_row_down_to_one_image_leaves_it_looping(qtbot):
    view = _view(qtbot, _MORE_THAN_ONE_ROW,
                 actions=SlideshowActions(neighbors=_around))
    _press(view, Qt.Key.Key_E)
    _press(view, Qt.Key.Key_E)
    view.slideshow._set.playlist.drop("id-b")

    view.slideshow.slideshow_step(-1)
    _settle(view)

    assert view.slideshow.hud_map().loop == "seed"


def _put_up(view) -> list:
    return EachTime(view.slideshow.media_changed, lambda: view.slideshow._set.playlist.current()[2])


def _actions_of(prompt_ids):
    named_for = {"id-a": "Source image, alpha", "id-b": "beta"}
    return {prompt_id: named_for.get(prompt_id, "") for prompt_id in prompt_ids}


def test_a_rows_button_narrows_the_slideshow_to_that_action_without_redrawing_what_shows_it(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(actions_of=_actions_of))
    shown = _put_up(view)

    view.slideshow.action_presses.filter("source_image,_alpha")
    _settle(view)

    assert (view.slideshow.hud_action_filter, view.slideshow.pass_size()) == ("source image, alpha", 1)
    assert shown == []
    assert words(view._note) == "Filter: 'source image, alpha' (1)"


def test_a_filter_past_the_slide_on_screen_puts_up_what_is_left(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(actions_of=_actions_of))
    shown = _put_up(view)

    view.slideshow.action_presses.filter("beta")
    _settle(view)

    assert shown == ["id-b"]


def test_an_action_nothing_here_shows_says_so_and_moves_nothing(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(actions_of=_actions_of))
    shown = _put_up(view)

    view.slideshow.action_presses.filter("gamma")
    _settle(view)

    assert (shown, view.slideshow.hud_action_filter) == ([], "")
    assert words(view._note) == "Filter: no matches for 'gamma'"


def test_filter_said_of_its_side_narrows_to_what_the_item_on_screen_is_named_for(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(actions_of=_actions_of))

    view.slideshow.action_presses.filter_to_the_one_on_screen()
    _settle(view)

    assert (view.slideshow.hud_action_filter, view.slideshow.pass_size()) == ("source image, alpha", 1)
    assert words(view._note) == "Filter: 'source image, alpha' (1)"


def test_filter_said_over_an_item_named_for_no_action_says_so(qtbot):
    view = _view(qtbot, _KEYED)

    view.slideshow.action_presses.filter_to_the_one_on_screen()
    _settle(view)

    assert (view.slideshow.hud_action_filter, words(view._note)) == ("", "No action for this one")


def test_enhanced_and_original_leaves_the_action_filter_on(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(actions_of=_actions_of))
    view.slideshow.action_presses.filter("beta")
    _settle(view)

    assert view.slideshow.set_enhanced_filter(False) is False

    assert (view.slideshow.hud_action_filter, view.slideshow.pass_size()) == ("beta", 1)


def test_a_walk_along_the_map_puts_the_next_cell_up(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(neighbors=_around))
    shown = _put_up(view)

    view.slideshow.slideshow_nav("right")
    _settle(view)
    view.slideshow.show_item("a.png")
    _settle(view)
    view.slideshow.slideshow_nav("down")
    _settle(view)

    assert shown == ["id-b", "id-a", "id-c"]


def _a_column_of_two(prompt_id):
    if prompt_id != "id-a":
        return NavMapNeighbors()
    dawn, dusk = Slide("c.png", "image", "id-c"), Slide("d.png", "image", "id-d")
    return NavMapNeighbors(column=(NavMapRow(dawn, "dawn"), NavMapRow(dusk, "dusk")), label="fox",
                        group=(dawn, dusk))


@_ARROW_KEYS_OR_WASD
def test_alt_down_and_up_walk_the_maps_column_of_actions_as_a_sessions_map_keys_do(qtbot, arrows):
    deleted = []
    view = _view(qtbot, _KEYED,
                 actions=SlideshowActions(neighbors=_a_column_of_two, delete=deleted.append))
    shown = _put_up(view)

    _alt(view, arrows.down)
    view.slideshow.show_item("a.png")
    _settle(view)
    _alt(view, arrows.up)

    assert shown == ["id-c", "id-a", "id-d"]
    assert (deleted, view.slideshow.locked) == ([], False)


def _a_row_of_two_seeds(prompt_id):
    if prompt_id != "id-a":
        return NavMapNeighbors()
    return NavMapNeighbors(seeds=(Slide("c.png", "image", "id-c"), Slide("d.png", "image", "id-d")))


@_ARROW_KEYS_OR_WASD
def test_alt_right_and_left_walk_the_maps_row_of_seeds(qtbot, arrows):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(neighbors=_a_row_of_two_seeds))
    shown = _put_up(view)

    _alt(view, arrows.right)
    view.slideshow.show_item("a.png")
    _settle(view)
    _alt(view, arrows.left)

    assert shown == ["id-c", "id-a", "id-d"]


def test_entering_a_loop_lets_go_of_a_locked_slide_as_a_funestra_does(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(neighbors=_around))
    _press(view, Qt.Key.Key_Down)
    assert view.slideshow.locked

    view.slideshow.slideshow_loop("seed")
    _settle(view)
    _runs_out(view)

    assert view.slideshow.locked is False
    assert view.slideshow._set.playlist.current()[2] == "id-b"


def test_a_folder_played_as_a_slideshow_opens_with_its_seed_loop_lit(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(neighbors=_around))

    assert view.slideshow.hud_map().loop == "seed"

    view.slideshow.slideshow_loop("")
    _settle(view)
    assert view.slideshow.hud_map().loop == ""


def _seeds_only(prompt_id):
    return (NavMapNeighbors(seeds=(Slide("b.png", "image", "id-b"),), label="fox")
            if prompt_id == "id-a" else NavMapNeighbors())


def _a_folder_slideshow_with_only_seeds_around(qtbot):
    widened = []
    view = _view(qtbot, _KEYED, actions=SlideshowActions(
        neighbors=_seeds_only,
        browse_all=lambda slideshow: widened.append(slideshow) or True))
    return view, widened


def test_taking_the_loop_off_a_folder_slideshow_asks_the_gallery_for_the_library(qtbot):
    view, widened = _a_folder_slideshow_with_only_seeds_around(qtbot)

    view.slideshow.slideshow_loop("")
    _settle(view)

    assert widened == [view.slideshow]
    assert words(view._note) == "Loop off"


def test_with_only_seeds_around_one_press_of_the_loop_key_leaves_the_folder(qtbot):
    view, widened = _a_folder_slideshow_with_only_seeds_around(qtbot)

    _press(view, Qt.Key.Key_E)

    assert widened == [view.slideshow], (
        "with only seeds around the slide, the loop key's stop after seeds is off rather than "
        "the actions, so one press leaves the folder")


def test_the_loop_key_off_a_folder_slideshow_leaves_the_folder_in_one_press(qtbot):
    view, widened = _a_folder_slideshow_with_only_seeds_around(qtbot)

    _press(view, Qt.Key.Key_Home)

    assert widened == [view.slideshow], (
        "the loop key is on both of the keys a session gives its two Satellites, so Home "
        "answers as E does")
    assert words(view._note) == "Loop off"


def test_up_over_a_favorite_takes_back_the_favorite_rather_than_the_image(qtbot):
    library_favorites, unfavorited, deleted = {"id-a"}, [], []

    def unfavorite(prompt_id):
        unfavorited.append(prompt_id)
        library_favorites.discard(prompt_id)

    view = _view(qtbot, _KEYED, actions=SlideshowActions(
        is_favorite=library_favorites.__contains__, unfavorite=unfavorite, delete=deleted.append))

    _press(view, Qt.Key.Key_Up)

    assert (unfavorited, deleted) == (["id-a"], []), (
        "the Funestras' own rule for Up: a favorite loses its star and the slideshow moves on; only "
        "an image wearing no star is condemned")
    assert view.slideshow._set.playlist.current()[2] == "id-b"
    assert len(view.slideshow._set.playlist) == 2
    assert view.slideshow.hud_is_favorite is False

    view.slideshow.slideshow_step(-1)
    _settle(view)
    _press(view, Qt.Key.Key_Up)

    assert deleted == ["id-a"]


def test_a_slide_whose_run_is_still_in_the_line_says_queued_not_enhancing(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: True))
    _press(view, Qt.Key.Key_Down)
    _press(view, Qt.Key.Key_Down)
    _press(view, Qt.Key.Key_Right)
    _press(view, Qt.Key.Key_Down)

    view.slideshow.note_enhancing({"id-a": "running", "id-b": "queued"})
    _settle(view)

    assert view.slideshow.hud_item_note == "Enhancement queued"
    _press(view, Qt.Key.Key_Down)
    _press(view, Qt.Key.Key_Left)
    assert view.slideshow.hud_item_note == "Enhancing…"


def test_the_note_follows_the_run_from_the_line_onto_the_gpu(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: True))
    _press(view, Qt.Key.Key_Down)
    assert view.slideshow.hud_item_note == "Enhancement queued"

    view.slideshow.note_enhancing({"id-a": "running"})
    _settle(view)

    assert view.slideshow.hud_item_note == "Enhancing…"


def test_a_run_of_an_item_this_slideshow_never_asked_about_is_named_all_the_same(qtbot):
    view = _view(qtbot, _KEYED)
    view.slideshow.note_enhancing({"id-a": "running"})
    _settle(view)
    assert view.slideshow.hud_item_note == "Enhancing…"
    assert view._note.isHidden()


def test_a_status_arriving_mid_sentence_does_not_wipe_a_spoken_answer(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: True))
    view.slideshow.note_voice_run("id-a", "fixing teeth…")

    view.slideshow.note_enhancing({"id-a": "running"})
    _settle(view)

    assert "fixing teeth" in words(view._note)
    assert view.slideshow.hud_item_note == "Enhancing…"


def test_the_enhanced_version_replaces_the_slide_when_it_lands(qtbot, tmp_path):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: True))
    _press(view, Qt.Key.Key_Down)
    better = _png(tmp_path / "a_enhanced.png")

    view.slideshow.note_enhanced("id-a", better)
    _settle(view)

    assert view.slideshow._set.playlist.current()[0] == better
    assert view.slideshow.hud_item_note == ""


def test_an_enhancement_that_lands_after_paging_on_still_upgrades_the_item(
        qtbot, tmp_path):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: True))
    _press(view, Qt.Key.Key_Down)
    _press(view, Qt.Key.Key_Right)
    better = _png(tmp_path / "a_enhanced.png")

    view.slideshow.note_enhanced("id-a", better)
    _settle(view)

    assert view.slideshow._set.playlist.current()[0] == "b.png"
    _press(view, Qt.Key.Key_Left)
    assert view.slideshow._set.playlist.current()[0] == better, (
        "it arrives minutes later, when the slideshow has moved on, and the slideshow plays a "
        "set fixed when it opened, so an arrival dropped for being late would replay the file "
        "from before the enhancement every pass from then on")


def test_an_enhancement_of_another_folders_item_changes_nothing(qtbot, tmp_path):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: True))

    view.slideshow.note_enhanced("id-elsewhere", _png(tmp_path / "other.png"))
    _settle(view)

    assert [item[0] for item in view.slideshow._set.playlist._items] == ["a.png", "b.png"]


def test_the_upgraded_item_is_drawn_on_the_map_as_its_new_still(qtbot, tmp_path):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: True))
    better_thumb = _png(tmp_path / "b_enhanced_thumb.png")

    view.slideshow.note_enhanced("id-b", _png(tmp_path / "b_enhanced.png"),
                       still=better_thumb)

    assert [item.still for item in view.slideshow._set.playlist.items if item.prompt_id == "id-b"] == [better_thumb], (
        "an item is drawn small on the map while another is on screen, and the thumbnail it "
        "arrived with is of the version the swap just retired")


def test_a_slideshow_with_no_enhancer_still_locks_on_down(qtbot):
    view = _view(qtbot, _KEYED)
    _press(view, Qt.Key.Key_Down)
    assert view.slideshow.locked
    assert view.slideshow.hud_item_note == ""


def test_a_spoken_answer_is_a_message_across_the_top(qtbot):
    view = _view(qtbot, _KEYED)
    view.resize(800, 600)

    view.slideshow.note_voice_command("next")

    note = view._note.geometry()
    assert note.top() == MESSAGE_TOP_MARGIN, (
        "at the center top, where Fun Time puts the same kind of message over a Funestra")
    assert abs(note.center().x() - view.width() // 2) <= 1


def test_a_press_is_answered_plain_and_a_spoken_word_after_the_mic(qtbot):
    view = _view(qtbot, _KEYED)

    _press(view, Qt.Key.Key_E)
    assert (view._note.textFormat(), view._note.text()) == (Qt.TextFormat.PlainText, "Locked")

    view.slideshow.note_voice_command("next")
    assert view._note.text() == icon_then_text(HEARD_MARK, "next", color=TEXT_PRIMARY,
                                               size=view._note.fontMetrics().height())


def test_what_is_being_made_of_the_slide_is_no_message_across_the_top(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: True))
    _press(view, Qt.Key.Key_Down)
    _fade(view)

    view.slideshow.note_enhancing({"id-a": "running"})
    _settle(view)

    assert view._note.isHidden()


def test_a_spoken_answer_sits_directly_on_the_slideshow_its_funestra_names(qtbot):
    stacked = []
    message = MessageWindow(stack=lambda own, beneath: stacked.append(beneath) or True)
    view = _view(qtbot, _KEYED, message=message)

    view.channel.heard.emit({"video": "", "window": "4242"}, {})
    view.slideshow.note_voice_command("next")

    assert stacked == [4242]


def test_the_message_wears_the_color_of_what_it_says(qtbot):
    message = MessageWindow()
    qtbot.addWidget(message)

    message.say("a plain line")
    assert TEXT_PRIMARY.name() in message.styleSheet(), (
        "the colors Fun Time's own messages read in, since this is the same kind of message")
    message.say("nothing to do", kind=WARNING)
    assert YELLOW.name() in message.styleSheet()
    message.say("it broke", kind=ERROR)
    assert RED.name() in message.styleSheet()
    message.say("favorite", kind=FAVORITE)
    assert GREEN.name() in message.styleSheet()


def _inflight(**kw):
    kw.setdefault("key", "j1")
    kw.setdefault("caption", "Alpha Workflow \u203a a paper kite")
    kw.setdefault("status", "queued")
    kw.setdefault("reveal", lambda: None)
    reading = {k: kw.pop(k) for k in list(kw) if k in ("status", "frame", "progress", "pass_progress", "stage", "started_at", "typical_seconds")}
    return InFlightItem(reading=RunReading(**reading), **kw)


def test_the_view_holds_what_is_in_flight_for_its_hud(qtbot):
    view = _view(qtbot)

    view.set_queue([_inflight(status="running", typical_seconds=30, job_kind="Image"),
                    _inflight(key="j2", typical_seconds=600, job_kind="Video")], 3)

    items, foreign = view.queue_foot.hud_queue
    assert [item.key for item in items] == ["j1", "j2"]
    assert foreign == 3


def test_a_row_let_go_elsewhere_on_the_hud_goes_to_the_gallery_to_be_moved(qtbot):
    asked = []
    view = _view(qtbot, actions=SlideshowActions(
        move=lambda key, before: asked.append((key, before))))
    view.set_queue([_inflight(), _inflight(key="j2"), _inflight(key="j3")])

    view.queue_foot.move("j3", "j2")

    assert asked == [("j3", "j2")]


def test_clearing_another_apps_work_goes_back_to_the_gallery(qtbot):
    cleared = []
    view = _view(qtbot, actions=SlideshowActions(clear_queue=lambda: cleared.append(True)))

    view.queue_foot.clear_foreign_queue()

    assert cleared == [True]


def test_cancel_all_goes_back_to_the_gallery_which_asks_over_this_slideshow(qtbot):
    asked_over = []
    view = _view(qtbot, actions=SlideshowActions(cancel_all=asked_over.append))

    view.queue_foot.cancel_all()

    assert asked_over == [view.over_the_funestra]


def test_start_now_goes_back_to_the_gallery(qtbot):
    started = []
    view = _view(qtbot, actions=SlideshowActions(start_now=lambda: started.append(True)))

    view.queue_foot.start_now()

    assert started == [True]


def test_locking_favorites_the_item_on_screen(qtbot):
    favorite = []
    items = [("a.png", "image", "gen-a", None), ("b.png", "image", "gen-b", None)]
    view = _view(qtbot, items=items, actions=SlideshowActions(favorite=favorite.append))

    _press(view, Qt.Key.Key_Down)

    assert view.slideshow.locked
    assert favorite == ["gen-a"], (
        "locking a slide is how the user says this one is worth keeping; having said it once "
        "they should not have to say it again in a second way")


def test_letting_go_of_the_lock_does_not_unfavorite(qtbot):
    favorite = []
    items = [("a.png", "image", "gen-a", None)]
    view = _view(qtbot, items=items, actions=SlideshowActions(favorite=favorite.append))

    _press(view, Qt.Key.Key_Down)
    _press(view, Qt.Key.Key_Down)

    assert not view.slideshow.locked
    assert favorite == ["gen-a"]


def test_a_slideshow_without_a_favoriter_still_locks(qtbot):
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Down)
    assert view.slideshow.locked


def test_asking_for_a_lock_locks_and_asking_again_changes_nothing(qtbot):
    favorite = []
    items = [("a.png", "image", "gen-a", None), ("b.png", "image", "gen-b", None)]
    view = _view(qtbot, items=items, actions=SlideshowActions(favorite=favorite.append))

    assert view.slideshow.set_locked(True) is True
    _settle(view)
    assert view.slideshow.locked
    assert favorite == ["gen-a"]

    assert view.slideshow.set_locked(True) is False, (
        "the user talking to an image asks for a state, not for the other one, and cannot see the "
        "padlock to know which a flip would give")
    _settle(view)
    assert view.slideshow.locked
    assert favorite == ["gen-a"]


def test_a_spoken_lock_favorites_the_slide_like_a_pressed_one(qtbot):
    favorite = []
    items = [("a.png", "image", "gen-a", None)]
    view = _view(qtbot, items=items, actions=SlideshowActions(favorite=favorite.append))

    view.slideshow.set_locked(True)
    _settle(view)

    assert favorite == ["gen-a"], (
        "locking is Down's whole gesture here; a spoken lock must not quietly mean less than a "
        "pressed one")


def test_asking_to_let_go_releases_only_what_was_locked(qtbot):
    view = _view(qtbot)

    assert view.slideshow.set_locked(False) is False
    view.slideshow.set_locked(True)
    _settle(view)
    assert view.slideshow.set_locked(False) is True
    _settle(view)
    assert not view.slideshow.locked


def test_favoriting_the_slide_on_screen_without_locking_it(qtbot):
    favorite = []
    items = [("a.png", "image", "gen-a", None)]
    view = _view(qtbot, items=items, actions=SlideshowActions(favorite=favorite.append))

    assert view.slideshow.favorite() is True

    assert favorite == ["gen-a"]
    assert not view.slideshow.locked


def test_favoriting_says_no_when_there_is_nothing_to_favorite(qtbot):
    assert _view(qtbot).slideshow.favorite() is False


def test_favoriting_an_item_with_no_generation_behind_it_says_no_and_favorites_nothing(qtbot):
    favorited = []
    view = _view(qtbot, [("scene one.png", "image")],
                 actions=SlideshowActions(favorite=favorited.append))

    said = view.slideshow.favorite()

    assert (said, favorited) == (False, []), (
        "a slideshow whose items carry no generation id has nothing to favorite, and says so "
        "rather than seeming to")


def test_stepping_and_culling_are_the_arrows_own_moves(qtbot):
    culled = []
    items = [("a.png", "image", "gen-a", None), ("b.png", "image", "gen-b", None),
             ("c.png", "image", "gen-c", None)]
    view = _view(qtbot, items=items, actions=SlideshowActions(delete=deleting_through_the_gallery(lambda: view.slideshow, culled)))

    view.slideshow.slideshow_step(1)
    _settle(view)
    assert view.slideshow._set.playlist.current()[2] == "gen-b"
    view.slideshow.slideshow_step(-1)
    _settle(view)
    assert view.slideshow._set.playlist.current()[2] == "gen-a"

    view.slideshow.cull()
    _settle(view)
    assert culled == ["gen-a"]
    assert view.slideshow._set.playlist.current()[2] == "gen-b"


def test_stepping_off_a_locked_slide_releases_it(qtbot):
    view = _view(qtbot)
    view.slideshow.set_locked(True)
    _settle(view)

    view.slideshow.slideshow_step(1)
    _settle(view)

    assert not view.slideshow.locked, (
        "the same rule the arrows follow: a lock holds the slide it was set on, not wherever "
        "the user wanders to")


def _on_screen_wearing_its_hud(qtbot, view):
    view.resize(900, 700)
    view.wear_the_hud("portrait")
    view.tick_the_funestra()
    _settle(view)
    return view


def test_the_dot_beside_its_title_is_white_since_every_spoken_word_reaches_it(qtbot):
    view = _on_screen_wearing_its_hud(qtbot, _view(qtbot))

    published = parse_hud(view.program.channel.hud_file.read_text(encoding="utf-8"))

    assert published.active is True


def test_a_move_of_its_volume_is_told_to_the_gallery(qtbot):
    moved = []
    view = _on_screen_wearing_its_hud(qtbot, _view(qtbot, on_volume_moved=moved.append))

    view.click(speaker_on_screen(view))
    _settle(view)

    assert moved == [VolumeHud(volume=100, muted=True)]


def _on_the_slide_clear_of_the_hud(view) -> tuple[int, int]:
    return view.width() * 3 // 4, view.height() * 3 // 4


def test_a_double_click_on_the_slide_is_two_clicks_and_nothing_more(qtbot):
    view = _on_screen_wearing_its_hud(qtbot, _view(qtbot))
    closes = []
    view.slideshow.closed.connect(lambda: closes.append(True))

    view.double_click(_on_the_slide_clear_of_the_hud(view))

    assert (view.is_up(), view._paused, closes) == (True, False, [])


def test_double_clicking_a_thumbnail_on_the_map_gives_it_the_lock_buttons_whole_lock(qtbot):
    asked = []
    view = _on_screen_wearing_its_hud(qtbot, _view(qtbot, _KEYED, actions=SlideshowActions(
        neighbors=_around, favorite=lambda pid: asked.append(("favorite", pid)),
        enhance=lambda pid: asked.append(("enhance", pid)) or True,
        lock=lambda pid: asked.append(("lock", pid)))))

    view.double_click(thumbnail_on_screen(view, "b.png"))

    assert view.is_up()
    assert (_media_on_screen(view), view.slideshow.locked) == ("b.png", True)
    assert asked == [("favorite", "id-b"), ("enhance", "id-b"), ("lock", "id-b")]


def test_two_quick_clicks_on_next_step_on_twice_and_leave_the_slideshow_up(qtbot):
    view = _on_screen_wearing_its_hud(qtbot, _view(qtbot))

    view.double_click(button_on_screen(view, "portrait_next"))

    assert view.is_up()
    assert _media_on_screen(view) == "c.png"


def test_a_spoken_fix_targets_the_slide_on_screen(qtbot):
    view = _view(qtbot, _KEYED)
    assert view.slideshow.voice_target() == "id-a"
    _press(view, Qt.Key.Key_Right)
    assert view.slideshow.voice_target() == "id-b"


def test_a_spoken_fix_answers_in_the_corner_and_the_hud_follows_its_run(qtbot):
    view = _view(qtbot, _KEYED, actions=SlideshowActions(enhance=lambda pid: True))
    view.slideshow.note_voice_run("id-a", "fixing teeth…")
    assert "fixing teeth" in words(view._note)
    assert view.slideshow.hud_item_note == "Enhancement queued"
    view.slideshow.note_enhancing({"id-a": "running"})
    _settle(view)
    assert view.slideshow.hud_item_note == "Enhancing…"


def test_a_declined_spoken_fix_flashes_and_marks_nothing(qtbot):
    view = _view(qtbot, _KEYED)
    view.slideshow.note_voice_run(None, "no teeth detector installed")
    assert "no teeth detector" in words(view._note)
    _fade(view)
    assert view._note.isHidden()
    assert view.slideshow.hud_item_note == ""


def test_closing_announces_itself(qtbot):
    view = _view(qtbot)
    closes = []
    view.slideshow.closed.connect(lambda: closes.append(True))
    view.close()
    assert closes == [True]



def test_the_osr2_controls_clip_seconds_are_the_app_wide_ones(qtbot):
    clip_seconds = SlideshowClipSeconds(parent=None)
    view = _view(qtbot, clip_seconds=clip_seconds)

    view.slideshow.step_clip_seconds(-2)
    _settle(view)

    assert (view.slideshow.clip_seconds, clip_seconds.seconds, _engine(view).clip_seconds) == (2, 2, 2)


def test_the_clip_seconds_start_at_four():
    assert SlideshowClipSeconds().seconds == 4


def test_the_clip_seconds_go_no_lower_than_one():
    clip_seconds = SlideshowClipSeconds(seconds=0)
    opened_at = clip_seconds.seconds
    clip_seconds.step(-5)
    assert (opened_at, clip_seconds.seconds) == (1, 1)


def test_turning_the_clip_seconds_up_changes_a_running_slideshow(qtbot):
    clip_seconds = SlideshowClipSeconds()
    view = _view(qtbot, items=[("a.png", "image", "g1"), ("b.png", "image", "g2")], clip_seconds=clip_seconds)
    clip_seconds.set_seconds(9)
    assert _engine(view).clip_seconds == 9
    assert view.slideshow.clip_seconds == 9


def test_a_slideshow_opens_on_the_item_it_was_asked_for(qtbot):
    view = _view(qtbot, start=2)
    assert view.slideshow._set.playlist.current() == Slide("c.png", "image")



def test_a_still_slide_is_handed_the_clip_seconds_it_keeps_the_screen_for(qtbot):
    view = _view(qtbot, _KEYED)

    _press(view, Qt.Key.Key_Right)

    assert _engine(view).clip_seconds == 4


def test_locking_a_slide_leaves_it_where_it_is(qtbot):
    view = _view(qtbot, _KEYED)
    opened = list(_engine(view).opened)

    _press(view, Qt.Key.Key_Down)

    assert _engine(view).opened == opened
    assert not _will_move_on(view)


def test_new_clip_seconds_reach_a_locked_slide_without_opening_it_again(qtbot):
    view = _view(qtbot, _KEYED)
    _press(view, Qt.Key.Key_Down)
    opened = list(_engine(view).opened)

    view.slideshow.step_clip_seconds(4)
    _settle(view)

    assert _engine(view).clip_seconds == 8
    assert _engine(view).opened == opened


def test_new_clip_seconds_reach_the_image_on_screen_without_opening_it_again(qtbot):
    view = _view(qtbot, _KEYED)
    opened = list(_engine(view).opened)

    view.slideshow.step_clip_seconds(4)
    _settle(view)

    assert _engine(view).clip_seconds == 8
    assert _engine(view).opened == opened


def test_a_slideshow_reopened_on_a_locked_slide_opens_it_locked(qtbot):
    closed = _view(qtbot, _KEYED)
    _press(closed, Qt.Key.Key_Down)
    reopened = _view(qtbot, _KEYED)

    reopened.slideshow.resume(closed.slideshow.state())
    _settle(reopened)

    assert _engine(reopened).clip_seconds == 4
    assert not _will_move_on(reopened)


def test_a_request_keeps_the_image_on_screen_still_moving_and_its_release_lets_it_go(qtbot):
    view = _view(qtbot, _KEYED)

    view.slideshow.pause_for_request(True, "listening…")
    _settle(view)
    while_said = (_engine(view).loop_file, _engine(view).clip_seconds)
    view.slideshow.pause_for_request(False)
    _settle(view)

    assert (while_said, _engine(view).loop_file) == ((True, 4), False)


def test_the_rooms_freeze_holds_it_and_its_resume_lets_it_go(qtbot):
    view = _view(qtbot, _KEYED)

    view.slideshow.set_paused(True)
    assert _engine(view).paused is True

    view.slideshow.set_paused(False)
    assert _engine(view).paused is False


def test_a_locked_slide_stays_locked_through_a_request_and_is_stilled_by_the_rooms_freeze(qtbot):
    view = _view(qtbot, _KEYED)
    _press(view, Qt.Key.Key_Down)

    view.slideshow.pause_for_request(True, "listening…")
    _settle(view)
    view.slideshow.pause_for_request(False)
    _settle(view)
    assert _engine(view).loop_file is True

    view.slideshow.set_paused(True)
    assert _engine(view).paused is True
    view.slideshow.set_paused(False)
    assert _engine(view).paused is False
    assert not _will_move_on(view)


def test_a_request_released_under_the_rooms_freeze_leaves_it_frozen(qtbot):
    view = _view(qtbot, _KEYED)

    view.slideshow.set_paused(True)
    view.slideshow.pause_for_request(True, "listening…")
    _settle(view)
    view.slideshow.pause_for_request(False)
    _settle(view)

    assert _engine(view).paused is True


def test_a_request_leaves_a_clip_playing_and_only_stops_the_slideshow_moving_on(qtbot):
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Right)

    view.slideshow.pause_for_request(True, "listening…")
    _settle(view)

    assert _engine(view).paused is False, (
        "the request is about what is on screen; a video that stopped in the middle of a "
        "sentence would be answering a question nobody asked")
    assert not _will_move_on(view)


def _click(view):
    view.click((view.width() // 2, view.height() // 2))


def _escape(view):
    _press(view, Qt.Key.Key_Escape)


_A_CLICK_OR_ESC = pytest.mark.parametrize("pause_press", [_click, _escape],
                                          ids=["a click on the slide", "Esc"])


@_A_CLICK_OR_ESC
def test_a_pause_press_pauses_a_slideshow_with_no_room_to_ask_at_once_and_a_second_plays_it(
        qtbot, pause_press):
    view = _view(qtbot, _KEYED)

    pause_press(view)
    assert not _will_move_on(view)
    assert _engine(view).paused is True

    pause_press(view)
    assert _will_move_on(view)
    assert _engine(view).paused is False


@_A_CLICK_OR_ESC
def test_a_pause_press_asks_the_room_to_pause_rather_than_pausing_the_slideshow_alone(
        qtbot, pause_press):
    asked = []
    view = _view(qtbot, _KEYED,
                 on_omnipause=lambda: asked.append(True))

    pause_press(view)

    assert asked == [True]
    assert _will_move_on(view)


def test_each_slide_is_opened_in_its_own_right(qtbot):
    view = _view(qtbot, _KEYED)
    _press(view, Qt.Key.Key_Right)
    opened = len(_engine(view).opened)

    _press(view, Qt.Key.Key_Right)

    assert len(_engine(view).opened) == opened + 1


def test_the_engine_is_let_go_by_the_time_closing_the_slideshow_returns(qtbot):
    view = _view(qtbot, _KEYED)

    view.close()

    assert _engine(view).closed is True


def test_a_slideshow_opened_on_one_item_of_a_folder_walks_the_folder_in_its_order(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a"), ("b.png", "image", "id-b"),
                         ("c.png", "image", "id-c")], start=1, shuffle=in_order)

    assert view.slideshow._set.playlist.current()[2] == "id-b"
    _press(view, Qt.Key.Key_Right)
    assert view.slideshow._set.playlist.current()[2] == "id-c"
    _press(view, Qt.Key.Key_Left)
    _press(view, Qt.Key.Key_Left)
    assert view.slideshow._set.playlist.current()[2] == "id-a"


def test_a_folder_walked_in_its_order_wraps_at_either_end(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a"), ("b.png", "image", "id-b")],
                 start=0, shuffle=in_order)

    _press(view, Qt.Key.Key_Left)
    assert view.slideshow._set.playlist.current()[2] == "id-b"
    _press(view, Qt.Key.Key_Right)
    assert view.slideshow._set.playlist.current()[2] == "id-a"


def test_shift_arrows_step_the_versions_of_the_image_on_screen(qtbot, tmp_path):
    enhanced, original = (_png(tmp_path / n) for n in ("e1.png", "src.png"))
    view = _view(qtbot, [(enhanced, "image", "id-a")])
    view.slideshow.set_versions({enhanced: [(enhanced, "image"), (original, "image")]})
    _settle(view)

    _shift(view, Qt.Key.Key_Up)
    assert _media_on_screen(view) == original, (
        "Shift+Up moves within the one image rather than along the set, because a version is "
        "not a neighbor: two versions of an image are compared by texture, which cannot be told "
        "apart from memory, from a thumbnail or over an image that is moving")
    _shift(view, Qt.Key.Key_Up)
    assert _media_on_screen(view) == enhanced


FACE = ((0.4, 0.1, 0.6, 0.3),)


def test_versions_that_arrive_with_places_hand_the_funestra_the_image_on_screens(qtbot, tmp_path):
    enhanced, original = (_png(tmp_path / n) for n in ("e1.png", "src.png"))
    view = _view(qtbot, [(enhanced, "image", "id-a")])

    view.slideshow.set_versions({enhanced: [(enhanced, "image", "Enhance 1", FACE), (original, "image")]})
    _settle(view)

    assert _engine(view).points_told == [FACE]


@_ARROW_KEYS_OR_WASD
def test_shift_right_and_left_step_the_image_on_screen_through_its_fixes(qtbot, tmp_path, arrows):
    image = _png(tmp_path / "e1.png")
    view = _view(qtbot, [(image, "image", "id-a")])

    for arrow in (arrows.right, arrows.left):
        _shift(view, arrow)

    assert (_engine(view).fix_steps, _media_on_screen(view)) == ([1, -1], image)


def test_a_version_stepped_to_goes_up_with_its_own_places(qtbot, tmp_path):
    newest, older = (_png(tmp_path / n) for n in ("e2.png", "e1.png"))
    view = _view(qtbot, [(newest, "image", "id-a")])
    view.slideshow.set_versions({newest: [(newest, "image", "Enhance 2", FACE),
                              (older, "image", "Enhance 1", ((0.0, 0.0, 0.5, 0.5),))]})

    _shift(view, Qt.Key.Key_Up)

    assert _engine(view).points_told[-1] == ((0.0, 0.0, 0.5, 0.5),)


@_ARROW_KEYS_OR_WASD
def test_shift_down_counts_the_enhancements_down_and_shift_up_counts_them_up(
        qtbot, tmp_path, arrows):
    newest, middle, original = (_png(tmp_path / n) for n in ("e2.png", "e1.png", "src.png"))
    view = _view(qtbot, [(newest, "image", "id-a")])
    view.slideshow.set_versions({newest: [(newest, "image", "Enhancement 2/2"),
                              (middle, "image", "Enhancement 1/2"),
                              (original, "image", "Original")]})

    named = []
    for arrow in (arrows.down, arrows.down, arrows.up, arrows.up):
        _shift(view, arrow)
        named.append(view.slideshow.hud_item_note)

    assert named == ["Enhancement 1/2", "Original", "Enhancement 1/2", "Enhancement 2/2"], (
        "Shift with a step key steps through an image's enhancements on the slideshow itself, so "
        "one can be compared against the one below it at full size rather than in a thumbnail")


def test_a_version_shift_stepped_to_comes_up_still_and_holds_the_slideshow(qtbot, tmp_path):
    enhanced, original = (_png(tmp_path / n) for n in ("e1.png", "src.png"))
    view = _view(qtbot, [(enhanced, "image", "id-a"), ("b.png", "image", "id-b")])
    view.slideshow.set_versions({enhanced: [(enhanced, "image"), (original, "image")]})
    _settle(view)

    _shift(view, Qt.Key.Key_Up)
    _runs_out(view)

    assert _engine(view).opened_at_clip_seconds[-1] == 0
    assert _media_on_screen(view) == original


@pytest.mark.parametrize("arrow", [Qt.Key.Key_Left, Qt.Key.Key_Right], ids=["Left", "Right"])
def test_a_plain_arrow_after_comparing_versions_sets_the_slideshow_going_again(
        qtbot, tmp_path, arrow):
    enhanced, original, other = (_png(tmp_path / n) for n in ("e1.png", "src.png", "b.png"))
    view = _view(qtbot, [(enhanced, "image", "id-a"), (other, "image", "id-b")])
    view.slideshow.set_versions({enhanced: [(enhanced, "image"), (original, "image")]})
    _settle(view)
    _shift(view, Qt.Key.Key_Up)

    _press(view, arrow)

    assert _media_on_screen(view) == other
    assert _engine(view).opened_at_clip_seconds[-1] == 4
    assert _will_move_on(view)


def test_clip_seconds_set_while_versions_are_compared_waits_for_the_arrow_that_moves_on(
        qtbot, tmp_path):
    enhanced, original, other = (_png(tmp_path / n) for n in ("e1.png", "src.png", "b.png"))
    view = _view(qtbot, [(enhanced, "image", "id-a"), (other, "image", "id-b")])
    view.slideshow.set_versions({enhanced: [(enhanced, "image"), (original, "image")]})
    _settle(view)
    _shift(view, Qt.Key.Key_Up)
    opened = list(_engine(view).opened)

    view.slideshow.step_clip_seconds(5)
    _settle(view)
    held = (_engine(view).clip_seconds, list(_engine(view).opened))
    _press(view, Qt.Key.Key_Right)

    assert held == (0, opened)
    assert _engine(view).opened_at_clip_seconds[-1] == 9


def test_a_version_landing_while_versions_are_compared_keeps_the_slideshow_held(
        qtbot, tmp_path):
    a, a_base, better = (_png(tmp_path / n) for n in ("a.png", "a0.png", "a2.png"))
    view = _view(qtbot, [(a, "image", "id-a"), ("b.png", "image", "id-b")])
    view.slideshow.set_versions({a: [(a, "image", "Enhancement 1/1"), (a_base, "image", "Original")]})
    _settle(view)
    _shift(view, Qt.Key.Key_Up)

    view.slideshow.note_enhanced("id-a", better)
    _settle(view)
    _runs_out(view)

    assert (_engine(view).clip_seconds, _media_on_screen(view)) == (0, better)


def test_comparing_a_videos_versions_holds_the_slideshow_on_them_too(qtbot):
    view = _view(qtbot, [("clip_evolved.mp4", "video", "id-a"), ("b.png", "image", "id-b")])
    view.slideshow.set_versions({"clip_evolved.mp4": [("clip_evolved.mp4", "video", "Evolved"),
                                                      ("clip.mp4", "video", "Original")]})

    _shift(view, Qt.Key.Key_Down)
    _runs_out(view)

    assert _media_on_screen(view) == "clip.mp4"
    assert _engine(view).loop_file is True


def test_an_image_being_enhanced_is_not_moved_on_early_while_its_versions_are_compared(
        qtbot, tmp_path):
    a, a_base = (_png(tmp_path / n) for n in ("a.png", "a0.png"))
    view = _view(qtbot, [(a, "image", "id-a"), ("b.png", "image", "id-b")], enhancing={"id-a": "running"})
    view.slideshow.set_versions({a: [(a, "image", "Enhancement 1/1"), (a_base, "image", "Original")]})
    _settle(view)
    _shift(view, Qt.Key.Key_Up)

    _time_passes(view, 3)

    assert view.slideshow._set.playlist.current()[2] == "id-a"


def test_shift_arrows_do_nothing_for_an_image_with_one_version(qtbot, tmp_path):
    lone = _png(tmp_path / "only.png")
    view = _view(qtbot, [(lone, "image", "id-a")])
    view.slideshow.set_versions({})
    _settle(view)

    _shift(view, Qt.Key.Key_Up)

    assert _media_on_screen(view) == lone
    assert _engine(view).clip_seconds == view.slideshow.clip_seconds


def test_stepping_to_another_image_starts_its_versions_from_the_top(qtbot, tmp_path):
    first, second, second_base = (_png(tmp_path / n) for n in
                                  ("a.png", "b.png", "b_base.png"))
    view = _view(qtbot, [(first, "image", "id-a"), (second, "image", "id-b")])
    view.slideshow.set_versions({second: [(second, "image"), (second_base, "image")]})
    _settle(view)

    _press(view, Qt.Key.Key_Right)
    _shift(view, Qt.Key.Key_Up)

    assert _media_on_screen(view) == second_base


def test_the_hud_says_which_version_is_on_screen(qtbot, tmp_path):
    enhanced, original = (_png(tmp_path / n) for n in ("e1.png", "src.png"))
    view = _view(qtbot, [(enhanced, "image", "id-a")])
    view.slideshow.set_versions({enhanced: [(enhanced, "image", "Enhancement 1/1"),
                                (original, "image", "Original")]})

    assert view.slideshow.hud_item_note == "Enhancement 1/1"
    _shift(view, Qt.Key.Key_Up)
    assert view.slideshow.hud_item_note == "Original"
    assert view._note.isHidden()


def test_an_image_with_one_version_says_nothing(qtbot, tmp_path):
    view = _view(qtbot, [(_png(tmp_path / "only.png"), "image", "id-a")])
    view.slideshow.set_versions({})
    _settle(view)
    assert view.slideshow.hud_item_note == ""


def test_a_version_step_keeps_the_item_as_the_enhance_target(qtbot, tmp_path):
    enhanced, original = (_png(tmp_path / n) for n in ("e1.png", "src.png"))
    view = _view(qtbot, [(enhanced, "image", "id-a")])
    view.slideshow.set_versions({enhanced: [(enhanced, "image"), (original, "image")]})
    _settle(view)

    _shift(view, Qt.Key.Key_Up)

    assert view.slideshow.voice_target() == "id-a"


def test_a_version_step_re_aims_the_device(qtbot, tmp_path):
    enhanced, original = (_png(tmp_path / n) for n in ("e1.png", "src.png"))
    view = _view(qtbot, [(enhanced, "image", "id-a")])
    view.slideshow.set_versions({enhanced: [(enhanced, "image"), (original, "image")]})
    _settle(view)
    changed = []
    view.slideshow.media_changed.connect(lambda: changed.append(True))

    _shift(view, Qt.Key.Key_Up)

    assert changed == [True]


def _frame_up(view):
    engine = _engine(view)
    if engine is None or view.slideshow._frame_on_funestra is None:
        return None
    on_screen = engine.on_screen
    return on_screen.read_bytes() if on_screen is not None and on_screen.exists() else None


def _showing_a_still(view):
    return _frame_up(view) is not None


def _following(qtbot, folder=(), frame=None, **kw):
    view = _view(qtbot, list(folder), **kw)
    view.slideshow.note_generating("id-run", frame or _png_bytes())
    view.slideshow.follow_what_is_being_made()
    _settle(view)
    return view


def test_opens_over_a_running_generation_showing_its_frame(qtbot):
    view = _following(qtbot)
    assert _media_on_screen(view) == ""
    assert _showing_a_still(view)
    assert _engine(view).loop_file is True


def test_a_run_whose_first_frame_comes_after_the_slideshow_opened_joins_it(qtbot):
    view = _view(qtbot, [])
    assert _engine(view) is None

    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)

    assert _showing_a_still(view)


def test_a_later_frame_replaces_the_one_it_opened_over(qtbot):
    view = _following(qtbot, frame=_png_bytes((10, 10, 10)))

    view.slideshow.note_generating("id-run", _png_bytes((200, 10, 10)))
    _settle(view)

    assert _frame_up(view) == _png_bytes((200, 10, 10))


def test_the_landed_file_takes_over_from_the_frames(qtbot, tmp_path):
    png = _png(tmp_path / "done.png")
    view = _following(qtbot)
    changed = []
    view.slideshow.media_changed.connect(lambda: changed.append(True))

    view.slideshow.note_added(Slide(png, "image", "id-run"))
    _settle(view)

    assert _media_on_screen(view) == png
    assert changed == [True]


def test_frames_are_ignored_once_it_has_landed(qtbot, tmp_path):
    png = _png(tmp_path / "done.png")
    view = _following(qtbot)
    view.slideshow.note_added(Slide(png, "image", "id-run"))
    _settle(view)

    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)

    assert _media_on_screen(view) == png
    assert not _showing_a_still(view)


def test_stepping_leaves_the_live_generation_behind(qtbot, tmp_path):
    a, b = (_png(tmp_path / n) for n in ("a.png", "b.png"))
    view = _following(qtbot, [(a, "image", "id-a"), (b, "image", "id-b")], shuffle=in_order)

    _press(view, Qt.Key.Key_Right)
    view.slideshow.note_generating("id-run", _png_bytes((200, 10, 10)))
    _settle(view)

    assert _media_on_screen(view) == a


def test_a_run_with_no_folder_armed_behind_it_ignores_the_arrows(qtbot):
    view = _following(qtbot)
    _press(view, Qt.Key.Key_Right)
    assert _showing_a_still(view)


def test_a_live_slideshow_drives_no_device(qtbot):
    view = _following(qtbot)
    assert view.slideshow.osr2_drive_target() is None


def test_it_plays_audio_unlike_the_muted_inline_preview(qtbot):
    view = _view(qtbot)
    assert _engine(view).muted is False, (
        "filling the screen with a video is deliberate, so it is heard")


def test_a_scripted_clip_hands_its_motion_to_the_hud(qtbot, tmp_path):
    vid = tmp_path / "c.mp4"
    write_funscript(vid.with_suffix(".funscript"),
                    back_and_forth_actions(2.0, hz=1.0))
    view = _view(qtbot, [(str(vid), "video")])
    assert view.funestra.playback.has_funscript


def test_releasing_the_only_file_ends_a_slideshow_with_nothing_to_reset_to(qtbot, tmp_path):
    video = str(tmp_path / "c.mp4")
    view = _view(qtbot, [(video, "video")])

    view.slideshow.release_media([video])
    _settle(view)

    assert view.slideshow.is_showing() is False


def test_releasing_another_file_leaves_the_slideshow_alone(qtbot, tmp_path):
    kept = str(tmp_path / "kept.mp4")
    view = _view(qtbot, [(kept, "video")])

    view.slideshow.release_media([str(tmp_path / "doomed.mp4")])
    _settle(view)

    assert _media_on_screen(view) == kept


def test_osr2_drive_target_bundles_the_scripted_video(qtbot, tmp_path):
    vid = tmp_path / "c.mp4"
    write_funscript(vid.with_suffix(".funscript"),
                    back_and_forth_actions(2.0, hz=1.0))
    view = _standalone([(str(vid), "video")], shuffle=lambda order: None)

    target = view.slideshow.osr2_drive_target()

    assert target is not None
    path, tgt_player, actions = target
    assert path == str(vid)
    assert tgt_player is view.player, (
        "what the drive follows is what knows where the video on the Funestra has got to")
    assert actions


def test_the_next_video_s_funscript_is_read_before_it_comes_on(qtbot, tmp_path, monkeypatch):
    first, following = tmp_path / "c.mp4", tmp_path / "d.mp4"
    for video in (first, following):
        write_funscript(video.with_suffix(".funscript"), back_and_forth_actions(2.0, hz=1.0))
    read = []

    def reading(path):
        read.append(path.name)
        return read_actions(path)

    monkeypatch.setattr(script_on_the_funestra, "SCRIPTS", DriveScripts(read=reading, now_ns=lambda: 2**62))
    view = _standalone([(str(first), "video"), (str(following), "video")],
                       shuffle=lambda order: None)

    view.slideshow.osr2_drive_target()
    view.slideshow.osr2_drive_target()

    assert read == ["c.funscript", "d.funscript"], (
        "the video on the Funestra is read once, and the one after it is read before it comes on,"
        " so neither is read on the window's thread at the moment it starts")


def test_osr2_drive_target_is_none_for_an_image(qtbot, tmp_path):
    view = _view(qtbot, [(_png(tmp_path / "p.png"), "image")])
    assert view.slideshow.osr2_drive_target() is None


def test_osr2_drive_target_is_none_for_an_unscripted_video(qtbot, tmp_path):
    view = _view(qtbot, [(str(tmp_path / "c.mp4"), "video")])
    assert view.slideshow.osr2_drive_target() is None


def test_the_video_on_screen_is_named_by_the_run_it_came_from(qtbot):
    view = _view(qtbot, [Slide("b.mp4", "video", "beta-1")])
    assert view.slideshow.video_on_screen() == "beta-1"


def test_an_image_or_the_frames_of_a_run_still_going_are_no_video_on_screen(qtbot, tmp_path):
    assert _view(qtbot, [Slide(_png(tmp_path / "p.png"), "image", "alpha-1")]
                 ).slideshow.video_on_screen() is None
    assert _following(qtbot).slideshow.video_on_screen() is None


def test_the_video_on_screen_follows_the_slideshow_onto_the_next_item(qtbot, tmp_path):
    view = _view(qtbot, [Slide(_png(tmp_path / "p.png"), "image", "alpha-1"),
                         Slide("b.mp4", "video", "beta-1")])

    _runs_out(view)

    assert view.slideshow.video_on_screen() == "beta-1"


def test_stepping_re_aims_the_device(qtbot):
    view = _view(qtbot)
    changed = []
    view.slideshow.media_changed.connect(lambda: changed.append(True))
    _press(view, Qt.Key.Key_Right)
    assert changed == [True]


def test_a_request_pauses_the_advance_and_says_so(qtbot):
    view = _view(qtbot, _KEYED)
    assert _will_move_on(view)

    view.slideshow.pause_for_request(True, "Request: no hat…")
    _settle(view)

    assert not _will_move_on(view)
    assert "Request" in words(view._note)


def test_releasing_the_pause_resumes_the_clip_seconds(qtbot):
    view = _view(qtbot, _KEYED)
    view.slideshow.pause_for_request(True, "Request…")
    _settle(view)

    view.slideshow.pause_for_request(False)
    _settle(view)

    assert _will_move_on(view)
    assert view._note.isHidden()


def test_the_slide_stays_put_while_a_request_is_being_said(qtbot):
    view = _view(qtbot, _KEYED)
    view.slideshow.pause_for_request(True, "Request…")
    _settle(view)

    _runs_out(view)

    assert view.slideshow.voice_target() == "id-a"


def test_releasing_the_pause_leaves_a_locked_slide_locked(qtbot):
    view = _view(qtbot, _KEYED)
    view.slideshow.set_locked(True)
    _settle(view)
    view.slideshow.pause_for_request(True, "Request…")
    _settle(view)

    view.slideshow.pause_for_request(False)
    _settle(view)

    assert view.slideshow.locked
    assert not _will_move_on(view)


def test_a_request_targets_the_slide_on_screen(qtbot):
    view = _view(qtbot, _KEYED)
    assert view.slideshow.voice_target() == "id-a"
    _press(view, Qt.Key.Key_Right)
    assert view.slideshow.voice_target() == "id-b"


def test_the_funestras_own_message_shows_over_it_as_in_fun_time(qtbot):
    view = _view(qtbot, _KEYED)
    MessageWriter(view.program.funestras_messages_file).say("no funscripting ahead",
                                                level=MessageLevel.WARNING)

    _settle(view)

    assert "no funscripting ahead" in words(view._note)


def test_a_finished_request_answers_in_the_corner(qtbot):
    view = _view(qtbot, _KEYED)
    view.slideshow.note_request("dropped “a hat” — generating")
    assert "dropped" in words(view._note)


def test_a_clip_the_backend_cannot_open_does_not_park_the_slideshow(qtbot, tmp_path):
    first, second = tmp_path / "a.png", tmp_path / "b.png"
    for path in (first, second):
        Image.new("RGB", (40, 30)).save(path)
    items = [(str(tmp_path / "broken.mp4"), "video", "v-1", None),
             (str(first), "image", "i-1", None),
             (str(second), "image", "i-2", None)]
    view = _view(qtbot, items, shuffle=in_order)
    assert view.slideshow._set.playlist.current()[2] == "v-1"

    _engine(view).idle = True
    view.tick_the_funestra()
    _settle(view)

    assert view.slideshow._set.playlist.current()[2] == "i-1", (
        "a video carries no clip seconds timer, its own length is its clip seconds, so a video that never "
        "reports an end would be a black screen for the rest of the session; it is stepped past "
        "instead")


def test_an_unopenable_clip_is_stepped_past_even_while_locked(qtbot, tmp_path):
    still = tmp_path / "a.png"
    Image.new("RGB", (40, 30)).save(still)
    view = _view(qtbot, [(str(tmp_path / "broken.mp4"), "video", "v-1", None),
                         (str(still), "image", "i-1", None)],
                 shuffle=in_order)
    view.slideshow.set_locked(True)
    _settle(view)

    _engine(view).idle = True
    view.tick_the_funestra()
    _settle(view)

    assert view.slideshow._set.playlist.current()[2] == "i-1", (
        "a lock replays the video it holds, which would hold a video that cannot play forever, "
        "so this one step happens regardless")


_THREE = [("a.png", "image", "id-a"), ("b.png", "image", "id-b"),
          ("c.png", "image", "id-c")]


def test_the_state_names_the_pass_and_the_slide_it_is_on(qtbot):
    view = _view(qtbot, _THREE)
    _press(view, Qt.Key.Key_Right)

    state = view.slideshow.state()

    assert state.order == ("id-a", "id-b", "id-c")
    assert state.current == "id-b"
    assert state.locked is False


def test_a_reopened_slideshow_stands_where_the_last_one_was_closed(qtbot):
    closed = _view(qtbot, _THREE)
    _press(closed, Qt.Key.Key_Right)
    _press(closed, Qt.Key.Key_Right)

    reopened = _view(qtbot, _THREE, shuffle=lambda order: order.reverse())
    assert reopened.slideshow.resume(closed.slideshow.state()) is True, (
        "closing a slideshow is usually a detour, to the folder under the item or a fix in a "
        "tab, so coming back is coming back to that item")

    assert reopened.slideshow._set.playlist.current()[2] == "id-c"
    assert _media_on_screen(reopened) == "c.png"


def test_a_reopened_slideshow_carries_on_in_the_order_it_was_playing(qtbot):
    closed = _view(qtbot, _THREE, shuffle=lambda order: order.reverse())
    _press(closed, Qt.Key.Key_Right)

    reopened = _view(qtbot, _THREE)
    reopened.slideshow.resume(closed.slideshow.state())
    _settle(reopened)

    _press(reopened, Qt.Key.Key_Right)
    assert reopened.slideshow._set.playlist.current()[2] == "id-a", (
        "the fresh order runs a, b, c, so from b it would step on to c; only the closed slideshow's "
        "pass, c, b, a, comes to a here")


def test_a_slide_closed_under_a_lock_reopens_locked(qtbot):
    closed = _view(qtbot, _THREE)
    _press(closed, Qt.Key.Key_Down)
    state = closed.slideshow.state()
    closed.close()

    reopened = _view(qtbot, _THREE)
    reopened.slideshow.resume(state)
    _settle(reopened)

    assert reopened.slideshow.locked
    assert not _will_move_on(reopened)


def test_a_slideshow_takes_up_each_filter_that_leaves_it_something(qtbot):
    view = _view(qtbot, _THREE, library_favorites={"id-a"}, library_enhanced={"id-b", "id-c"})

    view.slideshow.take_up(SlideshowFilters(favorites=True, enhanced=True))
    _settle(view)

    assert (view.slideshow.hud_favorites_filter, view.slideshow.hud_enhanced_filter) == (True, False)
    assert [item[2] for item in view.slideshow._set.playlist._items] == ["id-a"]


def test_a_slideshow_opened_on_an_image_keeps_it_up_under_filters_that_leave_it_out(qtbot):
    view = _view(qtbot, _THREE, start=0, library_enhanced={"id-b", "id-c"})

    view.slideshow.take_up(SlideshowFilters(enhanced=True), keep_the_slide=True)
    _settle(view)

    assert view.slideshow.hud_enhanced_filter
    assert view.slideshow._set.playlist.current()[2] == "id-a"
    _press(view, Qt.Key.Key_Right)
    assert view.slideshow._set.playlist.current()[2] == "id-b"


def test_a_slideshow_closed_looping_actions_reopens_looping_them_where_it_stood(qtbot):
    library = SlideshowActions(neighbors=_around, slides=slides_named(
        Slide("a.png", "image", "id-a"), Slide("c.png", "image", "id-c")))
    closed = _view(qtbot, _MORE_THAN_ONE_ROW, actions=library)
    for _stop in ("the lock", "the seed row", "the action column"):
        _press(closed, Qt.Key.Key_E)
    _press(closed, Qt.Key.Key_Right)

    reopened = _view(qtbot, _MORE_THAN_ONE_ROW, actions=library)
    reopened.slideshow.resume(closed.slideshow.state())
    _settle(reopened)

    assert reopened.slideshow.hud_map() == closed.slideshow.hud_map()
    assert reopened.slideshow.hud_map().loop == "action"
    assert _media_on_screen(reopened) == "c.png"


def test_a_slideshow_of_a_set_without_that_slide_starts_fresh(qtbot):
    closed = _view(qtbot, _THREE)
    _press(closed, Qt.Key.Key_Down)

    elsewhere = _view(qtbot, [("x.png", "image", "id-x"), ("y.png", "image", "id-y")])
    assert elsewhere.slideshow.resume(closed.slideshow.state()) is False

    assert elsewhere.slideshow._set.playlist.current()[2] == "id-x"
    assert not elsewhere.slideshow.locked


def test_a_reopened_slideshow_shows_the_version_that_was_on_screen(qtbot, tmp_path):
    enhanced, original = (_png(tmp_path / n) for n in ("e1.png", "src.png"))
    levels = {enhanced: [(enhanced, "image"), (original, "image")]}
    closed = _view(qtbot, [(enhanced, "image", "id-a")])
    closed.slideshow.set_versions(levels)
    _settle(closed)
    _shift(closed, Qt.Key.Key_Down)

    reopened = _view(qtbot, [(enhanced, "image", "id-a")])
    reopened.slideshow.set_versions(levels)
    _settle(reopened)
    reopened.slideshow.resume(closed.slideshow.state())
    _settle(reopened)

    assert _media_on_screen(reopened) == original, (
        "the versions are armed before the resume, as the gallery does: the resume steps to the "
        "version that was on screen through the versions the slideshow already holds")


def test_a_slideshow_following_a_running_generation_resumes_nothing(qtbot):
    closed = _view(qtbot, _THREE)
    live = _following(qtbot)

    assert live.slideshow.resume(closed.slideshow.state()) is False
    assert live.slideshow._set.current_prompt_id() == "id-run"


def test_the_state_read_as_a_slideshow_closes_still_shows_its_lock(qtbot):
    view = _view(qtbot, _THREE)
    _press(view, Qt.Key.Key_Down)
    seen = []
    view.slideshow.closed.connect(lambda slideshow: seen.append(slideshow.state()))

    view.close()

    assert seen[0].current == "id-a"
    assert seen[0].locked


def test_a_run_that_starts_to_look_like_something_joins_the_slideshow(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a")])

    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)

    assert len(view.slideshow._set.playlist) == 2
    assert view.slideshow._set.playlist.current()[2] == "id-a"
    assert ahead(view.slideshow._set.playlist, 1)[1] == LIVE
    assert view.slideshow.holds("id-run")


def test_a_live_slide_shows_the_newest_frame_while_it_is_on_screen(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a")])
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)
    _press(view, Qt.Key.Key_Right)

    later = _png_bytes(color=(200, 40, 40))
    view.slideshow.note_generating("id-run", later)
    _settle(view)

    assert _frame_up(view) == later


def test_a_live_slide_becomes_the_file_when_the_run_lands(qtbot, tmp_path):
    landed = _png(tmp_path / "landed.png")
    view = _view(qtbot, [(_png(tmp_path / "a.png"), "image", "id-a")])
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)
    _press(view, Qt.Key.Key_Right)

    view.slideshow.note_added(Slide(landed, "image", "id-run", None))
    _settle(view)

    assert len(view.slideshow._set.playlist) == 2
    assert view.slideshow._set.playlist.current() == (landed, "image", "id-run", None)
    assert _media_on_screen(view) == landed


def test_a_run_that_was_cancelled_leaves_the_slideshow(qtbot, tmp_path):
    view = _view(qtbot, [(_png(tmp_path / "a.png"), "image", "id-a")])
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)

    view.slideshow.note_in_flight(set())
    _settle(view)

    assert len(view.slideshow._set.playlist) == 1
    assert not view.slideshow.holds("id-run")


def test_a_run_still_going_keeps_its_slide(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a")])
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)

    view.slideshow.note_in_flight({"id-run"})
    _settle(view)

    assert view.slideshow.holds("id-run")


def test_culling_a_slide_being_made_calls_nothing_off(qtbot, tmp_path):
    condemned = []
    view = _view(qtbot, [(_png(tmp_path / "a.png"), "image", "id-a")],
                 actions=SlideshowActions(delete=condemned.append))
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)
    _press(view, Qt.Key.Key_Right)

    _press(view, Qt.Key.Key_Up)

    assert condemned == [], (
        "the run is on the GPU and its row is a record of that, not an image that has been "
        "judged")
    assert not view.slideshow.holds("id-run")


def test_a_culled_run_does_not_come_back_on_its_next_frame(qtbot, tmp_path):
    view = _view(qtbot, [(_png(tmp_path / "a.png"), "image", "id-a")])
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)
    _press(view, Qt.Key.Key_Right)
    _press(view, Qt.Key.Key_Up)

    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)

    assert not view.slideshow.holds("id-run")


def test_locking_a_slide_being_made_asks_for_no_enhancement(qtbot, tmp_path):
    asked = []
    view = _view(qtbot, [(_png(tmp_path / "a.png"), "image", "id-a")],
                 actions=SlideshowActions(enhance=lambda pid: asked.append(pid) or True))
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)
    _press(view, Qt.Key.Key_Right)

    _press(view, Qt.Key.Key_Down)

    assert asked == []
    assert view.slideshow.locked


def test_a_run_followed_full_screen_is_one_slide_however_many_frames_it_sends(qtbot):
    view = _following(qtbot)

    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)

    assert len(view.slideshow._set.playlist) == 1


def test_a_slide_still_being_made_says_so(qtbot, tmp_path):
    view = _view(qtbot, [(_png(tmp_path / "a.png"), "image", "id-a")])
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)

    _press(view, Qt.Key.Key_Right)

    assert view.slideshow.hud_item_note == "Generating…", (
        "an early iteration looks exactly like a bad generation, so the corner says which")


def test_the_order_pair_asks_the_gallery_for_the_side_in_that_order(qtbot):
    asked = []
    view = _view(qtbot, on_reorder=lambda items, latest: asked.append((items, latest)))

    view.slideshow.slideshow_order(latest=True)
    _settle(view)
    view.slideshow.slideshow_order(latest=False)
    _settle(view)

    assert asked == [(view.slideshow, True), (view.slideshow, False)]


def test_a_reorder_puts_the_top_of_the_new_set_on_screen_and_lets_go(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b", "c"))
    view.slideshow.slideshow_step(1)
    _settle(view)
    view.slideshow.slideshow_toggle_lock()
    _settle(view)

    view.slideshow.reorder(_named(tmp_path, "e", "d"), order_label=LATEST_LABEL)
    _settle(view)

    assert view.slideshow._set.playlist.current()[2] == "e"
    assert view.slideshow.locked is False
    assert view.slideshow.hud_order_label == "Latest"


def test_a_reorder_keeping_the_slide_leaves_the_image_up_and_browses_on(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b", "c"))
    view.slideshow.slideshow_step(1)
    _settle(view)
    shown = _put_up(view)

    view.slideshow.reorder(_named(tmp_path, "d", "b"), order_label=LATEST_LABEL, keep_slide=True)
    _settle(view)

    assert shown == []
    assert view.slideshow._set.playlist.current()[2] == "b"
    assert [item[2] for item in view.slideshow._set.playlist._items] == ["d", "b"]


def test_a_configuration_rows_button_puts_it_up_and_loops_its_seeds(qtbot):
    a_configuration = Slide("c.png", "image", "id-c")
    around = lambda pid: NavMapNeighbors(  # noqa: E731
        column=(NavMapRow(a_configuration, "E629425B", configuration=True),)
        if pid == "id-a" else (),
        seeds=(Slide("d.png", "image", "id-d"),) if pid == "id-c" else ())
    view = _view(qtbot, _KEYED, actions=SlideshowActions(neighbors=around, actions_of=_actions_of))
    shown = _put_up(view)

    view.slideshow.action_presses.filter("e629425b")
    _settle(view)

    assert shown == ["id-c"]
    assert (view.slideshow.hud_action_filter, view.slideshow.hud_map().loop) == ("", "seed")


class TestMovingTheSlideshowsHud:
    @staticmethod
    def _slideshow(qtbot, moves):
        return _standalone([("scene one.png", "image")], shuffle=in_order,
                           actions=SlideshowActions(move_hud=moves.append))

    @_ARROW_KEYS_OR_WASD
    def test_each_ctrl_arrow_asks_for_that_direction(self, qtbot, arrows):
        moves: list[str] = []
        slideshow = self._slideshow(qtbot, moves)

        for key in (arrows.left, arrows.right, arrows.up, arrows.down):
            slideshow.take_key(QKeyEvent(QKeyEvent.Type.KeyPress, key,
                                         Qt.KeyboardModifier.ControlModifier))

        assert moves == ["left", "right", "up", "down"], (
            "both sets of keys move the HUD, the ones a Fun Time session gives its portrait Funestra and its "
            "landscape one, since a Standalone slideshow can be either orientation")

    @_ARROW_KEYS_OR_WASD
    def test_an_arrow_with_no_ctrl_asks_for_no_move(self, qtbot, arrows):
        moves: list[str] = []
        slideshow = self._slideshow(qtbot, moves)

        slideshow.take_key(QKeyEvent(QKeyEvent.Type.KeyPress, arrows.right,
                                     Qt.KeyboardModifier.NoModifier))

        assert moves == []


def test_a_slideshow_opened_while_an_image_of_it_is_being_enhanced_opens_on_it(qtbot):
    view = _view(qtbot, _THREE, enhancing={"id-c": "running"})

    assert _media_on_screen(view) == "c.png"


def test_an_image_being_enhanced_holds_the_screen_for_half_the_clip_seconds(qtbot):
    view = _view(qtbot, _THREE, enhancing={"id-a": "running"})

    assert _engine(view).held_for == 2


def test_an_image_being_made_makes_its_move_at_the_ordinary_clip_seconds(qtbot):
    view = _view(qtbot, _THREE, enhancing={"id-a": "running"})

    assert _engine(view).clip_seconds == 4


def test_the_better_version_landing_on_screen_holds_for_the_whole_clip_seconds(qtbot):
    view = _view(qtbot, _THREE, enhancing={"id-a": "running"})

    view.slideshow.note_enhanced("id-a", "a_enhanced.png")
    _settle(view)

    assert _media_on_screen(view) == "a_enhanced.png"
    assert (_engine(view).clip_seconds, _engine(view).held_for) == (4, None)


def test_an_image_still_being_generated_holds_the_screen_for_half_the_clip_seconds(qtbot):
    view = _view(qtbot, _THREE)
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)
    view.slideshow.slideshow_step(1)
    _settle(view)

    assert (view.slideshow._set.playlist.current()[2], _engine(view).held_for) == ("id-run", 2)


def test_a_frozen_room_holds_an_image_still_being_generated_until_it_thaws(qtbot):
    view = _view(qtbot, _THREE)
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)
    view.slideshow.slideshow_step(1)
    _settle(view)

    view.slideshow.set_paused(True)
    _settle(view)
    frozen = (_engine(view).paused, view.slideshow._set.playlist.current()[2])
    view.slideshow.set_paused(False)
    _settle(view)

    assert frozen == (True, "id-run")
    assert (_engine(view).paused, _engine(view).held_for) == (False, 2)


def test_a_slideshow_picked_back_up_opens_on_what_is_being_made_then_where_it_left_off(qtbot):
    closed = _view(qtbot, _THREE)
    closed.slideshow.slideshow_step(1)
    _settle(closed)
    reopened = _view(qtbot, _THREE, enhancing={"id-c": "running"})

    assert reopened.slideshow.resume(closed.slideshow.state()) is True

    assert reopened.slideshow._set.playlist.current()[2] == "id-c"
    assert ahead(reopened.slideshow._set.playlist, 1)[2] == "id-b"


def test_a_slideshow_picked_back_up_on_a_locked_slide_stays_on_it(qtbot):
    closed = _view(qtbot, _THREE)
    closed.slideshow.slideshow_step(1)
    _settle(closed)
    _press(closed, Qt.Key.Key_Down)
    reopened = _view(qtbot, _THREE, enhancing={"id-c": "running"})

    reopened.slideshow.resume(closed.slideshow.state())
    _settle(reopened)

    assert reopened.slideshow._set.playlist.current()[2] == "id-b"
    assert reopened.slideshow.locked


def test_the_version_the_last_slideshow_was_on_is_not_stepped_on_what_is_being_made(
        qtbot, tmp_path):
    a, a_base, c, c_base = (_png(tmp_path / n) for n in ("a.png", "a0.png", "c.png", "c0.png"))
    items = [(a, "image", "id-a"), (c, "image", "id-c")]
    levels = {a: [(a, "image", "Enhancement 1/1"), (a_base, "image", "Original")],
              c: [(c, "image", "Enhancement 1/1"), (c_base, "image", "Original")]}
    closed = _view(qtbot, items)
    closed.slideshow.set_versions(levels)
    _settle(closed)
    _shift(closed, Qt.Key.Key_Up)
    reopened = _view(qtbot, items, enhancing={"id-c": "running"})
    reopened.slideshow.set_versions(levels)
    _settle(reopened)

    reopened.slideshow.resume(closed.slideshow.state())
    _settle(reopened)

    assert _media_on_screen(reopened) == c


def test_a_slideshow_told_to_lead_with_what_is_being_made_puts_it_on_screen_now(qtbot):
    view = _view(qtbot, _THREE)
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)

    view.slideshow.lead_with_what_is_being_made()
    _settle(view)

    assert view.slideshow._set.playlist.current()[2] == "id-run"
    assert _frame_up(view) == _png_bytes()


def test_an_image_enhanced_during_the_slideshow_steps_its_versions_without_reopening(
        qtbot, tmp_path):
    a, better, b = (_png(tmp_path / n) for n in ("a.png", "a_enhanced.png", "b.png"))
    view = _view(qtbot, [(a, "image", "id-a"), (b, "image", "id-b")])
    view.slideshow.set_versions({})
    _settle(view)
    view.slideshow.note_enhanced("id-a", better)
    _settle(view)

    view.slideshow.add_versions({better: [(better, "image", "Enhancement 1/1"), (a, "image", "Original")]})
    _settle(view)
    _shift(view, Qt.Key.Key_Up)

    assert _media_on_screen(view) == a
    assert view.slideshow.hud_item_note == "Original"


def test_an_image_being_enhanced_shows_the_enhancement_as_it_comes_in(qtbot):
    view = _view(qtbot, _THREE)
    frame = _png_bytes()

    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": frame})
    _settle(view)

    assert _frame_up(view) == frame


def test_each_new_frame_of_the_enhancement_replaces_the_last(qtbot):
    view = _view(qtbot, _THREE)
    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes()})
    _settle(view)
    newer = _png_bytes(color=(200, 40, 40))

    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": newer})
    _settle(view)

    assert _frame_up(view) == newer


def test_the_finished_enhancement_takes_the_place_of_its_frames(qtbot):
    view = _view(qtbot, _THREE)
    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes()})
    _settle(view)

    view.slideshow.note_enhanced("id-a", "a_enhanced.png")
    _settle(view)

    assert _media_on_screen(view) == "a_enhanced.png"


def test_an_enhancement_that_starts_on_screen_carries_the_images_move_onto_its_frames(qtbot):
    view = _view(qtbot, _THREE)

    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes()})
    _settle(view)

    engine = _engine(view)
    assert (engine.opened, len(engine.swapped)) == ([Path("a.png")], 1)


def test_an_image_come_to_while_it_is_enhanced_opens_on_its_newest_frame(qtbot):
    view = _view(qtbot, _THREE)
    frame_of_b = _png_bytes(color=(30, 160, 60))
    view.slideshow.note_enhancing({"id-b": "running"}, frames={"id-b": frame_of_b})
    _settle(view)

    _runs_out(view)

    assert view.slideshow._set.playlist.current()[2] == "id-b"
    assert _frame_up(view) == frame_of_b


def test_a_slideshow_following_a_run_stays_on_it_when_its_clip_seconds_run_out(qtbot, tmp_path):
    a, b, c = (_png(tmp_path / n) for n in ("a.png", "b.png", "c.png"))
    view = _following(qtbot, [(a, "image", "id-a"), (b, "image", "id-b"), (c, "image", "id-c")], shuffle=in_order)

    _runs_out(view)
    still_following = _frame_up(view) == _png_bytes()
    _press(view, Qt.Key.Key_Right)

    assert still_following
    assert _media_on_screen(view) == a


def test_a_locked_image_being_enhanced_is_held_by_the_lock_not_moved_on_early(qtbot):
    view = _view(qtbot, _KEYED,
                 actions=SlideshowActions(enhance=lambda prompt_id: True))
    _press(view, Qt.Key.Key_Down)
    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes()})
    _settle(view)

    _runs_out(view)
    _time_passes(view, 10)

    assert (_engine(view).clip_seconds, _engine(view).loop_file) == (4, True)
    assert view.slideshow._set.playlist.current()[2] == "id-a"


def test_a_cancelled_enhancement_puts_the_image_itself_back(qtbot):
    view = _view(qtbot, _THREE)
    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes()})
    _settle(view)

    view.slideshow.note_enhancing({})
    _settle(view)

    assert _media_on_screen(view) == "a.png"
    assert _frame_up(view) is None


def test_an_image_whose_enhancement_stops_comes_back_on_the_move_it_was_on(qtbot):
    view = _view(qtbot, _THREE)
    engine = _engine(view)
    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes()})
    _settle(view)
    opened_while_it_was_made = len(engine.opened)

    view.slideshow.note_enhancing({})
    _settle(view)

    assert len(engine.opened) == opened_while_it_was_made
    assert engine.swapped[-1] == Path("a.png")


def test_an_image_whose_enhancement_stops_takes_the_whole_clip_seconds_again(qtbot):
    view = _view(qtbot, _THREE, enhancing={"id-a": "running"})
    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes()})
    _settle(view)

    view.slideshow.note_enhancing({})
    _settle(view)

    assert _engine(view).held_for is None


def test_an_image_whose_enhancement_is_waiting_shows_as_itself(qtbot):
    view = _view(qtbot, _THREE)

    view.slideshow.note_enhancing({"id-a": "queued"}, frames={})
    _settle(view)

    assert _media_on_screen(view) == "a.png"
    assert _frame_up(view) is None


def test_a_version_stepped_to_while_the_image_is_enhanced_stays_up(qtbot, tmp_path):
    a, a_base = (_png(tmp_path / n) for n in ("a.png", "a0.png"))
    view = _view(qtbot, [(a, "image", "id-a"), ("b.png", "image", "id-b")])
    view.slideshow.set_versions({a: [(a, "image", "Enhancement 1/1"), (a_base, "image", "Original")]})
    _settle(view)
    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes()})
    _settle(view)

    _shift(view, Qt.Key.Key_Up)
    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes(color=(1, 2, 3))})
    _settle(view)

    assert _media_on_screen(view) == a_base


def test_a_closing_slideshow_ends_its_funestra_so_no_file_is_held_open(qtbot):
    view = _standalone(_ITEMS, shuffle=in_order)

    view.close()

    assert (view.program.ended, view.engine.closed) == (True, True)


def test_a_run_the_slideshow_opened_on_comes_back_finished_after_the_image_on_screen(qtbot):
    view = _view(qtbot, [("a.png", "image", "id-a"), ("b.png", "image", "id-b")])
    view.slideshow.note_generating("id-run", _png_bytes())
    _settle(view)
    view.slideshow.lead_with_what_is_being_made()
    _settle(view)
    assert view.slideshow._set.playlist.current()[2] == "id-run"
    _runs_out(view)
    moved_on_to = _media_on_screen(view)

    view.slideshow.note_added(Slide("run.png", "image", "id-run"))
    _settle(view)
    _runs_out(view)

    assert moved_on_to == "a.png"
    assert _media_on_screen(view) == "run.png"


def test_a_finished_image_comes_up_before_the_next_runs_first_frames(qtbot):
    view = _view(qtbot, _THREE)
    view.slideshow.note_generating("id-first", _png_bytes())
    _settle(view)
    _runs_out(view)
    _runs_out(view)

    view.slideshow.note_added(Slide("first.png", "image", "id-first"))
    _settle(view)
    view.slideshow.note_generating("id-second", _png_bytes(color=(200, 40, 40)))
    _settle(view)
    _runs_out(view)
    first_up = _media_on_screen(view)
    _runs_out(view)

    assert first_up == "first.png"
    assert view.slideshow._set.playlist.current()[2] == "id-second"


def test_locking_an_image_shows_its_enhancement_on_the_move_to_the_finished_image(qtbot):
    view = _view(qtbot, _KEYED,
                 actions=SlideshowActions(enhance=lambda prompt_id: True))
    whole, face, hand = (_png_bytes(color=color) for color in ((1, 2, 3), (4, 5, 6), (7, 8, 9)))
    engine = _engine(view)

    _press(view, Qt.Key.Key_Down)
    for frame in (whole, face, hand):
        view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": frame})
        _settle(view)
    each_on_the_images_move = [swapped.read_bytes() for swapped in engine.swapped]
    _runs_out(view)
    held_under_the_lock = (view.slideshow._set.playlist.current()[2], _frame_up(view))
    view.slideshow.note_enhanced("id-a", "a_enhanced.png")
    _settle(view)

    assert each_on_the_images_move == [whole, face, hand]
    assert held_under_the_lock == ("id-a", hand)
    assert _media_on_screen(view) == "a_enhanced.png"


def test_an_enhancement_landing_on_a_locked_image_carries_on_the_frames_move(qtbot, tmp_path):
    view = _view(qtbot, _KEYED,
                 actions=SlideshowActions(enhance=lambda prompt_id: True))
    engine = _engine(view)
    _press(view, Qt.Key.Key_Down)
    view.slideshow.note_enhancing({"id-a": "running"}, frames={"id-a": _png_bytes()})
    _settle(view)
    opened_while_it_was_made = len(engine.opened)
    better = _png(tmp_path / "a_enhanced.png")

    view.slideshow.note_enhanced("id-a", better)
    _settle(view)
    view.slideshow.note_enhancing({}, frames={})
    _settle(view)

    assert len(engine.opened) == opened_while_it_was_made
    assert engine.swapped[-1] == Path(better)
    assert _media_on_screen(view) == better


def test_an_enhancement_landing_on_an_older_version_stepped_to_counts_from_the_new_one(
        qtbot, tmp_path):
    a, a_base, better = (_png(tmp_path / n) for n in ("a.png", "a0.png", "a2.png"))
    view = _view(qtbot, [(a, "image", "id-a"), ("b.png", "image", "id-b")])
    view.slideshow.set_versions({a: [(a, "image", "Enhancement 1/1"), (a_base, "image", "Original")]})
    _settle(view)
    _shift(view, Qt.Key.Key_Up)

    view.slideshow.note_enhanced("id-a", better)
    _settle(view)
    view.slideshow.add_versions({better: [(better, "image", "Enhancement 2/2"),
                              (a, "image", "Enhancement 1/2"), (a_base, "image", "Original")]})

    assert _media_on_screen(view) == better
    assert view.slideshow.hud_item_note == "Enhancement 2/2"


def test_the_funestra_takes_the_clip_seconds_with_the_pass_it_is_handed(qtbot):
    view = _standalone(_ITEMS, shuffle=lambda order: None)

    assert view.engine.clip_seconds == 4


def test_a_name_that_cannot_be_worked_out_leaves_the_item_line_blank(qtbot):
    view = _view(qtbot, _KEYED)
    _settle(view)
    view.slideshow._actions = SlideshowActions(name_of=lambda prompt_id: f"name of {prompt_id}")
    assert view.slideshow.hud_item_name == "name of id-a"

    def cannot_name(prompt_id):
        raise RuntimeError("the gallery has no such row")

    view.slideshow._actions = SlideshowActions(name_of=cannot_name)

    assert view.slideshow.hud_item_name == ""


def test_a_requests_line_stays_up_long_enough_to_be_read(qtbot):
    view = _view(qtbot)

    view.request_message("Request submitted")
    assert view._note_timer.interval() == 3000

    view.request_message("Moved her to a tropical beach at golden hour, the way your beach "
                      "prompts usually have it, and kept the pose and the lighting as they were.")
    assert view._note_timer.interval() > 3000


@pytest.mark.parametrize("said", ["Locked", "Including no other items, so this one stays up a "
                                            "while longer than a word or two would"])
def test_every_message_stays_up_as_long_as_its_words_take_to_read(qtbot, said):
    view = _view(qtbot)

    view.flash(said)

    assert view._note_timer.interval() == time_to_read_ms(said), (
        "a press's message, a spoken command's and a request's all stay up for the reading "
        "time of their words, the same rule a Fun Time session's messages follow")


class _HeldRadio:
    def __init__(self) -> None:
        self.ticked: tuple | None = None
        self.closed = False

    def tick(self, *, image, level, paused) -> None:
        self.ticked = (image, level, paused)

    def close(self) -> None:
        self.closed = True


class _ARadio:
    def __init__(self) -> None:
        self.held = _HeldRadio()

    def held_by_a_slideshow(self) -> _HeldRadio:
        return self.held


def test_the_radio_its_slideshow_holds_plays_over_an_image_at_the_funestras_own_volume(qtbot):
    radio = _ARadio()
    view = _view(qtbot, _KEYED, radio=radio, volume=VolumeHud(volume=40, muted=False))
    _engine(view).showing_image = True

    _the_slideshow_follows_the_funestra(view)

    assert radio.held.ticked == (True, 40, False)


def test_a_status_read_off_the_window_thread_reaches_the_radio_on_the_window_thread(qtbot):
    radio, told_on = _ARadio(), []
    radio.held.tick = lambda **_said: told_on.append(threading.current_thread())
    view = _view(qtbot, _KEYED, radio=radio)
    told_on.clear()

    reader = threading.Thread(target=view.slideshow.channel.status)
    reader.start()
    reader.join()
    on_the_readers_thread = list(told_on)
    QCoreApplication.processEvents()

    assert (on_the_readers_thread, told_on) == ([], [threading.main_thread()])


def test_the_radio_gives_way_to_a_video_and_stops_with_the_pause(qtbot):
    radio = _ARadio()
    view = _view(qtbot, [("b.mp4", "video", "id-b")], radio=radio)
    _the_slideshow_follows_the_funestra(view)
    assert radio.held.ticked == (False, 100, False)

    view.slideshow.set_paused(True)
    _the_slideshow_follows_the_funestra(view)

    assert radio.held.ticked == (False, 100, True)


def test_a_muted_funestra_plays_no_radio(qtbot):
    radio = _ARadio()
    view = _view(qtbot, _KEYED, radio=radio, volume=VolumeHud(volume=40, muted=True))

    _the_slideshow_follows_the_funestra(view)

    assert radio.held.ticked[1] is None


def test_a_closing_slideshow_lets_its_hold_on_the_radio_go(qtbot):
    radio = _ARadio()
    view = _view(qtbot, _KEYED, radio=radio)

    view.close()

    assert radio.held.closed is True


def test_the_funestra_opens_with_its_sound_on(qtbot):
    view = _view(qtbot, _KEYED)

    assert (_engine(view).volume, _engine(view).muted) == (100, False)


def test_the_funestra_opens_at_the_volume_its_slideshow_was_left_at(qtbot):
    view = _view(qtbot, _KEYED, volume=VolumeHud(volume=40, muted=False))

    assert (_engine(view).volume, _engine(view).muted) == (40, False)


def test_the_volume_it_was_opened_at_is_no_move_of_his_to_tell_the_gallery(qtbot):
    moved = []
    view = _view(qtbot, _KEYED, volume=VolumeHud(volume=40, muted=False),
                 on_volume_moved=moved.append)

    _the_slideshow_follows_the_funestra(view)
    _the_slideshow_follows_the_funestra(view)

    assert moved == []


def _a_scripted_video_with_its_hud_up(qtbot, tmp_path, **how):
    video = tmp_path / "c.mp4"
    write_funscript(video.with_suffix(".funscript"), back_and_forth_actions(60.0, hz=0.9))
    return _view(qtbot, [(str(video), "video")], orientation="portrait", motion=FakeMotion(), **how)


def _readout_at(view, position_ms: float, hand: DriveHud) -> DriveHud:
    view.player.readout(hand)
    _engine(view).position_ms = position_ms
    view._clock.now += 0.1
    view.slideshow.tick()
    view.shown.hud_changed()
    view.tick_the_funestra()
    return view.player.readout(hand)


_HAND = DriveHud(speed=40, amplitude=60, center=50, position=4000, driven=DRIVEN_BY_ROBOT_HAND,
                 let_go=0.4, waveform=(0.4,) * TRACE_SAMPLES, edge=0.4)


def test_core_draws_the_readout_the_funestra_works_out_and_none_of_its_own(qtbot, tmp_path):
    view = _a_scripted_video_with_its_hud_up(qtbot, tmp_path)

    _readout_at(view, 1234.0, _HAND)
    readout = view.slideshow.osr2_readout(_HAND)

    assert drive_text(readout) == view.program.osr2_readout_file.read_text(encoding="utf-8")
    assert (readout.driven, readout.speed) == (DRIVEN_BY_FUNSCRIPT, _HAND.speed)


def test_the_peaks_of_the_funscripts_line_keep_their_heights_as_the_video_plays(qtbot, tmp_path):
    view = _a_scripted_video_with_its_hud_up(qtbot, tmp_path)
    readouts = [_readout_at(view, 5000.0 + at, _HAND) for at in range(0, 700, 37)]

    heights_at_either_end = {*readouts[0].waveform, *readouts[-1].waveform}
    for readout in readouts:
        assert set(readout.waveform[10:-10]) <= heights_at_either_end


def test_the_robot_hands_own_readout_shows_until_the_funestra_has_one(qtbot, tmp_path):
    view = _a_scripted_video_with_its_hud_up(qtbot, tmp_path)

    assert view.player.readout(_HAND) == _HAND


def test_a_funestra_that_has_gone_is_listened_to_no_longer(qtbot, tmp_path):
    class Listening(AtOnce):
        closed = False

        def close(self):
            self.closed = True

    listening = Listening()
    view = _a_scripted_video_with_its_hud_up(qtbot, tmp_path, off_the_loop=lambda: listening)

    view.close()

    assert listening.closed


def test_the_player_says_where_the_video_has_got_to_since_the_funestra_last_said(qtbot):
    clock = _Clock()
    view = _view(qtbot, [("b.mp4", "video", "id-b")], clock=clock)
    assert view.slideshow.playhead.position() == 0
    _engine(view).position_ms = 12345.6
    _settle(view)

    clock.now += 0.1

    assert view.slideshow.playhead.position() == 12445


def test_the_drive_is_told_the_funestra_drives_the_osr2_from_its_videos_funscript(qtbot):
    view = _view(qtbot, [("b.mp4", "video", "id-b")])

    view.player.let_the_script_drive(True)
    view.player.let_the_script_drive(False)

    assert view.program.sent[-2:] == ["SET_TCODE_ENABLED 1", "SET_TCODE_ENABLED 0"]


def test_the_drive_is_told_the_funestra_holds_the_scripts_depth_to_the_max_intensity(qtbot):
    view = _view(qtbot, [("b.mp4", "video", "id-b")])

    view.player.set_max_intensity(60)

    assert view.program.sent[-1] == "SET_MAX_INTENSITY 60"


@pytest.mark.parametrize(("has_funscript", "resting", "drives"),
                         [("1", "0", True), ("1", "1", False), ("0", "0", False)])
def test_the_script_has_the_osr2_while_the_funestra_has_one_that_is_not_resting(
        has_funscript, resting, drives):
    player = PlayerOnItsOwnFunestra(send=lambda _verb: True, readout=lambda hand: hand)

    player.heard({"position_ms": "0", "has_funscript": has_funscript,
                  "funscript_resting": resting})

    assert player.script_drives is drives


def test_the_slideshow_says_when_its_funestra_takes_the_osr2_or_gives_it_up(qtbot):
    view = _view(qtbot, [("b.mp4", "video", "id-b")])
    turns = []
    view.slideshow.script_turn_changed.connect(lambda: turns.append(view.player.script_drives))
    fields = {"position_ms": "0", "has_funscript": "1", "funscript_resting": "0"}

    view.shown._heard_from_the_funestra(fields, {})
    view.shown._heard_from_the_funestra(fields, {})
    view.shown._heard_from_the_funestra({**fields, "funscript_resting": "1"}, {})

    assert turns == [True, False]


def test_a_paused_video_stays_where_the_funestra_last_said(qtbot):
    clock = _Clock()
    view = _view(qtbot, [("b.mp4", "video", "id-b")], clock=clock)
    _engine(view).position_ms = 12345.6
    view.slideshow.set_paused(True)
    _settle(view)

    clock.now += 0.1

    assert view.slideshow.playhead.position() == 12345


def test_a_slideshow_shown_again_where_it_already_is_is_left_alone(qtbot):
    view = _view(qtbot, _KEYED)
    shown = len(view.program.shown_on)

    view.resize(1280, 720)

    assert len(view.program.shown_on) == shown, (
        "showing a window hands it the keyboard, so a slideshow given a new set where it "
        "already plays must not take the keyboard from Core each time")


def test_a_minimized_slideshow_shown_where_it_was_comes_back(qtbot):
    view = _view(qtbot, _KEYED)
    view.program.minimize()
    shown = len(view.program.shown_on)

    view.resize(1280, 720)

    assert (len(view.program.shown_on), view.program.minimized) == (shown + 1, False)


def test_each_press_on_its_hud_is_written_down_with_what_became_of_it(qtbot, caplog):
    view = _on_screen_wearing_its_hud(qtbot, _view(qtbot))
    view.shown.room_paused(True)

    with caplog.at_level("INFO", logger="origenerator.gui.on_its_own_funestra"):
        view.click(button_on_screen(view, "portrait_minimize"))

    assert view.program.minimized
    assert "HUD press portrait_minimize while paused: answered" in caplog.messages


def test_a_minimized_slideshow_shown_again_says_so(qtbot, caplog):
    view = _view(qtbot, _KEYED)
    view.program.minimize()

    with caplog.at_level("INFO", logger="origenerator.gui.on_its_own_funestra"):
        view.resize(1280, 720)

    assert "Showing the slideshow's Funestra again after it was minimized" in caplog.messages


@pytest.mark.parametrize(("said", "speed"), [("portrait_speed_50", 0.5), ("speed_200", 2.0)])
def test_a_playback_speed_said_to_the_slideshow_sets_the_rate_it_plays_at(qtbot, said, speed):
    view = _on_screen_wearing_its_hud(qtbot, _view(qtbot, _KEYED))

    assert view.press(said)
    view.tick_the_funestra()

    assert _engine(view).speed == speed


@pytest.mark.parametrize(("said", "sound", "message"), [
    ("portrait_volume_up", VolumeHud(volume=50), "Volume 50%"),
    ("volume_down", VolumeHud(volume=30), "Volume 30%"),
    ("portrait_mute", VolumeHud(volume=40, muted=True), "Muted"),
])
def test_a_sound_change_said_to_the_slideshow_moves_its_sound_and_says_where_it_went(
        qtbot, said, sound, message):
    moved = []
    view = _on_screen_wearing_its_hud(qtbot, _view(
        qtbot, _KEYED, volume=VolumeHud(volume=40, muted=False), on_volume_moved=moved.append))

    assert view.press(said)
    view.tick_the_funestra()

    assert (_engine(view).volume, _engine(view).muted) == (sound.volume, sound.muted)
    assert moved == [sound], "the slideshow opens at it next time, as after a click on its speaker"
    assert message in view._note.text()


def test_a_corner_said_to_the_slideshow_puts_its_hud_there(qtbot):
    put = []
    view = _on_screen_wearing_its_hud(qtbot, _view(qtbot, _KEYED))
    view.wear_the_hud("portrait", HudWear(put_in=put.append))

    assert view.press("portrait_hud_lower_right")

    assert put == [HudCorner.LOWER_RIGHT]


def test_f_on_the_slideshow_narrows_it_to_favorites_as_it_does_in_fun_time(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b", "c"), library_favorites={"b"})

    view.key("f")
    _settle(view)

    assert view.slideshow.hud_favorites_filter is True


def test_f_pressed_in_core_narrows_the_slideshow_to_favorites(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b", "c"), library_favorites={"b"})

    view.shown.take_key(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_F,
                                  Qt.KeyboardModifier.NoModifier))
    _settle(view)

    assert view.slideshow.hud_favorites_filter is True


def test_the_lock_key_lights_the_huds_lock_at_the_press_as_fun_times_does(qtbot, tmp_path):
    view = _view(qtbot, _named(tmp_path, "a", "b"))

    view.key("down")

    assert any(verb.startswith("LOCK_PRESSED ") for verb in view.program.sent)


def test_every_key_the_slideshow_gets_leaves_one_line_naming_it_and_whether_it_was_answered(
        qtbot, tmp_path, caplog):
    view = _view(qtbot, _named(tmp_path, "a", "b"))
    caplog.set_level("INFO", logger="origenerator.gui.on_its_own_funestra")
    view.key("f")
    view.key("z")
    keys = [record.getMessage() for record in caplog.records
            if record.getMessage().startswith("Key ")]
    assert keys == ["Key f: answered", "Key z: not answered"]


def _saving_a_stroke(monkeypatch, answer="Genaumacher: made up"):
    asked = []

    def save(video, position_ms, snippet_bounds=None):
        asked.append((video, position_ms))
        return answer

    monkeypatch.setattr(on_its_own_funestra, "save_a_stroke", save)
    return asked


def test_semicolon_saves_the_playing_video_at_its_moment_to_genaumacher_as_in_fun_time(
        qtbot, monkeypatch):
    asked = _saving_a_stroke(monkeypatch)
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Right)

    _press(view, Qt.Key.Key_Semicolon)

    wait_until(lambda: words(view._note) == "Genaumacher: made up", pump=QCoreApplication.processEvents)
    assert [video for video, _ms in asked] == ["b.mp4"]


def test_semicolon_over_an_image_saves_nothing(qtbot, monkeypatch):
    asked = _saving_a_stroke(monkeypatch)
    view = _view(qtbot)

    _press(view, Qt.Key.Key_Semicolon)

    assert asked == []


def test_a_failed_save_flashes_no_empty_note(qtbot, monkeypatch):
    asked = _saving_a_stroke(monkeypatch, answer="")
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Right)
    _fade(view)

    _press(view, Qt.Key.Key_Semicolon)

    wait_until(lambda: asked != [] and not any(
        thread.name == "genaumacher save" for thread in threading.enumerate()),
        pump=QCoreApplication.processEvents)
    QCoreApplication.processEvents()
    assert view._note.isHidden()


def test_save_said_or_pressed_on_the_hud_saves_the_playing_video_as_the_semicolon_does(
        qtbot, monkeypatch):
    asked = _saving_a_stroke(monkeypatch)
    view = _view(qtbot)
    _press(view, Qt.Key.Key_Right)

    assert view.shown.press(SAVE_FLICK)

    wait_until(lambda: words(view._note) == "Genaumacher: made up", pump=QCoreApplication.processEvents)
    assert [video for video, _ms in asked] == ["b.mp4"]


def test_a_slideshow_plays_no_video_while_its_funestra_shows_genau(qtbot, tmp_path):
    view = _view(qtbot, [(str(tmp_path / "b.mp4"), "video", "id-b")])
    _settle(view)
    in_kino = view.slideshow.plays("id-b")

    view.shown._mode = MainMode.GENAU

    assert (in_kino, view.slideshow.plays("id-b")) == (True, False)
