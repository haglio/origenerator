from __future__ import annotations

import json
from pathlib import Path

import pytest
from funestra.genau_buttons import NEXT_FLICK, TRASH_FLICK
from funestra.modes import MainMode
from funestra.playlist import read_playlist
from funestra.said_to_either_app import LOCK_FLICK, UNLOCK_FLICK
from funestra.satellite_hud import HudModel, parse_hud
from PIL import Image

from origenerator import gallery
from origenerator.fun_time_mode import FunestraChannel, FunTimeSession, Rect
from origenerator.genau_flicks import GenauLeft
from origenerator.genau_flicks import saved as genau_saved
from origenerator.gui import funestra_program
from origenerator.gui.gallery_view import GalleryView
from origenerator.item_geometry import geometry_key
from tests import gestures
from tests.gallery_view_support import _on_screen, _row, _viewport_of
from tests.own_funestra_support import VIEWPORT, FakeProgram
from tests.real_db import database_of, keep_rows_on_disk, kept_file

IMAGE, VIDEO, FLICK, ANOTHER_FLICK = "g1", "v1", "f1", "f2"
A_FLICKS_SECONDS = 10


def _made_from_the_image(prompt_id: str, workflow: str, action: str) -> dict:
    return _row(prompt_id, workflow,
                {"positive_prompt": "the fox runs", "seed": 5, "input_image": f"sdxl_t2i_{IMAGE}.png"},
                f"{prompt_id}.mp4", video_actions=json.dumps([action]))


def _a_columns_rows(*more: dict) -> list[dict]:
    portrait = kept_file("thumbnail.png")
    portrait.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (90, 160)).save(portrait)
    return [{**row, "thumbnail_path": str(portrait)} for row in (
        _row(IMAGE, "sdxl_t2i", {"positive_prompt": "a red fox", "seed": 1, "width": 720,
                                 "height": 1280}, f"sdxl_t2i_{IMAGE}.png"),
        _made_from_the_image(VIDEO, "wan22_i2v", "alpha"),
        _made_from_the_image(FLICK, "wan22_flf2v_loop", "beta"),
        _row(ANOTHER_FLICK, "wan22_flf2v_loop", {"positive_prompt": "a blue car", "seed": 9},
             f"{ANOTHER_FLICK}.mp4"), *more)]


class Column:
    def __init__(self, view: GalleryView, programs: list[FakeProgram], clock) -> None:
        self.view, self._programs, self._clock = view, programs, clock
        self.shown: list[str] = []

    @property
    def slideshow(self):
        return self.view.slideshows.showing

    @property
    def funestra(self):
        return self._programs[-1].funestra

    def pass_by(self, seconds: float = 0.2) -> None:
        for _ in range(round(seconds / 0.05)):
            self._clock.now += 0.05
            self.funestra.tick(viewport=VIEWPORT)
            self.slideshow.tick()
            _who, item = self.up
            if self.shown[-1:] != [item]:
                self.shown.append(item)

    @property
    def up(self) -> tuple[MainMode, str]:
        if self.funestra.showing == MainMode.GENAU:
            return MainMode.GENAU, _item_of(self.funestra.runs_here.front.own_frame().flick)
        return MainMode.KINO, _item_of(self._programs[-1].engine.on_screen)

    def kinos_item_ends(self) -> None:
        self._programs[-1].engine.run_out()
        self.pass_by()

    @property
    def hud(self) -> HudModel:
        return parse_hud(self._programs[-1].channel.hud_file.read_text(encoding="utf-8"))

    @property
    def nav_map(self) -> tuple[list[str], str, str]:
        hud = self.hud
        cells = [_item_of(cell.path) for cell in (hud.corner, *hud.actions) if cell is not None]
        bucket, at = hud.playing
        return cells, cells[0 if bucket == "corner" else at + 1] if cells else "", hud.active_loop

    def press(self, button: str) -> None:
        self.press_as_named(f"{self.slideshow.shown.hud_geometry}_{button}")

    def press_as_named(self, command: str) -> None:
        self.slideshow.shown.press(command)
        self.pass_by()

    def loop(self) -> None:
        self.press("action_loop")

    def press_the_thumbnail_of(self, item: str) -> None:
        hud = self.hud
        path, = [cell.path for cell in (hud.corner, *hud.actions) if _item_of(cell.path) == item]
        self.press(f"play_video|{path}")

    def double_click_the_viewport_showing(self, item: str) -> None:
        self.view.show_generation(item)
        viewport = _viewport_of(self.view)
        gestures.double_click(viewport, viewport.rect().center())
        self.pass_by()

    def handed_to_fun_time(self, tmp_path: Path):
        self.view.slideshows.become_hosted(FunTimeSession(
            main_rect=Rect(0, 0, 800, 600), command_file=None, paused_file=None, status_file=None,
            dashboard_cmd_file=tmp_path / "dashboard_cmd.txt", portrait_funestra=FunestraChannel(
                playlist=tmp_path / "portrait.tsv", command_file=tmp_path / "portrait_cmd.txt",
                status_file=tmp_path / "portrait_status.txt", hud_file=tmp_path / "portrait_hud.json",
                message_file=tmp_path / "portrait_said.txt")))
        self.view.slideshows.fill_the_region("portrait")
        return self.view.slideshows.region_slideshow("portrait")

    def handed_back(self) -> None:
        self.view.slideshows.become_standalone(None)
        self.start_the_slideshow_of_the_images_folder()

    def start_the_slideshow_of_the_images_folder(self) -> None:
        folder = gallery.settings_folder_key(_a_columns_rows()[0], {})
        self.view._tree.setCurrentItem(self.view.toc.item_for(geometry_key(folder, "portrait")))
        self.view.slideshows.start()
        self.pass_by()

    def double_click_the_tile_of(self, item: str) -> None:
        self.view._gallery_pane.slideshow_requested.emit(item)
        self.pass_by()

    def reach_the_flick(self) -> None:
        self.kinos_item_ends()
        self.kinos_item_ends()
        assert self.up == (MainMode.GENAU, FLICK)


