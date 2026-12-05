from __future__ import annotations

import hashlib
import io
import os
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from funestra.hud import (
    SYMBOL_FONT,
    ButtonGroundState,
    ButtonLook,
    button_ground,
    draw_button,
    draw_icon,
    load_font,
    text_width,
)
from funestra.hud_button import Button
from funestra.hud_icons import shared_icon
from funestra.hud_overlay import FOOT_DRAG, FOOT_MENU, FOOT_PRESS, FOOT_RELEASE, FOOT_WHEEL
from funestra.satellite_hud import (
    BLOCK_GAP,
    CTRL_BTN,
    ELLIPSIS,
    MAP_THUMB_LONG_SIDE,
    WORD_PAD,
    PaintedFoot,
    map_block_width,
)
from PIL import Image, ImageDraw
from PySide6.QtGui import QCursor
from shared_ui import palette
from shared_ui.icons_pil import paste_icon
from shared_ui.lettering import fit_text
from shared_ui.palette import (
    BG_BUTTON,
    BLUE,
    BLUE_LIGHT,
    BORDER_SUBTLE,
    TEXT_MUTED,
    TEXT_PRIMARY,
    Rgb,
)
from shared_ui.spacing import (
    BUTTON_ICON_INSET,
    BUTTON_RADIUS_HUD,
    GAP_MEDIUM,
    HAIRLINE,
)
from shared_ui.type_scale import SIZE_TINY

from origenerator.gallery.collection import Glyph
from origenerator.gui.hud_queue_thumbnails import (
    empty_thumbnail,
    fitted_frame,
    fitted_thumbnail,
    thumbnail_dates,
)
from origenerator.gui.inflight import (
    CANCEL_ALL_TEXT,
    CANCEL_ALL_TIP,
    CANCEL_TEXT,
    CLEAR_TEXT,
    FOLDER_CELLS,
    MOVE_DOWN_TIP,
    MOVE_UP_TIP,
    SHIELD_ALL_TEXT,
    SHIELD_ALL_TIP,
    SHIELD_TIP,
    START_NOW_TEXT,
    START_NOW_TOOLTIP,
    around_the_foreign_jobs,
    cancel_tooltip,
    clear_queue_tooltip,
    first_movable,
    foreign_jobs_tooltip,
    foreign_queue_text,
    jobs_to_cancel,
    jobs_to_shield,
    leading_job,
    movable,
    queue_lead_mark,
    queue_lead_text,
    queue_lead_tooltip,
    queue_wait_text,
    seconds_until_start,
    shield_every_job,
    starting_row_text,
)
from origenerator.gui.queue_row_menu import picks_cancel_below
from origenerator.workflows.derived_size import input_image_file

UP = "queue_up"
DOWN = "queue_down"
SHIELD = "queue_shield"
CANCEL = "queue_cancel"
SHIELD_ALL = "queue_shield_all"
CANCEL_ALL = "queue_cancel_all"
OPEN = "queue_open"
CLEAR = "queue_clear"
START_NOW = "queue_start_now"
FRAME = "queue_frame"

FRAME_TOOLTIP = "Open the folder this run will land in"

ROWS = 4
_DRAG_START = 6

_WORD_PAD = WORD_PAD
_GAP = GAP_MEDIUM
_ROW_H = CTRL_BTN + BLOCK_GAP
_BAR_H = CTRL_BTN
_BAR_PAD = GAP_MEDIUM
_SUBSTEP_BAR_H = 4
_CELL = CTRL_BTN
_CELL_GAP = HAIRLINE
_BLOCK_W = FOLDER_CELLS * _CELL + (FOLDER_CELLS - 1) * _CELL_GAP
_FRAME = MAP_THUMB_LONG_SIDE
_PLUS_W = 10
_PAREN_W = 5
_MARK_H = 8
_DROP_W = 2
_MARK = CTRL_BTN - 2 * BUTTON_ICON_INSET
_MARK_TO_WORD = 3
_HEIGHT = _FRAME + BLOCK_GAP + 2 * _MARK_H + ROWS * _ROW_H



@cache
def _caption_baseline(draw, text: str, top: int, *, with_substep_bar: bool) -> float:
    above_the_substep_bar = _BAR_H - (_SUBSTEP_BAR_H + 1 if with_substep_bar else 0)
    _left, ink_top, _right, ink_bottom = draw.textbbox((0, 0), text, font=_tiny(), anchor="ms")
    return top + above_the_substep_bar / 2 - (ink_top + ink_bottom) / 2


