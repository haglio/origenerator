from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import pytest
from funestra.hud import HUD_ALPHA, Hud, load_font, text_width
from funestra.satellite_hud import ELLIPSIS, WORD_PAD, map_block_width
from PIL import Image, ImageDraw
from shared_ui.palette import BLUE_LIGHT, RED, TEXT_PRIMARY, YELLOW
from shared_ui.spacing import BUTTON_ICON_INSET
from shared_ui.type_scale import SIZE_TINY

from origenerator.gui import hud_queue
from origenerator.gui.hud_queue import (
    _FRAME,
    CANCEL,
    CANCEL_ALL,
    CLEAR,
    DOWN,
    FRAME,
    OPEN,
    ROWS,
    SHIELD,
    SHIELD_ALL,
    START_NOW,
    UP,
    JobQueueFile,
    QueuePointer,
    queue_section,
)
from origenerator.gui.inflight import InFlightItem, RunReading
from origenerator.workflows import derived_size
from tests.foreign_jobs import job_names


def _item(key="j1", caption="Alpha Workflow \u203a a paper kite", status="queued", **kw):
    reading = {name: kw.pop(name) for name in list(kw)
               if name in ("frame", "progress", "pass_progress", "stage",
                           "started_at", "typical_seconds")}
    move = (lambda: None) if kw.pop("movable", status != "running") else None
    kw.setdefault("move_up", move)
    kw.setdefault("move_down", move)
    return InFlightItem(key=key, caption=caption,
                        reading=RunReading(status=status, **reading),
                        reveal=kw.pop("reveal", lambda: None), **kw)


def test_another_apps_backlog_alone_draws_its_head_and_no_empty_line_under_it():
    image, _targets = _painted(queue_section([], job_names(3)))

    assert _inked(image.crop((0, 0, image.width, _FRAME)))
    assert not _inked(image.crop((0, _FRAME, image.width, image.height))), (
        "he wants no \"(queued jobs show up here)\" on a HUD (2026-11-17)")


def test_the_job_queues_thumbnail_stays_54_pixels_tall_whatever_size_the_nav_map_draws():
    assert _FRAME == 54


def test_the_job_queue_keeps_one_size_whatever_is_in_flight():
    sizes = {queue_section(items, foreign).size() for items, foreign in (
        ([], ()),
        ([], job_names(3)),
        ([_item("running-one", status="running", started_at=0.0, typical_seconds=30)], ()),
        ([_item(f"j{index}", typical_seconds=30) for index in range(7)], job_names(2)),
    )}

    assert len(sizes) == 1, (
        "a HUD that grew a row per queued job would run off the screen the first time a folder's "
        "Modify filled the line")


def test_the_job_queue_fits_the_width_the_hud_already_has():
    long_line = [_item("j1", caption="Alpha Workflow \u203a " + "a paper kite " * 40,
                       typical_seconds=30)]

    assert queue_section(long_line, ()).size()[0] == 0


def _inked(image) -> bool:
    return bool(np.asarray(image)[..., 3].any())


def test_every_job_in_flight_is_a_row_of_its_own():
    section = queue_section([_item("running-one", status="running", job_kind="Image",
                                   typical_seconds=30),
                             _item("waiting-one", job_kind="Video", typical_seconds=600)], ())

    assert [line.key for line in section.drawn] == ["running-one", "waiting-one"]
    assert section.drawn[1].lead == "~10 min"


def test_a_long_queue_words_only_the_rows_the_hud_draws(monkeypatch):
    worded = []
    monkeypatch.setattr(hud_queue, "queue_lead_tooltip",
                        lambda item: worded.append(item.key) or "")

    section = queue_section([_item(f"j{index}", typical_seconds=30) for index in range(40)], (),
                            first=10)

    assert [line.key for line in section.drawn] == [f"j{index}" for index in range(10, 10 + ROWS)]
    assert worded == [line.key for line in section.drawn], (
        "each Funestra's HUD asks for the Job Queue five times a second, so wording all 40 "
        "waiting jobs to draw four of them held the window up")


def test_the_job_being_made_leads_the_block_with_its_frame_and_its_clock():
    section = queue_section([_item("running-one", status="running", frame=b"jpeg",
                                   started_at=0.0, typical_seconds=30,
                                   progress=(5, 20))], ())

    assert section.leader.key == "running-one"
    assert section.leader.frame == b"jpeg"
    assert section.leader.progress == (5, 20)
    assert "%" in section.leader.caption


def test_a_video_waiting_at_the_head_of_the_line_leads_the_block():
    section = queue_section([_item("waiting-one", job_kind="Video")], ())

    assert section.leader.key == "waiting-one"
    assert section.idle_note == ""