def _item_of(path: Path | None) -> str:
    return Path(path or "").stem.removeprefix("sdxl_t2i_")


class _Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


def _column_of(rows: list[dict], qtbot, monkeypatch, *, opened_on: list | None = None) -> Column:
    keep_rows_on_disk(monkeypatch)
    clock, programs = _Clock(), []

    def started(folder, wearing):
        programs.append(FakeProgram(folder, wearing, clock=clock))
        programs[-1].start()
        return programs[-1]

    monkeypatch.setattr(funestra_program, "_started", started)
    view = GalleryView(database_of(rows))
    _on_screen(qtbot, view, 1200, 800)
    view.slideshows.open(opened_on or [(kept_file(f"sdxl_t2i_{IMAGE}.png"), "image", IMAGE, None)],
                         geometry="portrait")
    column = Column(view, programs, clock)
    column.pass_by()
    return column


@pytest.fixture
def column(qtbot, monkeypatch) -> Column:
    return _column_of(_a_columns_rows(), qtbot, monkeypatch)


def test_a_looped_column_goes_round_its_image_its_video_and_its_flick(column):
    column.loop()

    for _ in range(3):
        column.kinos_item_ends()
        column.kinos_item_ends()
        column.pass_by(A_FLICKS_SECONDS + 0.5)

    assert column.shown == [IMAGE, VIDEO, FLICK] * 3 + [IMAGE]


def test_the_columns_flick_is_shown_by_genau_and_its_video_and_image_by_kino(column):
    column.loop()

    of_the_image = column.up
    column.kinos_item_ends()
    of_the_video = column.up
    column.kinos_item_ends()

    assert (of_the_image, of_the_video, column.up) == (
        (MainMode.KINO, IMAGE), (MainMode.KINO, VIDEO), (MainMode.GENAU, FLICK))


def test_the_nav_map_shows_the_same_column_all_the_way_round_with_the_item_on_screen_lit(column):
    column.loop()

    said = [column.nav_map]
    for _ in range(2):
        column.kinos_item_ends()
        said.append(column.nav_map)
    column.pass_by(A_FLICKS_SECONDS + 0.5)
    said.append(column.nav_map)

    assert said == [([IMAGE, VIDEO, FLICK], lit, "action") for lit in (IMAGE, VIDEO, FLICK, IMAGE)]