def _tiny():
    return load_font(SIZE_TINY)


@cache
def _glyphs():
    return load_font(SIZE_TINY, SYMBOL_FONT)


def _line_height() -> int:
    return sum(_tiny().getmetrics())


def _word_width(word: str) -> int:
    return text_width(_tiny(), word) + 2 * _WORD_PAD


@dataclass(frozen=True)
class _Canvas:
    image: Image.Image
    draw: ImageDraw.ImageDraw
    pointer: tuple[int, int] | None
    targets: list


def _on(rect, pointer) -> bool:
    if pointer is None:
        return False
    x, y, width, height = rect
    return x <= pointer[0] < x + width and y <= pointer[1] < y + height


@dataclass(frozen=True)
class JobLine:
    key: str
    lead: str
    note: str
    tooltip: str
    cancelable: bool
    cancel_tooltip: str
    shieldable: bool
    shielded: bool
    can_move_up: bool
    can_move_down: bool
    source_image: str | None
    source_video: str | None
    prompt_edited: bool
    folder: tuple[str, ...]
    made: Glyph | None = None

    @property
    def source(self) -> tuple[str | None, str | None]:
        return _source_of(self.source_image, self.source_video)


@dataclass(frozen=True)
class Leader:
    key: str
    frame: bytes | None
    source: tuple[str | None, str | None]
    prompt_edited: bool
    caption: str
    compact: str
    progress: tuple[int, int] | None
    pass_progress: tuple[int, int] | None
    wait: str
    start_now: bool = False