CLEAR_OF_A_ROLLOVER = 0.5


def test_a_video_waiting_out_the_minute_after_an_image_says_when_it_starts():
    section = queue_section([_item("waiting-one", job_kind="Video",
                                   starts_at=time.monotonic() + 42 + CLEAR_OF_A_ROLLOVER)], ())

    assert section.leader.wait == "Starts in 0:43"


def test_with_nothing_of_ours_in_flight_the_block_names_another_apps_backlog():
    section = queue_section([], job_names(3))

    assert section.leader is None
    assert section.idle_note == "3 jobs from another app are queued on ComfyUI"


def _painted(section, width=400):
    image = Image.new("RGBA", (width + 20, section.size()[1] + 20), (0, 0, 0, 0))
    return image, section.paint(image, 10, 10, width, None)


def test_our_job_waiting_behind_another_apps_leaves_the_block_to_that_apps_jobs():
    section = queue_section([_item("ours", foreign_ahead=job_names(1))], job_names(1))

    assert section.leader is None
    assert section.idle_note == "1 job from another app is queued on ComfyUI"
    assert [line.key for line in section.drawn] == ["ours"]


@pytest.mark.parametrize("ours", [[], [_item("ours", foreign_ahead=job_names(1))]],
                         ids=["nothing of ours", "ours waiting behind it"])
def test_another_apps_jobs_get_the_bar_whether_or_not_we_have_jobs(ours):
    image, _targets = _painted(queue_section(ours, job_names(1)))

    top_edge = [image.getpixel((x, 10))[3] for x in range(20, 200, 10)]
    assert all(top_edge), "the bar's top edge runs along the block's top"


def _posted(targets) -> list[str]:
    return [button.command for _rect, button in targets]


def test_a_video_waiting_out_the_minute_offers_start_now_beside_its_countdown():
    section = queue_section([_item("waiting-one", job_kind="Video",
                                   starts_at=time.monotonic() + 42 + CLEAR_OF_A_ROLLOVER)], ())

    _image, targets = _painted(section)

    assert [button.icon for _rect, button in targets
            if button.command == START_NOW] == ["Start now"]


def test_start_now_is_offered_only_while_a_countdown_runs():
    for leader in (_item("running-one", status="running", started_at=0.0, typical_seconds=30),
                   _item("waiting-one", job_kind="Video"),
                   _item("due-one", job_kind="Video", starts_at=time.monotonic() - 1)):
        _image, targets = _painted(queue_section([leader], ()))
        assert START_NOW not in _posted(targets)


def test_a_row_carries_the_button_that_throws_its_job_away():
    section = queue_section([_item("j1", cancel=lambda: None),
                             _item("j2", cancel=lambda: None, populating=True)], ())

    _image, targets = _painted(section)

    assert "queue_cancel|j1" in _posted(targets)
    assert [(button.icon, button.tooltip) for _rect, button in targets
            if button.command == "queue_cancel|j2"] == [
        ("Cancel", "Throw away this seed and start the next")]


def test_a_row_leads_with_an_up_and_a_down_arrow_ahead_of_its_shield():
    section = queue_section([_item("j1", cancel=lambda: None, shield=lambda _on: None,
                                   move_up=None, move_down=lambda: None)], ())

    _image, targets = _painted(section)

    drawn = {button.command: (rect, button) for rect, button in targets}
    (up_x, _y, up_width, _h), up = drawn[f"{UP}|j1"]
    (down_x, _y, down_width, _h), down = drawn[f"{DOWN}|j1"]
    (shield_x, *_rest), _shield = drawn[f"{SHIELD}|j1"]
    assert up_x + up_width <= down_x
    assert down_x + down_width <= shield_x
    assert (up.dim, down.dim) == (True, False)


def test_a_rows_shield_sits_just_left_of_its_cancel_lit_while_shielded():
    section = queue_section([_item("j1", cancel=lambda: None, shield=lambda _on: None,
                                   shielded=True),
                             _item("j2", cancel=lambda: None, shield=lambda _on: None)], ())

    _image, targets = _painted(section)

    drawn = {button.command: (rect, button) for rect, button in targets}
    (shield_x, _y, shield_width, _h), shield = drawn[f"{SHIELD}|j1"]
    (cancel_x, *_rest), _cancel = drawn[f"{CANCEL}|j1"]
    assert shield_x + shield_width <= cancel_x
    assert shield.lit
    assert not drawn[f"{SHIELD}|j2"][1].lit