def test_a_column_longer_than_the_map_draws_at_once_is_still_the_same_column_all_the_way_round(
        qtbot, monkeypatch):
    more = [_made_from_the_image(f"v{at}", "wan22_i2v", f"alpha {at}") for at in range(2, 6)]
    column = _column_of(_a_columns_rows(*more), qtbot, monkeypatch)
    column.loop()
    whole, _lit, _loop = column.nav_map

    lit = []
    for _ in whole:
        assert column.nav_map[0] == whole
        lit.append(column.nav_map[1])
        assert lit[-1] == column.up[1]
        if column.up[0] == MainMode.GENAU:
            column.pass_by(A_FLICKS_SECONDS + 0.5)
        else:
            column.kinos_item_ends()

    assert lit == whole
    assert set(whole) == {IMAGE, VIDEO, FLICK, "v2", "v3", "v4", "v5"}


def test_the_buttons_are_genaus_while_the_flick_plays_and_kinos_again_after_it(column):
    column.loop()
    column.kinos_item_ends()
    column.kinos_item_ends()
    during_the_flick = column.hud.facts.main_mode
    column.pass_by(A_FLICKS_SECONDS + 0.5)

    assert (during_the_flick, column.hud.facts.main_mode) == (MainMode.GENAU, MainMode.KINO)


def test_the_videos_thumbnail_pressed_during_the_flick_plays_the_video_and_the_loop_goes_on(column):
    column.loop()
    column.reach_the_flick()

    column.press_the_thumbnail_of(VIDEO)
    pressed = column.up, column.nav_map
    column.kinos_item_ends()

    assert pressed == ((MainMode.KINO, VIDEO), ([IMAGE, VIDEO, FLICK], VIDEO, "action"))
    assert column.up == (MainMode.GENAU, FLICK)


@pytest.mark.parametrize("before_it", range(3), ids=[IMAGE, VIDEO, FLICK])
@pytest.mark.parametrize("let_go", ["lock", "thumbnail"])
def test_a_lock_on_any_item_of_the_column_holds_it_and_ends_the_loop_for_good(
        column, before_it, let_go):
    column.loop()
    for _ in range(before_it):
        column.kinos_item_ends()
    item = [(MainMode.KINO, IMAGE), (MainMode.KINO, VIDEO), (MainMode.GENAU, FLICK)][before_it]

    column.press("lock")
    column.pass_by(5 * A_FLICKS_SECONDS)
    held, (cells, lit, looping), locked = column.up, column.nav_map, column.hud.locked
    if let_go == "lock":
        column.press("lock")
    else:
        column.press_the_thumbnail_of(VIDEO)

    assert (held, set(cells), lit, looping, locked) == (
        item, {IMAGE, VIDEO, FLICK}, item[1], "", True)
    assert column.up == (item if let_go == "lock" else (MainMode.KINO, VIDEO))
    assert (column.hud.locked, column.hud.active_loop) == (False, "")


def test_a_lock_said_on_the_columns_flick_keeps_it_as_a_favorite_as_a_satellites_lock_does(column):
    column.loop()
    column.reach_the_flick()

    column.press_as_named(LOCK_FLICK)
    locked = column.hud.locked, column.hud.is_favorite
    column.press_as_named(UNLOCK_FLICK)

    assert (locked, column.hud.locked) == ((True, True), False)


def test_the_flick_double_clicked_in_a_viewport_during_the_image_plays_and_the_loop_goes_on_from_it(
        column):
    column.loop()

    column.double_click_the_viewport_showing(FLICK)
    opened = column.up, column.nav_map
    column.pass_by(A_FLICKS_SECONDS + 0.5)

    assert opened == ((MainMode.GENAU, FLICK), ([IMAGE, VIDEO, FLICK], FLICK, "action"))
    assert (column.shown, column.nav_map[-1]) == ([IMAGE, FLICK, IMAGE], "action")


def test_the_video_double_clicked_on_its_tile_during_the_flick_plays_and_the_loop_goes_on(column):
    column.loop()
    column.reach_the_flick()

    column.double_click_the_tile_of(VIDEO)

    assert (column.up, column.nav_map) == (
        (MainMode.KINO, VIDEO), ([IMAGE, VIDEO, FLICK], VIDEO, "action"))


def test_a_flick_of_no_column_double_clicked_on_its_tile_ends_the_loop_and_plays_in_genau(column):
    column.loop()

    column.double_click_the_tile_of(ANOTHER_FLICK)
    opened = column.up, column.nav_map
    column.press("main_kino_activate")

    assert opened == ((MainMode.GENAU, ANOTHER_FLICK), ([], "", ""))
    assert (column.up, column.nav_map[-1]) == ((MainMode.KINO, IMAGE), "")