@dataclass(frozen=True)
class QueueSection:
    drawn: tuple[JobLine, ...] = ()
    count: int = 0
    leader: Leader | None = None
    foreign: tuple[str | None, ...] = ()
    any_to_shield: bool = False
    any_to_cancel: bool = False
    first: int = 0
    drop_at: int | None = None
    pointer: QueuePointer | None = field(default=None, compare=False)

    @property
    def idle_note(self) -> str:
        if self.leader is not None:
            return ""
        return foreign_queue_text(self.foreign) or ""

    def thumbnails(self) -> tuple[str | None, ...]:
        heads = self.leader.source if self.leader is not None else ()
        return (*heads, *(path for line in self.drawn for path in (*line.source, *line.folder)))

    def size(self) -> tuple[int, int]:
        return 0, _HEIGHT

    def paint(self, image, x: int, y: int, width: int,
              pointer: tuple[int, int] | None) -> list[tuple[tuple, Button]]:
        targets: list[tuple[tuple, Button]] = []
        self._paint_whats_in_flight(_Canvas(image, ImageDraw.Draw(image), pointer, targets), x, y, width)
        if self.pointer is not None:
            self.pointer.painted(targets, (x, y))
        return targets

    def _paint_for_all(self, canvas, x, y) -> None:
        column = _for_all_width()
        top = y + (_FRAME - 2 * CTRL_BTN - BLOCK_GAP) // 2
        _paint_shield_all(canvas, (x, top, column, CTRL_BTN), dim=not self.any_to_shield)
        _paint_button(canvas, (x, top + CTRL_BTN + BLOCK_GAP, column, CTRL_BTN),
                      Button(CANCEL_ALL, CANCEL_ALL_TEXT, CANCEL_ALL_TIP, width=column,
                             dim=not self.any_to_cancel))

    def _paint_whats_in_flight(self, canvas, x, y, width) -> None:
        image = canvas.image
        if self.leader is not None or self.foreign:
            self._paint_head(canvas, x, y, width)
        rows = y + _FRAME + BLOCK_GAP
        if not self.count:
            return
        self._paint_mark(image, x, rows, width, self.first > 0)
        self._paint_rows(canvas, x, rows + _MARK_H, width)
        self._paint_mark(image, x, rows + _MARK_H + ROWS * _ROW_H, width,
                         self.first + ROWS < self.count)

    def _paint_head(self, canvas, x, y, width) -> None:
        draw = canvas.draw
        if self.count:
            width = max(0, width - _GAP - _for_all_width())
            self._paint_for_all(canvas, x + width + _GAP, y)
        column, room = x, width
        if self.leader is not None:
            frame_width = self._paint_frame(canvas, x, y)
            rect = (x, y, frame_width, _FRAME)
            canvas.targets.append((rect, Button(f"{FRAME}|{self.leader.key}", "", FRAME_TOOLTIP)))
            column = x + frame_width + _GAP
            room = max(0, x + width - column)
        if self.foreign:
            room = max(0, room - _GAP - self._paint_word(
                canvas, column + room, y,
                Button(CLEAR, CLEAR_TEXT, clear_queue_tooltip(len(self.foreign)))))
        leader = self.leader
        under_the_bar = leader.wait if leader is not None else self.idle_note
        if leader is None and not under_the_bar:
            return
        self._paint_bar(draw, column, y, room)
        if under_the_bar:
            middle = y + _BAR_H + BLOCK_GAP + _line_height() / 2
            said = self._say(canvas, column, middle, room, under_the_bar)
            if leader is None and self.foreign:
                height = _line_height()
                canvas.targets.append(((column, round(middle - height / 2), said, height),
                                       Button("", "", foreign_jobs_tooltip(self.foreign))))
            if leader is not None and leader.start_now:
                word = _word_width(START_NOW_TEXT)
                self._paint_word(canvas, column + said + _GAP + word,
                                 round(middle - CTRL_BTN / 2),
                                 Button(START_NOW, START_NOW_TEXT, START_NOW_TOOLTIP))

    def _paint_word(self, canvas, right, y, button) -> int:
        word = _word_width(button.icon)
        _paint_button(canvas, (right - word, y, word, CTRL_BTN), button)
        return word

    def _say(self, canvas, x, y, room, text) -> int:
        names_jobs = bool(around_the_foreign_jobs(text, self.foreign)[1])
        info = text_width(_tiny(), " ") + _line_height() if names_jobs else 0
        before, jobs, after = around_the_foreign_jobs(
            fit_text(_tiny(), text, max(0, room - info)), self.foreign)
        end = x
        for part, color, gap in ((before, TEXT_MUTED, 0), (jobs, BLUE_LIGHT, info), (after, TEXT_MUTED, 0)):
            canvas.draw.text((end, y), part, font=_tiny(), anchor="lm", fill=(*color, 255))
            end += text_width(_tiny(), part) + gap
        if jobs:
            side = _line_height()
            left = x + text_width(_tiny(), before) + text_width(_tiny(), jobs) + info - side
            paste_icon(canvas.image, "info", (left, round(y - side / 2), side, side), BLUE_LIGHT)
        return end - x

    def _paint_bar(self, draw, x, y, width) -> None:
        draw.rounded_rectangle([x, y, x + width - 1, y + _BAR_H - 1], radius=BUTTON_RADIUS_HUD,
                               fill=(*BORDER_SUBTLE, 90), outline=(*BORDER_SUBTLE, 255))
        leader = self.leader
        if leader is None:
            return
        done = _fraction(leader.progress)
        if done:
            draw.rounded_rectangle([x, y, x + max(BUTTON_RADIUS_HUD, int(width * done)) - 1,
                                    y + _BAR_H - 1], radius=BUTTON_RADIUS_HUD, fill=(*BLUE, 255))
        substep = _fraction(leader.pass_progress)
        if substep is not None:
            foot = y + _BAR_H - 1 - _SUBSTEP_BAR_H
            draw.rectangle([x + 1, foot, x + width - 2, foot + _SUBSTEP_BAR_H - 1],
                           fill=(*BORDER_SUBTLE, 120))
            if substep:
                draw.rectangle([x + 1, foot, x + 1 + int((width - 3) * substep),
                                foot + _SUBSTEP_BAR_H - 1], fill=(*BLUE_LIGHT, 255))
        room = max(0, width - 2 * _BAR_PAD)
        caption = leader.caption
        if text_width(_tiny(), caption) > room:
            caption = leader.compact
        fitted = fit_text(_tiny(), caption, room)
        draw.text((x + width / 2, _caption_baseline(draw, fitted, y, with_substep_bar=substep is not None)),
                  fitted, font=_tiny(), anchor="ms", fill=(*TEXT_PRIMARY, 255))

    def _paint_frame(self, canvas, x, y) -> int:
        image, draw = canvas.image, canvas.draw
        live = fitted_frame(self.leader.frame, _FRAME)
        if live is not None:
            image.alpha_composite(live, (x, y + (_FRAME - live.height) // 2))
            return live.width
        return _paint_source(canvas, (x, y), _FRAME, self.leader.source,
                             self.leader.prompt_edited) or empty_thumbnail(draw, x, y, _FRAME)

    def _paint_rows(self, canvas, x, y, width) -> None:
        draw, targets = canvas.draw, canvas.targets
        for index, line in enumerate(self.drawn):
            row = y + index * _ROW_H
            if line.made is not None:
                draw_icon(canvas.image, line.made.name,
                          (x - BUTTON_ICON_INSET, row, CTRL_BTN, CTRL_BTN), _ink_of(line.made))
            cursor = x + _MARK + _GAP
            for verb, mark, tooltip, can_go in (
                    (UP, "chevron_up", MOVE_UP_TIP, line.can_move_up),
                    (DOWN, "chevron_down", MOVE_DOWN_TIP, line.can_move_down)):
                _paint_button(canvas, (cursor, row, CTRL_BTN, CTRL_BTN),
                              Button(f"{verb}|{line.key}", shared_icon(mark), tooltip,
                                     width=CTRL_BTN, dim=not can_go))
                cursor += CTRL_BTN + _GAP
            _paint_button(canvas, (cursor, row, CTRL_BTN, CTRL_BTN),
                          Button(f"{SHIELD}|{line.key}", shared_icon("shield"), SHIELD_TIP,
                                 width=CTRL_BTN, lit=line.shielded, dim=not line.shieldable))
            cursor += CTRL_BTN + _GAP
            word = _word_width(CANCEL_TEXT)
            _paint_button(canvas, (cursor, row, word, CTRL_BTN),
                          Button(f"{CANCEL}|{line.key}", CANCEL_TEXT, line.cancel_tooltip,
                                 width=word, dim=not line.cancelable))
            cursor += word + _GAP
            _paint_thumbnails(canvas, cursor, row, line)
            cursor += _BLOCK_W + _GAP
            room = max(0, x + width - cursor)
            lead = fit_text(_tiny(), line.lead, room)
            draw.text((cursor, row + CTRL_BTN / 2), lead, font=_tiny(), anchor="lm",
                      fill=(*TEXT_PRIMARY, 255))
            if line.note:
                said = cursor + text_width(_tiny(), lead) + _GAP
                draw.text((said, row + CTRL_BTN / 2),
                          fit_text(_tiny(), line.note, max(0, x + width - said)),
                          font=_tiny(), anchor="lm", fill=(*TEXT_MUTED, 255))
            targets.append(((x, row, width, CTRL_BTN),
                            Button(f"{OPEN}|{line.key}", "", line.tooltip)))
        self._paint_drop(draw, x, y, width)

    def _paint_drop(self, draw, x, y, width) -> None:
        if self.drop_at is None:
            return
        place = min(max(self.drop_at - self.first, 0), len(self.drawn))
        top = y + place * _ROW_H - _DROP_W // 2
        draw.rectangle([x, top, x + width - 1, top + _DROP_W - 1], fill=(*BLUE, 255))

    def _paint_mark(self, image, x, y, width, more: bool) -> None:
        if not more:
            return
        middle_x, middle_y = x + width / 2, y + _MARK_H / 2
        paste_icon(image, "more", (round(middle_x - ELLIPSIS / 2), round(middle_y - ELLIPSIS / 2),
                                   ELLIPSIS, ELLIPSIS), TEXT_PRIMARY)


def _ink_of(mark: Glyph) -> Rgb:
    return TEXT_PRIMARY if mark.color is None else getattr(palette, mark.color)


def _for_all_width() -> int:
    return max(_shield_all_width(), _word_width(CANCEL_ALL_TEXT))


def _shield_all_width() -> int:
    return _MARK + _MARK_TO_WORD + _word_width(SHIELD_ALL_TEXT)


def _paint_shield_all(canvas, rect, *, dim: bool) -> None:
    image, draw = canvas.image, canvas.draw
    x, y, width, height = rect
    ink = button_ground(
        draw, rect, BG_BUTTON, ButtonGroundState(hovered=_on(rect, canvas.pointer), dim=dim))
    left = x + (width - _shield_all_width()) // 2 + _WORD_PAD
    draw_icon(image, "shield", (left - BUTTON_ICON_INSET, y, height, height), ink)
    draw.text((left + _MARK + _MARK_TO_WORD, y + height / 2), SHIELD_ALL_TEXT,
              font=_tiny(), anchor="lm", fill=ink)
    canvas.targets.append((rect, Button(SHIELD_ALL, SHIELD_ALL_TEXT, SHIELD_ALL_TIP, width=width,
                                 dim=dim)))


def _paint_button(canvas, rect, button) -> None:
    draw_button(canvas.image, canvas.draw, rect, button, ButtonLook(
        hovered=_on(rect, canvas.pointer), icon_font=_glyphs(), word_font=_tiny()))
    canvas.targets.append((rect, button))


def _fraction(progress) -> float | None:
    if not progress or progress[1] <= 0:
        return None
    return min(1.0, max(0.0, progress[0] / progress[1]))


def _paint_source(canvas, at: tuple[int, int], side, source, prompt_edited: bool) -> int:
    image, draw = canvas.image, canvas.draw
    x, y = at
    frame = fitted_thumbnail(source[0], side)
    source_video = fitted_thumbnail(source[1], side, gray=True)
    if frame is None and source_video is None:
        return 0
    cursor = x
    if frame is not None:
        image.alpha_composite(frame, (cursor, y))
        cursor += side
    if source_video is not None:
        if frame is not None:
            draw.text((cursor + _PLUS_W / 2, y + side / 2), "+", font=_tiny(),
                      anchor="mm", fill=(*TEXT_MUTED, 255))
            cursor += _PLUS_W
        if prompt_edited:
            draw.text((cursor + _PAREN_W / 2, y + side / 2), "(", font=_tiny(),
                      anchor="mm", fill=(*TEXT_MUTED, 255))
            cursor += _PAREN_W
        image.alpha_composite(source_video, (cursor, y))
        cursor += side
        if prompt_edited:
            draw.text((cursor + _PAREN_W / 2, y + side / 2), ")", font=_tiny(),
                      anchor="mm", fill=(*TEXT_MUTED, 255))
            cursor += _PAREN_W
    return cursor - x


def _paint_thumbnails(canvas, x, y, line: JobLine) -> None:
    image, draw = canvas.image, canvas.draw
    if _paint_source(canvas, (x, y), _CELL, line.source, line.prompt_edited):
        return
    if not line.folder:
        return
    for index in range(FOLDER_CELLS):
        cell_x = x + index * (_CELL + _CELL_GAP)
        drawn = fitted_thumbnail(line.folder[index], _CELL) if index < len(line.folder) else None
        if drawn is None:
            empty_thumbnail(draw, cell_x, y, _CELL)
        else:
            image.alpha_composite(drawn, (cell_x, y))


def _source_of(source_image: str | None, source_video: str | None) -> tuple[str | None, str | None]:
    return input_image_file(source_image), source_video


def _line(item) -> JobLine:
    return JobLine(
        key=item.key,
        lead=queue_lead_text(item),
        note=starting_row_text(item.starting) or "",
        tooltip=f"{item.caption}\n\n{queue_lead_tooltip(item)}",
        cancelable=item.cancel is not None,
        cancel_tooltip=cancel_tooltip(item.populating),
        shieldable=item.shield is not None,
        shielded=item.shielded,
        can_move_up=item.move_up is not None,
        can_move_down=item.move_down is not None,
        source_image=item.source_image,
        source_video=item.source_video_thumbnail,
        prompt_edited=item.prompt_edited,
        folder=tuple(str(path) for path in item.folder_thumbnails[:FOLDER_CELLS]),
        made=queue_lead_mark(item),
    )


def _leader(item) -> Leader:
    return Leader(
        key=item.key,
        frame=item.reading.frame,
        source=_source_of(item.source_image, item.source_video_thumbnail),
        prompt_edited=item.prompt_edited,
        caption=item.reading.caption(),
        compact=item.reading.caption(compact=True),
        progress=item.reading.bars()[0],
        pass_progress=item.reading.bars()[1],
        wait=queue_wait_text(item.foreign_ahead, item.starts_at) or "",
        start_now=seconds_until_start(item.starts_at) is not None,
    )


def core_shows_the_queue(core, beside) -> bool:
    if core is None or not core.isVisible() or core.isMinimized():
        return False
    return beside is None or not beside.frameGeometry().contains(core.frameGeometry().center())


def queue_section(items, foreign: tuple[str | None, ...] = (), *, first: int = 0,
                  drop_at: int | None = None,
                  pointer: QueuePointer | None = None) -> QueueSection:
    first = max(0, min(first, len(items) - ROWS))
    return QueueSection(drawn=tuple(_line(item) for item in items[first:first + ROWS]),
                        count=len(items),
                        leader=_leader(lead) if (lead := leading_job(items)) else None,
                        foreign=foreign,
                        any_to_shield=bool(jobs_to_shield(items)),
                        any_to_cancel=bool(jobs_to_cancel(items)),
                        first=first,
                        drop_at=drop_at, pointer=pointer)


class QueueFoot:
    def __init__(self, actions, *, beside=lambda: None) -> None:
        self._actions = actions
        self._beside = beside
        self._items: list = []
        self._foreign: tuple[str | None, ...] = ()
        self.pointer = QueuePointer(self)
        if actions.queue_now is not None:
            self.set(*actions.queue_now())

    def set(self, items, foreign: tuple[str | None, ...] = ()) -> None:
        self._items = list(items)
        self._foreign = foreign

    @property
    def hud_queue(self) -> tuple[list, tuple[str | None, ...]]:
        return self._items, self._foreign

    def section(self) -> QueueSection | None:
        core = self._actions.core_window() if self._actions.core_window is not None else None
        if core_shows_the_queue(core, beside=self._beside()) or not (self._items or self._foreign):
            return None
        return queue_section(self._items, self._foreign, first=self.pointer.first,
                             drop_at=self.pointer.drop, pointer=self.pointer)

    def press(self, verb: str, payload: str) -> None:
        numbers = [int(part) for part in payload.split("|")]
        {FOOT_WHEEL: self.pointer.wheel, FOOT_PRESS: self.pointer.press,
         FOOT_DRAG: self.pointer.drag, FOOT_RELEASE: self.pointer.release,
         FOOT_MENU: self.pointer.menu}[verb](*numbers)

    def move(self, key: str, before: str | None) -> None:
        if self._actions.move is not None:
            self._actions.move(key, before)

    def clear_foreign_queue(self) -> None:
        if self._actions.clear_queue is not None:
            self._actions.clear_queue()

    def start_now(self) -> None:
        if self._actions.start_now is not None:
            self._actions.start_now()

    def cancel_all(self) -> None:
        if self._actions.cancel_all is not None:
            self._actions.cancel_all(self._beside())

    def menu_for(self, key: str) -> None:
        over = self._beside()
        if (self._actions.cancel_below is not None
                and picks_cancel_below(over, self._items, key, QCursor.pos())):
            self._actions.cancel_below(key, over)


class JobQueueFile:
    def __init__(self, hud_file: Path, side: str) -> None:
        self._hud_file = Path(hud_file)
        self._width = map_block_width(side)
        self._written: list[Path] = []
        self._kept: tuple[tuple, PaintedFoot] | None = None

    def of(self, section: QueueSection | None) -> PaintedFoot | None:
        if section is None:
            self.forget()
            return None
        drawn_from = (section, thumbnail_dates(section.thumbnails()))
        if self._kept is not None and self._kept[0] == drawn_from:
            foot = self._kept[1]
            if section.pointer is not None:
                section.pointer.painted(foot.targets, (0, 0))
            return foot
        foot = self._painted(section)
        self._kept = (drawn_from, foot)
        return foot

    def _painted(self, section: QueueSection) -> PaintedFoot:
        height = section.size()[1]
        image = Image.new("RGBA", (self._width, height), (0, 0, 0, 0))
        targets = section.paint(image, 0, 0, self._width, None)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        stamp = hashlib.sha1(buffer.getvalue()).hexdigest()[:12]
        painted = self._hud_file.with_name(f"{self._hud_file.stem}_foot_{stamp}.png")
        if not painted.exists():
            partial = painted.with_name(f"{painted.stem}.partial")
            partial.write_bytes(buffer.getvalue())
            os.replace(partial, painted)
        if painted not in self._written:
            self._written.append(painted)
        self._sweep(keeping=painted)
        return PaintedFoot(file=str(painted), width=self._width, height=height, stamp=stamp,
                           targets=tuple(targets))

    def forget(self) -> None:
        self._kept = None
        self._sweep(keeping=None)

    def _sweep(self, *, keeping: Path | None) -> None:
        self._written = [painted for painted in self._written
                         if painted == keeping or not _removed(painted)]


def _removed(path: Path) -> bool:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return False  # Windows refuses to delete a file another program has open; the next sweep takes it
    return True


class QueuePointer:
    def __init__(self, host) -> None:
        self._host = host
        self._buttons: list[tuple[tuple, str]] = []
        self.first = 0
        self._press: tuple[str, int, int, bool] | None = None
        self._drag: str | None = None
        self.drop: int | None = None

    def painted(self, targets, origin: tuple[int, int]) -> None:
        left, top = origin
        self._buttons = [((x - left, y - top, width, height), button.command)
                         for (x, y, width, height), button in targets]

    def where(self, command: str) -> tuple | None:
        return next((rect for rect, posted in self._buttons if posted == command), None)

    def press(self, px: int, py: int) -> None:
        verb, _, key = self._command_at(px, py).partition("|")
        if verb in (OPEN, FRAME):
            self._press = (key, px, py, verb == OPEN)
        elif verb in (UP, DOWN):
            item = self._item(key)
            move = None if item is None else item.move_up if verb == UP else item.move_down
            if move is not None:
                move()
        elif verb == SHIELD:
            item = self._item(key)
            if item is not None and item.shield is not None:
                item.shielded = not item.shielded
                item.shield(item.shielded)
        elif verb == CANCEL:
            item = self._item(key)
            if item is not None and item.cancel is not None:
                item.cancel()
        elif verb == SHIELD_ALL:
            shield_every_job(self._host.hud_queue[0])
        elif verb == CANCEL_ALL:
            self._host.cancel_all()
        elif verb == CLEAR:
            self._host.clear_foreign_queue()
        elif verb == START_NOW:
            self._host.start_now()

    def drag(self, px: int, py: int) -> None:
        if self._press is None:
            return
        key, start_x, start_y, draggable = self._press
        if self._drag is None:
            if not draggable or abs(px - start_x) + abs(py - start_y) < _DRAG_START:
                return
            item = self._item(key)
            if item is None or not movable(item):
                self._press = None
                return
            self._drag = key
        self.drop = self._drop_index(py)

    def release(self, px: int, py: int) -> None:
        pending, self._press = self._press, None
        dragged, drop = self._drag, self.drop
        self._drag, self.drop = None, None
        if dragged is not None:
            if drop is not None:
                self._drag_to(dragged, drop)
        elif pending is not None:
            item = self._item(pending[0])
            if item is not None:
                item.reveal()

    def wheel(self, steps: int, px: int, py: int) -> None:
        if not any(_on(rect, (px, py)) for rect, _key in self._rows()):
            return
        lines = len(self._host.hud_queue[0])
        self.first = max(0, min(self.first - steps, max(0, lines - ROWS)))

    def menu(self, px: int, py: int) -> None:
        key = next((key for (_x, y, _width, height), key in self._rows()
                    if y <= py < y + height), None)
        if key is not None:
            self._host.menu_for(key)

    def _command_at(self, px: int, py: int) -> str:
        return next((posted for rect, posted in self._buttons if _on(rect, (px, py))), "")

    def _rows(self) -> list[tuple[tuple, str]]:
        return [(rect, posted.partition("|")[2]) for rect, posted in self._buttons
                if posted.startswith(f"{OPEN}|")]

    def _item(self, key: str):
        return next((item for item in self._host.hud_queue[0] if item.key == key), None)

    def _drop_index(self, py: int) -> int:
        rows = self._rows()
        place = next((index for index, (rect, _key) in enumerate(rows)
                     if py < rect[1] + rect[3] / 2), len(rows))
        return max(first_movable(self._host.hud_queue[0]), self.first + place)

    def _drag_to(self, key: str, target: int) -> None:
        items = self._host.hud_queue[0]
        keys = [item.key for item in items]
        if key not in keys:
            return
        rest = [other for other in keys if other != key]
        landing = target - 1 if target > keys.index(key) else target
        if [*rest[:landing], key, *rest[landing:]] != keys:
            self._host.move(key, rest[landing] if landing < len(rest) else None)