def test_a_rows_shield_and_cancel_are_grayed_where_its_job_cannot_take_them():
    section = queue_section([_item("j1"), _item("j2", cancel=lambda: None,
                                                shield=lambda _on: None)], ())

    _image, targets = _painted(section)

    dim = {button.command: button.dim for _rect, button in targets}
    assert (dim[f"{SHIELD}|j1"], dim[f"{CANCEL}|j1"]) == (True, True), (
        "the user's answer for the Job Queue, and so here too")
    assert (dim[f"{SHIELD}|j2"], dim[f"{CANCEL}|j2"]) == (False, False)


def test_the_block_stacks_shield_all_over_cancel_all_at_the_right_end_of_its_top_line():
    section = queue_section([_item("j1", status="running", cancel=lambda: None,
                                   shield=lambda _on: None),
                             _item("j2", cancel=lambda: None, shield=lambda _on: None)], ())

    image, targets = _painted(section)

    drawn = {button.command: (rect, button) for rect, button in targets}
    (_x, frame_y, _w, frame_height), _frame = drawn[f"{FRAME}|j1"]
    (all_x, all_y, all_width, all_height), shield_all = drawn[SHIELD_ALL]
    (cancel_x, cancel_y, cancel_width, cancel_height), cancel_all = drawn[CANCEL_ALL]
    assert all_x == cancel_x
    assert all_width == cancel_width
    assert all_x + all_width == 10 + 400
    assert all_y + all_height < cancel_y
    above, below = all_y - frame_y, frame_y + frame_height - (cancel_y + cancel_height)
    assert above >= 0, (
        "where the user moved them on every slideshow's HUD: beside the job being made")
    assert below >= 0
    assert abs(above - below) <= 1
    assert image.getpixel((all_x - 1, frame_y + 1))[3] == 0, (
        "its bar stopping short of them")
    assert (shield_all.icon, cancel_all.icon) == ("All", "Cancel all")


def test_a_usual_line_reads_in_full_across_the_portrait_satellites_hud(monkeypatch):
    real_fit_text = hud_queue.fit_text
    fitted = []

    def fit_text(font, text, room):
        fitted.append(real_fit_text(font, text, room))
        return fitted[-1]

    monkeypatch.setattr(hud_queue, "fit_text", fit_text)
    width = map_block_width("portrait")
    section = queue_section([_item("j1", status="running", typical_seconds=30),
                             _item("j2", job_kind="Video", typical_seconds=600,
                                   cancel=lambda: None, shield=lambda _on: None)], ())

    _image, targets = _painted(section, width)

    rows = [rect for rect, button in targets if button.command.startswith(f"{OPEN}|")]
    assert len(rows) == 2
    assert all((x, row) == (10, width) for x, _y, row, _h in rows)
    assert section.drawn[1].lead in fitted


def test_with_nothing_of_ours_in_flight_shield_all_and_cancel_all_are_left_off():
    _image, targets = _painted(queue_section([], job_names(3)))

    assert not {SHIELD_ALL, CANCEL_ALL} & set(_posted(targets)), (
        "the user's answer for the Job Queue, and so here beside another app's backlog")


def _brightest(image, rect) -> int:
    x, y, width, height = rect
    return int(np.asarray(image.crop((x, y, x + width, y + height)))[..., :3].max())


def test_shield_all_is_grayed_out_while_no_job_is_left_for_it_to_shield():
    shielded = _item("j1", status="running", shield=lambda _on: None, shielded=True)
    grayed = queue_section([shielded, _item("j2")], ())
    lit = queue_section([shielded, _item("j2", shield=lambda _on: None)], ())

    for section, dim in ((grayed, True), (lit, False)):
        image, targets = _painted(section)
        rect, shield_all = next((rect, b) for rect, b in targets if b.command == SHIELD_ALL)
        assert shield_all.dim == dim, (
            "the user's answer for the Job Queue, and so here too")
        assert (_brightest(image, rect) < 180) == dim, (
            "the HUD's muted ink, never its bright one, on a press that would do nothing")


def test_shield_all_shows_the_shield_and_then_its_word(monkeypatch):
    real_draw_icon = hud_queue.draw_icon
    shields = []

    def draw_icon(image, name, rect, ink):
        if name == "shield":
            shields.append(rect)
        real_draw_icon(image, name, rect, ink)

    monkeypatch.setattr(hud_queue, "draw_icon", draw_icon)
    section = queue_section([_item("j1", status="running", shield=lambda _on: None)], ())

    image, targets = _painted(section)

    x, y, width, height = next(rect for rect, b in targets if b.command == SHIELD_ALL)
    after = [left + side for left, _top, side, _height in shields if x <= left < x + width]
    word_after_a_shield = bool(after) and _brightest(
        image, (after[0], y, x + width - after[0], height)) >= 180
    assert word_after_a_shield, (
        "no button face the HUD declares draws a shield and a word together, so Shield All "
        "is painted by hand: the shield, and its word after it")