def test_with_no_loop_the_flicks_thumbnail_plays_it_for_its_seconds_as_any_item(column):
    column.press_the_thumbnail_of(FLICK)
    pressed = column.up
    column.pass_by(A_FLICKS_SECONDS + 0.5)

    assert (pressed, column.up) == ((MainMode.GENAU, FLICK), (MainMode.KINO, IMAGE))


def test_with_no_loop_a_lock_keeps_the_flick_whose_thumbnail_was_pressed(column):
    column.press_the_thumbnail_of(FLICK)
    column.press("lock")
    column.pass_by(5 * A_FLICKS_SECONDS)

    cells, lit, loop = column.nav_map
    assert (column.up, set(cells), lit, loop) == (
        (MainMode.GENAU, FLICK), {IMAGE, VIDEO, FLICK}, FLICK, "")


def test_loop_pressed_during_the_flick_goes_round_the_column_from_it(column):
    column.press_the_thumbnail_of(FLICK)

    column.loop()
    column.pass_by(A_FLICKS_SECONDS + 0.5)
    column.kinos_item_ends()
    column.pass_by()

    assert sorted(column.shown[-3:]) == sorted([FLICK, IMAGE, VIDEO])


def test_the_column_is_walked_with_the_nav_map_keys_from_the_flick_as_from_any_item(column):
    column.loop()
    column.reach_the_flick()

    column.slideshow.shown.asked("key|down|alt", at=0.0)
    column.pass_by()

    assert column.up == (MainMode.KINO, IMAGE)


def test_the_next_button_during_the_flick_goes_on_round_the_column(column):
    column.loop()
    column.reach_the_flick()

    column.press_as_named(NEXT_FLICK)

    assert column.up == (MainMode.KINO, IMAGE)


def test_loop_pressed_off_during_the_flick_lets_it_play_its_seconds_before_the_slideshow_goes_on(
        qtbot, monkeypatch):
    column = _column_of(_a_columns_rows(_row(
        "g2", "sdxl_t2i", {"positive_prompt": "a green boat", "seed": 7, "width": 720, "height": 1280},
        "sdxl_t2i_g2.png")), qtbot, monkeypatch)
    column.loop()
    column.reach_the_flick()

    column.press("no_loop")
    column.pass_by(A_FLICKS_SECONDS - 2)
    still_up = column.up
    column.pass_by(3)

    assert (still_up, column.up, column.hud.active_loop) == (
        (MainMode.GENAU, FLICK), (MainMode.KINO, "g2"), "")


def test_a_pause_during_the_flick_holds_it_and_the_loop_goes_on_after(column):
    column.loop()
    column.reach_the_flick()

    column.view.slideshows.set_the_room_paused(True)
    column.pass_by(3 * A_FLICKS_SECONDS)
    paused = column.up
    column.view.slideshows.set_the_room_paused(False)
    column.pass_by(A_FLICKS_SECONDS + 0.5)

    assert (paused, column.up) == ((MainMode.GENAU, FLICK), (MainMode.KINO, IMAGE))


def test_the_slideshow_closed_with_the_loop_on_comes_back_looping_the_whole_column(column):
    column.slideshow.close()
    column.start_the_slideshow_of_the_images_folder()
    column.loop()

    column.slideshow.close()
    column.start_the_slideshow_of_the_images_folder()
    came_back = column.nav_map
    column.reach_the_flick()

    assert came_back == ([IMAGE, VIDEO, FLICK], IMAGE, "action")


def test_the_slideshow_closed_on_the_flick_comes_back_on_it_and_goes_on_round_the_column(column):
    column.loop()
    column.reach_the_flick()
    held = column.view.slideshows.held_slideshow()

    column.slideshow.close()
    column.view.slideshows.put_back(held)
    column.pass_by()
    came_back = column.nav_map
    column.pass_by(A_FLICKS_SECONDS + 0.5)

    assert came_back == ([IMAGE, VIDEO, FLICK], FLICK, "action")
    assert column.up == (MainMode.KINO, IMAGE)


def test_the_flick_sent_to_trash_leaves_the_column_and_the_loop_goes_on(column):
    column.loop()
    column.reach_the_flick()

    column.press_as_named(TRASH_FLICK)
    column.kinos_item_ends()
    column.kinos_item_ends()

    assert FLICK not in column.shown[-3:]
    assert column.nav_map[-1] == "action"


def test_the_loop_handed_to_fun_time_during_the_flick_goes_on_there_with_the_satellites_items(
        column, tmp_path):
    column.loop()
    column.reach_the_flick()

    left = column.handed_to_fun_time(tmp_path).state()

    assert (left.loop, set(left.loop_pool), left.current) == ("action", {IMAGE, VIDEO}, IMAGE)


def test_a_video_trashed_leaves_the_main_funestras_column_too(column, tmp_path):
    column.handed_to_fun_time(tmp_path)
    column.view.slideshows.open_on_tile(FLICK)
    told = tmp_path / "dashboard_cmd.txt"
    told.unlink()

    column.view.trash_generation(VIDEO)
    column.view.refresh()
    column.view.refresh()

    (told_the_map,) = [line for line in told.read_text(encoding="utf-8").splitlines()
                       if line.startswith("main_nav_map")]
    _verb, _hud, listed, _clip_seconds = told_the_map.split("|")
    assert [_item_of(item.path) for item in read_playlist(Path(listed))] == [IMAGE, FLICK]


def test_the_loop_handed_back_by_fun_time_has_its_flick_again(column, tmp_path):
    column.loop()
    column.handed_to_fun_time(tmp_path)

    column.handed_back()
    column.shown.clear()
    column.reach_the_flick()

    assert column.nav_map == ([IMAGE, VIDEO, FLICK], FLICK, "action")


def test_a_column_left_looping_on_its_flick_is_no_genau_left_showing(column):
    column.loop()
    column.reach_the_flick()

    assert column.slideshow.shown.genau_left().showing is False


def test_a_flick_double_clicked_on_its_tile_with_no_slideshow_up_opens_one_playing_it_in_genau(column):
    column.slideshow.close()

    column.double_click_the_tile_of(ANOTHER_FLICK)

    assert column.up == (MainMode.GENAU, ANOTHER_FLICK)


def test_an_image_double_clicked_on_its_tile_during_a_flick_of_no_column_plays_in_kino(column):
    column.double_click_the_tile_of(ANOTHER_FLICK)

    column.double_click_the_tile_of(IMAGE)

    assert (column.up, column.funestra.status_fields()["paused"]) == ((MainMode.KINO, IMAGE), "0")


def test_the_slideshow_button_pressed_during_a_flick_of_no_column_puts_the_slideshow_back(column):
    column.double_click_the_tile_of(ANOTHER_FLICK)

    column.start_the_slideshow_of_the_images_folder()

    assert (column.up, column.funestra.status_fields()["paused"]) == ((MainMode.KINO, IMAGE), "0")


def test_the_slideshow_that_comes_up_with_core_is_in_genau_when_he_left_it_there(column):
    column.slideshow.close()
    column.view.slideshows.remember({"genau": genau_saved(GenauLeft(showing=True))})

    column.view.slideshows.two_screens.core_is_up.emit()
    column.pass_by()

    assert column.up[0] == MainMode.GENAU


def test_the_item_the_loop_comes_to_next_is_next_up_while_the_flick_plays(column):
    column.loop()
    column.reach_the_flick()

    assert _item_of(column.hud.next_up.path) == IMAGE


def test_kino_pressed_over_a_looped_column_with_nothing_but_flicks_ends_the_loop_and_shows_kinos_next(
        qtbot, monkeypatch):
    image, *_others = _a_columns_rows()
    apart = {**_row("g2", "sdxl_t2i", {"positive_prompt": "a green hill", "seed": 2, "width": 720,
                                       "height": 1280}, "sdxl_t2i_g2.png"),
             "thumbnail_path": image["thumbnail_path"]}
    flicks = [row for row in _a_columns_rows(
        _made_from_the_image("f3", "wan22_flf2v_loop", "gamma")) if row["prompt_id"] in (FLICK, "f3")]
    column = _column_of([apart, *flicks], qtbot, monkeypatch, opened_on=[
        (kept_file("sdxl_t2i_g2.png"), "image", "g2", None),
        (kept_file(f"{FLICK}.mp4"), "video", FLICK, None)])
    column.kinos_item_ends()
    column.loop()
    of_the_loop = column.up[0], column.hud.active_loop

    column.press_as_named("main_kino_activate")
    column.pass_by(1)

    assert (of_the_loop, column.up, column.hud.active_loop) == (
        (MainMode.GENAU, "action"), (MainMode.KINO, "g2"), "")