def test_a_row_starts_with_the_icon_of_what_its_job_makes(monkeypatch):
    real_draw_icon = hud_queue.draw_icon
    drawn = []

    def draw_icon(image, name, rect, ink):
        drawn.append((name, rect, ink))
        real_draw_icon(image, name, rect, ink)

    monkeypatch.setattr(hud_queue, "draw_icon", draw_icon)
    section = queue_section([_item("j1", status="running", job_kind="Flick"),
                             _item("j2", job_kind="Video"), _item("j3", job_kind="Enhance"),
                             _item("j4", job_kind="Training")], ())

    _image, targets = _painted(section)

    marks = [(name, rect, ink) for name, rect, ink in drawn if name in ("flick", "play", "plus")]
    assert [(name, ink) for name, _rect, ink in marks] == [
        ("flick", TEXT_PRIMARY), ("play", TEXT_PRIMARY), ("plus", YELLOW)], (
        "the user asked for each row to start with the icon of what its job makes, as Core's "
        "Job Queue does, an enhancement with the Enhancements' plus (2026-12-09)")
    ups = sorted(x for (x, _y, _w, _h), b in targets if b.command.startswith(f"{UP}|"))
    assert len({rect[0] for _name, rect, _ink in marks}) == 1, "the icons line up"
    assert all(rect[0] + rect[2] <= ups[0] + BUTTON_ICON_INSET for _n, rect, _i in marks), (
        "the icon stands at the front of the row, before its buttons")
    assert len(set(ups)) == 1, "a row with no icon keeps its room, so the buttons line up"


def test_cancel_all_is_grayed_out_while_no_job_can_be_canceled():
    grayed = queue_section([_item("j1", status="running"), _item("j2")], ())
    lit = queue_section([_item("j1", status="running"), _item("j2", cancel=lambda: None)], ())

    for section, dim in ((grayed, True), (lit, False)):
        image, targets = _painted(section)
        rect, cancel_all = next((rect, b) for rect, b in targets if b.command == CANCEL_ALL)
        assert cancel_all.dim == dim, (
            "the user's answer for the Job Queue, and so here too")
        assert (_brightest(image, rect) < 180) == dim


def test_a_row_is_a_way_into_the_folder_its_job_will_land_in():
    section = queue_section([_item("j1")], ())

    _image, targets = _painted(section)

    assert "queue_open|j1" in _posted(targets)


def _reds(image) -> int:
    pixels = np.asarray(image).reshape(-1, 4).astype(int)
    near = np.all(np.abs(pixels[:, :3] - np.array(RED[:3])) < 24, axis=1)
    return int(np.count_nonzero(near & (pixels[:, 3] > 0)))


def _png(path, color) -> str:
    Image.new("RGB", (40, 40), color).save(path)
    return str(path)


def _head(section) -> tuple[Image.Image, tuple]:
    image, targets = _painted(section)
    x, y, width, height = next(rect for rect, button in targets
                               if button.command.startswith(f"{FRAME}|"))
    return image, (x, y, x + width, y + height)


def test_until_a_frame_streams_the_head_shows_what_its_job_is_made_from(tmp_path):
    start = _png(tmp_path / "start.png", RED[:3])
    section = queue_section([_item("j1", status="running", source_image=start)], ())

    image, head = _head(section)

    assert _reds(image.crop(head)) > 0, (
        "until ComfyUI has streamed a frame of it, the head shows what the job is being made "
        "from rather than standing empty")


def _icons_pasted(monkeypatch) -> list:
    pasted = []
    real = hud_queue.paste_icon

    def recording(image, name, frame, color):
        pasted.append((name, frame))
        real(image, name, frame, color)

    monkeypatch.setattr(hud_queue, "paste_icon", recording)
    return pasted


def _dots_under_the_rows(pasted, line) -> list[bool]:
    pasted.clear()
    _image, targets = _painted(queue_section(line, ()))
    last_row_foot = max(y + height for (_x, y, _w, height), button in targets
                        if button.command.startswith(f"{OPEN}|"))
    return [frame[1] >= last_row_foot for name, frame in pasted if name == "more"]


def test_three_dots_under_the_rows_say_the_line_runs_on_past_the_rows_drawn(monkeypatch):
    pasted = _icons_pasted(monkeypatch)
    line = [_item(f"j{number}") for number in range(ROWS + 1)]

    marks = [_dots_under_the_rows(pasted, line), _dots_under_the_rows(pasted, line[:ROWS])]

    assert marks == [[True], []], (
        "the family's three dots, as the map's own axes say it, stand under the rows to say "
        "the line runs on past the rows drawn")


def test_the_three_dots_under_the_rows_are_drawn_the_size_the_map_draws_its_own(monkeypatch):
    pasted = _icons_pasted(monkeypatch)
    _painted(queue_section([_item(f"j{number}") for number in range(ROWS + 1)], ()))

    assert [frame[2:] for name, frame in pasted if name == "more"] == [(ELLIPSIS, ELLIPSIS)], (
        "the three dots under the rows are drawn in a frame of funestra's ELLIPSIS, the figure the"
        " satellite's map draws its own three dots in, so the two look alike")


def _white_columns(image, head) -> list[int]:
    left, top, right, bottom = head
    middle = (top + bottom) // 2
    return [x for x in range(left, right) if image.getpixel((x, middle))[:3] == (255, 255, 255)]


def _inked_after_the_video(image, head) -> bool:
    _left, top, right, bottom = head
    return _inked(image.crop((_white_columns(image, head)[-1] + 1, top, right, bottom)))


def test_a_source_video_whose_prompt_was_edited_stands_in_parentheses_at_the_head(tmp_path):
    start, video = _png(tmp_path / "start.png", RED[:3]), _png(tmp_path / "video.png",
                                                               (255, 255, 255))
    as_made, head = _head(queue_section([_item(
        "j1", status="running", source_image=start, source_video_thumbnail=video)], 0))
    edited, edited_head = _head(queue_section([_item(
        "j1", status="running", source_image=start, source_video_thumbnail=video,
        prompt_edited=True)], 0))

    marks = [_white_columns(edited, edited_head)[0] > _white_columns(as_made, head)[0],
             _inked_after_the_video(as_made, head), _inked_after_the_video(edited, edited_head)]

    assert marks == [True, False, True], (
        "a source video whose prompt was edited stands in parentheses, which a video as it was "
        "made does not")


def test_the_word_that_throws_a_job_away_is_drawn_in_the_huds_own_ink():
    section = queue_section([_item("j1", cancel=lambda: None)], ())

    image, _targets = _painted(section)

    assert _reds(image) == 0, "the Funestras keep red for a recording under way"


class _Host:
    def __init__(self, items, foreign=()):
        self.hud_queue = (items, foreign)
        self.moved = []
        self.cleared = 0
        self.started_now = 0
        self.cancelled_all = 0
        self.menus = []

    def move(self, key, before):
        self.moved.append((key, before))

    def clear_foreign_queue(self):
        self.cleared += 1

    def start_now(self):
        self.started_now += 1

    def cancel_all(self):
        self.cancelled_all += 1

    def menu_for(self, key):
        self.menus.append(key)


def _pointer_over(items, foreign=()):
    host = _Host(items, foreign)
    pointer = QueuePointer(host)
    _painted(queue_section(items, foreign, first=pointer.first, drop_at=pointer.drop,
                           pointer=pointer))
    return pointer, host


def _middle_of(pointer, command):
    x, y, width, height = pointer.where(command)
    return x + width // 2, y + height // 2


def _lower_half_of(pointer, command):
    x, y, width, height = pointer.where(command)
    return x + width // 2, y + height - 2


class TestThePointerOnTheBlock:
    def test_a_press_on_a_rows_button_throws_that_job_away(self):
        stopped = []
        pointer, _host = _pointer_over([_item("j1", cancel=lambda: stopped.append("j1"),
                                              typical_seconds=30)])

        pointer.press(*_middle_of(pointer, f"{CANCEL}|j1"))

        assert stopped == ["j1"]

    def test_a_press_on_a_rows_arrows_moves_its_job_that_way(self):
        asked = []
        pointer, _host = _pointer_over([_item("j1", move_up=lambda: asked.append("up"),
                                              move_down=lambda: asked.append("down"))])

        pointer.press(*_middle_of(pointer, f"{UP}|j1"))
        pointer.press(*_middle_of(pointer, f"{DOWN}|j1"))

        assert asked == ["up", "down"]

    def test_a_press_on_a_grayed_arrow_does_nothing_at_all(self):
        opened = []
        pointer, _host = _pointer_over([_item("j1", reveal=lambda: opened.append("j1"),
                                              move_up=None, move_down=lambda: None)])
        at = _middle_of(pointer, f"{UP}|j1")

        pointer.press(*at)
        pointer.release(*at)

        assert opened == []

    def test_shield_all_puts_the_shield_on_every_job_that_has_none(self):
        asked = []
        pointer, host = _pointer_over([
            _item("j1", shield=lambda on: asked.append(("j1", on)), shielded=True),
            _item("j2", shield=lambda on: asked.append(("j2", on)))])

        pointer.press(*_middle_of(pointer, SHIELD_ALL))

        assert asked == [("j2", True)]
        assert all(line.shielded for line in queue_section(*host.hud_queue).drawn)

    def test_cancel_all_is_asked_of_the_slideshow_which_asks_first(self):
        pointer, host = _pointer_over([_item("j1", cancel=lambda: None)])

        pointer.press(*_middle_of(pointer, CANCEL_ALL))

        assert host.cancelled_all == 1

    def test_a_right_click_anywhere_along_a_row_asks_for_that_rows_menu(self):
        pointer, host = _pointer_over([_item("j1", cancel=lambda: None, typical_seconds=30),
                                       _item("j2", cancel=lambda: None)])

        pointer.menu(*_middle_of(pointer, f"{OPEN}|j2"))
        pointer.menu(*_middle_of(pointer, f"{CANCEL}|j1"))
        pointer.menu(*_middle_of(pointer, CANCEL_ALL))

        assert host.menus == ["j2", "j1"]

    def test_a_press_on_a_rows_shield_puts_it_on_and_lights_it_at_once(self):
        asked = []
        pointer, host = _pointer_over([_item("j1", cancel=lambda: None,
                                             shield=asked.append, typical_seconds=30)])

        pointer.press(*_middle_of(pointer, f"{SHIELD}|j1"))

        assert asked == [True]
        assert queue_section(*host.hud_queue).drawn[0].shielded

    def test_a_press_on_a_row_goes_to_the_folder_its_job_will_land_in(self):
        opened = []
        pointer, _host = _pointer_over([_item("j1", reveal=lambda: opened.append("j1"),
                                              typical_seconds=30)])
        at = _middle_of(pointer, f"{OPEN}|j1")

        pointer.press(*at)
        pointer.release(*at)

        assert opened == ["j1"]

    def test_clear_drops_another_apps_work(self):
        pointer, host = _pointer_over([], job_names(3))

        pointer.press(*_middle_of(pointer, CLEAR))

        assert host.cleared == 1

    def test_start_now_starts_the_video_waiting_out_the_minute(self):
        pointer, host = _pointer_over([_item("v1", job_kind="Video",
                                             starts_at=time.monotonic() + 42 + CLEAR_OF_A_ROLLOVER)])

        pointer.press(*_middle_of(pointer, START_NOW))

        assert host.started_now == 1

    def test_start_now_sits_under_the_bar_and_clear_keeps_the_bars_row(self):
        pointer, _host = _pointer_over([_item("v1", job_kind="Video",
                                              starts_at=time.monotonic() + 42 + CLEAR_OF_A_ROLLOVER)], job_names(3))
        frame_x, _y, frame_width, _h = pointer.where(f"{FRAME}|v1")
        start_x, start_y, _w, _h = pointer.where(START_NOW)
        _x, clear_y, _w, _h = pointer.where(CLEAR)

        assert start_x > frame_x + frame_width, (
            "where the user put it in the Job Queue: under the bar, just right of the countdown")
        assert start_y > clear_y

    def test_a_row_dragged_down_the_line_re_lines_the_queue(self):
        pointer, host = _pointer_over([_item("j1", status="running", typical_seconds=30),
                                       _item("j2", typical_seconds=30),
                                       _item("j3", typical_seconds=30)])

        pointer.press(*_middle_of(pointer, f"{OPEN}|j2"))
        pointer.drag(*_lower_half_of(pointer, f"{OPEN}|j3"))
        assert pointer.drop == 3
        pointer.release(*_lower_half_of(pointer, f"{OPEN}|j3"))

        assert host.moved == [("j2", None)]
        assert pointer.drop is None

    def test_a_row_let_go_where_it_already_was_asks_for_nothing(self):
        pointer, host = _pointer_over([_item("j1", status="running", typical_seconds=30),
                                       _item("j2", typical_seconds=30),
                                       _item("j3", typical_seconds=30)])

        pointer.press(*_middle_of(pointer, f"{OPEN}|j2"))
        x, y, width, _height = pointer.where(f"{OPEN}|j3")
        pointer.drag(x + width // 2, y + 2)
        assert pointer.drop is not None
        pointer.release(x + width // 2, y + 2)

        assert host.moved == [], "a row let go where it already was asks for nothing"

    def test_a_row_let_go_above_the_job_being_made_asks_for_the_top(self):
        pointer, host = _pointer_over([_item("j1", status="running", movable=True,
                                             typical_seconds=30),
                                       _item("j2", typical_seconds=30),
                                       _item("j3", typical_seconds=30)])

        pointer.press(*_middle_of(pointer, f"{OPEN}|j3"))
        x, y, _width, _height = pointer.where(f"{OPEN}|j1")
        pointer.drag(x + 5, y + 2)
        pointer.release(x + 5, y + 2)

        assert host.moved == [("j3", "j1")]

    def test_a_row_that_was_dragged_does_not_also_open_its_folder(self):
        opened = []
        pointer, _host = _pointer_over([_item("j1", typical_seconds=30),
                                        _item("j2", reveal=lambda: opened.append("j2"),
                                              typical_seconds=30)])
        x, y = _middle_of(pointer, f"{OPEN}|j2")

        pointer.press(x, y)
        pointer.drag(x, y - 20)
        pointer.release(x, y - 20)

        assert opened == []

    def test_a_job_that_holds_its_place_cannot_be_picked_up(self):
        pointer, host = _pointer_over([_item("j1", status="running", typical_seconds=30),
                                       _item("j2", typical_seconds=30)])
        x, y = _middle_of(pointer, f"{OPEN}|j1")

        pointer.press(x, y)
        pointer.drag(x, y + 40)
        pointer.release(x, y + 40)

        assert host.moved == [], (
            "a job with no move, as a shielded run being made or one this window holds no job for, "
            "leaves its row nowhere to go")

    def test_nothing_can_be_let_go_in_front_of_a_job_that_holds_its_place(self):
        pointer, host = _pointer_over([_item("j1", status="running", typical_seconds=30),
                                       _item("j2", typical_seconds=30),
                                       _item("j3", typical_seconds=30)])

        pointer.press(*_middle_of(pointer, f"{OPEN}|j3"))
        x, y, _width, _height = pointer.where(f"{OPEN}|j1")
        pointer.drag(x + 5, y + 2)
        pointer.release(x + 5, y + 2)

        assert host.moved == [("j3", "j2")]

    def test_the_wheel_scrolls_a_line_longer_than_the_rows_drawn(self):
        pointer, host = _pointer_over([_item(f"j{index}", typical_seconds=30)
                                       for index in range(7)])

        pointer.wheel(-1, *_middle_of(pointer, f"{OPEN}|j2"))

        assert pointer.first == 1
        drawn = queue_section(*host.hud_queue, first=pointer.first).drawn
        assert drawn[0].key == "j1"

    def test_the_wheel_off_the_rows_scrolls_nothing(self):
        pointer, _host = _pointer_over([_item(f"j{index}", typical_seconds=30)
                                        for index in range(7)])

        pointer.wheel(-1, 0, -50)

        assert pointer.first == 0


def test_a_press_on_the_heads_frame_opens_its_folder():
    opened = []
    pointer, _host = _pointer_over([
        _item("j1", status="running", started_at=0.0, typical_seconds=30,
              reveal=lambda: opened.append("j1")),
        _item("j2", typical_seconds=30)])
    at = _middle_of(pointer, f"{FRAME}|j1")

    pointer.press(*at)
    pointer.release(*at)

    assert opened == ["j1"], "the head's frame goes where its row goes"


def test_a_rows_cancel_pads_its_word_as_every_hud_word_button_does():
    section = queue_section([_item("j1", cancel=lambda: None)], ())

    _image, targets = _painted(section)

    (_x, _y, width, _h), cancel = next((rect, b) for rect, b in targets if b.command == f"{CANCEL}|j1")
    assert width == text_width(load_font(SIZE_TINY), cancel.icon) + 2 * WORD_PAD


def test_nothing_the_job_queue_draws_lets_the_slideshow_show_through_the_hud(tmp_path):
    not_yet_made = tmp_path / "not yet made.png"
    section = queue_section([_item("j1", status="running", progress=(3, 10),
                                   pass_progress=(1, 4)),
                             _item("j2", folder_thumbnails=[not_yet_made] * 4)], ())
    painted = JobQueueFile(tmp_path / "portrait_hud.json", "portrait").of(section)
    hud = Hud(painted.width + 40, painted.height + 20)
    painted.paint(hud.image, 10, 10, painted.width, None)

    inside = np.asarray(hud.image)[2:-2, 2:-2, 3]
    assert inside.min() >= HUD_ALPHA, (
        "the empty thumbnails and the progress bar are laid over the HUD, never cut into it, "
        "so the slideshow's item never shows through them")


def _paints_counted(monkeypatch) -> list:
    paints = []
    paint = hud_queue.QueueSection.paint
    monkeypatch.setattr(hud_queue.QueueSection, "paint",
                        lambda section, *args: paints.append(section) or paint(section, *args))
    return paints


def _published_queue(tmp_path) -> JobQueueFile:
    return JobQueueFile(tmp_path / "origenerator_portrait_hud.json", "portrait")


def test_an_unchanged_job_queue_is_painted_and_saved_once_however_often_the_hud_asks(
        tmp_path, monkeypatch):
    paints = _paints_counted(monkeypatch)
    published = _published_queue(tmp_path)
    items = [_item("j1", status="running", progress=(1, 4), frame=b"a made-up frame"),
             _item("j2", folder_thumbnails=[tmp_path / "made-up.png"])]

    feet = [published.of(queue_section(items)) for _tick in range(5)]

    assert len(paints) == 1
    assert len({foot.file for foot in feet}) == 1


def test_a_job_queue_that_moved_on_is_painted_again(tmp_path, monkeypatch):
    paints = _paints_counted(monkeypatch)
    published = _published_queue(tmp_path)

    first = published.of(queue_section([_item("j1", status="running", progress=(1, 4))]))
    second = published.of(queue_section([_item("j1", status="running", progress=(2, 4))]))

    assert len(paints) == 2
    assert first.file != second.file


def test_a_thumbnail_written_again_under_its_name_paints_the_job_queue_again(
        tmp_path, monkeypatch):
    paints = _paints_counted(monkeypatch)
    published = _published_queue(tmp_path)
    thumbnail = tmp_path / "made-up.png"
    _png(thumbnail, (200, 0, 0))
    items = [_item("j1", folder_thumbnails=[thumbnail])]
    published.of(queue_section(items))

    _png(thumbnail, (0, 200, 0))
    os.utime(thumbnail, ns=(thumbnail.stat().st_atime_ns, thumbnail.stat().st_mtime_ns + 10**9))
    published.of(queue_section(items))

    assert len(paints) == 2


def test_a_job_queue_kept_from_the_last_pass_still_tells_the_pointer_where_its_buttons_are(
        tmp_path):
    items = [_item("j1", cancel=lambda: None)]
    published = _published_queue(tmp_path)
    published.of(queue_section(items))
    pointer = QueuePointer(_Host(items))

    published.of(queue_section(items, pointer=pointer))

    assert pointer.where(f"{CANCEL}|j1") is not None


def test_a_job_queue_taken_off_the_hud_and_brought_back_is_saved_again(tmp_path):
    published = _published_queue(tmp_path)
    items = [_item("j1")]
    published.of(queue_section(items))
    published.of(None)

    foot = published.of(queue_section(items))

    assert Path(foot.file).exists()


def test_the_bars_writing_stays_clear_of_the_substep_progress_bar():
    draw = ImageDraw.Draw(Image.new("RGBA", (400, 40)))
    caption = "50% · ~6:02 left · Enhance gjpq"
    baseline = hud_queue._caption_baseline(draw, caption, 0, with_substep_bar=True)
    _left, _top, _right, bottom = draw.textbbox(
        (200, baseline), caption, font=load_font(SIZE_TINY), anchor="ms")

    substep_bar_top = hud_queue._BAR_H - 1 - hud_queue._SUBSTEP_BAR_H
    assert bottom <= substep_bar_top, (
        "the user found the writing unreadable where it crossed the light blue substep progress bar")


def test_a_long_queue_looks_for_the_source_images_of_the_rows_it_draws_alone(monkeypatch):
    looked_for = []
    monkeypatch.setattr(derived_size, "resolve_input_image_path", looked_for.append)
    items = [_item(f"j{index}", source_image=f"frame_{index}.png [output]", typical_seconds=30)
             for index in range(40)]

    section = queue_section(items, (), first=10)
    section.thumbnails()

    assert sorted(set(looked_for)) == sorted(
        ["frame_0.png [output]", *(f"frame_{index}.png [output]" for index in range(10, 14))]), (
        "a slideshow's HUD builds its Job Queue each time it hears its Funestra, and looking for "
        "the source image of all forty waiting jobs on the disk held the window's thread")


def test_the_huds_line_about_another_apps_jobs_names_each_one_on_hover():
    _image, targets = _painted(queue_section([], ("backfill audio", None)))

    assert [button.tooltip for _rect, button in targets if not button.command] == [
        "backfill audio\n(no name)"]


def test_the_hud_lights_its_words_for_another_apps_jobs():
    lit, _targets = _painted(queue_section([], job_names(2)))
    unlit, _targets = _painted(queue_section([_item("his")], ()))

    assert _has(lit, BLUE_LIGHT)
    assert not _has(unlit, BLUE_LIGHT)


def test_an_info_icon_on_the_hud_follows_its_lit_words():
    image, targets = _painted(queue_section([], ("backfill audio",)))
    (x, y, width, height), = [rect for rect, button in targets if not button.command]
    lit_to = max(column for column in range(x, x + width) for row in range(y, y + height)
                 if image.getpixel((column, row))[:3] == tuple(BLUE_LIGHT))

    assert lit_to > x + text_width(load_font(SIZE_TINY), "1 job from another app") + 4


def _has(image, color) -> bool:
    return any(pixel[:3] == tuple(color) for _count, pixel in image.convert("RGB").getcolors(1 << 24))
